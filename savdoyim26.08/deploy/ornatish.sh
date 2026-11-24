#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════
#  Savdoyim — Ubuntu Server 22.04/24.04 ga BIR MARTA o'rnatish skripti
#
#  Ishlatish (serverda, loyiha papkasidan):
#     sudo bash deploy/ornatish.sh savdoyim.uz
#  Domen hali yo'q bo'lsa — kompyuterning lokal IP'sini bering:
#     sudo bash deploy/ornatish.sh 192.168.1.50
#
#  Qayta ishga tushirsa bo'ladi (idempotent): bor narsani buzmaydi,
#  mavjud .env va bazani saqlab qoladi.
# ═══════════════════════════════════════════════════════════════════════
set -euo pipefail

DOMEN="${1:-}"
if [ -z "$DOMEN" ]; then
    echo "Ishlatish: sudo bash deploy/ornatish.sh <domen yoki IP>"; exit 1
fi
[ "$(id -u)" -eq 0 ] || { echo "sudo bilan ishga tushiring"; exit 1; }

MANBA="$(cd "$(dirname "$0")/.." && pwd)"     # loyiha (git) papkasi
ILDIZ=/srv/savdoyim
APP=$ILDIZ/app
VENV=$ILDIZ/venv
FOYD=savdoyim
DB_NOMI=savdoyim
DB_USER=savdoyim

qadam() { echo; echo "━━━ $* ━━━"; }

qadam "1/9 Tizim paketlari"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-dev build-essential libpq-dev \
    postgresql postgresql-contrib redis-server nginx git curl rsync ufw fail2ban fonts-dejavu-core \
    unattended-upgrades
# Xavfsizlik yangilanishlari avtomatik o'rnatilsin
dpkg-reconfigure -f noninteractive unattended-upgrades || true
# Redis — umumiy kesh (login/kod hisoblagichlari, cheklovlar) barcha gunicorn jarayonlari uchun.
# Standart sozlamada faqat 127.0.0.1 ni tinglaydi (tashqaridan ochiq emas).
systemctl enable --now redis-server

qadam "2/9 Foydalanuvchi va papkalar"
# Alohida guruh: nginx (www-data) .env va kodni O'QIY OLMAYDI
getent group $FOYD >/dev/null || groupadd --system $FOYD
id -u $FOYD >/dev/null 2>&1 || useradd --system --create-home --home-dir $ILDIZ --shell /bin/bash -g $FOYD $FOYD
usermod -g $FOYD $FOYD
mkdir -p $ILDIZ
if [ "$MANBA" != "$APP" ]; then
    mkdir -p $APP
    # Kodni ko'chiramiz (.env, baza, media, venv — ko'chirilmaydi)
    rsync -a --delete \
        --exclude '.git' --exclude '.env' --exclude 'db.sqlite3' --exclude 'media/' \
        --exclude 'backups/' --exclude 'logs/' --exclude '.cache/' --exclude 'staticfiles/' \
        --exclude '__pycache__' --exclude '.venv' --exclude '.idea' \
        "$MANBA"/ $APP/
fi
mkdir -p $APP/media $APP/logs $APP/.cache $APP/backups $ILDIZ/static $ILDIZ/xato
chown $FOYD:$FOYD $ILDIZ
chown -R $FOYD:$FOYD $APP $ILDIZ/static
# /srv/savdoyim — 755 (src/ git papkasi sizniki bo'lib qoladi).
# app/ (kod, .env, media, zaxira) — faqat savdoyim. nginx faqat static/ va xato/ ni o'qiydi.
chmod 755 $ILDIZ $ILDIZ/static $ILDIZ/xato
chmod -R o-rwx $APP
chmod 750 $APP
chmod 700 $APP/backups
chmod +x $APP/deploy/*.sh
install -m 644 $APP/deploy/nginx/503.html $ILDIZ/xato/503.html

qadam "3/9 Python muhiti (venv) va kutubxonalar"
[ -d $VENV ] || sudo -u $FOYD python3 -m venv $VENV
sudo -u $FOYD $VENV/bin/pip install -q --upgrade pip wheel
sudo -u $FOYD $VENV/bin/pip install -q -r $APP/requirements.txt

qadam "4/9 PostgreSQL baza"
DB_PAROL=""
if [ -f $APP/.env ] && grep -q '^DB_PASSWORD=.\+' $APP/.env; then
    DB_PAROL=$(grep '^DB_PASSWORD=' $APP/.env | cut -d= -f2-)
else
    DB_PAROL=$(python3 -c "import secrets;print(secrets.token_urlsafe(24))")
fi
sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'" | grep -q 1 \
    || sudo -u postgres psql -c "CREATE ROLE $DB_USER LOGIN PASSWORD '$DB_PAROL';"
sudo -u postgres psql -c "ALTER ROLE $DB_USER PASSWORD '$DB_PAROL';" >/dev/null
sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NOMI'" | grep -q 1 \
    || sudo -u postgres createdb -O $DB_USER -E UTF8 $DB_NOMI
# Vaqt zonasi va kodlash
sudo -u postgres psql -c "ALTER DATABASE $DB_NOMI SET timezone TO 'Asia/Tashkent';" >/dev/null

qadam "5/9 .env (maxfiy sozlamalar)"
if [ ! -f $APP/.env ]; then
    KALIT=$(python3 -c "import secrets;print(secrets.token_urlsafe(50))")
    # To'lov kalitlarini bazada shifrlash kaliti (Fernet: 32 bayt, urlsafe base64)
    SHIFR=$(python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())")
    ADMIN_YOL="boshqaruv-$(python3 -c "import secrets;print(secrets.token_hex(4))")/"
    sed -e "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$KALIT|" \
        -e "s|^MAYDON_SHIFR_KALITI=.*|MAYDON_SHIFR_KALITI=$SHIFR|" \
        -e "s|^DJANGO_ALLOWED_HOSTS=.*|DJANGO_ALLOWED_HOSTS=$DOMEN,www.$DOMEN|" \
        -e "s|^CSRF_TRUSTED_ORIGINS=.*|CSRF_TRUSTED_ORIGINS=https://$DOMEN,https://www.$DOMEN|" \
        -e "s|^DB_PASSWORD=.*|DB_PASSWORD=$DB_PAROL|" \
        -e "s|^ADMIN_URL=.*|ADMIN_URL=$ADMIN_YOL|" \
        -e "s|^# STATIC_ROOT=.*|STATIC_ROOT=$ILDIZ/static|" \
        $APP/deploy/env.production.example > $APP/.env
    # Domen emas, IP berilgan bo'lsa (lokal tarmoq, HTTPS yo'q) — HTTPS majburlash o'chiriladi,
    # aks holda sayt ochilmaydi. Cloudflare Tunnel ulangach True qiling (DEPLOY.md, 5-bo'lim).
    if [[ "$DOMEN" =~ ^[0-9.]+$ ]]; then
        sed -i -e 's|^SECURE_SSL_REDIRECT=.*|SECURE_SSL_REDIRECT=False|' \
               -e 's|^SECURE_COOKIES=.*|SECURE_COOKIES=False|' \
               -e "s|^DJANGO_ALLOWED_HOSTS=.*|DJANGO_ALLOWED_HOSTS=$DOMEN|" \
               -e "s|^CSRF_TRUSTED_ORIGINS=.*|CSRF_TRUSTED_ORIGINS=http://$DOMEN|" $APP/.env
        echo ">>> IP rejimi: HTTPS majburlash o'chirildi (faqat lokal tarmoq uchun)."
    fi
    echo ">>> .env yaratildi. Admin panel manzili: https://$DOMEN/$ADMIN_YOL  (yozib qo'ying!)"
else
    echo ">>> .env mavjud — o'zgartirilmadi."
    if ! grep -q '^DB_PASSWORD=.\+' $APP/.env; then
        sed -i '/^DB_PASSWORD=/d' $APP/.env
        echo "DB_PASSWORD=$DB_PAROL" >> $APP/.env
        echo ">>> .env ga DB_PASSWORD qo'shildi."
    fi
fi
# Statik fayllar nginx o'qiy oladigan papkaga yig'iladi (app/ nginx uchun yopiq)
grep -q '^STATIC_ROOT=' $APP/.env || echo "STATIC_ROOT=$ILDIZ/static" >> $APP/.env
grep -q "^REDIS_URL=" $APP/.env || echo "REDIS_URL=redis://127.0.0.1:6379/1" >> $APP/.env
chown $FOYD:$FOYD $APP/.env
chmod 600 $APP/.env

qadam "6/9 Migratsiya va statik fayllar"
cd $APP
sudo -u $FOYD env DB_STATEMENT_TIMEOUT=0 $VENV/bin/python manage.py migrate --noinput
# Barkod bazasi fayli (barkodlar/barkodlar.csv) — yangi barkodlar bazaga qo'shiladi
sudo -u $FOYD $VENV/bin/python manage.py barkodlar --tozala || true
sudo -u $FOYD $VENV/bin/python manage.py barkodlar --yukla || true
sudo -u $FOYD $VENV/bin/python manage.py collectstatic --noinput -v 0
sudo -u $FOYD $VENV/bin/python manage.py check --deploy --fail-level ERROR

qadam "7/9 systemd xizmatlari"
cp $APP/deploy/systemd/*.service $APP/deploy/systemd/*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now savdoyim.service
systemctl enable --now savdoyim-zaxira.timer savdoyim-anomaliya.timer savdoyim-obuna.timer
if grep -q '^TELEGRAM_BOT_TOKEN=.\+' $APP/.env; then
    systemctl enable --now savdoyim-bot.service
else
    echo ">>> TELEGRAM_BOT_TOKEN bo'sh — bot o'chiq. Token qo'shgach: sudo systemctl enable --now savdoyim-bot"
fi

qadam "8/9 nginx"
cp $APP/deploy/nginx/proxy_params.conf /etc/nginx/snippets/savdoyim_proxy.conf
install -d -m 700 -o www-data -g www-data /var/cache/nginx/savdoyim_media   # rasm keshi
cp $APP/deploy/nginx/savdoyim.conf /etc/nginx/sites-available/savdoyim
ln -sf /etc/nginx/sites-available/savdoyim /etc/nginx/sites-enabled/savdoyim
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl enable nginx
systemctl reload nginx

qadam "9/9 Firewall (ufw) va fail2ban"
# AWS (deploy/aws): SSH SSM tunneli orqali keladi — 22-port ochilmaydi, faqat 80/443
if [ -f /etc/savdoyim-ssh-yopiq ]; then
    ufw default deny incoming >/dev/null
else
    ufw allow OpenSSH >/dev/null
fi
ufw allow 'Nginx Full' >/dev/null
ufw --force enable >/dev/null
cp $APP/deploy/fail2ban-savdoyim.conf /etc/fail2ban/jail.d/savdoyim.conf
install -m 644 $APP/deploy/logrotate-savdoyim /etc/logrotate.d/savdoyim
systemctl enable --now fail2ban
systemctl restart fail2ban

sleep 2
echo
if curl -fsS http://127.0.0.1/healthz -H "Host: $DOMEN" -H "X-Forwarded-Proto: https" | grep -q ok; then
    echo "✅ TAYYOR: server ishlayapti (healthz = ok)"
else
    echo "⚠️  healthz javob bermadi. Tekshiring: sudo journalctl -u savdoyim -n 50"
fi
cat <<EOF

Keyingi qadamlar (deploy/DEPLOY.md da batafsil):
  1) Admin yarating:   cd $APP && sudo -u $FOYD $VENV/bin/python manage.py createsuperuser
  2) .env ni to'ldiring: sudo nano $APP/.env   (SMTP, TELEGRAM_BOT_TOKEN)
     keyin:             sudo systemctl restart savdoyim savdoyim-bot
  3) Internetga chiqarish: Cloudflare Tunnel (deploy/DEPLOY.md, 5-bo'lim)
EOF

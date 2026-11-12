#!/usr/bin/env bash
# Kodni yangilash (yangi versiyani serverga chiqarish).
#   sudo bash /srv/savdoyim/app/deploy/yangilash.sh /yangi/kod/papkasi
# Papka berilmasa — /srv/savdoyim/src (git clone) dan `git pull` qilinadi.
#
# Tartib: zaxira -> kod -> kutubxonalar -> migratsiya -> statik -> tekshiruv -> qayta ishga tushirish.
# Biror qadam xato bersa — skript TO'XTAYDI, ishlab turgan sayt buzilmaydi
# (gunicorn eski kod bilan ishlashda davom etadi).
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "sudo bilan ishga tushiring"; exit 1; }

ILDIZ=/srv/savdoyim
APP=$ILDIZ/app
VENV=$ILDIZ/venv
SRC="${1:-$ILDIZ/src}"
FOYD=savdoyim

echo "━━━ 1/6 Yangilashdan oldin zaxira ━━━"
sudo -u $FOYD $APP/deploy/zaxira.sh

echo "━━━ 2/6 Yangi kod ━━━"
if [ -d "$SRC/.git" ]; then
    # git papka egasi nomidan (root nomidan emas — "dubious ownership" xatosi bo'lmasin)
    sudo -u "$(stat -c %U "$SRC")" git -C "$SRC" pull --ff-only
fi
[ -f "$SRC/manage.py" ] || { echo "Kod topilmadi: $SRC"; exit 1; }
rsync -a --delete \
    --exclude '.git' --exclude '.env' --exclude 'db.sqlite3' --exclude 'media/' \
    --exclude 'backups/' --exclude 'logs/' --exclude '.cache/' --exclude 'staticfiles/' \
    --exclude '__pycache__' --exclude '.venv' --exclude '.idea' \
    "$SRC"/ $APP/
chown -R $FOYD:$FOYD $APP
chmod -R o-rwx $APP
chmod 700 $APP/backups
chmod +x $APP/deploy/*.sh
install -m 644 $APP/deploy/nginx/503.html $ILDIZ/xato/503.html

cd $APP
echo "━━━ 3/6 Kutubxonalar ━━━"
sudo -u $FOYD $VENV/bin/pip install -q -r requirements.txt

echo "━━━ 4/6 Tekshiruv + migratsiya ━━━"
sudo -u $FOYD $VENV/bin/python manage.py check --deploy --fail-level ERROR
sudo -u $FOYD env DB_STATEMENT_TIMEOUT=0 $VENV/bin/python manage.py migrate --noinput
# Barkod bazasi fayli (barkodlar/barkodlar.csv) — yangi barkodlar bazaga qo'shiladi
sudo -u $FOYD $VENV/bin/python manage.py barkodlar --tozala || true
sudo -u $FOYD $VENV/bin/python manage.py barkodlar --yukla || true

echo "━━━ 5/6 Statik fayllar ━━━"
sudo -u $FOYD $VENV/bin/python manage.py collectstatic --noinput -v 0

echo "━━━ 6/6 Qayta ishga tushirish ━━━"
cp $APP/deploy/systemd/*.service $APP/deploy/systemd/*.timer /etc/systemd/system/
systemctl daemon-reload
# Yangi qo'shilgan taymerlar (eski serverda ham yoqilsin)
systemctl enable --now savdoyim-obuna.timer || true
# restart (reload emas): unit fayldagi o'zgarishlar ham qo'llansin; ~2-3 soniya uzilish
systemctl restart savdoyim
systemctl is-enabled --quiet savdoyim-bot 2>/dev/null && systemctl restart savdoyim-bot || true
cp $APP/deploy/nginx/proxy_params.conf /etc/nginx/snippets/savdoyim_proxy.conf
install -m 644 $APP/deploy/logrotate-savdoyim /etc/logrotate.d/savdoyim
install -d -m 700 -o www-data -g www-data /var/cache/nginx/savdoyim_media   # rasm keshi
cp $APP/deploy/nginx/savdoyim.conf /etc/nginx/sites-available/savdoyim && nginx -t && systemctl reload nginx

sleep 2
curl -fsS http://127.0.0.1/healthz | grep -q ok && echo "✅ Yangilandi, sayt ishlayapti" \
    || { echo "⚠️ healthz xato — sudo journalctl -u savdoyim -n 80"; exit 1; }

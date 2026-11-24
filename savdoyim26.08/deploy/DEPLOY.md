# Savdoyim — eski kompyuterni serverga aylantirish va deploy

> **AWS (Elastic IP) da ishga tushirish** — [aws/AWS.md](aws/AWS.md). U yerda server, o'zgarmas IP,
> faqat 80/443 port va kalit bilan SSH bitta skript bilan yaratiladi; qolgani shu yo'riqnomadagi kabi.

Bu yo'riqnoma bo'yicha **bir kunda** ishga tushadi. Hamma buyruqlar serverda (Ubuntu) bajariladi,
agar boshqacha yozilmagan bo'lsa.

Arxitektura:

```
Internet ─► Cloudflare (HTTPS) ─► cloudflared (tunnel) ─► nginx :80 ─► gunicorn (unix socket) ─► Django
                                                              │                                  │
                                                     /static/ ni o'zi beradi              PostgreSQL
Fon xizmatlari: savdoyim-bot (Telegram), savdoyim-zaxira.timer (03:30), savdoyim-anomaliya.timer (09:00), savdoyim-obuna.timer (har soat: obunani kartadan uzaytirish)
```

---

## 0. Kompyuterni tayyorlash (bir marta)

| Narsa | Tavsiya | Nega |
|---|---|---|
| RAM | kamida 4 GB (2 GB da ham ishlaydi, `GUNICORN_WORKERS=2`) | PostgreSQL + 3–5 worker |
| Disk | SSD bo'lsa juda yaxshi | HDD sekin, tez buziladi |
| BIOS | **"Restore on AC Power Loss" = Power On** | Svet o'chib-yonsa server o'zi yonadi |
| Elektr | UPS (ИБП) — hech bo'lmasa 10 daqiqalik | Baza yozilayotganda o'chsa buzilishi mumkin |
| Tarmoq | **Kabel** (Wi‑Fi emas) | Barqarorlik |
| Router | Serverga **doimiy lokal IP** (DHCP reservation, masalan 192.168.1.50) | IP o'zgarmasin |

## 1. Ubuntu Server 24.04 LTS o'rnatish

1. https://ubuntu.com/download/server dan ISO yuklab, **Rufus** bilan fleshkaga yozing.
2. O'rnatishda: til English, **"Install OpenSSH server" ni belgilang**, foydalanuvchi yarating.
3. O'rnatilgach, o'z kompyuteringizdan ulaning: `ssh foydalanuvchi@192.168.1.50`
4. Yangilang va uyqu rejimini o'chiring:

```bash
sudo apt update && sudo apt -y full-upgrade
```

```bash
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
```

Noutbuk bo'lsa — qopqoq yopilganda o'chmasin: `/etc/systemd/logind.conf` da
`HandleLidSwitch=ignore`, keyin `sudo systemctl restart systemd-logind`.

## 2. Kodni serverga olish

**Variant A — GitHub (repo private bo'lsa ham):**

```bash
sudo mkdir -p /srv/savdoyim && sudo chown $USER /srv/savdoyim
```

```bash
git clone https://github.com/afruzbackend/savdoyimtoliq.git /srv/savdoyim/src
```

Private repo parol so'raydi → GitHub'da *Settings → Developer settings → Personal access tokens*
(faqat shu repo, faqat `Contents: Read`) yarating va parol o'rniga shuni kiriting.

**Variant B — fleshka/scp:** Windows'dan `scp -r savdoyim foydalanuvchi@192.168.1.50:/srv/savdoyim/src`

## 3. Avtomatik o'rnatish (bitta buyruq)

Domen bo'lsa — domenni, hali bo'lmasa — lokal IP'ni bering:

```bash
cd /srv/savdoyim/src && sudo bash deploy/ornatish.sh savdoyim.uz
```

Skript o'zi qiladi: paketlar, `savdoyim` tizim foydalanuvchisi, venv, PostgreSQL baza va parol, Redis kesh,
`.env` (tasodifiy SECRET_KEY va **admin manzili** — ekranga chiqaradi, yozib oling!), migratsiya,
statik fayllar, systemd xizmatlari, nginx, firewall (ufw), fail2ban va oxirida `healthz` tekshiruvi.

## 4. Sozlashni tugatish

Admin (superuser) yarating:

```bash
cd /srv/savdoyim/app && sudo -u savdoyim /srv/savdoyim/venv/bin/python manage.py createsuperuser
```

`.env` ga email (Brevo SMTP) va Telegram bot tokenini yozing:

```bash
sudo nano /srv/savdoyim/app/.env
```

```bash
sudo systemctl restart savdoyim && sudo systemctl enable --now savdoyim-bot
```

> Diqqat: lokal kompyuterda bot ishlab tursa, serverdagini yoqishdan oldin lokaldagini o'chiring
> (bitta token — bitta bot jarayoni, aks holda Telegram `409 Conflict` beradi).

## 5. Internetga chiqarish — Cloudflare Tunnel (uy uchun eng to'g'ri yo'l)

Afzalligi: **oq IP kerak emas**, routerda port ochilmaydi, uy IP manzilingiz yashirin qoladi,
HTTPS sertifikat bepul va avtomatik, DDoS himoyasi bor.

1. Domen oling (masalan `.uz` — cctld.uz ro'yxatidagi registrator orqali) va https://dash.cloudflare.com
   ga qo'shing (bepul tarif). Registratorda NS serverlarni Cloudflare bergan ikkitasiga almashtiring.
2. Serverga `cloudflared` o'rnating:

```bash
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
```

```bash
echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" | sudo tee /etc/apt/sources.list.d/cloudflared.list
```

```bash
sudo apt update && sudo apt install -y cloudflared
```

3. Tunnel yarating (brauzer ochiladi — domenni tanlang):

```bash
cloudflared tunnel login
```

```bash
cloudflared tunnel create savdoyim
```

```bash
cloudflared tunnel route dns savdoyim savdoyim.uz
```

4. `deploy/cloudflared/config.yml.example` ni `/etc/cloudflared/config.yml` ga nusxalang,
   `<TUNNEL-ID>` ni `cloudflared tunnel list` dagi ID bilan almashtiring, `.json` faylni
   `~/.cloudflared/` dan `/etc/cloudflared/` ga ko'chiring. Keyin xizmat sifatida yoqing:

```bash
sudo cloudflared service install && sudo systemctl enable --now cloudflared
```

5. Cloudflare panelida: **SSL/TLS → Edge Certificates → Always Use HTTPS = On**.
6. Agar 3-qadamda IP bergan bo'lsangiz — `.env` da domenga moslang:
   `DJANGO_ALLOWED_HOSTS=savdoyim.uz`, `CSRF_TRUSTED_ORIGINS=https://savdoyim.uz`,
   `SECURE_SSL_REDIRECT=True`, `SECURE_COOKIES=True`, keyin `sudo systemctl restart savdoyim`.
7. HSTS standart yoqiq (`ENABLE_HSTS=True`). Barcha subdomenlar ham HTTPS'da bo'lsa: `HSTS_SUBDOMENLAR=True`.

**Muqobil (oq IP bo'lsa):** routerda 80 va 443 portni serverga yo'naltiring, keyin
`sudo apt install -y certbot python3-certbot-nginx && sudo certbot --nginx -d savdoyim.uz`.

## 6. Ishga tushirgandan keyin tekshirish ro'yxati

- [ ] `https://savdoyim.uz` ochiladi, qulf belgisi bor
- [ ] `http://` → avtomatik `https://` ga o'tadi
- [ ] `https://savdoyim.uz/admin/` → **404** (admin faqat `.env` dagi maxfiy manzilda)
- [ ] `https://savdoyim.uz/bunday-sahifa-yoq` → chiroyli 404 sahifa (Django sariq sahifasi emas!)
- [ ] Ro'yxatdan o'tish → email kodi keladi
- [ ] Do'kon: mahsulot qo'shish (rasm bilan), kassa sotuvi, chek QR, smena yopish
- [ ] Distribyutor: katalog → do'kon buyurtmasi → jo'natma → do'kon QR qabul → "Do'konlar hisobi"da qarz
- [ ] Telegram bot: `/start` → login → bugungi hisobot
- [ ] Zaxira: `sudo systemctl start savdoyim-zaxira && ls -lh /srv/savdoyim/app/backups`
- [ ] Svetni o'chirib-yoqib ko'ring: server o'zi yonib, sayt 2 daqiqada ochilsin

## 7. Kundalik boshqaruv

| Vazifa | Buyruq |
|---|---|
| Holat | `systemctl status savdoyim savdoyim-bot nginx postgresql cloudflared` |
| Jonli log | `sudo journalctl -u savdoyim -f` |
| Kam RAM (2 GB) | `.env` ga `GUNICORN_WORKERS=2`, keyin `sudo systemctl restart savdoyim` |
| Xato kodini topish (foydalanuvchi aytgan `A1B2C3…`) | `grep A1B2C3 /srv/savdoyim/app/logs/savdoyim.log` |
| Xavfsizlik logi (login xatolari, CSRF) | `tail -50 /srv/savdoyim/app/logs/xavfsizlik.log` |
| Qayta ishga tushirish | `sudo systemctl restart savdoyim` |
| Yangi versiya chiqarish | `sudo bash /srv/savdoyim/app/deploy/yangilash.sh` (o'zi zaxira oladi) |
| Qo'lda zaxira | `sudo systemctl start savdoyim-zaxira` |
| Disk joyi | `df -h /` |

**Zaxiradan tiklash** (diqqat — hozirgi bazani almashtiradi). Zaxira `--no-owner` bilan olingan,
shuning uchun uni **ilova foydalanuvchisi nomidan** tiklang (postgres nomidan tiklansa, jadvallar
postgres'niki bo'lib qoladi va sayt "permission denied" beradi):

```bash
sudo systemctl stop savdoyim savdoyim-bot
```

```bash
sudo -u postgres dropdb savdoyim && sudo -u postgres createdb -O savdoyim -E UTF8 savdoyim && sudo -u postgres psql -c "ALTER DATABASE savdoyim SET timezone TO 'Asia/Tashkent';"
```

```bash
cd /srv/savdoyim/app && sudo -u savdoyim bash -c 'set -a; . ./.env; PGPASSWORD="$DB_PASSWORD" psql -h localhost -U savdoyim -d savdoyim -v ON_ERROR_STOP=1 -f backups/savdoyim_2026-10-20_033000.sql'
```

> Zaxira endi `.sql.enc` (shifrlangan) holda saqlanadi. Avval oching (ZAXIRA_KALITI yoki .env dagi
> DJANGO_SECRET_KEY kerak), so'ng yuqoridagi psql buyrug'ida `.sql` faylni bering:
>
> ```bash
> cd /srv/savdoyim/app && sudo -u savdoyim /srv/savdoyim/venv/bin/python - backups/savdoyim_2026-10-20_033000.sql.enc /tmp/tiklash.sql <<'EOF'
> import base64, hashlib, sys
> from pathlib import Path
> from cryptography.fernet import Fernet
> from dotenv import dotenv_values
> env = dotenv_values('.env'); src, dst = Path(sys.argv[1]), Path(sys.argv[2])
> k = (env.get('ZAXIRA_KALITI') or '').strip().encode() or base64.urlsafe_b64encode(
>     hashlib.sha256(f"zaxira:{env.get('DJANGO_SECRET_KEY','')}".encode()).digest())
> dst.write_bytes(Fernet(k).decrypt(src.read_bytes()))
> EOF
> sudo cp /tmp/tiklash.sql backups/ && sudo rm -f /tmp/tiklash.sql
> ```

```bash
sudo systemctl start savdoyim savdoyim-bot
```

Zaxira **shu kompyuterda** turadi — disk buzilsa, u ham yo'qoladi. `.env` da tashqi nusxani yoqing:
`ZAXIRA_S3=s3://bucket/savdoyim` (AWS — `deploy/aws/AWS.md` → «Tashqi zaxira») yoki
`ZAXIRA_NUSXA_PAPKA` (tashqi disk/fleshka).

**Zaxira tiklanishini tekshirish** — oyiga bir marta va har katta yangilanishdan keyin. Eng yangi zaxirani
vaqtinchalik bazaga tiklab, qatorlar sonini solishtiradi; ishlab turgan bazaga tegmaydi:

```bash
sudo bash /srv/savdoyim/app/deploy/zaxira_tekshir.sh
```

## 8. Lokal (Windows) ma'lumotlarni serverga ko'chirish (ixtiyoriy)

Windows'da (loyiha papkasida):

```bash
python manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.permission -e sessions -e admin.logentry -e authtoken --indent 2 -o malumot.json
```

`malumot.json` va `media/` papkasini serverga ko'chiring, keyin serverda:

```bash
cd /srv/savdoyim/app && sudo -u savdoyim /srv/savdoyim/venv/bin/python manage.py loaddata /tmp/malumot.json
```

## 9. Xavfsizlik — o'rnatgandan keyin albatta

- SSH'ni kalit bilan qiling va parolni o'chiring: Windows'da `ssh-keygen`, `ssh-copy-id`, keyin
  `/etc/ssh/sshd_config` da `PasswordAuthentication no`, `sudo systemctl restart ssh`.
- PostgreSQL faqat `localhost` da tinglaydi (Ubuntu standarti) — 5432 portni ochmang.
- `.env` faqat `savdoyim` foydalanuvchiga o'qiladi (640). Uni hech kimga yubormang.
- **Sirni almashtirish:** `.env` fayli boshqalarga (chat, skrinshot, audit) tushgan bo'lsa, quyidagilarni
  yangilang: `DJANGO_SECRET_KEY`, `DB_PASSWORD` (`ALTER USER savdoyim WITH PASSWORD '...'`), Brevo/SMTP
  kaliti, Telegram bot tokeni (`/revoke` orqali), to'lov tizimlari (Payme/Click/TezCheck) kalitlari,
  `MAYDON_SHIFR_KALITI` (eskisini `MAYDON_SHIFR_ESKI` ga yozib), `ZAXIRA_KALITI`.
  `DJANGO_SECRET_KEY` almashsa barcha sessiyalar tugaydi; `ZAXIRA_KALITI` alohida berilmagan bo'lsa,
  eski shifrlangan zaxiralar ochilmay qoladi — shuning uchun uni doim alohida saqlang.
- GitHub repo **private** bo'lsin.
- Tunnel rejimida routerda **hech qanday port ochilmaydi** — ochmang.

## 10. Muammo bo'lsa

| Belgi | Sabab / yechim |
|---|---|
| `502 Bad Gateway` / "Tizim yangilanmoqda" | gunicorn ishlamayapti: `sudo journalctl -u savdoyim -n 80` |
| `400 Bad Request` | domen `DJANGO_ALLOWED_HOSTS` da yo'q |
| Forma yuborilganda "Sahifa eskirgan" | `CSRF_TRUSTED_ORIGINS` da `https://domen` yo'q |
| Sayt cheksiz qayta yo'naltiradi | `TRUST_X_FORWARDED_FOR=True` va nginx konfiguratsiyasi o'rnatilganini tekshiring |
| Hamma bir xil IP'dan kirgandek bloklanadi | `TRUST_X_FORWARDED_FOR=True` emas |
| Rasm yuklanmaydi (413) | fayl 15 MB dan katta |
| Bot javob bermaydi | `sudo journalctl -u savdoyim-bot -n 50`; boshqa joyda shu token bilan bot ishlamayotganini tekshiring |
| Email kelmaydi | `.env` SMTP_*; Brevo'da yuboruvchi email tasdiqlanganmi |

## 11. Uy kompyuteridan VPS'ga ko'chish (birinchi mijozlar to'lay boshlaganda)

Uy serveri pilot uchun yetadi, lekin svet yoki internet o'chsa, haydovchi ham, do'kon ham to'xtaydi.
VPS'da `ornatish.sh` xuddi shunday ishlaydi (Ubuntu 24.04, kamida 2 GB RAM). Ko'chish ~1 soat,
ish to'xtashi — faqat oxirgi zaxira va tiklash vaqti (10–15 daqiqa). Kechqurun, savdo yo'q paytda qiling.

**1. VPS'ni tayyorlash** — yuqoridagi 2–4-bo'limlarni VPS'da bajaring (kod, `ornatish.sh`, `.env`).
`.env` dagi kalitlarni (TELEGRAM_BOT_TOKEN, SMTP_*, AI kaliti, Payme/Click) eski serverdan qo'lda ko'chiring.
`DJANGO_SECRET_KEY` va `ADMIN_URL` yangisi qolishi mumkin (hamma faqat bir marta qayta kiradi).

**2. Eski serverda — yozishni to'xtatib, oxirgi zaxirani olish:**

```bash
sudo systemctl stop savdoyim savdoyim-bot && sudo systemctl start savdoyim-zaxira
```

**3. Zaxirani VPS'ga ko'chirish** (eski serverdan; `VPS_IP` — yangi server manzili):

```bash
rsync -avz /srv/savdoyim/app/backups/ /srv/savdoyim/app/media root@VPS_IP:/root/kochish/
```

**4. VPS'da tiklash.** Avval zaxirani ilova papkasiga qo'ying (tiklash `savdoyim` foydalanuvchisi nomidan
ishlaydi va `/root` ni o'qiy olmaydi):

```bash
sudo mkdir -p /srv/savdoyim/app/backups && sudo cp /root/kochish/savdoyim_*.sql /srv/savdoyim/app/backups/ && sudo chown -R savdoyim:savdoyim /srv/savdoyim/app/backups
```

So'ng 7-bo'limdagi "Zaxiradan tiklash" buyruqlari — `.sql` fayl sifatida `backups/` dagi eng yangisini bering.
Keyin rasmlar:

```bash
sudo rsync -a /root/kochish/media/ /srv/savdoyim/app/media/ && sudo chown -R savdoyim:savdoyim /srv/savdoyim/app/media
```

```bash
sudo systemctl start savdoyim savdoyim-bot
```

**5. Trafikni VPS'ga burish:**
- Cloudflare Tunnel bo'lsa — eski serverdagi `/etc/cloudflared/` ni VPS'ga ko'chirib, 5-bo'limdagidek xizmatni
  yoqing, keyin eski serverda `sudo systemctl disable --now cloudflared`.
- Yoki domen A-yozuvini VPS IP'siga yo'naltirib, `sudo certbot --nginx -d domen.uz` (nginx konfiguratsiyasidagi B variant).

**6. Tekshirish** — 6-bo'limdagi ro'yxat. Eski serverni bir hafta o'chirib, lekin buzmasdan saqlang (orqaga qaytish uchun).

**7. Zaxira boshqa joyda ham tursin.** VPS diski ham yagona nuqta. Haftada bir marta (yoki Windows
"Task Scheduler" bilan avtomatik) zaxirani uyingizdagi kompyuterga torting — Windows PowerShell'da:

```bash
scp -r root@VPS_IP:/srv/savdoyim/app/backups C:\Savdoyim-zaxira
```

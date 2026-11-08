# Savdoyim

**Distribyutorning do'kon tarmog'i, nasiya va yetkazib berishini boshqaruvchi tizim.**

Distribyutor do'konlarga tovar jo'natadi, haydovchi yetkazadi, do'kon QR orqali qabul qiladi — qarz o'zi yoziladi,
to'lov (naqd, bank o'tkazmasi, nasiya) belgilanadi va undiriladi. Do'kon tomonida esa oflayn ishlaydigan kassa,
ombor va qarz daftar bor. Interfeys o'zbekcha (rus va ingliz tillari ham bor).

> Holat: **pilot**. Payme/Click onlayn to'lov va hisob-faktura (PDF) bor; fiskal chek (OFD) va elektron hisob-faktura
> yuborish hali yo'q — qarang: [Yo'l xaritasi](#yol-xaritasi).

## Asosiy imkoniyatlar

| Kim | Nima qiladi |
|-----|-------------|
| **Distribyutor** | Katalog, do'kon buyurtmalari, jo'natma (barkod bilan tekshirib), to'lov turi, nasiya limiti va muddati, akt-sverka, hisob-faktura (PDF), Payme/Click orqali qarz undirish, haydovchilar kassasi, jonli GPS kuzatuv, pilot KPI (DSO, yetkazish aniqligi, faol do'konlar) |
| **Haydovchi** | Jo'natmani GPS bilan olish/yetkazish, do'kondan pul olish, QR ko'rsatish |
| **Do'kon egasi** | Kassa (oflayn ham), tarozi/PLU, ombor, inventarizatsiya, qarz daftar, jo'natmani QR bilan qabul (qisman ham), distribyutorlarga qarzim, hisobot (PDF/Excel), Telegram hisobot |
| **Sotuvchi** | Kassa, qaytarish, qarz to'lovi. Do'konga faqat so'rov orqali, egasi tasdiqlagach ulanadi |
| **Zavod** | Distribyutor buyurtmalari, jo'natish va to'lov turi |
| **Mijoz / mehmon** | Mahsulot qidirish, eng yaqin do'kon (GPS), do'kon joylashuvi va marshrut, onlayn buyurtma |
| **Admin** | Markaziy barkod bazasi (aqlli qidiruv), Django admin |

## Texnologiyalar

Django 5.2 LTS · Python 3.12 · PostgreSQL · Django REST Framework · vanilla JS + PWA (oflayn kassa) · Leaflet/OSRM xarita ·
WhiteNoise · gunicorn + nginx · Cloudflare Tunnel.

## Lokal ishga tushirish

```bash
python -m venv ../.venv
../.venv/Scripts/activate            # Linux/Mac: source ../.venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # DJANGO_DEBUG=True qiling, kerak bo'lsa DB_* ni to'ldiring
python manage.py migrate
python manage.py barkodlar --yukla   # barkod bazasi (faqat O'zbekiston, 478...)
python manage.py test_akkauntlar     # har rol uchun sinov akkauntlari (TEST_AKKAUNTLAR.txt ga yoziladi)
python manage.py runserver
```

Lokal ishlab chiqishda `.env` da `DJANGO_DEBUG=True` qo'ying. Brauzer: http://127.0.0.1:8000

## Testlar va CI

```bash
python manage.py test
```

Har push'da GitHub Actions PostgreSQL bilan `check`, `makemigrations --check`, `migrate` va to'liq testlarni ishlatadi
(`.github/workflows/testlar.yml`).

## Deploy

Ubuntu + PostgreSQL + gunicorn + nginx + Cloudflare Tunnel, avtomatik zaxira: [deploy/DEPLOY.md](deploy/DEPLOY.md).
Yangilash: `deploy/yangilash.sh` (migratsiya, statik fayllar, barkod bazasini tozalash/yuklash).

## Hujjatlar

- [deploy/DEPLOY.md](deploy/DEPLOY.md) — serverga o'rnatish, yangilash, zaxira
- [docs/TELEGRAM_BOT.md](docs/TELEGRAM_BOT.md) — Telegram botni ulash
- [docs/PILOT_SINOV.md](docs/PILOT_SINOV.md) — pilot sinov rejasi
- Foydalanuvchi uchun: `/user/maxfiylik/` (maxfiylik siyosati), `/user/shartlar/` (foydalanish shartlari)

## Yo'l xaritasi

1. Onlayn to'lov — TezCheck (Click, Payme, Uzum, Uzcard/Humo bitta ulanishda) va to'g'ridan-to'g'ri Payme/Click: kod tayyor, real kalitlar bilan sinov qoldi
2. Elektron hisob-faktura (Didox / Faktura.uz API, ERI imzo) — hozir PDF asos chiqadi
3. Haydovchi uchun native Android ilova (ekran o'chganda ham fon GPS) — hozir PWA: ekran yoqiq turadi, oflayn GPS navbati bor
4. Fiskal chek — do'kon POS sifatida sotilganda

# Savdoyim

**Distribyutorning do'kon tarmog'i, nasiya va yetkazib berishini boshqaruvchi tizim.**

Distribyutor do'konlarga tovar jo'natadi, haydovchi yetkazadi, do'kon QR orqali qabul qiladi — qarz o'zi yoziladi,
to'lov (naqd, bank o'tkazmasi, nasiya) belgilanadi va undiriladi. Do'kon tomonida esa oflayn ishlaydigan kassa,
ombor va qarz daftar bor. Interfeys o'zbekcha, rus va ingliz tillari ham bor. Sayt telefonda ham to'liq ishlaydi,
Android ilova va Telegram bot bilan birga keladi.

> Holat: **pilot**. Payme/Click/TezCheck onlayn to'lov va hisob-faktura (PDF) bor; fiskal chek (OFD) va elektron
> hisob-faktura yuborish hali yo'q — qarang: [Yo'l xaritasi](#yol-xaritasi).

## Mundarija

- [Rollar va imkoniyatlar](#rollar-va-imkoniyatlar)
- [Modullar](#modullar)
- [Xavfsizlik](#xavfsizlik)
- [Texnologiyalar](#texnologiyalar)
- [Loyiha tuzilishi](#loyiha-tuzilishi)
- [Lokal ishga tushirish](#lokal-ishga-tushirish)
- [Sozlamalar (.env)](#sozlamalar-env)
- [Boshqaruv buyruqlari](#boshqaruv-buyruqlari)
- [Fon vazifalari](#fon-vazifalari)
- [Telegram bot](#telegram-bot)
- [Mobil ilova](#mobil-ilova)
- [Testlar](#testlar)
- [Deploy](#deploy)
- [Hujjatlar](#hujjatlar)
- [Yo'l xaritasi](#yol-xaritasi)

## Rollar va imkoniyatlar

| Kim | Nima qiladi |
|-----|-------------|
| **Distribyutor** | Katalog, do'kon buyurtmalari, jo'natma (barkod bilan tekshirib), to'lov turi, nasiya limiti va muddati, akt-sverka, hisob-faktura (PDF), Payme/Click/TezCheck orqali qarz undirish, haydovchilar kassasi, jonli GPS kuzatuv, zavoddan buyurtma va omborga kirim (nakladnoy), pilot KPI (DSO, yetkazish aniqligi, faol do'konlar) |
| **Haydovchi** | Jo'natmani GPS bilan olish/yetkazish, do'kondan pul olish (qayta bosilsa ikki marta yozilmaydi), QR ko'rsatish, oflayn GPS navbati |
| **Do'kon egasi** | Kassa (oflayn ham), tezkor mahsulot qo'shish (kassadan turib), tarozi/PLU, ombor, inventarizatsiya, qarz daftar, jo'natmani QR bilan qabul (qisman ham), distribyutorlarga qarzim, hisobot (PDF/Excel), AI hisobot yordamchisi, anomaliya ogohlantirishlari, soliq sozlamasi, obuna va promokod, Telegram hisobot |
| **Sotuvchi** | Kassa, qaytarish, qarz to'lovi. Do'konga faqat so'rov orqali, egasi tasdiqlagach ulanadi |
| **Zavod** | Distribyutor buyurtmalari, qabul/bekor qilish, jo'natish va to'lov turi |
| **Mijoz / mehmon** | Mahsulot qidirish, eng yaqin do'kon (GPS), do'kon joylashuvi va marshrut, onlayn buyurtma (rezerv bilan) |
| **Admin** | Markaziy barkod bazasi (aqlli qidiruv), tariflar va promokodlar, Django admin (faqat serverning o'zidan) |

Zavod va distribyutor sifatida ro'yxatdan o'tgan hisob admin tasdiqlagunicha faqat kutish sahifasini ko'radi.

## Modullar

| Modul | Vazifasi |
|-------|----------|
| `users/` | Ro'yxatdan o'tish, kirish, rollar, profil, bildirishnomalar, audit jurnali, xavfsizlik middleware'lari, Telegram bot, zaxira buyruqlari |
| `dokon/` | Do'kon egasi va sotuvchi paneli, sotuvchini ulash so'rovlari |
| `mahsulot/` | Mahsulotlar, kategoriyalar, markaziy barkod bazasi va uni import/tozalash buyruqlari |
| `kassa/` | Kassa (oflayn navbat bilan), cheklar, qaytarish, qarz daftar, hisobotlar (PDF/Excel), anomaliya aniqlash |
| `buyurtma/` | Mijozning onlayn buyurtmalari, mahsulot rezervi va uning muddati |
| `yetkazib_beruvchi/` | Distribyutor: katalog, jo'natma, haydovchilar, GPS kuzatuv, nasiya, akt-sverka, hisob-faktura, onlayn to'lov |
| `taminot/` | Zavod → distribyutor ta'minot zanjiri: zavod katalogi, buyurtmalar, omborga kirim (nakladnoy) |
| `obuna/` | SaaS obuna: tariflar, TezCheck orqali to'lov, Payme Subscribe orqali har oy avtomatik yechish, promokodlar |
| `soliq/` | Do'konning soliq turi (QQS 12%, patent, soddalashtirilgan) va stavkasi |
| `chat/` | Foydalanuvchilar o'rtasida yozishma (do'kon ↔ distribyutor va boshqalar) |
| `ai/` | AI hisobot yordamchisi: hisobotni tahlil qiladi (nega shunday, nima qilish kerak) va faqat hisobot bo'yicha savollarga javob beradi |
| `api/` | REST API (token bilan, 30 kunlik muddat) — [api/README.md](api/README.md) |

**Anomaliya aniqlash** (`kassa/anomaliya_service.py`) — LLM'siz, qoidalar asosida: kassadagi kamomad, minusga
tushgan qoldiq, sotilmay turgan tovar (yangi qo'shilganlari hisobga olinmaydi), kam qolgan tovar va boshqalar.
Natija dashboard'da ko'rinadi va har kuni ertalab Telegram'ga yuboriladi.

**Ko'p tillilik** — sahifalar o'zbekcha yoziladi, rus va ingliz tarjimasi brauzerda lug'at orqali qo'yiladi
(`static/i18n.js`, `static/i18n-dict.js`). Yangi matn qo'shsangiz, lug'atga ham qo'shing.

**Telefon interfeysi** — 768px dan tor ekranda: har rol uchun pastki menyu (`templates/partials/pastki_menyu.html`),
jadvallar kartaga aylanadi (`table.sv-kj`), tugmalar kamida 44px, kiritish maydonlari 16px (iPhone kattalashtirmasin),
oynalar pastdan chiqadi. Kassada pastki panel savatdagi tovarlar soni, jami summa va "To'lov" tugmasini ko'rsatadi.

## Xavfsizlik

- Django admin internetdan yopiq — faqat serverning o'zidan (SSH tunnel) ochiladi, manzili `ADMIN_URL` bilan o'zgartiriladi.
- Kirishda va promokod kiritishda xato urinishlar soni cheklanadi (hisob va IP bo'yicha), keyin vaqtincha bloklanadi.
- Parol o'zgartirilganda boshqa barcha qurilmalardagi sessiyalar yopiladi.
- Har so'rov faqat o'z do'koni/distribyutori ma'lumotini ko'radi (IDOR tekshiruvlari testlarda).
- To'lov kalitlari bazada shifrlangan (`MAYDON_SHIFR_KALITI`), baza zaxirasi ham shifrlanadi (`ZAXIRA_KALITI`).
- Xavfsizlik sarlavhalari (CSP, Permissions-Policy, HSTS, X-Frame-Options: DENY), juda katta so'rovlar Django'gacha rad etiladi.
- Pul bilan bog'liq amallar audit jurnaliga yoziladi; to'lov yozuvlarini o'chirib bo'lmaydi (`PROTECT`).
- Serverda fail2ban, faqat 80/443 portlar ochiq, SSH faqat kalit bilan — [deploy/aws/AWS.md](deploy/aws/AWS.md).

## Texnologiyalar

Django 5.2 LTS · Python 3.12 · PostgreSQL · Django REST Framework · vanilla JS + PWA (oflayn kassa) · Leaflet/OSRM xarita ·
pyTelegramBotAPI · WhiteNoise · gunicorn + nginx · Cloudflare Tunnel · Flutter (Android WebView ilova).

## Loyiha tuzilishi

```
settings.py, urls.py, wsgi.py   Django sozlamalari va marshrutlar
users/ dokon/ mahsulot/ kassa/ buyurtma/ yetkazib_beruvchi/ taminot/ obuna/ soliq/ chat/ ai/ api/
templates/                      HTML sahifalar (partials/ — umumiy qismlar, xato/ — 403/404/500)
static/                         css/asos.css, js/asos.js, i18n lug'ati, rasmlar
barkodlar/                      markaziy barkod bazasi (CSV alohida qo'yiladi)
deploy/                         server: nginx, systemd, gunicorn, zaxira, fail2ban, AWS skriptlari
docs/                           Telegram bot va pilot sinov qo'llanmalari
```

## Lokal ishga tushirish

```bash
python -m venv ../.venv
../.venv/Scripts/activate            # Linux/Mac: source ../.venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # DJANGO_DEBUG=True qiling, kerak bo'lsa DB_* ni to'ldiring
python manage.py migrate
python manage.py barkodlar --yukla   # barkod bazasi (barkodlar/barkodlar.csv alohida qo'yiladi)
python manage.py test_akkauntlar     # har rol uchun sinov akkauntlari (TEST_AKKAUNTLAR.txt ga yoziladi)
python manage.py runserver
```

Brauzer: http://127.0.0.1:8000. PostgreSQL'siz sinab ko'rish uchun `.env` da `DB_ENGINE=sqlite` qo'ying.

Birinchi admin: `python manage.py createsuperuser`. Do'kon egasi obunasiz faqat obuna oynasini ko'radi —
tarifni admin paneldan qo'shing yoki promokod yarating (pastda).

## Sozlamalar (.env)

To'liq ro'yxat izohlari bilan — `.env.example`. Asosiylari:

| O'zgaruvchi | Nima uchun |
|-------------|------------|
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | Django asoslari. `DEBUG=False` da kalit va domenlar majburiy |
| `DB_ENGINE`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | Baza (`postgres` yoki `sqlite`) |
| `SECURE_SSL_REDIRECT`, `SECURE_COOKIES`, `ENABLE_HSTS`, `TRUST_X_FORWARDED_FOR` | HTTPS va proxy sozlamalari |
| `ADMIN_URL` | Admin panel manzili (taxmin qilinmasin) |
| `MAYDON_SHIFR_KALITI` | To'lov kalitlarini shifrlash. Bir marta yaratiladi, o'zgartirilmaydi |
| `ONLAYN_TOLOV` | Distribyutorlar uchun Payme/Click/TezCheck onlayn to'lovini yoqish |
| `SAAS_TEZCHECK_*`, `PAYME_SUBSCRIBE_*` | Platforma obunasi: to'lov va kartadan avtomatik yechish |
| `TELEGRAM_BOT_TOKEN` | Telegram bot |
| `SMTP_HOST`, `SMTP_LOGIN`, `SMTP_PAROL`, `SMTP_FROM` | Email (parolni tiklash), Brevo SMTP |
| `TOKENROUTER_API_KEY`, `AI_BASE_URL`, `AI_MODEL`, `AI_API` | AI hisobot yordamchisi (OpenAI-mos API). Bo'sh bo'lsa AI o'chadi |
| `ZAXIRA_KALITI`, `ZAXIRA_YUBORISH` | Zaxirani shifrlash va serverdan tashqariga yuborish |
| `API_TOKEN_KUN` | REST API token muddati (standart 30 kun) |
| `REDIS_URL` | Ixtiyoriy: bir nechta worker uchun umumiy kesh |

## Boshqaruv buyruqlari

| Buyruq | Vazifasi |
|--------|----------|
| `barkodlar --yukla` | Markaziy barkod bazasini CSV'dan yuklash |
| `import_barkod`, `import_soliq_barkod`, `import_narxbozor_barkod` | Barkodlarni turli manbalardan import qilish |
| `tozala_barkod`, `uzbek_barkod` | Barkod nomlarini tozalash, o'zbek do'konlariga moslash |
| `promokod_yarat --soni 10 --oylar 1` | Bepul obuna promokodlari (`SV-XXXXXXXXXX`). `--muddat`, `--izoh`, `--fayl` ham bor |
| `obuna_avto_yechish` | Muddati kelgan obunalar uchun kartadan pul yechish |
| `anomaliya_yubor` | Do'kon egalariga anomaliya xulosasini Telegram'ga yuborish |
| `nasiya_eslatma` | Muddati yaqin/o'tgan nasiyalar haqida eslatma |
| `rezerv_tozala` | Muddati o'tgan mijoz buyurtmalari rezervini bo'shatish |
| `backup_db --keep N` | Bazaning shifrlangan zaxirasi |
| `media_tozala --ochir` | Bazada ishlatilmayotgan media fayllarni o'chirish |
| `rasmlarni_siq` | Eski rasmlarni WebP'ga siqish |
| `telegram_bot` | Telegram botni ishga tushirish |
| `test_akkauntlar` | Har rol uchun sinov akkauntlari (faqat `DEBUG=True`) |

Hammasi `python manage.py <buyruq>` ko'rinishida ishlaydi.

## Fon vazifalari

Serverda systemd timer'lar (`deploy/systemd/`):

| Timer | Qachon | Nima qiladi |
|-------|--------|-------------|
| `savdoyim-obuna` | har soat | `rezerv_tozala`, `obuna_avto_yechish` |
| `savdoyim-anomaliya` | har kuni 09:00 | `anomaliya_yubor`, `nasiya_eslatma`, `media_tozala --ochir` |
| `savdoyim-zaxira` | har kuni 03:30 | `deploy/zaxira.sh` — shifrlangan baza + media arxivi |

Sayt — `savdoyim.service` (gunicorn), bot — `savdoyim-bot.service`.

## Telegram bot

`TELEGRAM_BOT_TOKEN` ni qo'yib `python manage.py telegram_bot` bilan ishga tushiriladi. Do'kon egasi saytdagi
«Botni ulash» tugmasi bilan parolsiz bog'lanadi (yoki botda login/parol bilan kiradi), keyin:

- `/start` — menyu, `/login` — qayta kirish, `/logout` — chiqish, `/help` — yordam;
- `/bugun`, `/top`, `/ombor`, `/kassa` — tezkor hisobotlar; menyudan hisobotni PDF yoki Excel'da olish;
- har kuni ertalab anomaliya xulosasi va nasiya eslatmalari keladi.

Bot faqat shaxsiy chatda ishlaydi — guruhga qo'shilsa ma'lumot bermaydi.
Batafsil: [docs/TELEGRAM_BOT.md](docs/TELEGRAM_BOT.md).

## Mobil ilova

Android ilova (`../savdoyim_mobile/`) saytni ichida ochadi (WebView). Sayt manzili ilovani yig'ishda beriladi,
ilova ichida o'zgartirib bo'lmaydi. Fayllar (PDF/Excel hisobot) telefonning "Yuklanmalar" papkasiga tushadi,
kamera (barkod skaner) va GPS ishlaydi.

```bash
cd ../savdoyim_mobile
flutter build apk --release --dart-define=SITE_URL=https://savdoyim.uz
```

Release uchun imzo kaliti kerak: `android/key.properties.example` ni `key.properties` qilib to'ldiring
(kalit va `key.properties` git'ga tushmaydi).

## Testlar

```bash
python manage.py test
```

32 ta test fayli, 450 dan ortiq test: rollar va ruxsatlar, begona ma'lumotga kirish (IDOR), kassa, nasiya,
to'lovlar, obuna va promokod, Telegram bot. Har push'da GitHub Actions PostgreSQL bilan `check`,
`makemigrations --check`, `migrate` va to'liq testlarni ishlatadi (`.github/workflows/testlar.yml`).

## Deploy

- Ubuntu + PostgreSQL + gunicorn + nginx + Cloudflare Tunnel, avtomatik zaxira: [deploy/DEPLOY.md](deploy/DEPLOY.md)
- AWS (Elastic IP, faqat 80/443, SSH kalit + SSM): [deploy/aws/AWS.md](deploy/aws/AWS.md)
- Yangilash: `deploy/yangilash.sh` (migratsiya, statik fayllar, barkod bazasini tozalash/yuklash)
- Zaxirani tekshirish: `deploy/zaxira_tekshir.sh`

## Hujjatlar

- [deploy/DEPLOY.md](deploy/DEPLOY.md) — serverga o'rnatish, yangilash, zaxira
- [deploy/aws/AWS.md](deploy/aws/AWS.md) — AWS'da server
- [api/README.md](api/README.md) — REST API
- [docs/TELEGRAM_BOT.md](docs/TELEGRAM_BOT.md) — Telegram botni ulash
- [docs/PILOT_SINOV.md](docs/PILOT_SINOV.md) — pilot sinov rejasi
- Foydalanuvchi uchun: `/user/maxfiylik/` (maxfiylik siyosati), `/user/shartlar/` (foydalanish shartlari)

## Yo'l xaritasi

1. Onlayn to'lov — TezCheck (Click, Payme, Uzum, Uzcard/Humo bitta ulanishda) va to'g'ridan-to'g'ri Payme/Click: kod tayyor, real kalitlar bilan sinov qoldi
2. Elektron hisob-faktura (Didox / Faktura.uz API, ERI imzo) — hozir PDF asos chiqadi
3. Haydovchi uchun native Android ilova (ekran o'chganda ham fon GPS) — hozir PWA: ekran yoqiq turadi, oflayn GPS navbati bor
4. Fiskal chek — do'kon POS sifatida sotilganda

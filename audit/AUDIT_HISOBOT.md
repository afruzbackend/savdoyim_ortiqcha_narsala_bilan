# Savdoyim — deploy oldi audit (2026-11-10). Holat: HIGH/MEDIUM TUZATILDI (2-sessiya)

Bu fayl git repodan TASHQARIDA (`savdoyim/audit/`). Keyingi sessiya shu fayldan davom etadi.

## Qanday tekshirildi
- Kod o'qildi: users, kassa, mahsulot, buyurtma, obuna, yetkazib_beruvchi, taminot, chat, api, soliq, ai, bot, deploy.
- `fuzz.py` — 156 URL x 8 rol x noto'g'ri kiritmalar: 66 272 so'rov, **33 joyda 500** (`fuzz1.json`).
- `biznes.py` — 25 ta biznes/xavfsizlik tekshiruvi: tuzatishdan oldin **8 OK, 17 BUG** (`biznes_oldin.txt`).
- `idor.py` — A do'kon foydalanuvchilari B do'kon ID'lari bilan (birinchi urinishlar 10 daqiqalik chegaraga sig'may to'xtagan).
- **Tuzatishlardan KEYIN (3-sessiya, yakuniy kod):**
  - `biznes.py`: **25 OK, 0 BUG**.
  - `fuzz.py` (ikki jarayonga bo'lib: `AUDIT_ROLLAR=...`, `fuzzA.json` + `fuzzB.json`): 66 272 so'rov, **0 ta 500**.
  - `idor.py` (ikki jarayon, `idorA.txt` + `idorB.txt`), 7 rol to'liq: **begona do'kon ma'lumotiga ruxsatsiz kirish topilmadi**.
    O'qishda B belgisi faqat ataylab ochiq joylarda (vitrina, mahsulot sahifasi/qidiruvi, do'konlar xaritasi, reyting, chat
    qidiruvi, distribyutor/zavod katalogi) va maxfiy UUID havolali sahifalarda (chek, karta to'lovi). Yozishda faqat qonuniy
    amallar: mijoz buyurtmasi, haydovchi so'rovi, karta sahifasida "To'ladim". Mayda: mijoz bo'lmagan rollar ham savatga
    qo'sha oladi (zararsiz — buyurtmani faqat mijoz yaratadi).
    Cheklov: skript umumiy "ishlaydigan" so'rov tanasi bilan sinaydi — bu dalil, to'liq isbot emas.
- Baza: PostgreSQL xizmati o'chiq edi -> audit xotiradagi SQLite'da. Postgres'ga xos xatolar (uzun satr DataError,
  `\x00` belgisi, son sig'masligi, haqiqiy parallel poyga) TEKSHIRILMAGAN.
- Ishga tushirish: `cd audit; ..\.venv\Scripts\python.exe biznes.py` (fuzz.py ~8 daqiqa, idor.py ~10 daqiqa).
- Loyiha testlari: `$env:DB_ENGINE='sqlite'; python manage.py test` — yakuniy kod bilan butun loyiha: **372 ta OK** (`test_yakuniy.log`).

## TUZATILDI (kod o'zgargan, commit qilinmagan)
| # | Topilma | Fayl |
|---|---|---|
| T1 | [HIGH] Chegirmali qarz chekini qaytarishda chegirma summasi kassadan chiqib ketardi (80 000 lik chek -> 100 000 qaytarish). Endi nisbat bo'yicha, jami qaytarish chek summasidan oshmaydi | kassa/savdo_service.py `_qaytarish_ichki` |
| T2 | [MEDIUM] Hisobot sahifasi "Jami savdo" yalpi edi (grafik/PDF/Telegram sof) -> sof qilindi | kassa/views.py `hisobot_view`, templates/kassa/hisobot.html |
| T3 | [MEDIUM] Soliq bazasi qaytarishlarni ayirmasdi; haftalik 8 kun edi; soliq_api obuna cheklovini aylanib o'tardi | soliq/views.py |
| T4 | [MEDIUM] Web login: begona odam 28 xato bilan egasini 15 daqiqaga qulflardi -> yagona `login_bloklangan` | users/views.py `login_view` |
| T5 | [LOW] 500 xatolar: savdo (mahsulot id 'abc', mahsulotlar ro'yxat emas, qaytarish_sana noto'g'ri), kassa_skan, qaytarish_qil, qarz_tolash, ai_chat, send-code, check-username/dokon/password | kassa/views.py, kassa/savdo_service.py (`butun_id`, `_json_lugat`), users/views.py (`_sorov_matni`) |
| T6 | [HIGH] Qarzdor ismi orqali saqlangan XSS: backtick shablon-satri o'rniga qo'shtirnoqli satr + `escapejs` | templates/kassa/qarzdor.html |
| T7 | [HIGH] To'langan obuna uzaymay qolishi: kutilayotgan TezCheck to'lovlari obuna sahifasida (daqiqada 1), yangi to'lovdan oldin va soatlik cron'da tekshiriladi; webhook siri bo'sh bo'lsa `check --deploy` ogohlantiradi (obuna.W001) | obuna/services.py `kutilayotganlarni_tekshir`, obuna/views.py, obuna_avto_yechish, obuna/apps.py |
| T8 | [HIGH] Kartadan ikki marta yechish: Obuna qatori qulfi + 10 daqiqalik "bajarilmoqda"/2 daqiqalik "hozirgina to'landi" tekshiruvi (Payme so'rovi tranzaksiyadan tashqarida) | obuna/services.py `kartadan_tola` |
| T9 | [HIGH] Inventarizatsiya 1500+: bo'sh maydonlar yuborilmaydi (server baribir bo'sh deb o'qiydi), DATA_UPLOAD_MAX_NUMBER_FIELDS=20000 | inventarizatsiya_detail.html, settings.py |
| T10 | [HIGH] API ro'yxatlari: limit/offset (100, max 500), javob ro'yxatligicha, `X-Total-Count` + `Link` | api/views.py `RoyxatSahifa` |
| T11 | [MEDIUM] Ro'yxatdan o'tish: koordinata oldindan tekshiriladi, user+profil `transaction.atomic()` | users/views.py, users/validators.py `koordinata` |
| T12 | [MEDIUM] Profilsiz foydalanuvchi: login/register/bosh sahifada tizimdan chiqariladi + xabar (redirect halqasi yo'q) | users/views.py `_profilsiz_chiqar` |
| T13 | [MEDIUM] update_location: JSON obyekt, NaN/Infinity/chegaradan tashqari rad | users/api_views.py |
| T14 | [MEDIUM] Mahsulot qo'shish: bo'sh/uzun nom, manfiy narx -> 400; import: manfiy narx qatori o'tkaziladi, 10 000 qator chegarasi | mahsulot/views.py |
| T15 | [MEDIUM] Bashorat OverflowError: qolgan kun 3650 bilan cheklandi | kassa/hisobot_service.py |
| T16 | [MEDIUM] Bot: chat boshqa hisobga qayta bog'lanadi (`telegram_bogla`); rejalashtiruvchi har aylanishda `close_old_connections()` | users/services.py, telegram_bot.py |
| T17 | [MEDIUM] AI mijozi: timeout=60, max_retries=1 | ai/services.py |
| T18 | [LOW] Fuzz 500 joylari (api, buyurtma, chat, mahsulot, yetkazib_beruvchi): umumiy `users/sorov.py` (`json_lugat`, `matn`, `butun_id`, `lugat`) | bir nechta fayl |
| T19 | [MEDIUM] Muddati o'tgan mijoz buyurtmasi rezervi: `rezerv_tozala` buyrug'i soatlik (savdoyim-obuna.service) | buyurtma/management/commands/rezerv_tozala.py |

## TUZATILMADI — keyingi sessiya uchun
Oldingi ro'yxatdagi HIGH 1-5 va MEDIUM 6-14 — hammasi tuzatildi (yuqoridagi T6–T19). Qolganlari: quyidagi
QAROR KERAK, PERFORMANCE, DEPLOY va "Tekshirilmagan" bo'limlari.

### QAROR KERAK (biznes qoidasi — o'zim o'zgartirmadim)
- Haydovchi naqd bo'lmagan to'lovni (o'tkazma/karta) istalgan summada yozadi va u darhol "topshirilgan" bo'ladi (yetkazib_beruvchi/views.py `haydovchi_tolov`).
- Sotuvchi qarz sotuvida 100% gacha chegirma bera oladi; qaytarishni egasi tasdig'isiz qiladi.
- API tokeni muddatsiz; bitta token — logout hamma qurilmani chiqaradi.
- Obuna kartasi raqami server orqali Payme'ga o'tadi (PCI doirasi).
- Har yangi do'konga 30 kun sinov — qayta ro'yxatdan o'tib cheksiz sinov.

### PERFORMANCE (hali tuzatilmagan)
- `login_nomini_aniqla`: telefon bilan kirishda barcha foydalanuvchilar xotiraga yuklanadi.
- `dokon_egasi_dashboard`: barcha mahsulotlar + 12 ta oylik so'rov; `kassa_view`: butun katalog sahifaga joylanadi.
- `dokonlar_balanslari` -> har do'konga `qarz_holati` (N+1); `foydalanuvchi_kirishlarini_bekor_qil` barcha sessiyalarni dekod qiladi.
- B2B buyurtmalar ro'yxati, chat xonasi xabarlari — sahifalanmagan.
- Bot rejalashtiruvchisi har 30 s da har do'konga 2-3 so'rov.

### DEPLOY
- Konfiguratsiya (nginx, systemd, gunicorn, .env namunasi, zaxira) puxta; `check --deploy` skriptda bor.
- Prod `.env` da ALBATTA: `SAAS_TEZCHECK_WEBHOOK_SIR`, `MAYDON_SHIFR_KALITI`, SMTP, `TRUST_X_FORWARDED_FOR=True`, `REDIS_URL`.
- Lokal `.env`: `SECURE_COOKIES=False`, `SECURE_SSL_REDIRECT=False` — serverga shu fayl ko'chirilmasin.
- Zaxira faqat shu kompyuterda; tiklash sinab ko'rilmagan.
- Kecha `kassa.0020_karta_p2p` migratsiyasi dev Postgres'ga qo'llangan; serverda `migrate` kerak.

## Tekshirilmagan / yetishmayotgan
- Shablonlar (84 ta) bittalab ko'rilmadi: tugma/forma/mobil ko'rinish brauzerda sinalmagan.
- Payme/Click/TezCheck haqiqiy sandbox bilan sinalmagan (faqat kod va mavjud testlar).
- Postgres'da to'liq test (hozir xizmat o'chiq): `Start-Service postgresql-x64-18` (administrator).

## Xulosa
Topilgan HIGH/MEDIUM xatolarning hammasi tuzatildi va avtomatik tekshiruvlar toza (biznes 25/25, fuzz 0 ta 500, IDOR toza).
Deploy'dan OLDIN qolgan shartlar:
1. PostgreSQL'ni yoqib `python manage.py test` (hozirgacha hammasi SQLite'da).
2. "QAROR KERAK" bandlari bo'yicha qaror (ayniqsa haydovchining naqd bo'lmagan to'lovi).
3. Asosiy sahifalarni brauzerda/telefonda qo'lda ko'rib chiqish (kassa, qaytarish, inventarizatsiya, obuna, ro'yxatdan o'tish).
4. Prod `.env` (webhook siri, shifr kaliti, SMTP, Redis) va serverda `migrate`.
5. Commit (hozir hech narsa commit qilinmagan).

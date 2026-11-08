# Savdoyim — Mobil ilova (Flutter)

> ## 📌 HOLAT (mobil dasturchi uchun handoff)
> Bu ilova **to'xtatilgan holatда** — mobil dasturchi davom ettirishi uchun tayyor.
>
> **Ikki variant kod bazада mavjud:**
> 1. **WebView ilova (joriy `lib/main.dart`)** — haqiqiy Django saytني ilova ichида
>    ochadi (1=1 sayt bilan). Faqat **Android/iOS**да ishlaydi (Chrome web'да emas).
>    `AndroidManifest.xml` ga INTERNET, CAMERA, `usesCleartextTraffic=true` qo'shilgan.
> 2. **Native Flutter UI (eski fayllar)** — `lib/screens/`, `lib/state/`, `lib/api/`,
>    `lib/theme.dart` — REST API bilan ishlaydigan to'liq ekranlar (login, POS/sotuv,
>    smena, qarz, qaytarish, mijoz buyurtma, sodiqlik, sharh). Hozir `main.dart`dan
>    chaqirilmaydi (WebView tanlangani uchun). Kerak bo'lsa qaytarib ulash mumkin.
>
> **Qilinishi kerak (TODO):**
> - Android qurilma/emulyatorда ishga tushirib sinash (`flutter run`).
> - WebView'да **kamera (barkod skaner)** uchun `AndroidWebViewController
>   .setOnPlatformPermissionRequest` qo'shish.
> - Ilova ikonasi + `flutter build apk`.
>
> **Backend (Django) — tayyor va tekshirilgan:** butun REST API (`/api/...`) yozilgan,
> 40 test o'tadi. Endpointlar ro'yxati pastда.


Bu ilova Django backend (`savdoyim26.08`) ning REST API'si bilan ishlaydi.
Rolga qarab boshqa ekran ko'rsatadi:

**Do'kon egasi / Sotuvchi** (POS):
- 🛒 **Sotuv** — smena ochish/yopish (naqd verka), savat, naqd/karta/qarz (qaytim)
- 📷 **Barkod skaner** (kamera) — skanerlab savatga qo'shish (+ qo'lda kiritish)
- 📋 **Qarzlar** — ro'yxat + "To'lash" (kassaga qo'shiladi)
- ↩️ **Qaytarish (refund)** — chek raqami bo'yicha topib, tovar qaytarish
- 💰 Kassa balansi

**Mijoz**:
- 🏬 Barcha do'kon mahsulotlarini ko'rish/qidirish, savatga qo'shish
- 🧾 Buyurtma berish (Click & Collect) — ombor rezervlanadi
- 📦 Buyurtmalarim + bekor qilish
- ⭐ **Sodiqlik ballari** (balans, daraja, tarix) + **mahsulotni baholash** (sharh)

Barcha pul/ombor amallari backend'da atomik (`kassa.savdo_service`, `buyurtma.OrderService`).

> 📷 **Kamera:** barkod skaner uchun ilova kamera ruxsatini so'raydi. Kamera ishlamasa
> (yoki web'da), skaner ekranidagi ⌨️ tugmasi bilan barkodni **qo'lda** kiriting.

---

## 0. Bir marta: Flutter o'rnatish (Windows)

1. Flutter SDK: https://docs.flutter.dev/get-started/install/windows
   (ZIP'ni yechib, `flutter\bin` ni PATH'ga qo'shing).
2. Tekshirish:
   ```bash
   flutter doctor
   ```
   - Faqat brauzerda test qilsangiz: Chrome yetarli.
   - Android telefon/emulyator uchun: Android Studio + emulyator kerak.

---

## 1. Django serverни ishga tushirish (avval shu!)

Backend papkasida (`savdoyim26.08`):
```bash
python manage.py runserver 0.0.0.0:8000
```
`0.0.0.0` — telefon/emulyator kompyuterga ulana olishi uchun **muhim**.

---

## 2. Mobil ilovani ishga tushirish

Shu papkada (`savdoyim_mobile`):
```bash
flutter create .
flutter pub get
```
`flutter create .` — android/ios/web platforma papkalarini yaratadi (mavjud `lib/`
va `pubspec.yaml` fayllarga tegmaydi).

### Variant A — Brauzerda (eng oson, emulyator shart emas)
```bash
flutter run -d chrome --dart-define=API_URL=http://127.0.0.1:8000
```

### Variant B — Android emulyatorda
```bash
flutter run
```
(Emulyator ichidan kompyuter = `10.0.2.2`, bu standart qiymat — hech narsa yozish shart emas.)

### Variant C — Real telefonda (USB, bir xil Wi-Fi)
Kompyuteringizning LAN IP manzilini bilib oling (masalan `192.168.1.50`):
```bash
flutter run --dart-define=API_URL=http://192.168.1.50:8000
```

---

## 3. Kirish (login)

Django'dagi mavjud foydalanuvchi login/parolini ishlating:
- Do'kon egasi yoki tasdiqlangan sotuvchi → sotuvchi ekranlari
- Mijoz → mahsulotlar ekrani

Test uchun admin: `python manage.py createsuperuser` (lekin unga `rol` bermang —
u mijoz ekranini ko'radi; sotuvchi ekrani uchun `dokon_egasi` rolli hisob kerak).

---

## Tuzilish

```
lib/
  config.dart            — server manzili (API_URL)
  api/api_service.dart   — HTTP + token
  models/models.dart     — User, Mahsulot, Qarz
  state/auth_state.dart  — login holati (token saqlash)
  state/cart.dart        — savat (POS va mijoz)
  utils/format.dart      — pul/son formatlash
  screens/
    login_screen.dart
    sotuvchi_home.dart   — Sotuv(POS+smena+skaner) · Qarzlar(to'lash) · Balans
    qaytarish_screen.dart — refund (chek topish + qaytarish)
    skaner_screen.dart   — kamera barkod skaner (+ qo'lda kiritish)
    mijoz_home.dart      — Mahsulot · Savat · Buyurtmalarim(baholash)
    sodiqlik_screen.dart — mijoz sodiqlik ballari
  main.dart              — rolga qarab yo'naltirish
```

## API endpointlar (backend)

```
POST /api/auth/login/           {username,password} -> {token,user}
GET  /api/me/
GET  /api/mahsulotlar/?q=        (sotuvchi: o'z do'koni)
GET  /api/ommaviy/mahsulotlar/?q=  (mijoz: barcha do'kon, login shart emas)
GET  /api/qarzlar/  ·  GET /api/kassa/
GET  /api/smena/  ·  POST /api/smena/ochish/  ·  POST /api/smena/yopish/
POST /api/savdo/                 {mahsulotlar:[{id,soni}],tolash_turi,berilgan,...}
POST /api/qarz/<id>/tolash/
GET  /api/mahsulot/barkod/<barkod>/
GET  /api/chek/topish/?q=        ·  POST /api/qaytarish/  {chek_id,sabab,qatorlar}
GET  /api/mijoz/buyurtmalar/
POST /api/mijoz/buyurtma/        {mahsulotlar:[{id,soni}]}
POST /api/mijoz/buyurtma/<id>/bekor/
GET  /api/mijoz/sodiqlik/
GET  /api/mahsulot/<id>/sharh/   ·  POST /api/mahsulot/<id>/sharh/  {yulduz,izoh}
```

## Muammolar

- **"Serverga ulanib bo'lmadi"** → Django `0.0.0.0:8000` da ishlayaptimi? `API_URL` to'g'rimi?
- **Chrome'da CORS xatosi** → Django `DEBUG=True` bo'lsin (CORS ochiq).
- **Login ishlamayapti** → foydalanuvchi va parol to'g'rimi; `POST /api/auth/login/` javobini tekshiring.

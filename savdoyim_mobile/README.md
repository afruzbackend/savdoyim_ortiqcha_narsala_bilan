# Savdoyim — mobil ilova (Flutter)

Ilova Savdoyim saytini telefon ichida ochadi (WebView): sayt bilan bir xil imkoniyatlar,
alohida backend shart emas. Faqat **Android/iOS** da ishlaydi.

- Paket nomi (Android `applicationId`, iOS bundle): **`uz.savdoyim.app`**
- Backend: alohida repozitoriy (Django sayt + Telegram bot).

> **Holat:** asosiy ilova — WebView (`lib/main.dart`). `lib/screens/`, `lib/state/`, `lib/api/`,
> `lib/models/`, `lib/theme.dart` — REST API bilan ishlaydigan native ekranlar (login, POS va smena,
> qarz, qaytarish, mijoz buyurtmasi, sodiqlik). Ular hozir `main.dart` dan chaqirilmaydi;
> keyinchalik native ilovaga o'tilsa shu yerdan davom ettiriladi.

---

## 1. Flutter o'rnatish (bir marta, Windows)

1. Flutter SDK: https://docs.flutter.dev/get-started/install/windows (`flutter\bin` ni PATH'ga qo'shing).
2. Android Studio + emulyator (yoki USB orqali real telefon).
3. Tekshirish:
   ```bash
   flutter doctor
   ```

## 2. Sinov uchun ishga tushirish

Avval backend'ni ishga tushiring (telefon ulana olishi uchun `0.0.0.0`):
```bash
python manage.py runserver 0.0.0.0:8000
```

Shu papkada:
```bash
flutter pub get
```

**Android emulyator** — hech narsa yozish shart emas (`http://10.0.2.2:8000` standart):
```bash
flutter run
```

**Real telefon** (kompyuter bilan bir Wi-Fi'da, kompyuter IP'si masalan `192.168.1.50`):
```bash
flutter run --dart-define=SITE_URL=http://192.168.1.50:8000
```

`http://` faqat debug/profile yig'ilmalarida ruxsat etilgan; release ilova faqat `https://` ochadi.

## 3. Release (Google Play uchun)

1. Imzo kalitini bir marta yarating va xavfsiz joyda zaxira saqlang (yo'qolsa ilovani yangilab bo'lmaydi):
   ```bash
   keytool -genkey -v -keystore android/savdoyim-release.jks -keyalg RSA -keysize 2048 -validity 10000 -alias savdoyim
   ```
2. `android/key.properties.example` ni `android/key.properties` nomi bilan nusxalab, parollarni yozing.
   `key.properties` va `*.jks` git'ga tushmaydi. Release yig'ishda bu fayl **majburiy** — bo'lmasa
   Gradle xato beradi (imzosiz/debug kalitli APK chiqmasligi uchun).
3. Sayt manzili bilan yig'ing (**majburiy** — berilmasa ilova "manzil berilmagan" xabarini ko'rsatadi,
   `https://` bo'lishi shart):
   ```bash
   flutter build appbundle --release --dart-define=SITE_URL=https://savdoyim.uz
   ```
   APK kerak bo'lsa: `flutter build apk --release --dart-define=SITE_URL=https://savdoyim.uz`

Versiya `pubspec.yaml` dagi `version: 1.0.0+1` dan olinadi — har yangi yuklashda `+1` ni oshiring.

## 4. Tekshirish

```bash
flutter analyze
```
```bash
flutter test
```

## Tuzilish

```
lib/
  main.dart              — WebView: saytni ochadi, orqaga tugmasi, ulanish xatosi ekrani;
                           saytning kunduzgi/tungi rejimi va rangiga moslashadi (status bar, fon)
  config.dart            — SITE_URL / API_URL (--dart-define orqali)
  api/, models/, state/, screens/, theme.dart, utils/  — native ekranlar (hozir ishlatilmaydi)
android/key.properties.example — release imzo namunasi
android/app/src/main/kotlin/uz/savdoyim/app/MainActivity.kt — kamera/joylashuv ruxsati,
                           fayl tanlash (<input type=file>), tel:/xarita/Telegram havolalarini tashqi ilovada ochish
```

Ikonka va ochilish ekrani saytdagi logotiplardan (`static/logo3.png`, `logol.png`, `logod.png`) olingan.
To'lov sahifalari (Payme, Click) ilova ichida ochiladi; boshqa tashqi saytlar — telefon brauzerida.

## Muammolar

- **"Saytga ulanib bo'lmadi"** — backend `0.0.0.0:8000` da ishlayaptimi, `SITE_URL` to'g'rimi?
- **"Sayt manzili berilmagan"** — release `--dart-define=SITE_URL=...` siz yig'ilgan.
- **Barkod skaner kamerasi** — birinchi marta ochilganda Android kamera ruxsatini so'raydi; rad etilsa
  telefon Sozlamalar → Ilovalar → Savdoyim → Ruxsatlar'dan yoqiladi.
- **Fayl yuklab olish** (Excel eksport, barkod PDF) WebView ichida hali ishlamaydi — saytni brauzerda oching.
- **iOS** da tel:/xarita havolalari tashqi ilovada ochilmaydi (url_launcher paketi qo'shilmagan).

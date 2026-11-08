/// Ilova sozlamalari.
///
/// [siteUrl] — Django saytning manzili (WebView shu saytni ochadi).
/// Ishga tushirishda o'zgartirasiz:
///   flutter run --dart-define=SITE_URL=http://192.168.1.50:8000   (real telefon, LAN IP)
///
/// Standart:
///   • Android emulyator → http://10.0.2.2:8000  (emulyator ichidan kompyuter shu manzil)
///   • Real telefon      → kompyuteringiz LAN IP manzilini bering (yuqoridagi kabi)
class Config {
  static const String siteUrl = String.fromEnvironment(
    'SITE_URL',
    defaultValue: 'http://10.0.2.2:8000',
  );

  // (Eski) REST API bazasi — hozir WebView ishlatilyapti, kerak bo'lsa qoladi.
  static const String baseUrl = String.fromEnvironment(
    'API_URL',
    defaultValue: 'http://10.0.2.2:8000',
  );
  static String api(String path) => '$baseUrl/api$path';
}

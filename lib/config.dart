import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Ilova sozlamalari.
///
/// Manzil FAQAT `--dart-define=SITE_URL=...` orqali beriladi:
///   flutter build appbundle --release --dart-define=SITE_URL=https://savdoyim.uz
///
/// Xavfsizlik qoidalari:
///   • manzil FAQAT yig'ish paytida qotiriladi — ilova ichida uni o'zgartirib bo'lmaydi
///     (na release'da, na debug'da);
///   • release/profile yig'ilmada faqat `https://` qabul qilinadi (MITM/cleartext yo'q);
///   • `http://` faqat debug yig'ilmada (lokal sinov: --dart-define=SITE_URL=http://192.168.x.x:8000).
class Config {
  static const String _buildUrl = String.fromEnvironment('SITE_URL');

  /// Debug'da standart (Android emulyator host kompyuteri). Release'da bo'sh.
  static const String _debugStandart = 'http://10.0.2.2:8000';

  static final String _currentUrl = _tozala(_buildUrl.isNotEmpty ? _buildUrl : (kDebugMode ? _debugStandart : ''));

  static String get siteUrl => _currentUrl;
  static bool get siteUrlBor => _currentUrl.isNotEmpty;

  static String get baseUrl => _currentUrl;
  static String api(String path) => '$baseUrl/api$path';

  /// Manzilni normallashtiradi: bo'sh joylar, oxirgi `/`, sxema tekshiruvi.
  static String _tozala(String xom) {
    var x = xom.trim();
    while (x.endsWith('/')) {
      x = x.substring(0, x.length - 1);
    }
    if (x.isEmpty) return '';
    final u = Uri.tryParse(x);
    if (u == null || u.host.isEmpty) return '';
    if (u.scheme == 'https') return x;
    // http faqat debug'da (lokal test). Release'da manzil rad etiladi.
    if (u.scheme == 'http' && kDebugMode) return x;
    return '';
  }

  /// Eski versiyalarda foydalanuvchi qo'lda saqlagan manzil (`server_url`) — o'chiriladi.
  /// Manzilni ilova ichidan o'zgartirish imkoniyati olib tashlangan: begona odam telefonda
  /// boshqa manzil yozib, login/parol va ma'lumotlarni o'z serveriga yo'naltira olardi.
  static Future<void> eskiSozlamaniTozala() async {
    try {
      final sp = await SharedPreferences.getInstance();
      await sp.remove('server_url');
    } catch (_) {}
  }
}

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Ilova sozlamalari.
///
/// Manzil FAQAT `--dart-define=SITE_URL=...` orqali beriladi:
///   flutter build appbundle --release --dart-define=SITE_URL=https://savdoyim.uz
///
/// Xavfsizlik qoidalari:
///   • release/profile yig'ilmada faqat `https://` qabul qilinadi (MITM/cleartext yo'q);
///   • `http://` va qo'lda manzil kiritish FAQAT debug yig'ilmada ishlaydi;
///   • foydalanuvchi saqlagan manzil release'da o'qilmaydi (APK ichidagi manzil
///     o'zgartirilib, ma'lumot boshqa serverga yuborilmasin).
class Config {
  static const String _buildUrl = String.fromEnvironment('SITE_URL');

  /// Debug'da standart (Android emulyator host kompyuteri). Release'da bo'sh.
  static const String _debugStandart = 'http://10.0.2.2:8000';

  static String _currentUrl = _tozala(_buildUrl.isNotEmpty ? _buildUrl : (kDebugMode ? _debugStandart : ''));

  /// Qo'lda manzil kiritish faqat debug'da.
  static bool get qoldaSozlashMumkin => kDebugMode;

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

  static bool _ruxsat(String url) {
    final u = Uri.tryParse(url);
    if (u == null || u.host.isEmpty) return false;
    if (u.scheme == 'https') return true;
    return kDebugMode && u.scheme == 'http';
  }

  static Future<void> yukla() async {
    if (!kDebugMode) return; // release: faqat yig'ilgan (build-time) manzil
    try {
      final sp = await SharedPreferences.getInstance();
      final saqlangan = sp.getString('server_url');
      if (saqlangan != null && _ruxsat(_tozala(saqlangan))) {
        _currentUrl = _tozala(saqlangan);
      }
    } catch (_) {}
  }

  /// Yangi manzilni saqlaydi. Noto'g'ri yoki ruxsatsiz manzil — `false`.
  static Future<bool> saqla(String yangiUrl) async {
    if (!qoldaSozlashMumkin) return false;
    final tozalangan = _tozala(yangiUrl);
    if (tozalangan.isEmpty) return false;
    _currentUrl = tozalangan;
    try {
      final sp = await SharedPreferences.getInstance();
      await sp.setString('server_url', _currentUrl);
    } catch (_) {}
    return true;
  }
}

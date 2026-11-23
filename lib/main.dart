import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:webview_flutter/webview_flutter.dart';
import 'package:webview_flutter_android/webview_flutter_android.dart';

import 'config.dart';

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await Config.yukla();
  runApp(const SavdoyimApp());
}

/// Savdoyim ilovasi — 1:1 Sayt bilan to'liq bir xil interfeys (WebView App).
class SavdoyimApp extends StatelessWidget {
  const SavdoyimApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Savdoyim',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        brightness: Brightness.dark,
        scaffoldBackgroundColor: const Color(0xFF0A1326),
      ),
      home: const SiteWebView(),
    );
  }
}

/// Saytning yangi dizayni bilan bir xil ranglar (static/css/asos.css).
class SaytRang {
  static const accent = Color(0xFFF07C1E);
  static const fonKun = Color(0xFFF5F6F8);
  static const fonTun = Color(0xFF0A1326);
  static const matnKun = Color(0xFF111827);
  static const matnTun = Color(0xFFF4F7FC);
  static const matn2Kun = Color(0xFF4B5563);
  static const matn2Tun = Color(0xFFB3C1D9);
}

/// Haqiqiy Savdoyim veb-portalini ilova ichida ochadi (1:1 Sayt bilan).
class SiteWebView extends StatefulWidget {
  const SiteWebView({super.key});

  @override
  State<SiteWebView> createState() => _SiteWebViewState();
}

class _SiteWebViewState extends State<SiteWebView> {
  static const _tizim = MethodChannel('uz.savdoyim.app/tizim');
  static const _ichkiHostlar = ['checkout.paycom.uz', 'checkout.test.paycom.uz', 'my.click.uz'];

  late final WebViewController _controller;
  bool _loading = true;
  bool _xato = false;
  bool _tungi = true;
  Color _accent = SaytRang.accent;

  Color get _fon => _tungi ? SaytRang.fonTun : SaytRang.fonKun;

  @override
  void initState() {
    super.initState();
    _tungi = WidgetsBinding.instance.platformDispatcher.platformBrightness == Brightness.dark;
    _oxirgiTemaniOl();

    _controller = WebViewController(onPermissionRequest: _ruxsatSorovi)
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(_fon)
      ..addJavaScriptChannel('SvIlova', onMessageReceived: _saytdanXabar)
      ..setNavigationDelegate(
        NavigationDelegate(
          onNavigationRequest: _yonalish,
          onPageStarted: (_) {
            if (mounted) setState(() { _loading = true; _xato = false; });
          },
          onPageFinished: (_) {
            if (mounted) setState(() => _loading = false);
            _controller.runJavaScript(_temaKuzatuvchi);
          },
          onWebResourceError: (err) {
            if (err.isForMainFrame ?? true) {
              if (mounted) setState(() { _loading = false; _xato = true; });
            }
          },
        ),
      );

    final p = _controller.platform;
    if (p is AndroidWebViewController) {
      p.setOnShowFileSelector(_faylTanla);
      p.setGeolocationPermissionsPromptCallbacks(onShowPrompt: _joylashuvSorovi);
      p.setMediaPlaybackRequiresUserGesture(false);
    }

    _yukla();
  }

  void _yukla() {
    if (Config.siteUrlBor) {
      _controller.loadRequest(Uri.parse(Config.siteUrl));
    } else {
      setState(() => _xato = true);
    }
  }

  static const _temaKuzatuvchi = r'''
(function () {
  if (window.__svIlova || !window.SvIlova) return;
  window.__svIlova = 1;
  var D = document.documentElement, oxirgi = '';
  function yubor() {
    try {
      var cs = getComputedStyle(D);
      var x = JSON.stringify({tema: D.getAttribute('data-theme') || 'light',
                              accent: (cs.getPropertyValue('--accent') || '').trim()});
      if (x !== oxirgi) { oxirgi = x; SvIlova.postMessage(x); }
    } catch (e) {}
  }
  new MutationObserver(yubor).observe(D, {attributes: true, attributeFilter: ['data-theme', 'style']});
  yubor();
})();
''';

  void _saytdanXabar(JavaScriptMessage m) {
    try {
      final d = jsonDecode(m.message) as Map<String, dynamic>;
      final tungi = d['tema'] == 'dark';
      final accent = _hexRang(d['accent'] as String?) ?? SaytRang.accent;
      if (tungi == _tungi && accent == _accent) return;
      if (mounted) setState(() { _tungi = tungi; _accent = accent; });
      _controller.setBackgroundColor(_fon);
      SharedPreferences.getInstance().then((s) {
        s.setBool('sv_tungi', tungi);
        s.setInt('sv_accent', accent.toARGB32());
      });
    } catch (_) {}
  }

  Future<void> _oxirgiTemaniOl() async {
    try {
      final s = await SharedPreferences.getInstance();
      final t = s.getBool('sv_tungi');
      final a = s.getInt('sv_accent');
      if (!mounted || (t == null && a == null)) return;
      setState(() {
        if (t != null) _tungi = t;
        if (a != null) _accent = Color(a);
      });
      _controller.setBackgroundColor(_fon);
    } catch (_) {}
  }

  static Color? _hexRang(String? h) {
    if (h == null) return null;
    final m = RegExp(r'^#([0-9a-fA-F]{6})$').firstMatch(h.trim());
    return m == null ? null : Color(0xFF000000 | int.parse(m.group(1)!, radix: 16));
  }

  bool _ozSaytimi(Uri u) {
    final sayt = Uri.tryParse(Config.siteUrl);
    // Faqat bir xil sxema + host (http→https almashtirishga yo'l qo'yilmaydi: release'da https).
    return sayt != null && u.host == sayt.host && u.scheme == sayt.scheme;
  }

  Future<NavigationDecision> _yonalish(NavigationRequest r) async {
    final u = Uri.tryParse(r.url);
    if (u == null) return NavigationDecision.prevent;
    const ichkiSxemalar = ['about', 'data', 'blob', 'javascript'];
    if (ichkiSxemalar.contains(u.scheme)) return NavigationDecision.navigate;

    // Fayllarni yuklab olish (Excel, PDF, CSV, JSON). Tashqi brauzerda ochilsa u yerda sessiya yo'q —
    // foydalanuvchi login sahifasini ko'rardi. Shuning uchun o'z saytimiz fayli Android DownloadManager
    // orqali WebView cookie'si bilan yuklanadi ("Yuklanmalar" papkasiga, bildirishnoma bilan).
    final path = u.path.toLowerCase();
    final faylYuklabOlish = path.endsWith('.pdf') ||
        path.endsWith('.xlsx') ||
        path.endsWith('.xls') ||
        path.endsWith('.csv') ||
        path.contains('/export/') ||
        path.contains('/eksport/') ||
        path.contains('/yuklash/') ||
        path.contains('/yuklab-olish/');
    if (faylYuklabOlish) {
      if (_ozSaytimi(u) && await _yuklabOl(r.url, _faylNomi(path))) {
        _xabar("Yuklab olinmoqda — tayyor bo'lgach bildirishnomada chiqadi");
      } else {
        await _tashqiOch(r.url);
      }
      return NavigationDecision.prevent;
    }

    // Ilgari har qanday http(s) IFRAME ochiq edi — sayt ichiga begona sahifa (fishing)
    // joylashtirib, login formasi ustidan soxta forma ko'rsatish mumkin edi.
    // Endi har bir freym ham faqat o'z saytimiz yoki ma'lum to'lov hostlariga o'tadi.
    if ((u.scheme == 'http' || u.scheme == 'https') &&
        (_ozSaytimi(u) || _ichkiHostlar.contains(u.host))) {
      return NavigationDecision.navigate;
    }
    await _tashqiOch(r.url);
    return NavigationDecision.prevent;
  }

  static String _faylNomi(String path) {
    final vaqt = DateTime.now();
    final sana = '${vaqt.year}-${vaqt.month.toString().padLeft(2, '0')}-${vaqt.day.toString().padLeft(2, '0')}'
        '_${vaqt.hour.toString().padLeft(2, '0')}${vaqt.minute.toString().padLeft(2, '0')}';
    for (final k in ['.pdf', '.xlsx', '.xls', '.csv', '.json']) {
      if (path.endsWith(k)) return 'savdoyim_$sana$k';
    }
    if (path.contains('pdf')) return 'hisobot_$sana.pdf';
    if (path.contains('excel') || path.contains('xlsx')) return 'hisobot_$sana.xlsx';
    if (path.contains('barkod')) return 'barkodlar_$sana.csv';
    if (path.contains('malumotlarim')) return 'savdoyim_malumotlarim_$sana.json';
    return 'savdoyim_$sana';
  }

  Future<bool> _yuklabOl(String url, String nom) async {
    if (defaultTargetPlatform != TargetPlatform.android) return false;
    try {
      return await _tizim.invokeMethod<bool>('yuklabOl', {'url': url, 'nom': nom}) ?? false;
    } catch (_) {
      return false;
    }
  }

  void _xabar(String matn) {
    if (!mounted) return;
    ScaffoldMessenger.maybeOf(context)
      ?..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(matn), duration: const Duration(seconds: 3)));
  }

  Future<void> _tashqiOch(String url) async {
    try {
      await _tizim.invokeMethod('tashqiOch', {'url': url});
    } catch (_) {}
  }

  Future<bool> _ozSaytOchiqmi() async {
    final url = await _controller.currentUrl();
    final u = url == null ? null : Uri.tryParse(url);
    return u != null && _ozSaytimi(u);
  }

  Future<bool> _androidRuxsat(List<String> turlar) async {
    if (defaultTargetPlatform != TargetPlatform.android) return true;
    try {
      return await _tizim.invokeMethod<bool>('ruxsat', {'turlar': turlar}) ?? false;
    } catch (_) {
      return false;
    }
  }

  Future<void> _ruxsatSorovi(WebViewPermissionRequest req) async {
    final faqatKamera = req.types.length == 1 &&
        req.types.contains(WebViewPermissionResourceType.camera);
    if (faqatKamera && await _ozSaytOchiqmi() && await _androidRuxsat(['kamera'])) {
      await req.grant();
    } else {
      await req.deny();
    }
  }

  Future<List<String>> _faylTanla(FileSelectorParams p) async {
    final rasm = p.acceptTypes.isEmpty ||
        p.acceptTypes.every((t) => t.trim().isEmpty) ||
        p.acceptTypes.any((t) => t.startsWith('image/'));
    if (rasm) await _androidRuxsat(['kamera']);
    try {
      final r = await _tizim.invokeMethod<List<dynamic>>('faylTanla', {
        'turlar': p.acceptTypes,
        'kop': p.mode == FileSelectorMode.openMultiple,
        'kamera': p.isCaptureEnabled,
      });
      return r?.cast<String>() ?? const [];
    } catch (_) {
      return const [];
    }
  }

  Future<GeolocationPermissionsResponse> _joylashuvSorovi(
      GeolocationPermissionsRequestParams p) async {
    final u = Uri.tryParse(p.origin);
    final ruxsat = u != null && _ozSaytimi(u) && await _androidRuxsat(['joylashuv']);
    return GeolocationPermissionsResponse(allow: ruxsat, retain: false);
  }

  Future<void> _qayta() async {
    setState(() { _loading = true; _xato = false; });
    _yukla();
  }

  Future<void> _serverSozlashOynasi() async {
    // Release yig'ilmada manzilni qo'lda o'zgartirish YO'Q: aks holda ilovani
    // "boshqa serverga" yo'naltirib, login/parol va ma'lumotlarni o'g'irlash mumkin bo'lardi.
    if (!Config.qoldaSozlashMumkin) return;
    final ctrl = TextEditingController(text: Config.siteUrl);
    await showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF111E38),
        title: const Text('⚙️ Server sozlamalari', style: TextStyle(color: Colors.white, fontSize: 18)),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Server manzilini kiriting (masalan: http://192.168.1.50:8000).\n'
              'Bu sozlama faqat sinov (debug) yig\'ilmasida mavjud.',
              style: TextStyle(color: Color(0xFFB3C1D9), fontSize: 13),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: ctrl,
              keyboardType: TextInputType.url,
              style: const TextStyle(color: Colors.white),
              decoration: InputDecoration(
                filled: true,
                fillColor: const Color(0xFF0A1326),
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(10)),
                hintText: 'http://192.168.1.50:8000',
                hintStyle: const TextStyle(color: Colors.white30),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Bekor qilish', style: TextStyle(color: Colors.white60)),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: _accent),
            onPressed: () async {
              final ok = await Config.saqla(ctrl.text);
              if (!ctx.mounted) return;
              if (!ok) {
                ScaffoldMessenger.of(ctx).showSnackBar(
                  const SnackBar(content: Text('Manzil noto\'g\'ri (http:// yoki https:// bilan yozing)')),
                );
                return;
              }
              Navigator.pop(ctx);
              _qayta();
            },
            child: const Text('Saqlash', style: TextStyle(color: Colors.white)),
          ),
        ],
      ),
    );
    ctrl.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final yorugBelgilar = _tungi ? Brightness.light : Brightness.dark;
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle(
        statusBarColor: Colors.transparent,
        statusBarIconBrightness: yorugBelgilar,
        statusBarBrightness: _tungi ? Brightness.dark : Brightness.light,
        systemNavigationBarColor: _fon,
        systemNavigationBarIconBrightness: yorugBelgilar,
      ),
      child: PopScope(
        canPop: false,
        onPopInvokedWithResult: (didPop, _) async {
          if (didPop) return;
          if (!_xato && await _controller.canGoBack()) {
            _controller.goBack();
          } else {
            SystemNavigator.pop();
          }
        },
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 300),
          color: _fon,
          child: Scaffold(
            backgroundColor: Colors.transparent,
            body: SafeArea(
              child: Stack(
                children: [
                  if (!_xato) WebViewWidget(controller: _controller),
                  if (_loading && !_xato)
                    LinearProgressIndicator(
                      minHeight: 2.5,
                      color: _accent,
                      backgroundColor: Colors.transparent,
                    ),
                  if (_xato)
                    _XatoEkran(
                      qayta: _qayta,
                      sozlash: Config.qoldaSozlashMumkin ? _serverSozlashOynasi : null,
                      tungi: _tungi,
                      accent: _accent,
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _XatoEkran extends StatelessWidget {
  final VoidCallback qayta;
  final VoidCallback? sozlash;
  final bool tungi;
  final Color accent;
  const _XatoEkran({
    required this.qayta,
    required this.sozlash,
    required this.tungi,
    required this.accent,
  });

  @override
  Widget build(BuildContext context) {
    final matn = tungi ? SaytRang.matnTun : SaytRang.matnKun;
    final matn2 = tungi ? SaytRang.matn2Tun : SaytRang.matn2Kun;
    final fonKarta = tungi ? const Color(0xFF111E38) : Colors.white;

    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 32),
        child: Container(
          constraints: const BoxConstraints(maxWidth: 380),
          padding: const EdgeInsets.all(28),
          decoration: BoxDecoration(
            color: fonKarta,
            borderRadius: BorderRadius.circular(20),
            boxShadow: [
              BoxShadow(
                color: Colors.black.withValues(alpha: tungi ? 0.4 : 0.08),
                blurRadius: 24,
                offset: const Offset(0, 8),
              ),
            ],
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 64,
                height: 64,
                decoration: BoxDecoration(
                  color: accent.withValues(alpha: 0.12),
                  shape: BoxShape.circle,
                ),
                child: Icon(Icons.wifi_off_rounded, size: 32, color: accent),
              ),
              const SizedBox(height: 18),
              Text(
                'Saytga ulanib bo\'lmadi',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 19, fontWeight: FontWeight.w700, color: matn),
              ),
              const SizedBox(height: 8),
              Text(
                Config.siteUrlBor
                    ? 'Server manzili:\n${Config.siteUrl}'
                    : 'Server manzili berilmagan.\nIlovani SITE_URL bilan qayta yig\'ing.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 13, color: matn2),
              ),
              const SizedBox(height: 10),
              Text(
                Config.qoldaSozlashMumkin
                    ? 'Kompyuteringizda Django ishlab turganini (python manage.py runserver 0.0.0.0:8000) va telefon bitta Wi-Fi tarmog‘ida ekanini tekshiring.'
                    : 'Internet aloqasini tekshiring va qayta urinib ko‘ring.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 12, height: 1.4, color: matn2),
              ),
              const SizedBox(height: 20),
              SizedBox(
                width: double.infinity,
                child: ElevatedButton.icon(
                  onPressed: qayta,
                  icon: const Icon(Icons.refresh_rounded, size: 18),
                  label: const Text('Qayta urinish', style: TextStyle(fontWeight: FontWeight.w600)),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: accent,
                    foregroundColor: Colors.white,
                    padding: const EdgeInsets.symmetric(vertical: 13),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    elevation: 0,
                  ),
                ),
              ),
              if (sozlash != null) ...[
                const SizedBox(height: 10),
                SizedBox(
                  width: double.infinity,
                  child: OutlinedButton.icon(
                    onPressed: sozlash,
                    icon: const Icon(Icons.settings, size: 18),
                    label: const Text('⚙️ Server manzilini o\'zgartirish',
                        style: TextStyle(fontWeight: FontWeight.w500)),
                    style: OutlinedButton.styleFrom(
                      foregroundColor: matn,
                      side: BorderSide(color: matn2.withValues(alpha: 0.3)),
                      padding: const EdgeInsets.symmetric(vertical: 12),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

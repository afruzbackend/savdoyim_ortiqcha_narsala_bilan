import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';
import 'config.dart';

void main() => runApp(const SavdoyimApp());

class SavdoyimApp extends StatelessWidget {
  const SavdoyimApp({super.key});
  @override
  Widget build(BuildContext context) {
    return const MaterialApp(
      title: 'Savdoyim',
      debugShowCheckedModeBanner: false,
      home: SiteWebView(),
    );
  }
}

/// Haqiqiy Savdoyim saytini ilova ichida ochadi (1=1 sayt bilan).
class SiteWebView extends StatefulWidget {
  const SiteWebView({super.key});
  @override
  State<SiteWebView> createState() => _SiteWebViewState();
}

class _SiteWebViewState extends State<SiteWebView> {
  late final WebViewController _controller;
  bool _loading = true;
  bool _xato = false;

  @override
  void initState() {
    super.initState();
    _controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(const Color(0xFF070B14))
      ..setNavigationDelegate(
        NavigationDelegate(
          onPageStarted: (_) {
            if (mounted) setState(() { _loading = true; _xato = false; });
          },
          onPageFinished: (_) {
            if (mounted) setState(() => _loading = false);
          },
          onWebResourceError: (err) {
            // Faqat asosiy sahifa xatosi (ikkilamchi resurslar emas)
            if (err.isForMainFrame ?? true) {
              if (mounted) setState(() { _loading = false; _xato = true; });
            }
          },
        ),
      )
      ..loadRequest(Uri.parse(Config.siteUrl));
  }

  Future<void> _qayta() async {
    setState(() { _loading = true; _xato = false; });
    await _controller.loadRequest(Uri.parse(Config.siteUrl));
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        if (await _controller.canGoBack()) {
          _controller.goBack();
        }
      },
      child: Scaffold(
        backgroundColor: const Color(0xFF070B14),
        body: SafeArea(
          child: Stack(
            children: [
              if (!_xato) WebViewWidget(controller: _controller),
              if (_loading && !_xato)
                const LinearProgressIndicator(
                  color: Color(0xFF7C3AED),
                  backgroundColor: Color(0xFF0B1220),
                ),
              if (_xato) _XatoEkran(qayta: _qayta),
            ],
          ),
        ),
      ),
    );
  }
}

class _XatoEkran extends StatelessWidget {
  final VoidCallback qayta;
  const _XatoEkran({required this.qayta});
  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.wifi_off, size: 56, color: Color(0xFF7B8CA7)),
            const SizedBox(height: 16),
            const Text(
              'Saytga ulanib bo\'lmadi',
              style: TextStyle(
                  color: Color(0xFFF7FAFF),
                  fontSize: 18,
                  fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            Text(
              'Server ishlab turibdimi tekshiring:\n${Config.siteUrl}',
              textAlign: TextAlign.center,
              style: const TextStyle(color: Color(0xFFB3C1D8)),
            ),
            const SizedBox(height: 20),
            FilledButton.icon(
              onPressed: qayta,
              icon: const Icon(Icons.refresh),
              label: const Text('Qayta urinish'),
              style: FilledButton.styleFrom(
                  backgroundColor: const Color(0xFF7C3AED),
                  foregroundColor: Colors.white),
            ),
          ],
        ),
      ),
    );
  }
}

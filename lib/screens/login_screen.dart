import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../state/auth_state.dart';
import '../api/api_service.dart';
import '../theme.dart';
import '../main.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});
  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _login = TextEditingController();
  final _parol = TextEditingController();
  bool _loading = false;
  bool _yashir = true;
  String? _xato;

  @override
  void dispose() {
    _login.dispose();
    _parol.dispose();
    super.dispose();
  }

  Future<void> _kirish() async {
    final u = _login.text.trim();
    final p = _parol.text;
    if (u.isEmpty || p.isEmpty) {
      setState(() => _xato = 'Login va parolni kiriting');
      return;
    }
    setState(() {
      _loading = true;
      _xato = null;
    });
    try {
      await context.read<AuthState>().login(u, p);
      // Muvaffaqiyat — _Root avtomatik keyingi ekranga o'tkazadi
    } on ApiException catch (e) {
      setState(() => _xato = e.message);
    } catch (_) {
      setState(() => _xato = 'Serverga ulanib bo\'lmadi. Manzilni tekshiring.');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [AppRang.bg2, AppRang.bg, AppRang.bg],
          ),
        ),
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 400),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  // ── Logo + nom (gradient ustida oq) ──
                  Container(
                    height: 84,
                    width: 84,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      gradient: const LinearGradient(
                        begin: Alignment.centerLeft,
                        end: Alignment.centerRight,
                        colors: [AppRang.accent2, AppRang.accent],
                      ),
                      borderRadius: BorderRadius.circular(22),
                      boxShadow: [
                        BoxShadow(
                          color: AppRang.accent.withValues(alpha: 0.35),
                          blurRadius: 28,
                          offset: const Offset(0, 10),
                        ),
                      ],
                    ),
                    child: const Icon(Icons.storefront, size: 44, color: Colors.white),
                  ),
                  const SizedBox(height: 16),
                  const Text('Savdoyim',
                      textAlign: TextAlign.center,
                      style: TextStyle(
                          fontSize: 30, fontWeight: FontWeight.bold, color: Colors.white)),
                  const SizedBox(height: 4),
                  Text('Do\'kon boshqaruv tizimi',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: Colors.white.withValues(alpha: 0.85))),
                  const SizedBox(height: 28),
                  // ── Oq karta: forma ──
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(20),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          TextField(
                            controller: _login,
                            decoration: const InputDecoration(
                              labelText: 'Login',
                              prefixIcon: Icon(Icons.person_outline),
                            ),
                            textInputAction: TextInputAction.next,
                          ),
                          const SizedBox(height: 14),
                          TextField(
                            controller: _parol,
                            obscureText: _yashir,
                            decoration: InputDecoration(
                              labelText: 'Parol',
                              prefixIcon: const Icon(Icons.lock_outline),
                              suffixIcon: IconButton(
                                icon: Icon(
                                    _yashir ? Icons.visibility : Icons.visibility_off),
                                onPressed: () => setState(() => _yashir = !_yashir),
                              ),
                            ),
                            onSubmitted: (_) => _kirish(),
                          ),
                          if (_xato != null) ...[
                            const SizedBox(height: 12),
                            Row(
                              children: [
                                const Icon(Icons.error_outline,
                                    color: AppRang.qizil, size: 18),
                                const SizedBox(width: 6),
                                Expanded(
                                  child: Text(_xato!,
                                      style: const TextStyle(color: AppRang.qizil)),
                                ),
                              ],
                            ),
                          ],
                          const SizedBox(height: 20),
                          FilledButton(
                            onPressed: _loading ? null : _kirish,
                            child: _loading
                                ? const SizedBox(
                                    height: 20,
                                    width: 20,
                                    child: CircularProgressIndicator(
                                        strokeWidth: 2, color: Colors.white))
                                : const Text('Kirish'),
                          ),
                          const SizedBox(height: 8),
                          TextButton.icon(
                            onPressed: () => Navigator.push(context,
                                MaterialPageRoute(builder: (_) => const SiteWebView())),
                            icon: const Icon(Icons.language_rounded, size: 16),
                            label: const Text('Veb sayt orqali kirish'),
                          ),
                        ],
                      ),
                    ),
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

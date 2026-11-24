import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../state/auth_state.dart';
import '../state/cart.dart';
import '../models/models.dart';
import '../api/api_service.dart';
import '../utils/format.dart';
import '../theme.dart';
import '../main.dart';
import 'skaner_screen.dart';
import 'qaytarish_screen.dart';

/// Sotuvchi / do'kon egasi: Sotuv (POS) · Qarzlar · Balans.
class SotuvchiHome extends StatefulWidget {
  const SotuvchiHome({super.key});
  @override
  State<SotuvchiHome> createState() => _SotuvchiHomeState();
}

class _SotuvchiHomeState extends State<SotuvchiHome> {
  int _tab = 0;
  final Cart _cart = Cart();

  @override
  void dispose() {
    _cart.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthState>();
    final pages = [_PosTab(cart: _cart), const _QarzlarTab(), const _BalansTab()];
    return Scaffold(
      appBar: AppBar(
        title: Text(auth.user?.dokonNomi ?? 'Do\'kon'),
        actions: [
          IconButton(
            icon: const Icon(Icons.card_giftcard_rounded, color: AppRang.warn),
            tooltip: 'Promokod kiritish (Bepul obuna)',
            onPressed: _promokodDialog,
          ),
          IconButton(
            icon: const Icon(Icons.language_rounded),
            tooltip: 'Web Portal / To\'liq hisobotlar',
            onPressed: () => Navigator.push(context,
                MaterialPageRoute(builder: (_) => const SiteWebView())),
          ),
          IconButton(
            icon: const Icon(Icons.assignment_return_outlined),
            tooltip: 'Qaytarish',
            onPressed: () => Navigator.push(context,
                MaterialPageRoute(builder: (_) => const QaytarishScreen())),
          ),
          IconButton(
            icon: const Icon(Icons.logout),
            tooltip: 'Chiqish',
            onPressed: () => context.read<AuthState>().logout(),
          ),
        ],
      ),
      body: IndexedStack(index: _tab, children: pages),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (i) => setState(() => _tab = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.point_of_sale), label: 'Sotuv'),
          NavigationDestination(icon: Icon(Icons.receipt_long_outlined), label: 'Qarzlar'),
          NavigationDestination(icon: Icon(Icons.account_balance_wallet_outlined), label: 'Balans'),
        ],
      ),
    );
  }

  Future<void> _promokodDialog() async {
    final controller = TextEditingController();
    final ha = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Row(
          children: [
            Icon(Icons.card_giftcard_rounded, color: AppRang.warn),
            SizedBox(width: 8),
            Text('Promokod kiritish', style: TextStyle(fontSize: 18)),
          ],
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              '1 yoki 3 oylik bepul obuna promokodingizni kiriting:',
              style: TextStyle(fontSize: 13.5, color: AppRang.text2),
            ),
            const SizedBox(height: 14),
            TextField(
              controller: controller,
              textCapitalization: TextCapitalization.characters,
              decoration: const InputDecoration(
                hintText: 'SAVDO3-XXXXXX',
                labelText: 'Promokod',
                border: OutlineInputBorder(),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Bekor')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Faollashtirish')),
        ],
      ),
    );

    if (ha != true || !mounted) return;
    final kod = controller.text.trim();
    if (kod.isEmpty) return;

    try {
      final res = await context.read<AuthState>().api.post('/obuna/promokod/', {'kod': kod}) as Map<String, dynamic>;
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(res['xabar'] ?? 'Promokod muvaffaqiyatli faollashtirildi! 🎁'),
          backgroundColor: AppRang.success,
          duration: const Duration(seconds: 4),
        ),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(e.message), backgroundColor: AppRang.danger),
      );
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Xatolik yuz berdi. Qayta urinib ko\'ring.'), backgroundColor: AppRang.danger),
      );
    }
  }
}

// ══════════════════════════════════════════════════════════
//  POS (Sotuv) tab: smena + mahsulot ro'yxati + savat + sotish
// ══════════════════════════════════════════════════════════
class _PosTab extends StatefulWidget {
  final Cart cart;
  const _PosTab({required this.cart});
  @override
  State<_PosTab> createState() => _PosTabState();
}

class _PosTabState extends State<_PosTab> {
  late Future<List<Mahsulot>> _future;
  String _q = '';
  Map<String, dynamic>? _smena; // null = hali yuklanmagan
  bool _smenaYuklandi = false;

  ApiService get _api => context.read<AuthState>().api;

  @override
  void initState() {
    super.initState();
    _future = _mahsulotlar();
    _smenaYukla();
  }

  Future<List<Mahsulot>> _mahsulotlar() async {
    final data = await _api.get('/mahsulotlar/', query: _q.isEmpty ? null : {'q': _q});
    return (data as List).map((e) => Mahsulot.fromJson(e)).toList();
  }

  Future<void> _smenaYukla() async {
    try {
      final s = await _api.get('/smena/') as Map<String, dynamic>;
      if (mounted) setState(() { _smena = s; _smenaYuklandi = true; });
    } catch (_) {
      if (mounted) setState(() { _smena = {'ochiq': false}; _smenaYuklandi = true; });
    }
  }

  bool get _ochiq => _smena?['ochiq'] == true;

  void _qidir(String v) => setState(() { _q = v; _future = _mahsulotlar(); });

  Future<void> _smenaOchish() async {
    final boshlangich = await _sonSora(context, 'Smena ochish', 'Boshlang\'ich naqd (ixtiyoriy)');
    if (boshlangich == null) return;
    try {
      await _api.post('/smena/ochish/', {'boshlangich_naqd': boshlangich});
      await _smenaYukla();
      _toast('Smena ochildi');
    } on ApiException catch (e) {
      _toast(e.message, xato: true);
    }
  }

  Future<void> _smenaYopish() async {
    final real = await _sonSora(context, 'Smena yopish', 'Kassada sanalgan naqd (ixtiyoriy)');
    if (real == null) return;
    try {
      final r = await _api.post('/smena/yopish/',
          real.isEmpty ? {} : {'real_naqd': real}) as Map<String, dynamic>;
      await _smenaYukla();
      if (mounted) _smenaNatija(r);
    } on ApiException catch (e) {
      _toast(e.message, xato: true);
    }
  }

  void _smenaNatija(Map<String, dynamic> r) {
    final farq = r['naqd_farq'];
    showDialog(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('Smena yopildi'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Sof savdo: ${pul(r['jami_savdo'])}'),
            Text('Kassaga tushgan: ${pul(r['kassaga_tushgan'])}'),
            Text('Cheklar: ${r['chek_soni']} ta'),
            const Divider(),
            Text('Naqd: ${pul(r['naqd'])} · Karta: ${pul(r['karta'])} · Qarz: ${pul(r['qarz'])}'),
            if (farq != null) ...[
              const SizedBox(height: 8),
              Text(
                farq == 0
                    ? '✅ Naqd to\'g\'ri'
                    : (farq < 0
                        ? '⛔ Kamomad: ${pul(-(farq as num))}'
                        : '⚠️ Ortiqcha: ${pul(farq)}'),
                style: TextStyle(
                    fontWeight: FontWeight.bold,
                    color: farq == 0 ? Colors.green : Colors.red),
              ),
            ],
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Yopish')),
        ],
      ),
    );
  }

  Future<void> _sotish() async {
    final natija = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      isScrollControlled: true,
      builder: (_) => _CheckoutSheet(cart: widget.cart),
    );
    if (natija == null) return;
    try {
      final r = await _api.post('/savdo/', natija) as Map<String, dynamic>;
      widget.cart.tozala();
      setState(() => _future = _mahsulotlar()); // ombor o'zgardi
      final qaytim = (r['qaytim'] ?? 0) as num;
      _toast('Savdo yakunlandi. Qaytim: ${pul(qaytim)}');
    } on ApiException catch (e) {
      _toast(e.message, xato: true);
    }
  }

  Future<void> _skanQosh() async {
    if (!_ochiq) {
      _toast('Avval smenani oching', xato: true);
      return;
    }
    final kod = await Navigator.push<String>(
        context, MaterialPageRoute(builder: (_) => const SkanerScreen()));
    if (kod == null || kod.isEmpty) return;
    try {
      final data = await _api.get('/mahsulot/barkod/$kod/') as Map<String, dynamic>;
      final m = Mahsulot.fromJson(data);
      widget.cart.qosh(m);
      _toast('${m.nomi} savatga qo\'shildi');
    } on ApiException catch (e) {
      _toast(e.message, xato: true);
    }
  }

  void _toast(String m, {bool xato = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(m),
      backgroundColor: xato ? Colors.red : null,
    ));
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        // ── Smena banneri ──
        if (_smenaYuklandi)
          Container(
            width: double.infinity,
            color: (_ochiq ? AppRang.success : AppRang.warn).withValues(alpha: 0.15),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(
              children: [
                Icon(_ochiq ? Icons.lock_open : Icons.lock_outline,
                    size: 18, color: _ochiq ? AppRang.success : AppRang.warn),
                const SizedBox(width: 8),
                Expanded(child: Text(_ochiq ? 'Smena ochiq' : 'Smena yopiq')),
                TextButton(
                  onPressed: _ochiq ? _smenaYopish : _smenaOchish,
                  child: Text(_ochiq ? 'Yopish' : 'Ochish'),
                ),
              ],
            ),
          ),
        Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  decoration: const InputDecoration(
                    hintText: 'Mahsulot yoki barkod...',
                    prefixIcon: Icon(Icons.search),
                    border: OutlineInputBorder(),
                    isDense: true,
                  ),
                  onSubmitted: _qidir,
                ),
              ),
              const SizedBox(width: 8),
              IconButton.filledTonal(
                icon: const Icon(Icons.qr_code_scanner),
                tooltip: 'Barkod skaner',
                onPressed: _skanQosh,
              ),
            ],
          ),
        ),
        Expanded(
          child: FutureBuilder<List<Mahsulot>>(
            future: _future,
            builder: (context, snap) {
              if (snap.connectionState == ConnectionState.waiting) {
                return const Center(child: CircularProgressIndicator());
              }
              if (snap.hasError) {
                return _XatoWidget('${snap.error}', () => _qidir(_q));
              }
              final list = snap.data ?? [];
              if (list.isEmpty) return const _BoshWidget('Mahsulot topilmadi');
              return ListenableBuilder(
                listenable: widget.cart,
                builder: (context, _) => ListView.separated(
                  itemCount: list.length,
                  separatorBuilder: (_, __) => const Divider(height: 1),
                  itemBuilder: (_, i) {
                    final m = list[i];
                    final savatda = widget.cart.soniOf(m.id);
                    return ListTile(
                      title: Text(m.nomi),
                      subtitle: Text('${son(m.soni)} ${m.birlik} · ${pul(m.narx)}'),
                      trailing: savatda > 0
                          ? Chip(
                              label: Text(son(savatda),
                                  style: const TextStyle(color: AppRang.accent)),
                              backgroundColor: AppRang.accent.withValues(alpha: 0.18),
                              side: BorderSide.none,
                              visualDensity: VisualDensity.compact,
                            )
                          : const Icon(Icons.add_circle_outline, color: AppRang.accent),
                      onTap: _ochiq && m.soni > 0
                          ? () => widget.cart.qosh(m)
                          : () => _toast(_ochiq ? 'Omborda yo\'q' : 'Avval smenani oching',
                              xato: true),
                    );
                  },
                ),
              );
            },
          ),
        ),
        // ── Savat pastki paneli ──
        ListenableBuilder(
          listenable: widget.cart,
          builder: (context, _) {
            if (widget.cart.boshmi) return const SizedBox.shrink();
            return SafeArea(
              child: Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: Theme.of(context).colorScheme.surface,
                  boxShadow: const [BoxShadow(color: Colors.black12, blurRadius: 6)],
                ),
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text('${widget.cart.count} xil mahsulot'),
                          Text(pul(widget.cart.jami),
                              style: const TextStyle(
                                  fontSize: 18, fontWeight: FontWeight.bold)),
                        ],
                      ),
                    ),
                    FilledButton.icon(
                      onPressed: _sotish,
                      icon: const Icon(Icons.check),
                      label: const Text('Sotish'),
                    ),
                  ],
                ),
              ),
            );
          },
        ),
      ],
    );
  }
}

/// Sotish oynasi: to'lov turi + berilgan/qarz ma'lumotlari. Natija — /savdo/ body.
class _CheckoutSheet extends StatefulWidget {
  final Cart cart;
  const _CheckoutSheet({required this.cart});
  @override
  State<_CheckoutSheet> createState() => _CheckoutSheetState();
}

class _CheckoutSheetState extends State<_CheckoutSheet> {
  String _tolash = 'naqd';
  final _berilgan = TextEditingController();
  final _mijozIsm = TextEditingController();
  final _mijozTel = TextEditingController();

  @override
  void dispose() {
    _berilgan.dispose();
    _mijozIsm.dispose();
    _mijozTel.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        left: 16, right: 16, top: 16,
        bottom: MediaQuery.of(context).viewInsets.bottom + 16,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Center(
            child: Text('Jami: ${pul(widget.cart.jami)}',
                style: const TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
          ),
          const SizedBox(height: 16),
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'naqd', label: Text('Naqd'), icon: Icon(Icons.payments)),
              ButtonSegment(value: 'karta', label: Text('Karta'), icon: Icon(Icons.credit_card)),
              ButtonSegment(value: 'qarz', label: Text('Qarz'), icon: Icon(Icons.schedule)),
            ],
            selected: {_tolash},
            onSelectionChanged: (s) => setState(() => _tolash = s.first),
          ),
          const SizedBox(height: 16),
          if (_tolash == 'naqd')
            TextField(
              controller: _berilgan,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(
                labelText: 'Berilgan pul (ixtiyoriy)',
                border: OutlineInputBorder(),
              ),
            ),
          if (_tolash == 'qarz') ...[
            TextField(
              controller: _mijozIsm,
              decoration: const InputDecoration(
                  labelText: 'Mijoz ismi', border: OutlineInputBorder()),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _mijozTel,
              keyboardType: TextInputType.phone,
              decoration: const InputDecoration(
                  labelText: 'Telefon', border: OutlineInputBorder()),
            ),
          ],
          const SizedBox(height: 16),
          FilledButton(
            style: FilledButton.styleFrom(
                padding: const EdgeInsets.symmetric(vertical: 14)),
            onPressed: () {
              final body = <String, dynamic>{
                'mahsulotlar': widget.cart.toApi(),
                'tolash_turi': _tolash,
              };
              if (_tolash == 'naqd' && _berilgan.text.trim().isNotEmpty) {
                body['berilgan'] = _berilgan.text.trim();
              }
              if (_tolash == 'qarz') {
                body['mijoz_ism'] = _mijozIsm.text.trim();
                body['mijoz_telefon'] = _mijozTel.text.trim();
              }
              Navigator.pop(context, body);
            },
            child: const Text('Tasdiqlash'),
          ),
        ],
      ),
    );
  }
}

/// Kichik son so'rovchi dialog (smena naqd summasi uchun). '' = bo'sh tasdiq, null = bekor.
Future<String?> _sonSora(BuildContext context, String sarlavha, String label) {
  final ctrl = TextEditingController();
  return showDialog<String>(
    context: context,
    builder: (_) => AlertDialog(
      title: Text(sarlavha),
      content: TextField(
        controller: ctrl,
        keyboardType: TextInputType.number,
        autofocus: true,
        decoration: InputDecoration(labelText: label, border: const OutlineInputBorder()),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Bekor')),
        FilledButton(
            onPressed: () => Navigator.pop(context, ctrl.text.trim()),
            child: const Text('OK')),
      ],
    ),
  );
}

// ══════════════════════════════════════════════════════════
class _QarzlarTab extends StatefulWidget {
  const _QarzlarTab();
  @override
  State<_QarzlarTab> createState() => _QarzlarTabState();
}

class _QarzlarTabState extends State<_QarzlarTab> {
  late Future<List<Qarz>> _future;
  @override
  void initState() {
    super.initState();
    _future = _yukla();
  }

  Future<List<Qarz>> _yukla() async {
    final data = await context.read<AuthState>().api.get('/qarzlar/');
    return (data as List).map((e) => Qarz.fromJson(e)).toList();
  }

  Future<void> _tolash(Qarz q) async {
    final ha = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('Qarzni to\'lash'),
        content: Text('${q.mijozIsm} — ${pul(q.summa)} to\'landi deb belgilansinmi? '
            'Summa kassaga qo\'shiladi.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Yo\'q')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Ha')),
        ],
      ),
    );
    if (ha != true || !mounted) return;
    try {
      await context.read<AuthState>().api.post('/qarz/${q.id}/tolash/', {});
      if (mounted) setState(() => _future = _yukla());
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(e.message), backgroundColor: Colors.red));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<List<Qarz>>(
      future: _future,
      builder: (context, snap) {
        if (snap.connectionState == ConnectionState.waiting) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snap.hasError) {
          return _XatoWidget('${snap.error}', () => setState(() => _future = _yukla()));
        }
        final list = snap.data ?? [];
        if (list.isEmpty) return const _BoshWidget('To\'lanmagan qarz yo\'q');
        return RefreshIndicator(
          onRefresh: () async => setState(() => _future = _yukla()),
          child: ListView.separated(
            itemCount: list.length,
            separatorBuilder: (_, __) => const Divider(height: 1),
            itemBuilder: (_, i) {
              final q = list[i];
              return ListTile(
                leading: const CircleAvatar(child: Icon(Icons.person)),
                title: Text(q.mijozIsm),
                subtitle: Text(
                    '${q.mijozTelefon.isEmpty ? '' : '${q.mijozTelefon} · '}${pul(q.summa)}'),
                trailing: FilledButton.tonal(
                  onPressed: () => _tolash(q),
                  child: const Text('To\'lash'),
                ),
              );
            },
          ),
        );
      },
    );
  }
}

class _BalansTab extends StatefulWidget {
  const _BalansTab();
  @override
  State<_BalansTab> createState() => _BalansTabState();
}

class _BalansTabState extends State<_BalansTab> {
  late Future<Map<String, dynamic>> _future;
  @override
  void initState() {
    super.initState();
    _future = _yukla();
  }

  Future<Map<String, dynamic>> _yukla() async =>
      await context.read<AuthState>().api.get('/kassa/') as Map<String, dynamic>;

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Map<String, dynamic>>(
      future: _future,
      builder: (context, snap) {
        if (snap.connectionState == ConnectionState.waiting) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snap.hasError) {
          return _XatoWidget('${snap.error}', () => setState(() => _future = _yukla()));
        }
        final balans = double.tryParse('${snap.data?['balans'] ?? 0}') ?? 0;
        return RefreshIndicator(
          onRefresh: () async => setState(() => _future = _yukla()),
          child: ListView(
            children: [
              const SizedBox(height: 40),
              const Icon(Icons.account_balance_wallet,
                  size: 56, color: AppRang.accent),
              const SizedBox(height: 16),
              const Center(child: Text('Kassa balansi', style: TextStyle(color: AppRang.text2))),
              const SizedBox(height: 6),
              Center(
                child: Text(pul(balans),
                    style: const TextStyle(fontSize: 30, fontWeight: FontWeight.bold)),
              ),
            ],
          ),
        );
      },
    );
  }
}

// ── Umumiy kichik widgetlar ──
class _XatoWidget extends StatelessWidget {
  final String matn;
  final VoidCallback qayta;
  const _XatoWidget(this.matn, this.qayta);
  @override
  Widget build(BuildContext context) {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Icon(Icons.error_outline, size: 44, color: Colors.redAccent),
          const SizedBox(height: 8),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 24),
            child: Text(matn, textAlign: TextAlign.center),
          ),
          const SizedBox(height: 12),
          OutlinedButton(onPressed: qayta, child: const Text('Qayta urinish')),
        ],
      ),
    );
  }
}

class _BoshWidget extends StatelessWidget {
  final String matn;
  const _BoshWidget(this.matn);
  @override
  Widget build(BuildContext context) =>
      Center(child: Text(matn, style: const TextStyle(color: Colors.grey)));
}

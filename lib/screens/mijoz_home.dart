import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../state/auth_state.dart';
import '../state/cart.dart';
import '../models/models.dart';
import '../api/api_service.dart';
import '../utils/format.dart';
import 'sodiqlik_screen.dart';

/// Mijoz: Mahsulotlar · Savat · Buyurtmalarim.
class MijozHome extends StatefulWidget {
  const MijozHome({super.key});
  @override
  State<MijozHome> createState() => _MijozHomeState();
}

class _MijozHomeState extends State<MijozHome> {
  int _tab = 0;
  final Cart _cart = Cart();
  final GlobalKey<_BuyurtmalarimTabState> _buyurtmaKey = GlobalKey();

  @override
  void dispose() {
    _cart.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      _MahsulotTab(cart: _cart, savatgaTab: () => setState(() => _tab = 1)),
      _SavatTab(
        cart: _cart,
        buyurtmadanKeyin: () {
          setState(() => _tab = 2);
          _buyurtmaKey.currentState?.qaytaYukla();
        },
      ),
      _BuyurtmalarimTab(key: _buyurtmaKey),
    ];
    return Scaffold(
      appBar: AppBar(
        title: const Text('Savdoyim'),
        actions: [
          IconButton(
            icon: const Icon(Icons.star_border),
            tooltip: 'Sodiqlik ballari',
            onPressed: () => Navigator.push(context,
                MaterialPageRoute(builder: (_) => const SodiqlikScreen())),
          ),
          IconButton(
            icon: const Icon(Icons.logout),
            tooltip: 'Chiqish',
            onPressed: () => context.read<AuthState>().logout(),
          ),
        ],
      ),
      body: IndexedStack(index: _tab, children: pages),
      bottomNavigationBar: ListenableBuilder(
        listenable: _cart,
        builder: (context, _) => NavigationBar(
          selectedIndex: _tab,
          onDestinationSelected: (i) => setState(() => _tab = i),
          destinations: [
            const NavigationDestination(
                icon: Icon(Icons.storefront_outlined), label: 'Mahsulot'),
            NavigationDestination(
              icon: Badge(
                isLabelVisible: _cart.count > 0,
                label: Text('${_cart.count}'),
                child: const Icon(Icons.shopping_cart_outlined),
              ),
              label: 'Savat',
            ),
            const NavigationDestination(
                icon: Icon(Icons.receipt_long_outlined), label: 'Buyurtmalar'),
          ],
        ),
      ),
    );
  }
}

// ── Mahsulot tab ──
class _MahsulotTab extends StatefulWidget {
  final Cart cart;
  final VoidCallback savatgaTab;
  const _MahsulotTab({required this.cart, required this.savatgaTab});
  @override
  State<_MahsulotTab> createState() => _MahsulotTabState();
}

class _MahsulotTabState extends State<_MahsulotTab> {
  late Future<List<Mahsulot>> _future;
  String _q = '';

  @override
  void initState() {
    super.initState();
    _future = _yukla();
  }

  Future<List<Mahsulot>> _yukla() async {
    final data = await context
        .read<AuthState>()
        .api
        .get('/ommaviy/mahsulotlar/', query: _q.isEmpty ? null : {'q': _q});
    return (data as List).map((e) => Mahsulot.fromJson(e)).toList();
  }

  void _qidir(String v) => setState(() { _q = v; _future = _yukla(); });

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(12),
          child: TextField(
            decoration: const InputDecoration(
              hintText: 'Qidirish...',
              prefixIcon: Icon(Icons.search),
              border: OutlineInputBorder(),
              isDense: true,
            ),
            onSubmitted: _qidir,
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
                return _Xato('${snap.error}', () => _qidir(_q));
              }
              final list = snap.data ?? [];
              if (list.isEmpty) return const _Bosh('Mahsulot topilmadi');
              return RefreshIndicator(
                onRefresh: () async => _qidir(_q),
                child: ListView.separated(
                  itemCount: list.length,
                  separatorBuilder: (_, __) => const Divider(height: 1),
                  itemBuilder: (_, i) {
                    final m = list[i];
                    return ListTile(
                      leading: const CircleAvatar(
                          child: Icon(Icons.shopping_bag_outlined)),
                      title: Text(m.nomi),
                      subtitle: Text(m.dokonNomi ?? ''),
                      trailing: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        crossAxisAlignment: CrossAxisAlignment.end,
                        children: [
                          Text(pul(m.narx),
                              style: const TextStyle(fontWeight: FontWeight.bold)),
                          Text('${son(m.soni)} ${m.birlik}',
                              style: const TextStyle(fontSize: 12, color: Colors.grey)),
                        ],
                      ),
                      onTap: () {
                        widget.cart.qosh(m);
                        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
                          content: Text('${m.nomi} savatga qo\'shildi'),
                          duration: const Duration(milliseconds: 900),
                          action: SnackBarAction(
                              label: 'Savat', onPressed: widget.savatgaTab),
                        ));
                      },
                    );
                  },
                ),
              );
            },
          ),
        ),
      ],
    );
  }
}

// ── Savat tab ──
class _SavatTab extends StatelessWidget {
  final Cart cart;
  final VoidCallback buyurtmadanKeyin;
  const _SavatTab({required this.cart, required this.buyurtmadanKeyin});

  Future<void> _buyurtma(BuildContext context) async {
    final api = context.read<AuthState>().api;
    try {
      await api.post('/mijoz/buyurtma/', {'mahsulotlar': cart.toApi()});
      cart.tozala();
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Buyurtma qabul qilindi ✅')));
        buyurtmadanKeyin();
      }
    } on ApiException catch (e) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(e.message), backgroundColor: Colors.red));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: cart,
      builder: (context, _) {
        if (cart.boshmi) return const _Bosh('Savat bo\'sh');
        return Column(
          children: [
            Expanded(
              child: ListView.separated(
                itemCount: cart.items.length,
                separatorBuilder: (_, __) => const Divider(height: 1),
                itemBuilder: (_, i) {
                  final line = cart.items[i];
                  return ListTile(
                    title: Text(line.mahsulot.nomi),
                    subtitle: Text(pul(line.mahsulot.narx)),
                    trailing: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        IconButton(
                          icon: const Icon(Icons.remove_circle_outline),
                          onPressed: () =>
                              cart.ozgartir(line.mahsulot.id, line.soni - 1),
                        ),
                        Text(son(line.soni),
                            style: const TextStyle(fontWeight: FontWeight.bold)),
                        IconButton(
                          icon: const Icon(Icons.add_circle_outline),
                          onPressed: () =>
                              cart.ozgartir(line.mahsulot.id, line.soni + 1),
                        ),
                      ],
                    ),
                  );
                },
              ),
            ),
            SafeArea(
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Row(
                  children: [
                    Expanded(
                      child: Text('Jami: ${pul(cart.jami)}',
                          style: const TextStyle(
                              fontSize: 18, fontWeight: FontWeight.bold)),
                    ),
                    FilledButton.icon(
                      onPressed: () => _buyurtma(context),
                      icon: const Icon(Icons.check),
                      label: const Text('Buyurtma berish'),
                    ),
                  ],
                ),
              ),
            ),
          ],
        );
      },
    );
  }
}

// ── Buyurtmalarim tab ──
class _BuyurtmalarimTab extends StatefulWidget {
  const _BuyurtmalarimTab({super.key});
  @override
  State<_BuyurtmalarimTab> createState() => _BuyurtmalarimTabState();
}

class _BuyurtmalarimTabState extends State<_BuyurtmalarimTab> {
  late Future<List<dynamic>> _future;

  @override
  void initState() {
    super.initState();
    _future = _yukla();
  }

  Future<List<dynamic>> _yukla() async =>
      await context.read<AuthState>().api.get('/mijoz/buyurtmalar/') as List;

  void qaytaYukla() => setState(() => _future = _yukla());

  Future<void> _baholash(int mahsulotId, String nomi) async {
    int yulduz = 5;
    final izoh = TextEditingController();
    final natija = await showDialog<bool>(
      context: context,
      builder: (_) => StatefulBuilder(
        builder: (context, setSt) => AlertDialog(
          title: Text('Baholash: $nomi'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: List.generate(5, (i) {
                  return IconButton(
                    icon: Icon(i < yulduz ? Icons.star : Icons.star_border,
                        color: Colors.amber),
                    onPressed: () => setSt(() => yulduz = i + 1),
                  );
                }),
              ),
              TextField(
                controller: izoh,
                maxLines: 2,
                decoration: const InputDecoration(
                    hintText: 'Izoh (ixtiyoriy)', border: OutlineInputBorder()),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Bekor')),
            FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Yuborish')),
          ],
        ),
      ),
    );
    if (natija != true || !mounted) return;
    try {
      await context.read<AuthState>().api.post(
          '/mahsulot/$mahsulotId/sharh/', {'yulduz': yulduz, 'izoh': izoh.text.trim()});
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Baho yuborildi ⭐')));
      }
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(e.message), backgroundColor: Colors.red));
      }
    }
  }

  Future<void> _bekor(int id) async {
    final ha = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('Bekor qilish'),
        content: const Text('Buyurtma bekor qilinsinmi?'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Yo\'q')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Ha')),
        ],
      ),
    );
    if (ha != true || !mounted) return;
    try {
      await context.read<AuthState>().api.post('/mijoz/buyurtma/$id/bekor/', {});
      qaytaYukla();
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(e.message), backgroundColor: Colors.red));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<List<dynamic>>(
      future: _future,
      builder: (context, snap) {
        if (snap.connectionState == ConnectionState.waiting) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snap.hasError) {
          return _Xato('${snap.error}', qaytaYukla);
        }
        final list = snap.data ?? [];
        if (list.isEmpty) return const _Bosh('Buyurtmalar yo\'q');
        return RefreshIndicator(
          onRefresh: () async => qaytaYukla(),
          child: ListView.separated(
            padding: const EdgeInsets.all(12),
            itemCount: list.length,
            separatorBuilder: (_, __) => const SizedBox(height: 10),
            itemBuilder: (_, i) {
              final b = list[i] as Map<String, dynamic>;
              final holat = b['holat'] as String?;
              final bekorBoluvchi = holat != 'olib_ketildi' && holat != 'bekor';
              final itemlar = (b['itemlar'] as List?) ?? [];
              return Card(
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Text('${b['raqam']}',
                              style: const TextStyle(fontWeight: FontWeight.bold)),
                          const Spacer(),
                          Chip(
                            label: Text('${b['holat_nomi']}',
                                style: const TextStyle(fontSize: 12)),
                            visualDensity: VisualDensity.compact,
                          ),
                        ],
                      ),
                      Text('${b['dokon'] ?? ''}',
                          style: const TextStyle(color: Colors.grey)),
                      const SizedBox(height: 6),
                      ...itemlar.map((it) {
                        final baholaMumkin =
                            holat == 'olib_ketildi' && it['mahsulot_id'] != null;
                        return Row(
                          children: [
                            Expanded(
                              child: Text('• ${it['nomi']} × ${son(it['soni'])}',
                                  style: const TextStyle(fontSize: 13)),
                            ),
                            if (baholaMumkin)
                              TextButton.icon(
                                onPressed: () => _baholash(
                                    it['mahsulot_id'] as int, '${it['nomi']}'),
                                icon: const Icon(Icons.star_border, size: 16),
                                label: const Text('Baholash',
                                    style: TextStyle(fontSize: 12)),
                                style: TextButton.styleFrom(
                                    visualDensity: VisualDensity.compact,
                                    padding: const EdgeInsets.symmetric(horizontal: 6)),
                              ),
                          ],
                        );
                      }),
                      const SizedBox(height: 6),
                      Row(
                        children: [
                          Text(pul(b['jami']),
                              style: const TextStyle(fontWeight: FontWeight.bold)),
                          const Spacer(),
                          if (bekorBoluvchi)
                            TextButton(
                              onPressed: () => _bekor(b['id'] as int),
                              style: TextButton.styleFrom(foregroundColor: Colors.red),
                              child: const Text('Bekor qilish'),
                            ),
                        ],
                      ),
                    ],
                  ),
                ),
              );
            },
          ),
        );
      },
    );
  }
}

// ── Umumiy widgetlar ──
class _Xato extends StatelessWidget {
  final String matn;
  final VoidCallback qayta;
  const _Xato(this.matn, this.qayta);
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

class _Bosh extends StatelessWidget {
  final String matn;
  const _Bosh(this.matn);
  @override
  Widget build(BuildContext context) =>
      Center(child: Text(matn, style: const TextStyle(color: Colors.grey)));
}

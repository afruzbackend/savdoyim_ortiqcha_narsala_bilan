import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../state/auth_state.dart';
import '../api/api_service.dart';
import '../utils/format.dart';

/// Qaytarish (refund): chekni raqami bo'yicha topib, tovarlarni qaytarish.
class QaytarishScreen extends StatefulWidget {
  const QaytarishScreen({super.key});
  @override
  State<QaytarishScreen> createState() => _QaytarishScreenState();
}

class _QaytarishScreenState extends State<QaytarishScreen> {
  final _qCtrl = TextEditingController();
  Map<String, dynamic>? _chek;
  final Map<int, double> _tanlangan = {}; // cm_id -> qaytariladigan soni
  String _sabab = 'nuqson';
  bool _yuklanmoqda = false;

  static const _sabablar = {
    'nuqson': 'Nuqsonli / buzuq',
    'mijoz': 'Mijoz fikri o\'zgardi',
    'xato': 'Kassir xatosi',
    'muddat': 'Muddati o\'tgan',
    'boshqa': 'Boshqa sabab',
  };

  ApiService get _api => context.read<AuthState>().api;

  @override
  void dispose() {
    _qCtrl.dispose();
    super.dispose();
  }

  Future<void> _qidir() async {
    final q = _qCtrl.text.trim();
    if (q.isEmpty) return;
    setState(() { _yuklanmoqda = true; _chek = null; _tanlangan.clear(); });
    try {
      final data = await _api.get('/chek/topish/', query: {'q': q}) as Map<String, dynamic>;
      setState(() => _chek = data);
    } on ApiException catch (e) {
      _toast(e.message, xato: true);
    } finally {
      if (mounted) setState(() => _yuklanmoqda = false);
    }
  }

  Future<void> _qaytar() async {
    if (_chek == null) return;
    final qatorlar = _tanlangan.entries
        .where((e) => e.value > 0)
        .map((e) => {'cm_id': e.key, 'soni': e.value})
        .toList();
    if (qatorlar.isEmpty) {
      _toast('Kamida bitta mahsulot sonini tanlang', xato: true);
      return;
    }
    try {
      final r = await _api.post('/qaytarish/', {
        'chek_id': _chek!['id'],
        'sabab': _sabab,
        'qatorlar': qatorlar,
      }) as Map<String, dynamic>;
      _toast('${pul(r['summa'])} qaytarildi (${r['manba']})');
      if (mounted) Navigator.pop(context, true);
    } on ApiException catch (e) {
      _toast(e.message, xato: true);
    }
  }

  void _toast(String m, {bool xato = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(m), backgroundColor: xato ? Colors.red : null));
  }

  @override
  Widget build(BuildContext context) {
    final qatorlar = (_chek?['qatorlar'] as List?) ?? [];
    return Scaffold(
      appBar: AppBar(title: const Text('Qaytarish (refund)')),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(12),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _qCtrl,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(
                      hintText: 'Chek raqami (masalan 123)',
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                    onSubmitted: (_) => _qidir(),
                  ),
                ),
                const SizedBox(width: 8),
                FilledButton(onPressed: _qidir, child: const Text('Topish')),
              ],
            ),
          ),
          if (_yuklanmoqda) const LinearProgressIndicator(),
          if (_chek != null)
            Expanded(
              child: ListView(
                padding: const EdgeInsets.symmetric(horizontal: 12),
                children: [
                  Text('Chek #${_chek!['id']} · ${pul(_chek!['jami'])} · ${_chek!['tolash_turi']}',
                      style: const TextStyle(fontWeight: FontWeight.bold)),
                  const Divider(),
                  ...qatorlar.map((q) {
                    final cmId = q['cm_id'] as int;
                    final qolgan = (q['qolgan'] as num).toDouble();
                    final tanlab = _tanlangan[cmId] ?? 0;
                    return ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text('${q['nomi']}'),
                      subtitle: Text('Qaytarish mumkin: ${son(qolgan)} · ${pul(q['narx'])}'),
                      trailing: qolgan <= 0
                          ? const Text('—', style: TextStyle(color: Colors.grey))
                          : Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                IconButton(
                                  icon: const Icon(Icons.remove_circle_outline),
                                  onPressed: tanlab <= 0
                                      ? null
                                      : () => setState(() => _tanlangan[cmId] = tanlab - 1),
                                ),
                                Text(son(tanlab)),
                                IconButton(
                                  icon: const Icon(Icons.add_circle_outline),
                                  onPressed: tanlab >= qolgan
                                      ? null
                                      : () => setState(() => _tanlangan[cmId] = tanlab + 1),
                                ),
                              ],
                            ),
                    );
                  }),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: _sabab,
                    decoration: const InputDecoration(
                        labelText: 'Sabab', border: OutlineInputBorder()),
                    items: _sabablar.entries
                        .map((e) => DropdownMenuItem(value: e.key, child: Text(e.value)))
                        .toList(),
                    onChanged: (v) => setState(() => _sabab = v ?? 'boshqa'),
                  ),
                  const SizedBox(height: 16),
                  FilledButton.icon(
                    onPressed: _qaytar,
                    icon: const Icon(Icons.assignment_return),
                    label: const Text('Qaytarish'),
                    style: FilledButton.styleFrom(
                        padding: const EdgeInsets.symmetric(vertical: 14)),
                  ),
                ],
              ),
            )
          else
            const Expanded(
              child: Center(
                child: Text('Chek raqamini kiriting',
                    style: TextStyle(color: Colors.grey)),
              ),
            ),
        ],
      ),
    );
  }
}

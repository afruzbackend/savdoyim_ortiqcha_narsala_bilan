import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../state/auth_state.dart';
import '../utils/format.dart';

/// Mijoz sodiqlik ballari: balans, daraja, tarix.
class SodiqlikScreen extends StatefulWidget {
  const SodiqlikScreen({super.key});
  @override
  State<SodiqlikScreen> createState() => _SodiqlikScreenState();
}

class _SodiqlikScreenState extends State<SodiqlikScreen> {
  late Future<Map<String, dynamic>> _future;

  @override
  void initState() {
    super.initState();
    _future = _yukla();
  }

  Future<Map<String, dynamic>> _yukla() async =>
      await context.read<AuthState>().api.get('/mijoz/sodiqlik/') as Map<String, dynamic>;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Sodiqlik ballari')),
      body: FutureBuilder<Map<String, dynamic>>(
        future: _future,
        builder: (context, snap) {
          if (snap.connectionState == ConnectionState.waiting) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snap.hasError) {
            return Center(child: Text('${snap.error}'));
          }
          final d = snap.data ?? {};
          final ball = d['ball'] ?? 0;
          final qiymat = d['qiymat'] ?? 0;
          final daraja = d['daraja'] as Map<String, dynamic>?;
          final tarix = (d['tarix'] as List?) ?? [];
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              const SizedBox(height: 12),
              Center(
                child: Text(daraja?['emoji'] ?? '🎖️', style: const TextStyle(fontSize: 48)),
              ),
              const SizedBox(height: 8),
              Center(
                child: Text(daraja?['nom'] ?? '—',
                    style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
              ),
              const SizedBox(height: 20),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    children: [
                      Text('$ball ball',
                          style: const TextStyle(fontSize: 28, fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      Text('≈ ${pul(qiymat)} chegirma',
                          style: const TextStyle(color: Colors.grey)),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 20),
              const Text('Tarix', style: TextStyle(fontWeight: FontWeight.bold)),
              const SizedBox(height: 8),
              if (tarix.isEmpty)
                const Text('Hozircha ball harakati yo\'q',
                    style: TextStyle(color: Colors.grey))
              else
                ...tarix.map((t) => ListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      leading: Icon(
                        (t['ball'] as num) >= 0 ? Icons.add : Icons.remove,
                        color: (t['ball'] as num) >= 0 ? Colors.green : Colors.red,
                      ),
                      title: Text('${t['sabab']}'),
                      trailing: Text('${(t['ball'] as num) >= 0 ? '+' : ''}${t['ball']}',
                          style: const TextStyle(fontWeight: FontWeight.bold)),
                    )),
            ],
          );
        },
      ),
    );
  }
}

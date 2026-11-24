import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

/// Kamera barkod skaneri. Barkod topilganda Navigator.pop(context, kod) qiladi.
class SkanerScreen extends StatefulWidget {
  const SkanerScreen({super.key});
  @override
  State<SkanerScreen> createState() => _SkanerScreenState();
}

class _SkanerScreenState extends State<SkanerScreen> {
  bool _topildi = false;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Barkodni skanerlang'),
        actions: [
          IconButton(
            tooltip: 'Qo\'lda kiritish',
            icon: const Icon(Icons.keyboard),
            onPressed: _qolda,
          ),
        ],
      ),
      body: MobileScanner(
        onDetect: (capture) {
          if (_topildi) return;
          if (capture.barcodes.isEmpty) return;
          final kod = capture.barcodes.first.rawValue;
          if (kod == null || kod.isEmpty) return;
          _topildi = true;
          Navigator.pop(context, kod);
        },
      ),
    );
  }

  Future<void> _qolda() async {
    final ctrl = TextEditingController();
    final kod = await showDialog<String>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('Barkod raqami'),
        content: TextField(
          controller: ctrl,
          keyboardType: TextInputType.number,
          autofocus: true,
          decoration: const InputDecoration(border: OutlineInputBorder()),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Bekor')),
          FilledButton(
              onPressed: () => Navigator.pop(context, ctrl.text.trim()),
              child: const Text('OK')),
        ],
      ),
    );
    if (kod != null && kod.isNotEmpty && mounted) Navigator.pop(context, kod);
  }
}

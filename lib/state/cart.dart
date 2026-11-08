import 'package:flutter/foundation.dart';
import '../models/models.dart';

/// Savatdagi bitta qator.
class CartLine {
  final Mahsulot mahsulot;
  double soni;
  CartLine(this.mahsulot, this.soni);
  double get jami => mahsulot.narx * soni;
}

/// Oddiy savat (sotuvchi POS va mijoz uchun). ChangeNotifier — o'zgarganda UI yangilanadi.
class Cart extends ChangeNotifier {
  final Map<int, CartLine> _items = {};

  List<CartLine> get items => _items.values.toList();
  int get count => _items.length;
  double get jami => _items.values.fold(0.0, (s, e) => s + e.jami);
  bool get boshmi => _items.isEmpty;

  double soniOf(int id) => _items[id]?.soni ?? 0;

  void qosh(Mahsulot m, [double d = 1]) {
    final line = _items[m.id];
    if (line == null) {
      _items[m.id] = CartLine(m, d);
    } else {
      line.soni += d;
    }
    notifyListeners();
  }

  void ozgartir(int id, double soni) {
    if (soni <= 0) {
      _items.remove(id);
    } else {
      final l = _items[id];
      if (l != null) l.soni = soni;
    }
    notifyListeners();
  }

  void ochir(int id) {
    _items.remove(id);
    notifyListeners();
  }

  void tozala() {
    _items.clear();
    notifyListeners();
  }

  /// API'ga yuboriladigan ko'rinish: [{id, soni}, ...]
  List<Map<String, dynamic>> toApi() =>
      _items.values.map((e) => {'id': e.mahsulot.id, 'soni': e.soni}).toList();
}

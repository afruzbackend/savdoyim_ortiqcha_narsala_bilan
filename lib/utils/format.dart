library;

/// Pul va son formatlash (tashqi kutubxonasiz — sof Dart).

/// 1250000 -> "1 250 000 so'm"
String pul(num? v) {
  final n = (v ?? 0).round();
  return "${_guruhla(n)} so'm";
}

/// Miqdorni chiroyli ko'rsatadi: 3.0 -> "3", 0.75 -> "0.75"
String son(num? v) {
  final d = (v ?? 0).toDouble();
  if (d == d.roundToDouble()) return d.toInt().toString();
  // Ortiqcha nollarni kesamiz (0.750 -> 0.75)
  return d.toString().replaceFirst(RegExp(r'0+$'), '').replaceFirst(RegExp(r'\.$'), '');
}

/// 1250000 -> "1 250 000" (har 3 xonaga bo'sh joy)
String _guruhla(int n) {
  final manfiy = n < 0;
  var s = n.abs().toString();
  final b = StringBuffer();
  for (int i = 0; i < s.length; i++) {
    if (i > 0 && (s.length - i) % 3 == 0) b.write(' ');
    b.write(s[i]);
  }
  return manfiy ? '-${b.toString()}' : b.toString();
}

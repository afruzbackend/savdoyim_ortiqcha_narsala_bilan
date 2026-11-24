library;

/// Server JSON'ini Dart obyektiga aylantiradigan modellar.

double _toDouble(dynamic v) => double.tryParse('${v ?? 0}') ?? 0;

class AppUser {
  final int id;
  final String username;
  final String? rol;
  final String? dokonNomi;

  AppUser({required this.id, required this.username, this.rol, this.dokonNomi});

  factory AppUser.fromJson(Map<String, dynamic> j) => AppUser(
        id: j['id'] ?? 0,
        username: j['username'] ?? '',
        rol: j['rol'],
        dokonNomi: j['dokon_nomi'],
      );

  bool get sotuvchiTomoni => rol == 'dokon_egasi' || rol == 'sotuvchi';
}

class Mahsulot {
  final int id;
  final String nomi;
  final String? barkod;
  final double narx;
  final double soni;
  final String birlik;
  final String? dokonNomi;
  final bool kamQoldi;

  Mahsulot({
    required this.id,
    required this.nomi,
    this.barkod,
    required this.narx,
    required this.soni,
    required this.birlik,
    this.dokonNomi,
    this.kamQoldi = false,
  });

  factory Mahsulot.fromJson(Map<String, dynamic> j) => Mahsulot(
        id: j['id'] ?? 0,
        nomi: j['nomi'] ?? '',
        barkod: j['barkod'],
        narx: _toDouble(j['narx']),
        soni: _toDouble(j['soni']),
        birlik: j['birlik'] ?? 'dona',
        dokonNomi: j['dokon_nomi'],
        kamQoldi: j['kam_qoldi'] == true,
      );
}

class Qarz {
  final int id;
  final String mijozIsm;
  final String mijozTelefon;
  final double summa;
  final bool toLangan;

  Qarz({
    required this.id,
    required this.mijozIsm,
    required this.mijozTelefon,
    required this.summa,
    required this.toLangan,
  });

  factory Qarz.fromJson(Map<String, dynamic> j) => Qarz(
        id: j['id'] ?? 0,
        mijozIsm: j['mijoz_ism'] ?? '',
        mijozTelefon: j['mijoz_telefon'] ?? '',
        summa: _toDouble(j['summa']),
        toLangan: j['to_langan'] == true,
      );
}

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../api/api_service.dart';
import '../models/models.dart';

/// Login holati + token saqlash (shared_preferences) + joriy foydalanuvchi.
class AuthState extends ChangeNotifier {
  final ApiService api = ApiService();
  String? _token;
  AppUser? user;
  bool loading = true;

  AuthState() {
    _yukla();
  }

  bool get isLoggedIn => _token != null && user != null;

  Future<void> _yukla() async {
    final sp = await SharedPreferences.getInstance();
    _token = sp.getString('token');
    api.token = _token;
    if (_token != null) {
      try {
        final me = await api.get('/me/');
        user = AppUser.fromJson(me as Map<String, dynamic>);
      } catch (_) {
        // Token eskirgan/yaroqsiz — tozalaymiz
        _token = null;
        api.token = null;
        await sp.remove('token');
      }
    }
    loading = false;
    notifyListeners();
  }

  Future<void> login(String username, String password) async {
    final data = await api.post('/auth/login/', {
      'username': username,
      'password': password,
    }) as Map<String, dynamic>;
    _token = data['token'] as String;
    api.token = _token;
    user = AppUser.fromJson(data['user'] as Map<String, dynamic>);
    final sp = await SharedPreferences.getInstance();
    await sp.setString('token', _token!);
    notifyListeners();
  }

  Future<void> logout() async {
    try {
      await api.post('/auth/logout/', {});
    } catch (_) {}
    _token = null;
    user = null;
    api.token = null;
    final sp = await SharedPreferences.getInstance();
    await sp.remove('token');
    notifyListeners();
  }
}

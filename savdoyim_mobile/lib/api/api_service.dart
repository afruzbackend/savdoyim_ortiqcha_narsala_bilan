import 'dart:convert';
import 'package:http/http.dart' as http;
import '../config.dart';

/// API xatosi — status kod + o'zbekcha xabar bilan.
class ApiException implements Exception {
  final String message;
  final int status;
  ApiException(this.message, this.status);
  @override
  String toString() => message;
}

/// Django REST API bilan gaplashadigan yagona mijoz.
/// Token bo'lsa har so'rovga `Authorization: Token <token>` qo'shiladi.
class ApiService {
  String? token;
  ApiService({this.token});

  Map<String, String> _headers({bool json = true}) {
    final h = <String, String>{};
    if (json) h['Content-Type'] = 'application/json';
    if (token != null && token!.isNotEmpty) {
      h['Authorization'] = 'Token $token';
    }
    return h;
  }

  Future<dynamic> get(String path, {Map<String, String>? query}) async {
    final uri = Uri.parse(Config.api(path)).replace(queryParameters: query);
    final r = await http.get(uri, headers: _headers(json: false));
    return _handle(r);
  }

  Future<dynamic> post(String path, Map<String, dynamic> body) async {
    final uri = Uri.parse(Config.api(path));
    final r = await http.post(uri, headers: _headers(), body: jsonEncode(body));
    return _handle(r);
  }

  dynamic _handle(http.Response r) {
    dynamic data;
    final ctype = r.headers['content-type'] ?? '';
    if (r.body.isNotEmpty && ctype.contains('json')) {
      data = jsonDecode(utf8.decode(r.bodyBytes));
    }
    if (r.statusCode >= 200 && r.statusCode < 300) return data;

    String msg = 'Xatolik (${r.statusCode})';
    if (data is Map) {
      msg = (data['error'] ?? data['detail'] ?? data['message'] ?? msg).toString();
    }
    throw ApiException(msg, r.statusCode);
  }
}

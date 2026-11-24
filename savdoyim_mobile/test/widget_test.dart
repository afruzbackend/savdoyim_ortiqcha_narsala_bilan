import 'package:flutter_test/flutter_test.dart';

import 'package:savdoyim_mobile/config.dart';

void main() {
  test('Sinov yig\'ilmasida sayt manzili bo\'sh emas', () {
    // `flutter test` debug rejimda ishlaydi: SITE_URL berilmasa emulyator manzili
    expect(Config.siteUrlBor, isTrue);
    expect(Config.siteUrl, isNotEmpty);
  });

  test('API manzili sayt manzilidan hosil bo\'ladi', () {
    expect(Config.api('/auth/login/'), endsWith('/api/auth/login/'));
  });
}

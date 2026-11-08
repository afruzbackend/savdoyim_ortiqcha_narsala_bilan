"""Tizimga kirmagan foydalanuvchi har qanday sahifani ochsa — 500 emas, login'ga yo'naltirish yoki ochiq sahifa.

(Dekorator tasodifan boshqa funksiyaga "ko'chib" qolsa, himoyalangan sahifa ochiq qolib 500 berardi.)
"""
from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver

# Parol/kod so'ramaydigan, ochiq bo'lishi kerak bo'lgan sahifalar
OCHIQ = ('/user/login/', '/user/register/', '/user/forgot-password/', '/user/about/', '/user/mehmon/',
         '/sw.js', '/manifest.webmanifest', '/healthz', '/product/mahsulot/qidirish/',
         '/user/settings/',   # mehmon ham rang/rejimni tanlaydi
         '/user/maxfiylik/', '/user/shartlar/')


def _urllar(patterns=None, prefix=''):
    for p in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(p, URLResolver):
            yield from _urllar(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yol = prefix + str(p.pattern)
            if '<' in yol or '(' in yol or '^' in yol or '$' in yol:   # parametrli — o'tkazamiz
                continue
            yield '/' + yol


@override_settings(DEBUG=False)
class AnonimFoydalanuvchiTest(TestCase):

    def test_hech_bir_sahifa_500_bermaydi_va_himoyalangani_yopiq(self):
        tekshirildi = 0
        for url in sorted(set(_urllar())):
            if url.startswith(('/static/', '/media/')) or 'admin' in url:
                continue
            r = self.client.get(url)
            tekshirildi += 1
            self.assertLess(r.status_code, 500, f"{url} -> {r.status_code}")
            if r.status_code == 200 and url not in OCHIQ and r.get('Content-Type', '').startswith('text/html'):
                # Ochiq HTML sahifa bo'lsa — shaxsiy bo'lim emasligini tekshiramiz (sidebar yo'q)
                self.assertNotIn(b'class="logout-btn"', r.content, f"{url} anonimga panelni ko'rsatdi")
        self.assertGreater(tekshirildi, 50)


class MaxfiyFiltrTest(TestCase):
    """Xato hisobotida SMTP_PAROL kabi o'zbekcha nomli maxfiy qiymatlar ham yashiriladi."""

    def test_maxfiy_qiymatlar_yashiriladi(self):
        from users.xatolar import MaxfiyFiltr
        f = MaxfiyFiltr()
        for kalit in ('SMTP_PAROL', 'SMTP_LOGIN', 'DB_PASSWORD', 'TELEGRAM_BOT_TOKEN', 'DJANGO_SECRET_KEY'):
            self.assertEqual(f.cleanse_setting(kalit, 'juda-maxfiy'), f.cleansed_substitute, kalit)
        self.assertEqual(f.cleanse_setting('DB_NAME', 'savdoyim2'), 'savdoyim2')

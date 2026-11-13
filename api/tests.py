# -*- coding: utf-8 -*-
"""REST API poydevori uchun testlar.

Tekshiriladi:
  • token login (to'g'ri / noto'g'ri parol / bo'sh maydon);
  • himoya — token'siz kirish rad etiladi;
  • DO'KON IZOLYATSIYASI — foydalanuvchi FAQAT o'z do'koni mahsulotini ko'radi;
  • mahsulot qidiruv (?q=) va kassa balansi.

Ishga tushirish:
    python manage.py test api
"""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from rest_framework.authtoken.models import Token

from users.models import CustomUser, DokonEgasiProfil
from mahsulot.models import Mahsulot
from kassa.models import Kassa


class ApiBazasi(TestCase):
    def setUp(self):
        # 1-do'kon egasi + mahsuloti
        self.u1 = CustomUser.objects.create_user(
            username='egasi1', password='parol12345', rol='dokon_egasi'
        )
        self.d1 = DokonEgasiProfil.objects.create(
            foydalanuvchi=self.u1, dokon_nomi='Do\'kon 1'
        )
        self.m1 = Mahsulot.objects.create(
            nomi='Non', dokon=self.d1, barkod='111',
            narx=Decimal('5000'), soni=10,
        )
        # 2-do'kon egasi + mahsuloti (izolyatsiya tekshiruvi uchun)
        self.u2 = CustomUser.objects.create_user(
            username='egasi2', password='parol12345', rol='dokon_egasi'
        )
        self.d2 = DokonEgasiProfil.objects.create(
            foydalanuvchi=self.u2, dokon_nomi='Do\'kon 2'
        )
        self.m2 = Mahsulot.objects.create(
            nomi='Sut', dokon=self.d2, barkod='222',
            narx=Decimal('12000'), soni=5,
        )

    def _auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        return {'HTTP_AUTHORIZATION': f'Token {token.key}'}


class TokenMuddatiTest(ApiBazasi):
    """API tokeni API_TOKEN_KUN (30) kundan keyin ishlamaydi; qayta login yangi token beradi."""

    def test_eskirgan_token_rad_etiladi_va_login_yangisini_beradi(self):
        from datetime import timedelta
        from django.utils import timezone
        auth = self._auth(self.u1)
        self.assertEqual(self.client.get(reverse('api-me'), **auth).status_code, 200)
        Token.objects.filter(user=self.u1).update(created=timezone.now() - timedelta(days=31))
        eski = Token.objects.get(user=self.u1).key
        self.assertEqual(self.client.get(reverse('api-me'), **auth).status_code, 401)
        self.assertFalse(Token.objects.filter(key=eski).exists())            # eskirgan token o'chirildi
        r = self.client.post(reverse('api-login'), data={'username': 'egasi1', 'password': 'parol12345'})
        self.assertEqual(r.status_code, 200)
        self.assertNotEqual(r.json()['token'], eski)

    def test_login_eskirgan_tokenni_almashtiradi(self):
        from datetime import timedelta
        from django.utils import timezone
        eski = Token.objects.create(user=self.u1).key
        Token.objects.filter(user=self.u1).update(created=timezone.now() - timedelta(days=45))
        r = self.client.post(reverse('api-login'), data={'username': 'egasi1', 'password': 'parol12345'})
        self.assertNotEqual(r.json()['token'], eski)


class LoginTest(ApiBazasi):

    def test_togri_login_token_beradi(self):
        resp = self.client.post(
            reverse('api-login'),
            data={'username': 'egasi1', 'password': 'parol12345'},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn('token', resp.json())
        self.assertEqual(resp.json()['user']['username'], 'egasi1')
        self.assertEqual(resp.json()['user']['dokon_nomi'], "Do'kon 1")

    def test_notogri_parol_401(self):
        resp = self.client.post(
            reverse('api-login'),
            data={'username': 'egasi1', 'password': 'xato'},
        )
        self.assertEqual(resp.status_code, 401)

    def test_bosh_maydon_400(self):
        resp = self.client.post(reverse('api-login'), data={'username': 'egasi1'})
        self.assertEqual(resp.status_code, 400)


class HimoyaTest(ApiBazasi):

    def test_tokensiz_401(self):
        resp = self.client.get(reverse('api-me'))
        self.assertEqual(resp.status_code, 401)

    def test_token_bilan_me_ishlaydi(self):
        resp = self.client.get(reverse('api-me'), **self._auth(self.u1))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['username'], 'egasi1')


class DokonIzolyatsiyaTest(ApiBazasi):
    """Eng muhim xavfsizlik tekshiruvi — begona do'kon ma'lumoti ko'rinmasligi."""

    def test_faqat_oz_mahsulotini_koradi(self):
        resp = self.client.get(reverse('api-mahsulot-list'), **self._auth(self.u1))
        self.assertEqual(resp.status_code, 200)
        nomlar = [m['nomi'] for m in resp.json()]
        self.assertIn('Non', nomlar)         # o'ziniki
        self.assertNotIn('Sut', nomlar)      # BEGONA do'kon — ko'rinmasligi shart

    def test_qidiruv_ishlaydi(self):
        Mahsulot.objects.create(nomi='Guruch', dokon=self.d1, barkod='333',
                                narx=Decimal('9000'), soni=3)
        resp = self.client.get(
            reverse('api-mahsulot-list') + '?q=guru', **self._auth(self.u1)
        )
        nomlar = [m['nomi'] for m in resp.json()]
        self.assertEqual(nomlar, ['Guruch'])

    def test_royxat_sahifalanadi(self):
        Mahsulot.objects.bulk_create([Mahsulot(nomi=f'Tovar {i:03d}', dokon=self.d1, narx=Decimal('1000'), soni=1)
                                      for i in range(150)])
        resp = self.client.get(reverse('api-mahsulot-list'), **self._auth(self.u1))
        self.assertIsInstance(resp.json(), list)               # javob shakli o'zgarmadi
        self.assertEqual(len(resp.json()), 100)
        self.assertEqual(resp['X-Total-Count'], '151')
        self.assertIn('rel="next"', resp['Link'])
        resp = self.client.get(reverse('api-mahsulot-list') + '?limit=9999&offset=100', **self._auth(self.u1))
        self.assertEqual(len(resp.json()), 51)
        self.assertFalse(resp.has_header('Link'))

    def test_kassa_balansi(self):
        Kassa.objects.create(dokon=self.d1, balans=Decimal('45000'))
        resp = self.client.get(reverse('api-kassa'), **self._auth(self.u1))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Decimal(resp.json()['balans']), Decimal('45000'))

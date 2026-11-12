"""Kassada karta orqali (P2P) to'lov: QR -> ochiq sahifa -> "To'ladim" -> egasi "Pul tushdi" -> sotuv yakunlanadi.

    python manage.py test kassa.tests_karta
"""
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil
from .models import DokonOnlaynSozlama, KassaOnlaynTolov, SavdoChek, Smena
from .onlayn_tolov import karta_tozala
from .views import _cart_key
from users.services import ServiceError

KARTA = '8600123456789012'          # Luhn bo'yicha to'g'ri sinov raqami


@override_settings(ONLAYN_TOLOV=True)
class KassaKartaTest(TestCase):
    def setUp(self):
        cache.clear()
        self.user = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.user, dokon_nomi='Baraka')
        Smena.objects.create(dokon=self.dokon, sotuvchi=self.user, holat='ochiq')
        self.non = Mahsulot.objects.create(nomi='Non', dokon=self.dokon, narx=Decimal('5000'),
                                           sotib_olish_narxi=Decimal('3000'), soni=10)
        self.s = DokonOnlaynSozlama.objects.create(dokon=self.dokon, karta_raqam=KARTA, karta_egasi='ALIYEV VALI')
        self.client.force_login(self.user)

    def _qr(self):
        s = self.client.session
        s[_cart_key(self.dokon)] = {str(self.non.id): '2'}
        s.save()
        r = self.client.post('/checkout/kassa/onlayn/qr/', json.dumps({'kanal': 'karta'}),
                             content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_karta_raqami_tekshiriladi(self):
        self.assertEqual(karta_tozala('8600 1234-5678 9012'), KARTA)
        for xato in ('8600123456789013', '86001234', 'abcd123456789012', ''):
            with self.assertRaises(ServiceError):
                karta_tozala(xato)

    def test_karta_bazada_shifrlangan(self):
        from django.db import connection
        with connection.cursor() as c:
            c.execute('SELECT karta_raqam FROM kassa_dokononlaynsozlama WHERE id=%s', [self.s.id])
            xom = c.fetchone()[0]
        self.assertNotIn(KARTA, xom)
        self.assertTrue(xom.startswith('enc1:'))

    def test_kassada_karta_plitkasi(self):
        r = self.client.get('/checkout/kassa/')
        self.assertContains(r, 'data-kanal="karta"')
        self.assertNotContains(r, 'data-kanal="payme"')

    def test_toliq_oqim(self):
        d = self._qr()
        t = KassaOnlaynTolov.objects.get(id=d['id'])
        self.assertEqual((t.provayder, t.kanal, t.summa, t.holat), ('karta', 'karta', Decimal('10000'), 'kutilmoqda'))
        self.assertIn(f'/checkout/tolov/{t.token}/', d['url'])
        self.assertTrue(d['qr'] and d['tasdiqlay_oladi'])

        # Mijoz (login'siz) sahifani ochadi: to'liq karta, ism va summa ko'rinadi
        mijoz = self.client_class()
        r = mijoz.get(f'/checkout/tolov/{t.token}/')
        self.assertContains(r, '8600 1234 5678 9012')
        self.assertContains(r, 'ALIYEV VALI')
        self.assertEqual(r['Cache-Control'], 'no-store')
        # 'no-referrer' bo'lsa brauzer formani "Origin: null" bilan yuboradi va CSRF 403 qaytadi
        self.assertEqual(r['Referrer-Policy'], 'same-origin')
        self.assertNotContains(r, 'content="no-referrer"')

        # "To'ladim" -> tekshirilmoqda + egasiga Telegram (bir marta)
        with mock.patch('kassa.onlayn_tolov.egasiga_xabar') as xabar:
            mijoz.post(f'/checkout/tolov/{t.token}/')
            mijoz.post(f'/checkout/tolov/{t.token}/')
        self.assertEqual(xabar.call_count, 1)
        t.refresh_from_db()
        self.assertEqual(t.holat, 'tekshirilmoqda')
        self.assertIsNotNone(t.mijoz_toladi)

        # "To'ladim" sotuvni YAKUNLAMAYDI — faqat egasi tasdig'i
        r = self.client.post('/checkout/kassa/savdo/', json.dumps({
            'mahsulotlar': [{'id': self.non.id, 'soni': 2}], 'tolash_turi': 'onlayn', 'onlayn_id': t.id}),
            content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(SavdoChek.objects.exists())

        # Egasi "Pul tushdi" -> tolandi -> sotuv yakunlanadi
        r = self.client.post(f'/checkout/kassa/onlayn/qr/{t.id}/tasdiq/', json.dumps({'natija': 'tushdi'}),
                             content_type='application/json')
        self.assertEqual(r.json()['holat'], 'tolandi')
        r = self.client.post('/checkout/kassa/savdo/', json.dumps({
            'mahsulotlar': [{'id': self.non.id, 'soni': 2}], 'tolash_turi': 'onlayn', 'onlayn_id': t.id}),
            content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        chek = SavdoChek.objects.get()
        self.assertEqual((chek.tolash_turi, chek.jami), ('karta', Decimal('10000')))
        t.refresh_from_db()
        self.assertEqual((t.chek_id, t.tasdiqladi_id), (chek.id, self.user.id))
        self.assertEqual(mijoz.get(f'/checkout/tolov/{t.token}/?json=1').json()['holat'], 'tolandi')

    def test_sotuvchi_ruxsatsiz_tasdiqlay_olmaydi(self):
        d = self._qr()
        sotuvchi = CustomUser.objects.create_user('kassir', password='parol12345', rol='sotuvchi')
        with mock.patch('users.services.foydalanuvchi_dokoni', return_value=self.dokon), \
                mock.patch('kassa.views._get_dokon', return_value=self.dokon):
            self.client.force_login(sotuvchi)
            r = self.client.post(f'/checkout/kassa/onlayn/qr/{d["id"]}/tasdiq/', json.dumps({'natija': 'tushdi'}),
                                 content_type='application/json')
            self.assertEqual(r.status_code, 403)
            self.assertFalse(self.client.get(f'/checkout/kassa/onlayn/qr/{d["id"]}/').json()['tasdiqlay_oladi'])
            # Egasi ruxsat bersa — sotuvchi ham tasdiqlaydi
            self.s.karta_sotuvchi_tasdiqlaydi = True
            self.s.save()
            r = self.client.post(f'/checkout/kassa/onlayn/qr/{d["id"]}/tasdiq/', json.dumps({'natija': 'tushdi'}),
                                 content_type='application/json')
            self.assertEqual(r.json()['holat'], 'tolandi')

    def test_tushmadi_va_bekor(self):
        d = self._qr()
        r = self.client.post(f'/checkout/kassa/onlayn/qr/{d["id"]}/tasdiq/', json.dumps({'natija': 'tushmadi'}),
                             content_type='application/json')
        self.assertEqual(r.json()['holat'], 'bekor')
        # bekor qilingandan keyin mijoz "To'ladim" bosolmaydi, egasi ham "tushdi" deya olmaydi
        t = KassaOnlaynTolov.objects.get(id=d['id'])
        r = self.client_class().post(f'/checkout/tolov/{t.token}/')
        self.assertContains(r, 'bekor qilgan')
        r = self.client.post(f'/checkout/kassa/onlayn/qr/{t.id}/tasdiq/', json.dumps({'natija': 'tushdi'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 409)

    def test_kassir_tekshirilayotganni_bekor_qila_oladi(self):
        d = self._qr()
        t = KassaOnlaynTolov.objects.get(id=d['id'])
        with mock.patch('kassa.onlayn_tolov.egasiga_xabar'):
            self.client_class().post(f'/checkout/tolov/{t.token}/')
        r = self.client.post(f'/checkout/kassa/onlayn/qr/{t.id}/bekor/', '{}', content_type='application/json')
        self.assertEqual(r.json()['holat'], 'bekor')

    def test_muddati_otgan(self):
        d = self._qr()
        KassaOnlaynTolov.objects.filter(id=d['id']).update(yaratilgan=timezone.now() - timedelta(hours=1))
        t = KassaOnlaynTolov.objects.get(id=d['id'])
        mijoz = self.client_class()
        self.assertContains(mijoz.get(f'/checkout/tolov/{t.token}/'), "muddati o'tdi")
        mijoz.post(f'/checkout/tolov/{t.token}/')
        t.refresh_from_db()
        self.assertEqual(t.holat, 'kutilmoqda')
        # pul haqiqatan tushgan bo'lsa — egasi muddatdan keyin ham tasdiqlay oladi
        r = self.client.post(f'/checkout/kassa/onlayn/qr/{t.id}/tasdiq/', json.dumps({'natija': 'tushdi'}),
                             content_type='application/json')
        self.assertEqual(r.json()['holat'], 'tolandi')

    def test_begona_token_va_payme_yozuvi_ochilmaydi(self):
        import uuid
        self.assertEqual(self.client.get(f'/checkout/tolov/{uuid.uuid4()}/').status_code, 404)

    def test_sozlama_sahifasi_saqlash_va_kutayotganni_tasdiqlash(self):
        r = self.client.post('/checkout/kassa/onlayn/', {
            'amal': 'karta_saqla', 'karta_raqam': '9860 0000 0000 0001', 'karta_egasi': '  VALIYEV  ALI '})
        self.assertEqual(r.status_code, 302)
        self.s.refresh_from_db()
        self.assertEqual(self.s.karta_raqam, KARTA)          # Luhn xato -> eskisi qoldi
        self.client.post('/checkout/kassa/onlayn/', {
            'amal': 'karta_saqla', 'karta_raqam': '', 'karta_egasi': '  VALIYEV  ALI '})
        self.s.refresh_from_db()
        self.assertEqual((self.s.karta_raqam, self.s.karta_egasi), (KARTA, 'VALIYEV ALI'))   # bo'sh raqam — eskisi

        d = self._qr()
        r = self.client.get('/checkout/kassa/onlayn/')
        self.assertContains(r, 'Tekshirish kerak')
        self.assertNotContains(r, KARTA)                    # kabinetda to'liq raqam chiqmaydi
        self.client.post('/checkout/kassa/onlayn/', {'amal': 'karta_tasdiq', 'tolov_id': d['id'], 'natija': 'tushdi'})
        self.assertEqual(KassaOnlaynTolov.objects.get(id=d['id']).holat, 'tolandi')

        self.client.post('/checkout/kassa/onlayn/', {'amal': 'karta_uzish'})
        self.s.refresh_from_db()
        self.assertFalse(self.s.karta_yoqilgan)

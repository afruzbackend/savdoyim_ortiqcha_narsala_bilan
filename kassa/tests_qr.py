"""Kassada QR (onlayn) to'lov: TezCheck hisobi, holat so'rovi, webhook, sotuvni yakunlash. Tarmoq mock qilinadi.

    python manage.py test kassa.tests_qr
"""
import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings

from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil
from .models import DokonOnlaynSozlama, KassaOnlaynTolov, SavdoChek, Smena
from .views import _cart_key

SIR = 'wbs_dokon_sir'


def _javob(status, data):
    r = mock.Mock(status_code=status)
    r.json.return_value = data
    return r


BILL = _javob(201, {'data': {'bill': {'id': 'link_k1', 'state': 'active'}, 'payment_url': 'https://tezcheck.uz/pay/plk_k1'}})


@override_settings(ONLAYN_TOLOV=True)
class KassaQrTest(TestCase):
    def setUp(self):
        cache.clear()
        self.user = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.user, dokon_nomi='Baraka')
        Smena.objects.create(dokon=self.dokon, sotuvchi=self.user, holat='ochiq')
        self.non = Mahsulot.objects.create(nomi='Non', dokon=self.dokon, narx=Decimal('5000'),
                                           sotib_olish_narxi=Decimal('3000'), soni=10)
        self.s = DokonOnlaynSozlama.objects.create(dokon=self.dokon, tezcheck_api_kalit='aps_dokon_kalit',
                                                   tezcheck_kassa_kodi='cdk_dokon', tezcheck_webhook_sir=SIR)
        self.client.force_login(self.user)

    def _savat(self, soni='2'):
        s = self.client.session
        s[_cart_key(self.dokon)] = {str(self.non.id): soni}
        s.save()

    def _qr(self, kanal='click'):
        self._savat()
        with mock.patch('requests.Session.request', return_value=BILL) as req:
            r = self.client.post('/checkout/kassa/onlayn/qr/', json.dumps({'kanal': kanal}),
                                 content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        return r, req

    def test_kassada_qr_tugmasi_va_qr_yaratiladi(self):
        self.assertContains(self.client.get('/checkout/kassa/'), 'value="onlayn"')
        r, req = self._qr()
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertTrue(d['qr'].startswith('data:image/svg+xml;base64,'))                 # SVG — tez va tiniq
        self.assertEqual(d['summa'], 10000.0)                                   # summa serverdagi savatdan: 2 × 5 000
        self.assertEqual(req.call_args.kwargs['json']['amount_minor'], 1000000)
        self.assertEqual(req.call_args.kwargs['json']['external_reference'], f"KS-{d['id']}")
        self.assertEqual(req.call_args.kwargs['headers']['Authorization'], 'Bearer aps_dokon_kalit')
        self.assertEqual(req.call_args.kwargs['json']['allowed_provider_codes'], ['click'])   # QR — to'g'ri Click'ga

    def test_tizim_tanlanadi_faqat_kassadagilar(self):
        DokonOnlaynSozlama.objects.filter(id=self.s.id).update(tezcheck_usullar=[
            {'code': 'payme', 'name': 'Payme'}, {'code': 'wlcm', 'channel_code': 'wlcm_uzum', 'name': 'WLCM'}])
        r = self.client.get('/checkout/kassa/')
        self.assertContains(r, 'data-kanal="payme"')
        self.assertContains(r, 'data-kanal="uzum"')
        self.assertNotContains(r, 'data-kanal="click"')
        r, req = self._qr('uzum')
        self.assertEqual(req.call_args.kwargs['json']['allowed_provider_codes'], ['wlcm'])
        r, req = self._qr('click')                                               # kassada yo'q tizim
        self.assertEqual(r.status_code, 400)
        r, req = self._qr('')                                                    # tanlanmagan
        self.assertEqual(r.status_code, 400)

    def test_kassir_yopgandan_keyin_tolansa_pul_yoqolmaydi(self):
        d = self._qr()[0].json()
        KassaOnlaynTolov.objects.filter(id=d['id']).update(holat='bekor')
        self._hook(d['id'])
        self.assertEqual(KassaOnlaynTolov.objects.get().holat, 'tolandi')         # egasi ro'yxatda ko'radi

    def test_qr_yoq_bayroq_ochiq_yoki_ulanmagan(self):
        with self.settings(ONLAYN_TOLOV=False):
            self.assertNotContains(self.client.get('/checkout/kassa/'), 'value="onlayn"')
        DokonOnlaynSozlama.objects.filter(id=self.s.id).update(tezcheck_api_kalit='')
        self.assertNotContains(self.client.get('/checkout/kassa/'), 'value="onlayn"')

    def test_tolandi_api_orqali_va_sotuv_yakunlanadi(self):
        d = self._qr()[0].json()
        holat = _javob(200, {'data': {'bill': {'id': 'link_k1', 'paid': True, 'state': 'exhausted'},
                                      'payment': {'state': 'succeeded', 'provider_code': 'payme',
                                                  'amount_minor': 1000000, 'environment': 'live'}}})
        with mock.patch('requests.Session.request', return_value=holat):
            r = self.client.get(f"/checkout/kassa/onlayn/qr/{d['id']}/").json()
        self.assertEqual((r['holat'], r['usul']), ('tolandi', 'Payme'))
        r = self.client.post('/checkout/kassa/savdo/', {'tolash_turi': 'onlayn', 'onlayn_id': d['id']})
        self.assertEqual(r.status_code, 302)
        chek = SavdoChek.objects.get()
        self.assertEqual((chek.jami, chek.tolash_turi), (Decimal('10000'), 'karta'))
        self.assertEqual(KassaOnlaynTolov.objects.get().chek_id, chek.id)
        self.non.refresh_from_db()
        self.assertEqual(self.non.soni, 8)
        self._savat()                                                            # o'sha to'lov bilan ikkinchi sotuv yo'q
        self.client.post('/checkout/kassa/savdo/', {'tolash_turi': 'onlayn', 'onlayn_id': d['id']})
        self.assertEqual(SavdoChek.objects.count(), 1)

    def test_tolanmagan_yoki_summa_boshqa_bolsa_sotuv_yozilmaydi(self):
        d = self._qr()[0].json()
        self.client.post('/checkout/kassa/savdo/', {'tolash_turi': 'onlayn', 'onlayn_id': d['id']})
        self.assertFalse(SavdoChek.objects.exists())                             # hali to'lanmagan
        KassaOnlaynTolov.objects.filter(id=d['id']).update(holat='tolandi')
        self._savat('3')                                                         # to'lovdan keyin savat o'zgardi
        self.client.post('/checkout/kassa/savdo/', {'tolash_turi': 'onlayn', 'onlayn_id': d['id']})
        self.assertFalse(SavdoChek.objects.exists())
        self.non.refresh_from_db()
        self.assertEqual(self.non.soni, 10)                                      # ombor tegilmadi (rollback)

    def _hook(self, t, turi='payment.succeeded', amount=1000000, sir=SIR):
        body = json.dumps({'id': 'oev_1', 'type': turi, 'data': {
            'external_reference': f'KS-{t}', 'bill_id': 'link_k1', 'provider_code': 'wlcm',
            'environment': 'live', 'amount_minor': amount}}).encode()
        ts = str(int(time.time()))
        imzo = hmac.new(sir.encode(), f'{ts}.whd_1.'.encode() + body, hashlib.sha256).hexdigest()
        return self.client.post(f'/checkout/kassa/onlayn/tezcheck/{self.dokon.id}/', body, content_type='application/json',
                                HTTP_X_CHECKOUT_TIMESTAMP=ts, HTTP_X_CHECKOUT_DELIVERY='whd_1',
                                HTTP_X_CHECKOUT_SIGNATURE=f'v1={imzo}')

    def test_webhook_imzo_va_summa(self):
        d = self._qr()[0].json()
        self.assertEqual(self._hook(d['id'], sir='soxta').status_code, 401)
        self._hook(d['id'], amount=500)                                          # summa mos emas — yozilmaydi
        self.assertEqual(KassaOnlaynTolov.objects.get().holat, 'kutilmoqda')
        self.assertEqual(self._hook(d['id']).status_code, 200)
        t = KassaOnlaynTolov.objects.get()
        self.assertEqual((t.holat, t.usul_nomi), ('tolandi', 'Uzum'))

    def test_bekor_qilish(self):
        d = self._qr()[0].json()
        kutilmoqda = _javob(200, {'data': {'bill': {'id': 'link_k1', 'paid': False, 'state': 'active'}, 'payment': None}})
        with mock.patch('requests.Session.request', return_value=kutilmoqda) as req:
            r = self.client.post(f"/checkout/kassa/onlayn/qr/{d['id']}/bekor/").json()
        self.assertEqual(r['holat'], 'bekor')
        self.assertTrue(req.call_args.args[1].endswith('/bills/link_k1/cancel'))

    def test_sozlama_sahifasi_kalit_shifrlangan_va_korinmaydi(self):
        r = self.client.get('/checkout/kassa/onlayn/')
        self.assertContains(r, 'Onlayn to\'lov (QR)')
        self.assertNotContains(r, 'aps_dokon_kalit')
        self.assertNotContains(r, 'cdk_dokon"')
        with connection.cursor() as c:
            c.execute(f'SELECT tezcheck_api_kalit FROM {DokonOnlaynSozlama._meta.db_table} WHERE id = %s', [self.s.id])
            self.assertTrue(c.fetchone()[0].startswith('enc1:'))
        boshqa = CustomUser.objects.create_user('kassir', password='parol12345', rol='sotuvchi')
        self.client.force_login(boshqa)
        self.assertEqual(self.client.get('/checkout/kassa/onlayn/').status_code, 302)   # faqat do'kon egasi

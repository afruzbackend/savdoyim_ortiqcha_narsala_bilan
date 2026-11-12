"""Kassada to'g'ridan-to'g'ri Payme: QR havolasi (kassa + aniq summa), Merchant API oqimi, sotuvni yakunlash.

    python manage.py test kassa.tests_payme
"""
import base64
import json
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings

from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil
from .models import DokonOnlaynSozlama, KassaOnlaynTolov, SavdoChek, Smena
from .views import _cart_key

MERCHANT = '5e730e8e0b852a417aa49ceb'
KALIT = 'payme_sinov_kaliti'


@override_settings(ONLAYN_TOLOV=True)
class KassaPaymeTest(TestCase):
    def setUp(self):
        cache.clear()
        self.user = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.user, dokon_nomi='Baraka')
        Smena.objects.create(dokon=self.dokon, sotuvchi=self.user, holat='ochiq')
        self.non = Mahsulot.objects.create(nomi='Non', dokon=self.dokon, narx=Decimal('5000'),
                                           sotib_olish_narxi=Decimal('3000'), soni=10)
        self.s = DokonOnlaynSozlama.objects.create(dokon=self.dokon, payme_merchant_id=MERCHANT, payme_kalit=KALIT)
        self.client.force_login(self.user)
        self.url = f'/checkout/kassa/onlayn/payme/{self.dokon.id}/'

    def _qr(self):
        s = self.client.session
        s[_cart_key(self.dokon)] = {str(self.non.id): '2'}
        s.save()
        with mock.patch('requests.Session.request') as tarmoq:
            r = self.client.post('/checkout/kassa/onlayn/qr/', json.dumps({'kanal': 'payme'}),
                                 content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        tarmoq.assert_not_called()                     # QR darhol — tashqi so'rovsiz
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def _payme(self, metod, params, kalit=KALIT, rid=1):
        auth = 'Basic ' + base64.b64encode(f'Paycom:{kalit}'.encode()).decode()
        return self.client.post(self.url, json.dumps({'id': rid, 'method': metod, 'params': params}),
                                content_type='application/json', HTTP_AUTHORIZATION=auth).json()

    def test_kassada_faqat_payme_ulangan_bolsa_ham_qr_bor(self):
        r = self.client.get('/checkout/kassa/')
        self.assertContains(r, 'data-kanal="payme"')
        self.assertNotContains(r, 'data-kanal="click"')

    def test_qr_ichida_kassa_va_aniq_summa(self):
        d = self._qr()
        t = KassaOnlaynTolov.objects.get(id=d['id'])
        self.assertEqual((t.provayder, t.kanal, d['usul']), ('payme', 'payme', 'Payme'))
        self.assertTrue(d['url'].startswith('https://checkout.paycom.uz/'))
        ichida = base64.b64decode(d['url'].rsplit('/', 1)[1]).decode()
        self.assertIn(f'm={MERCHANT}', ichida)
        self.assertIn(f'ac.order_id={t.id}', ichida)
        self.assertIn('a=1000000', ichida)                                       # 10 000 so'm — tiyinda

    def test_tolov_oqimi_va_sotuv_yakunlanadi(self):
        d = self._qr()
        acc = {'order_id': d['id']}
        self.assertEqual(self._payme('CheckPerformTransaction', {'amount': 1000000, 'account': acc})['result'],
                         {'allow': True})
        r = self._payme('CreateTransaction', {'id': 'pm_tx_1', 'time': 1, 'amount': 1000000, 'account': acc})
        self.assertEqual(r['result']['state'], 1)
        # Kassa hali kutadi
        self.assertEqual(self.client.get(f"/checkout/kassa/onlayn/qr/{d['id']}/").json()['holat'], 'kutilmoqda')
        r = self._payme('PerformTransaction', {'id': 'pm_tx_1'})
        self.assertEqual(r['result']['state'], 2)
        self.assertEqual(self.client.get(f"/checkout/kassa/onlayn/qr/{d['id']}/").json()['holat'], 'tolandi')
        self.client.post('/checkout/kassa/savdo/', {'tolash_turi': 'onlayn', 'onlayn_id': d['id']})
        chek = SavdoChek.objects.get()
        self.assertEqual(chek.jami, Decimal('10000'))
        self.assertEqual(KassaOnlaynTolov.objects.get().chek_id, chek.id)
        # Takroriy Perform — o'sha javob, ikkinchi marta yozilmaydi
        self.assertEqual(self._payme('PerformTransaction', {'id': 'pm_tx_1'})['result']['state'], 2)
        self.assertEqual(self._payme('CheckTransaction', {'id': 'pm_tx_1'})['result']['state'], 2)

    def test_summa_boshqa_yoki_kalit_xato(self):
        d = self._qr()
        acc = {'order_id': d['id']}
        self.assertEqual(self._payme('CheckPerformTransaction', {'amount': 500000, 'account': acc})['error']['code'],
                         -31001)
        self.assertEqual(self._payme('CheckPerformTransaction', {'amount': 1000000, 'account': acc},
                                     kalit='soxta')['error']['code'], -32504)
        self.assertEqual(self._payme('CheckPerformTransaction', {'amount': 1000000, 'account': {'order_id': 999}})
                         ['error']['code'], -31050)

    def test_boshqa_dokon_cheki_bilan_tolab_bolmaydi(self):
        d = self._qr()
        user2 = CustomUser.objects.create_user('egasi2', password='parol12345', rol='dokon_egasi')
        dokon2 = DokonEgasiProfil.objects.create(foydalanuvchi=user2, dokon_nomi='Boshqa')
        DokonOnlaynSozlama.objects.create(dokon=dokon2, payme_merchant_id=MERCHANT, payme_kalit=KALIT)
        self.url = f'/checkout/kassa/onlayn/payme/{dokon2.id}/'
        r = self._payme('CheckPerformTransaction', {'amount': 1000000, 'account': {'order_id': d['id']}})
        self.assertEqual(r['error']['code'], -31050)

    def test_kassir_yopsa_pul_yechilmaydi(self):
        d = self._qr()
        acc = {'order_id': d['id']}
        self._payme('CreateTransaction', {'id': 'pm_tx_2', 'time': 1, 'amount': 1000000, 'account': acc})
        self.client.post(f"/checkout/kassa/onlayn/qr/{d['id']}/bekor/")
        r = self._payme('PerformTransaction', {'id': 'pm_tx_2'})
        self.assertEqual(r['error']['code'], -31008)                             # Payme tranzaksiyani bekor qiladi
        t = KassaOnlaynTolov.objects.get()
        self.assertEqual((t.holat, t.payme_holat), ('bekor', -1))

    def test_bekor_qilish_va_ikkinchi_tranzaksiya_rad(self):
        d = self._qr()
        acc = {'order_id': d['id']}
        self._payme('CreateTransaction', {'id': 'pm_tx_3', 'time': 1, 'amount': 1000000, 'account': acc})
        r = self._payme('CreateTransaction', {'id': 'pm_tx_4', 'time': 2, 'amount': 1000000, 'account': acc})
        self.assertEqual(r['error']['code'], -31050)                             # bitta chek — bitta tranzaksiya
        r = self._payme('CancelTransaction', {'id': 'pm_tx_3', 'reason': 3})
        self.assertEqual(r['result']['state'], -1)
        self.assertEqual(KassaOnlaynTolov.objects.get().holat, 'bekor')

    def test_tezcheck_kassada_yoq(self):
        self.assertNotContains(self.client.get('/checkout/kassa/onlayn/'), 'TezCheck')
        self.assertEqual(self.client.post(f'/checkout/kassa/onlayn/tezcheck/{self.dokon.id}/').status_code, 404)
        r = self.client.post('/checkout/kassa/onlayn/qr/', json.dumps({'kanal': 'click'}),
                             content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.status_code, 400)                                     # faqat do'konning o'z Payme kassasi

    def test_tolanmagan_yoki_summa_boshqa_bolsa_sotuv_yozilmaydi(self):
        d = self._qr()
        self.client.post('/checkout/kassa/savdo/', {'tolash_turi': 'onlayn', 'onlayn_id': d['id']})
        self.assertFalse(SavdoChek.objects.exists())                             # hali to'lanmagan
        KassaOnlaynTolov.objects.filter(id=d['id']).update(holat='tolandi', summa=Decimal('5000'))
        self.client.post('/checkout/kassa/savdo/', {'tolash_turi': 'onlayn', 'onlayn_id': d['id']})
        self.assertFalse(SavdoChek.objects.exists())                             # summa savatdagidan boshqa

    def test_sozlama_sahifasi_payme_saqlash(self):
        DokonOnlaynSozlama.objects.filter(id=self.s.id).update(payme_merchant_id='', payme_kalit='')
        r = self.client.post('/checkout/kassa/onlayn/', {'amal': 'payme_saqla', 'payme_merchant_id': 'notogri',
                                                         'payme_kalit': 'k'})
        self.assertEqual(DokonOnlaynSozlama.objects.get(id=self.s.id).payme_merchant_id, '')
        self.client.post('/checkout/kassa/onlayn/', {'amal': 'payme_saqla', 'payme_merchant_id': MERCHANT.upper(),
                                                     'payme_kalit': 'yangi_kalit'})
        s = DokonOnlaynSozlama.objects.get(id=self.s.id)
        self.assertEqual((s.payme_merchant_id, s.payme_kalit), (MERCHANT, 'yangi_kalit'))
        r = self.client.get('/checkout/kassa/onlayn/')
        self.assertContains(r, f'/checkout/kassa/onlayn/payme/{self.dokon.id}/')
        self.assertNotContains(r, 'yangi_kalit')                                 # kalit sahifaga chiqmaydi

"""TezCheck (tezcheck.uz): hisob yaratish, imzolangan webhook, qarz kamayishi. Tarmoq mock qilinadi.

    python manage.py test yetkazib_beruvchi.tests_tezcheck
"""
import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings

from users.models import CustomUser, DistribyutorProfil, DokonEgasiProfil
from users.services import ServiceError
from .models import DistribyutorTolov, Jonatma, OnlaynTolov, OnlaynTolovSozlama
from . import onlayn_tolov, services as hisob

SIR = 'wbs_test_sir'
USULLAR = [{'code': 'click', 'channel_code': 'click_shop', 'name': 'Click'},
           {'code': 'payme', 'channel_code': 'payme_checkout', 'name': 'Payme'},
           {'code': 'plum', 'channel_code': 'plum_card', 'name': 'Uzcard / Humo'},
           {'code': 'wlcm', 'channel_code': 'wlcm_uzum', 'name': 'WLCM'}]


def _javob(status, data):
    r = mock.Mock(status_code=status)
    r.json.return_value = data
    return r


@override_settings(ONLAYN_TOLOV=True)
class TezCheckTest(TestCase):
    def setUp(self):
        self.e_user = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.e_user, dokon_nomi='Baraka')
        self.d_user = CustomUser.objects.create_user('dist', password='parol12345', rol='distribyutor')
        self.dist = DistribyutorProfil.objects.create(foydalanuvchi=self.d_user, kompaniya_nomi='Ulgurji')
        Jonatma.objects.create(distribyutor=self.dist, manzil_dokon=self.dokon, jami_summa=Decimal('500000'),
                               dokon_qabul=True, holat='yetkazildi')
        self.s = OnlaynTolovSozlama.objects.create(distribyutor=self.dist, tezcheck_api_kalit='aps_live_x',
                                                   tezcheck_kassa_kodi='cdk_1', tezcheck_webhook_sir=SIR)

    def _qarz(self):
        return hisob.dokon_balansi(self.dist, self.dokon)['qarz']

    def _tolov(self, summa='150000'):
        return onlayn_tolov.tolov_yarat(self.dokon, self.dist, summa, 'tezcheck', self.e_user)

    def _hook(self, ot, turi='payment.succeeded', environment='live', amount=None, provider='uzum', sir=SIR,
              ts=None, bill_id=None):
        body = json.dumps({'id': 'oev_1', 'type': turi, 'data': {
            'payment_id': 'pay_1', 'state': turi.split('.')[1], 'external_reference': f'OT-{ot.id}',
            'bill_id': bill_id or ot.tashqi_id or 'link_1', 'provider_code': provider, 'environment': environment,
            'amount_minor': int(ot.summa * 100) if amount is None else amount, 'problem': None}}).encode()
        ts = str(int(time.time()) if ts is None else ts)
        imzo = hmac.new(sir.encode(), f'{ts}.whd_1.'.encode() + body, hashlib.sha256).hexdigest()
        return self.client.post(f'/distribyutor/onlayn/tezcheck/{self.dist.id}/', body, content_type='application/json',
                                HTTP_X_CHECKOUT_TIMESTAMP=ts, HTTP_X_CHECKOUT_DELIVERY='whd_1',
                                HTTP_X_CHECKOUT_SIGNATURE=f'v1=eskisi,v1={imzo}')

    @mock.patch('requests.Session.request')
    def test_hisob_yaratiladi_summa_tiyinda_va_havola_saqlanadi(self, req):
        req.return_value = _javob(201, {'data': {'bill': {'id': 'link_01', 'state': 'active'},
                                                 'payment_url': 'https://tezcheck.uz/pay/plk_1'}})
        ot = self._tolov('150000')
        url = onlayn_tolov.tolov_havolasi(ot, 'https://savdoyim.uz/qaytish')
        self.assertEqual(url, 'https://tezcheck.uz/pay/plk_1')
        metod, manzil = req.call_args.args
        kw = req.call_args.kwargs
        self.assertEqual((metod, manzil), ('POST', 'https://api.tezcheck.uz/api/merchant/v1/bills'))
        self.assertEqual(kw['json']['amount_minor'], 15000000)                    # 150 000 so'm = 15 000 000 tiyin
        self.assertEqual(kw['json']['external_reference'], f'OT-{ot.id}')
        self.assertEqual(kw['headers']['Authorization'], 'Bearer aps_live_x')
        self.assertEqual(kw['headers']['X-Cash-Desk-Code'], 'cdk_1')
        self.assertEqual(kw['headers']['Idempotency-Key'], f'savdoyim-ot-{ot.id}')
        ot.refresh_from_db()
        self.assertEqual((ot.tashqi_id, ot.holat, ot.tolov_url), ('link_01', 'kutilmoqda', url))

    @mock.patch('requests.Session.request')
    def test_api_xatosi_tushunarli_xabar(self, req):
        req.return_value = _javob(401, {'error': {'code': 'auth.unauthenticated', 'message': 'x', 'status': 401}})
        with self.assertRaises(ServiceError) as e:
            onlayn_tolov.tolov_havolasi(self._tolov(), '')
        self.assertIn("kaliti", e.exception.message)

    def test_webhook_tolandi_qarz_kamayadi_va_takror_yozilmaydi(self):
        ot = self._tolov('150000')
        self.assertEqual(self._qarz(), Decimal('500000'))
        r = self._hook(ot)
        self.assertEqual(r.status_code, 200, r.content)
        ot.refresh_from_db()
        self.assertEqual((ot.holat, ot.kanal, ot.usul_nomi), ('tolandi', 'uzum', 'Uzum (TezCheck)'))
        self.assertEqual(self._qarz(), Decimal('350000'))
        self.assertEqual(DistribyutorTolov.objects.get().tolov_turi, 'uzum')
        self.assertEqual(self._hook(ot).status_code, 200)                          # TezCheck qayta yubordi
        self.assertEqual(DistribyutorTolov.objects.count(), 1)

    def test_karta_bilan_tolov_turi_karta(self):
        ot = self._tolov()
        self._hook(ot, provider='humo')
        self.assertEqual(DistribyutorTolov.objects.get().tolov_turi, 'karta')

    def test_soxta_eski_va_notogri_webhook_rad(self):
        ot = self._tolov()
        OnlaynTolov.objects.filter(id=ot.id).update(tashqi_id='link_1')            # hisob avval yaratilgan
        ot.refresh_from_db()
        self.assertEqual(self._hook(ot, sir='boshqa_sir').status_code, 401)        # imzo soxta
        self.assertEqual(self._hook(ot, ts=int(time.time()) - 1000).status_code, 401)   # eski (replay)
        self.assertEqual(self._hook(ot, amount=100).status_code, 200)              # summa mos emas — yozilmaydi
        self.assertEqual(self._hook(ot, bill_id='link_boshqa').status_code, 200)  # boshqa hisob
        self.assertEqual(self._hook(ot, environment='test').status_code, 200)     # sinov to'lovi
        ot.refresh_from_db()
        self.assertNotEqual(ot.holat, 'tolandi')
        self.assertEqual(self._qarz(), Decimal('500000'))
        OnlaynTolovSozlama.objects.filter(id=self.s.id).update(tezcheck_sinov=True)
        self._hook(ot, environment='test')
        self.assertEqual(self._qarz(), Decimal('350000'))

    def test_qaytarilsa_qarz_tiklanadi(self):
        ot = self._tolov()
        self._hook(ot)
        self._hook(ot, turi='payment.refunded')
        ot.refresh_from_db()
        self.assertEqual(ot.holat, 'bekor')
        self.assertEqual(self._qarz(), Decimal('500000'))

    def test_dokon_sahifasida_tugma_va_tolash_yonaltiradi(self):
        OnlaynTolovSozlama.objects.filter(id=self.s.id).update(tezcheck_usullar=USULLAR)
        self.client.force_login(self.e_user)
        r = self.client.get(f'/order/distribyutor-hisob/?d={self.dist.id}')
        for logo in ('click-light.svg', 'click-dark.svg', 'payme-light.png', 'payme-dark.png', 'uzcard-light.png',
                     'uzcard-dark.png', 'humo.png', 'uzum-light.png', 'uzum-dark.png'):
            self.assertContains(r, f'img/tolov/{logo}')
        javob = _javob(201, {'data': {'bill': {'id': 'link_9'}, 'payment_url': 'https://tezcheck.uz/pay/plk_9'}})
        with mock.patch('requests.Session.request', return_value=javob) as req:
            r = self.client.post(f'/distribyutor/onlayn/tolash/{self.dist.id}/', {'summa': '100000', 'tc_kanal': 'click'})
        self.assertRedirects(r, 'https://tezcheck.uz/pay/plk_9', fetch_redirect_response=False)
        self.assertEqual(req.call_args.kwargs['json']['allowed_provider_codes'], ['click'])   # to'g'ri Click'ga
        with mock.patch('requests.Session.request', return_value=javob) as req:
            self.client.post(f'/distribyutor/onlayn/tolash/{self.dist.id}/', {'summa': '100000', 'tc_kanal': 'uzum'})
        self.assertEqual(req.call_args.kwargs['json']['allowed_provider_codes'], ['wlcm'])    # Uzum — kassada "wlcm"
        with mock.patch('requests.Session.request', return_value=javob) as req:
            self.client.post(f'/distribyutor/onlayn/tolash/{self.dist.id}/', {'summa': '100000', 'tc_kanal': 'karta'})
        self.assertEqual(req.call_args.kwargs['json']['allowed_provider_codes'], ['plum'])    # Uzcard/Humo — "plum"
        with mock.patch('requests.Session.request', side_effect=__import__('requests').ConnectionError()):
            r = self.client.post(f'/distribyutor/onlayn/tolash/{self.dist.id}/', {'summa': '100000', 'tc_kanal': 'payme'})
        self.assertEqual(r.status_code, 302)                                        # 500 emas — xabar bilan qaytadi
        self.assertEqual(OnlaynTolov.objects.filter(holat='bekor').count(), 1)

    def test_distribyutor_sozlamasi_va_ulanishni_tekshirish(self):
        self.client.force_login(self.d_user)
        r = self.client.get('/distribyutor/onlayn/')
        self.assertContains(r, f'/distribyutor/onlayn/tezcheck/{self.dist.id}/')
        self.assertNotContains(r, 'aps_live_x')                                    # kalit sahifada ko'rinmaydi
        with mock.patch('requests.Session.request', return_value=_javob(200, {'data': [
                {'provider_code': 'click', 'name': 'Click'}, {'provider_code': 'payme', 'name': 'Payme'}]})):
            r = self.client.post('/distribyutor/onlayn/', {'amal': 'tezcheck_tekshir'}, follow=True)
        self.assertContains(r, 'Click, Payme')
        self.s.refresh_from_db()
        self.assertEqual([u['code'] for u in self.s.tezcheck_usullar], ['click', 'payme'])   # do'konga shular

    def test_kalitlar_bazada_shifrlangan(self):
        from django.db import connection
        with connection.cursor() as c:
            c.execute(f'SELECT tezcheck_api_kalit, tezcheck_webhook_sir FROM {OnlaynTolovSozlama._meta.db_table} '
                      'WHERE id = %s', [self.s.id])
            kalit, sir = c.fetchone()
        self.assertTrue(kalit.startswith('enc1:') and sir.startswith('enc1:'))
        self.assertNotIn('aps_live_x', kalit)
        self.assertNotIn(SIR, sir)
        s = OnlaynTolovSozlama.objects.get(id=self.s.id)
        self.assertEqual((s.tezcheck_api_kalit, s.tezcheck_webhook_sir), ('aps_live_x', SIR))   # kod ochiq o'qiydi

    def test_sahifada_hech_bir_qiymat_toliq_chiqmaydi_va_uzish(self):
        OnlaynTolovSozlama.objects.filter(id=self.s.id).update(tezcheck_kassa_kodi='cdk_NamunaKassaKodi01')
        self.client.force_login(self.d_user)
        r = self.client.get('/distribyutor/onlayn/')
        for qiymat in ('aps_live_x', 'cdk_NamunaKassaKodi01', SIR):
            self.assertNotContains(r, qiymat)
        self.assertContains(r, '••••di01')                                          # faqat oxirgi 4 belgi
        # Bo'sh qoldirilgan maydon eskisini o'chirmaydi, yangisi yoziladi
        with mock.patch('requests.Session.request', return_value=_javob(200, {'data': USULLAR})):
            self.client.post('/distribyutor/onlayn/', {'tezcheck_api_kalit': '  aps_yangi_kalit  ',
                                                       'tezcheck_kassa_kodi': '', 'tezcheck_webhook_sir': ''})
        s = OnlaynTolovSozlama.objects.get(id=self.s.id)
        self.assertEqual((s.tezcheck_api_kalit, s.tezcheck_kassa_kodi, s.tezcheck_webhook_sir),
                         ('aps_yangi_kalit', 'cdk_NamunaKassaKodi01', SIR))
        self.assertEqual(len(s.tezcheck_usullar), 4)                                # yangi kalit — darhol tekshirildi
        self.client.post('/distribyutor/onlayn/', {'amal': 'uzish_tezcheck'})
        s.refresh_from_db()
        self.assertEqual((s.tezcheck_api_kalit, s.tezcheck_kassa_kodi, s.tezcheck_webhook_sir, s.tezcheck_usullar),
                         ('', '', '', []))

    def test_dokonga_faqat_kassadagi_tizimlar_korinadi(self):
        OnlaynTolovSozlama.objects.filter(id=self.s.id).update(tezcheck_usullar=[USULLAR[0], USULLAR[2]])
        self.client.force_login(self.e_user)
        r = self.client.get(f'/order/distribyutor-hisob/?d={self.dist.id}')
        self.assertContains(r, 'value="click"')
        self.assertContains(r, 'value="karta"')
        self.assertNotContains(r, 'value="payme"')
        self.assertNotContains(r, 'value="uzum"')
        self.assertContains(r, f'href="?d={self.dist.id}#onlaynTolov"')             # ro'yxatda alohida tugma

    def test_begona_distribyutor_sahifasi_ochilmaydi(self):
        begona = DistribyutorProfil.objects.create(
            foydalanuvchi=CustomUser.objects.create_user('begona', password='parol12345', rol='distribyutor'),
            kompaniya_nomi='Begona MChJ')
        OnlaynTolovSozlama.objects.create(distribyutor=begona, tezcheck_api_kalit='k', tezcheck_kassa_kodi='c',
                                          tezcheck_webhook_sir='s')
        self.client.force_login(self.e_user)
        r = self.client.get(f'/order/distribyutor-hisob/?d={begona.id}')
        self.assertNotContains(r, 'Begona MChJ')
        self.assertNotContains(r, 'tc_kanal')

    def test_webhooksiz_qaytganda_tolov_yoziladi(self):
        from django.core.cache import cache
        cache.clear()
        OnlaynTolovSozlama.objects.filter(id=self.s.id).update(tezcheck_webhook_sir='')
        ot = self._tolov('150000')
        OnlaynTolov.objects.filter(id=ot.id).update(tashqi_id='link_q', holat='kutilmoqda')
        tolandi = _javob(200, {'data': {'bill': {'id': 'link_q', 'paid': True},
                                        'payment': {'state': 'succeeded', 'provider_code': 'click',
                                                    'amount_minor': 15000000, 'environment': 'live'}}})
        self.client.force_login(self.e_user)
        with mock.patch('requests.Session.request', return_value=tolandi):
            self.client.get(f'/order/distribyutor-hisob/?d={self.dist.id}')
        ot.refresh_from_db()
        self.assertEqual((ot.holat, ot.kanal), ('tolandi', 'click'))
        self.assertEqual(self._qarz(), Decimal('350000'))
        with mock.patch('requests.Session.request', return_value=tolandi):
            cache.clear()
            self.client.get(f'/order/distribyutor-hisob/?d={self.dist.id}')    # qayta kirdi — ikkinchi marta yozilmaydi
        self.assertEqual(DistribyutorTolov.objects.count(), 1)

    def test_uzum_webhook_kanali(self):
        ot = self._tolov()
        self._hook(ot, provider='wlcm')
        ot.refresh_from_db()
        self.assertEqual((ot.kanal, ot.usul_nomi), ('uzum', 'Uzum (TezCheck)'))
        self.assertEqual(DistribyutorTolov.objects.get().tolov_turi, 'uzum')

    def test_bosh_sahifada_distribyutor_qarzi_va_tolash(self):
        self.client.force_login(self.e_user)
        r = self.client.get('/user/dokon-egasi/')
        self.assertContains(r, 'Distribyutorlarga qarzim')
        self.assertContains(r, "Onlayn to'lash")
        self.assertContains(r, f'/order/distribyutor-hisob/?d={self.dist.id}')
        with self.settings(ONLAYN_TOLOV=False):
            r = self.client.get('/user/dokon-egasi/')
        self.assertContains(r, 'Distribyutorlarga qarzim')                         # qarz ko'rinadi, tugma — akt-sverka
        self.assertNotContains(r, "Onlayn to'lash")


@override_settings(ONLAYN_TOLOV=False)
class OnlaynTolovOchiqTest(TestCase):
    """1-bosqich (pilot): ONLAYN_TOLOV=False — onlayn to'lov hech qayerda ko'rinmaydi va ishlamaydi, kalitlar saqlanib qoladi."""

    def setUp(self):
        self.e_user = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.e_user, dokon_nomi='Baraka')
        self.d_user = CustomUser.objects.create_user('dist', password='parol12345', rol='distribyutor')
        self.dist = DistribyutorProfil.objects.create(foydalanuvchi=self.d_user, kompaniya_nomi='Ulgurji')
        Jonatma.objects.create(distribyutor=self.dist, manzil_dokon=self.dokon, jami_summa=Decimal('500000'),
                               dokon_qabul=True, holat='yetkazildi')
        self.s = OnlaynTolovSozlama.objects.create(distribyutor=self.dist, tezcheck_api_kalit='aps_live_x',
                                                   tezcheck_kassa_kodi='cdk_1', tezcheck_webhook_sir=SIR)

    def test_dokon_sahifasida_tolov_bloki_yoq_va_tolash_yopiq(self):
        self.client.force_login(self.e_user)
        r = self.client.get(f'/order/distribyutor-hisob/?d={self.dist.id}')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'tc_kanal')
        self.assertNotContains(r, 'img/tolov/')
        with mock.patch('requests.Session.request') as req:
            r = self.client.post(f'/distribyutor/onlayn/tolash/{self.dist.id}/', {'summa': '100000', 'tc_kanal': 'click'})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(req.called)                                                # TezCheck'ga so'rov ketmaydi
        self.assertFalse(OnlaynTolov.objects.exists())

    def test_distribyutor_faqat_rekvizitlar_va_kalitlar_ochmaydi(self):
        self.client.force_login(self.d_user)
        r = self.client.get('/distribyutor/onlayn/')
        self.assertContains(r, 'Rekvizitlar')
        self.assertNotContains(r, 'TezCheck')
        self.assertNotContains(r, 'tcTekshirForma')
        r = self.client.post('/distribyutor/onlayn/', {'mchj_nomi': 'Ulgurji MChJ', 'soliq_raqami': '123456789',
                                                        'tezcheck_kassa_kodi': '', 'tezcheck_api_kalit_ochir': '1'},
                             follow=True)
        self.assertContains(r, 'Rekvizitlar saqlandi')
        self.dist.refresh_from_db()
        self.assertEqual(self.dist.soliq_raqami, '123456789')
        self.s.refresh_from_db()
        self.assertEqual((self.s.tezcheck_api_kalit, self.s.tezcheck_kassa_kodi, self.s.tezcheck_webhook_sir),
                         ('aps_live_x', 'cdk_1', SIR))                              # yashirin maydonlar kalitni o'chirmaydi

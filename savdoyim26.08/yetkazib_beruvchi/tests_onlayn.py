# -*- coding: utf-8 -*-
"""Onlayn to'lov: Payme Merchant API (JSON-RPC) va Click Shop API (Prepare/Complete) — qarz o'zi kamayadi."""
import base64
import hashlib
import json
from decimal import Decimal

from django.test import TestCase, override_settings

from users.models import CustomUser, DistribyutorProfil, DokonEgasiProfil
from .models import DistribyutorTolov, Jonatma, OnlaynTolov, OnlaynTolovSozlama
from . import onlayn_tolov, services as hisob

KALIT = 'payme-test-kalit'


@override_settings(ONLAYN_TOLOV=True)
class OnlaynTolovTest(TestCase):

    def setUp(self):
        self.e_user = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.e_user, dokon_nomi='Baraka')
        self.d_user = CustomUser.objects.create_user('dist', password='parol12345', rol='distribyutor')
        self.dist = DistribyutorProfil.objects.create(foydalanuvchi=self.d_user, kompaniya_nomi='Ulgurji')
        # 500 000 so'mlik qabul qilingan jo'natma = qarz
        Jonatma.objects.create(distribyutor=self.dist, manzil_dokon=self.dokon, jami_summa=Decimal('500000'),
                               dokon_qabul=True, holat='yetkazildi')
        OnlaynTolovSozlama.objects.create(distribyutor=self.dist, payme_merchant_id='m123', payme_kalit=KALIT,
                                          click_service_id='77', click_merchant_id='88', click_secret='click-sir')

    def _qarz(self):
        return hisob.dokon_balansi(self.dist, self.dokon)['qarz']

    # ── do'kon tomoni ──
    def test_dokon_tolov_yaratadi_va_payme_ga_otadi(self):
        self.client.force_login(self.e_user)
        r = self.client.post(f'/distribyutor/onlayn/tolash/{self.dist.id}/', {'summa': '200000', 'provayder': 'payme'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith('https://checkout.test.paycom.uz/'))
        ot = OnlaynTolov.objects.get()
        params = base64.b64decode(r['Location'][len('https://checkout.test.paycom.uz/'):]).decode()
        self.assertIn(f'ac.tolov_id={ot.id}', params)
        self.assertIn('a=20000000', params)                               # tiyinda
        # aloqasi yo'q distribyutor / sozlanmagan provayder — yaratilmaydi
        boshqa = DistribyutorProfil.objects.create(
            foydalanuvchi=CustomUser.objects.create_user('d2', password='x', rol='distribyutor'), kompaniya_nomi='B')
        self.client.post(f'/distribyutor/onlayn/tolash/{boshqa.id}/', {'summa': '5000', 'provayder': 'payme'})
        self.assertEqual(OnlaynTolov.objects.count(), 1)

    # ── Payme ──
    def _payme(self, method, params, kalit=KALIT):
        auth = 'Basic ' + base64.b64encode(f'Paycom:{kalit}'.encode()).decode()
        return self.client.post(f'/distribyutor/onlayn/payme/{self.dist.id}/',
                                json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}),
                                content_type='application/json', HTTP_AUTHORIZATION=auth).json()

    def test_payme_toliq_oqim_va_qaytarish(self):
        ot = onlayn_tolov.tolov_yarat(self.dokon, self.dist, '200000', 'payme', self.e_user)
        acc = {'tolov_id': str(ot.id)}
        self.assertEqual(self._payme('CheckPerformTransaction', {'amount': 1, 'account': acc}, kalit='xato')['error']['code'], -32504)
        self.assertEqual(self._payme('CheckPerformTransaction', {'amount': 100, 'account': acc})['error']['code'], -31001)
        self.assertEqual(self._payme('CheckPerformTransaction', {'amount': 20000000, 'account': {'tolov_id': '999'}})['error']['code'], -31050)
        self.assertTrue(self._payme('CheckPerformTransaction', {'amount': 20000000, 'account': acc})['result']['allow'])
        r = self._payme('CreateTransaction', {'id': 'tx1', 'time': 1, 'amount': 20000000, 'account': acc})['result']
        self.assertEqual(r['state'], 1)
        self.assertEqual(self._payme('CreateTransaction', {'id': 'tx1', 'time': 1, 'amount': 20000000, 'account': acc})['result']['state'], 1)
        # shu buyurtmaga ikkinchi tranzaksiya — band
        self.assertEqual(self._payme('CreateTransaction', {'id': 'tx2', 'time': 1, 'amount': 20000000, 'account': acc})['error']['code'], -31050)
        self.assertEqual(self._qarz(), Decimal('500000'))
        self.assertEqual(self._payme('PerformTransaction', {'id': 'tx1'})['result']['state'], 2)
        self.assertEqual(self._payme('PerformTransaction', {'id': 'tx1'})['result']['state'], 2)   # takror — xavfsiz
        self.assertEqual(DistribyutorTolov.objects.get().tolov_turi, 'payme')
        self.assertEqual(self._qarz(), Decimal('300000'))
        self.assertTrue(self.d_user.bildirishnomalar.filter(matn__contains='Payme').exists())
        self.assertEqual(self._payme('CheckTransaction', {'id': 'tx1'})['result']['state'], 2)
        # qaytarish (refund) — qarz tiklanadi
        self.assertEqual(self._payme('CancelTransaction', {'id': 'tx1', 'reason': 5})['result']['state'], -2)
        self.assertFalse(DistribyutorTolov.objects.exists())
        self.assertEqual(self._qarz(), Decimal('500000'))
        self.assertEqual(self._payme('PerformTransaction', {'id': 'tx1'})['error']['code'], -31008)
        self.assertEqual(self._payme('CheckTransaction', {'id': 'yoq'})['error']['code'], -31003)
        self.assertEqual(len(self._payme('GetStatement', {'from': 0, 'to': 10 ** 13})['result']['transactions']), 1)

    def test_payme_timeout_bekor(self):
        ot = onlayn_tolov.tolov_yarat(self.dokon, self.dist, '50000', 'payme')
        self._payme('CreateTransaction', {'id': 'tx9', 'time': 1, 'amount': 5000000, 'account': {'tolov_id': str(ot.id)}})
        OnlaynTolov.objects.filter(id=ot.id).update(payme_yaratildi=1)    # 12 soatdan eski
        self.assertEqual(self._payme('PerformTransaction', {'id': 'tx9'})['error']['code'], -31008)
        ot.refresh_from_db()
        self.assertEqual((ot.payme_holat, ot.bekor_sabab, ot.holat), (-1, 4, 'bekor'))

    def test_payme_get_va_notogri_json(self):
        url = f'/distribyutor/onlayn/payme/{self.dist.id}/'
        self.assertEqual(self.client.get(url).json()['error']['code'], -32300)
        self.assertEqual(self.client.post(url, 'x{', content_type='application/json').json()['error']['code'], -32700)

    # ── Click ──
    def _click(self, bosqich, ot, prepare_id='', **qosh):
        p = {'click_trans_id': '555', 'service_id': '77', 'click_paydoc_id': '1', 'merchant_trans_id': str(ot.id),
             'amount': f'{ot.summa:.2f}', 'action': '0' if bosqich == 'prepare' else '1', 'error': '0',
             'error_note': 'Success', 'sign_time': '2026-11-04 12:00:00'}
        if prepare_id:
            p['merchant_prepare_id'] = prepare_id
        p.update(qosh)
        satr = (p['click_trans_id'] + p['service_id'] + 'click-sir' + p['merchant_trans_id'] + prepare_id
                + p['amount'] + p['action'] + p['sign_time'])
        p.setdefault('sign_string', hashlib.md5(satr.encode()).hexdigest())
        return self.client.post(f'/distribyutor/onlayn/click/{self.dist.id}/{bosqich}/', p).json()

    def test_click_prepare_complete(self):
        ot = onlayn_tolov.tolov_yarat(self.dokon, self.dist, '100000', 'click')
        self.assertEqual(self._click('prepare', ot, sign_string='buzilgan')['error'], -1)
        r = self._click('prepare', ot)
        self.assertEqual(r['error'], 0)
        r = self._click('complete', ot, prepare_id=str(r['merchant_prepare_id']))
        self.assertEqual(r['error'], 0)
        self.assertEqual(self._qarz(), Decimal('400000'))
        self.assertEqual(DistribyutorTolov.objects.get().tolov_turi, 'click')
        self.assertEqual(self._click('complete', ot, prepare_id=str(ot.id))['error'], -4)          # ikkinchi marta
        self.assertEqual(self._click('prepare', ot)['error'], -4)

    def test_click_xato_bilan_complete_bekor(self):
        ot = onlayn_tolov.tolov_yarat(self.dokon, self.dist, '100000', 'click')
        self._click('prepare', ot)
        self.assertEqual(self._click('complete', ot, prepare_id=str(ot.id), error='-5017')['error'], -9)
        self.assertEqual(self._qarz(), Decimal('500000'))
        self.assertEqual(self._click('complete', ot, prepare_id=str(ot.id), sign_string='buzilgan')['error'], -1)
        ot2 = onlayn_tolov.tolov_yarat(self.dokon, self.dist, '100000', 'click')
        self.assertEqual(self._click('prepare', ot2, amount='1.00')['error'], -2)        # summa mos emas

    # ── distribyutor sozlamasi ──
    def test_sozlama_kalit_korinmaydi_va_saqlanadi(self):
        self.client.force_login(self.d_user)
        r = self.client.get('/distribyutor/onlayn/')
        self.assertNotContains(r, KALIT)
        self.assertContains(r, f'/distribyutor/onlayn/payme/{self.dist.id}/')
        self.client.post('/distribyutor/onlayn/', {'payme_merchant_id': 'yangi', 'payme_kalit': '', 'click_service_id': '77',
                                                  'click_merchant_id': '88', 'click_secret': ''})
        s = OnlaynTolovSozlama.objects.get()
        self.assertEqual((s.payme_merchant_id, s.payme_kalit, s.click_secret), ('yangi', KALIT, 'click-sir'))


@override_settings(ONLAYN_TOLOV=True)
class OnlaynTolovHimoyaTest(TestCase):
    """Distribyutor puli faqat uning o'z Payme/Click kassasiga; TezCheck aralashmaydi; kalitlar himoyalangan."""
    setUp = OnlaynTolovTest.setUp

    def test_tezcheck_distribyutor_tolovida_ishlatilmaydi(self):
        from users.services import ServiceError
        with self.assertRaises(ServiceError):
            onlayn_tolov.tolov_yarat(self.dokon, self.dist, '100000', 'tezcheck', self.e_user)
        self.client.force_login(self.d_user)
        self.assertNotContains(self.client.get('/distribyutor/onlayn/'), 'TezCheck')
        self.assertEqual(self.client.post(f'/distribyutor/onlayn/tezcheck/{self.dist.id}/').status_code, 404)

    def test_kalitlar_bazada_shifrlangan(self):
        from django.db import connection
        s = OnlaynTolovSozlama.objects.get()
        with connection.cursor() as c:
            c.execute(f'SELECT payme_kalit, click_secret FROM {OnlaynTolovSozlama._meta.db_table} WHERE id = %s', [s.id])
            payme, click = c.fetchone()
        self.assertTrue(payme.startswith('enc1:') and click.startswith('enc1:'))
        self.assertNotIn(KALIT, payme)
        self.assertEqual((s.payme_kalit, s.click_secret), (KALIT, 'click-sir'))

    def test_dokon_sahifasida_payme_click_plitkalari(self):
        self.client.force_login(self.e_user)
        r = self.client.get(f'/order/distribyutor-hisob/?d={self.dist.id}')
        self.assertContains(r, 'name="provayder" value="payme"')
        self.assertContains(r, 'name="provayder" value="click"')
        self.assertNotContains(r, 'tc_kanal')
        self.assertContains(r, f'href="?d={self.dist.id}#onlaynTolov"')

    def test_begona_distribyutor_sahifasi_ochilmaydi(self):
        begona = DistribyutorProfil.objects.create(
            foydalanuvchi=CustomUser.objects.create_user('begona', password='parol12345', rol='distribyutor'),
            kompaniya_nomi='Begona MChJ')
        OnlaynTolovSozlama.objects.create(distribyutor=begona, payme_merchant_id='m9', payme_kalit='k9')
        self.client.force_login(self.e_user)
        r = self.client.get(f'/order/distribyutor-hisob/?d={begona.id}')
        self.assertNotContains(r, 'Begona MChJ')

    def test_bosh_sahifada_distribyutor_qarzi_va_tolash(self):
        self.client.force_login(self.e_user)
        r = self.client.get('/user/dokon-egasi/')
        self.assertContains(r, 'Distribyutorlarga qarzim')
        self.assertContains(r, "Onlayn to'lash")
        with self.settings(ONLAYN_TOLOV=False):
            r = self.client.get('/user/dokon-egasi/')
        self.assertContains(r, 'Distribyutorlarga qarzim')
        self.assertNotContains(r, "Onlayn to'lash")

    def test_bayroq_ochiq_tolov_yopiq_kalitlar_saqlanadi(self):
        with self.settings(ONLAYN_TOLOV=False):
            self.client.force_login(self.e_user)
            r = self.client.post(f'/distribyutor/onlayn/tolash/{self.dist.id}/', {'summa': '100000', 'provayder': 'payme'})
            self.assertEqual(r.status_code, 302)
            self.assertFalse(OnlaynTolov.objects.exists())
            self.client.force_login(self.d_user)
            self.client.post('/distribyutor/onlayn/', {'mchj_nomi': 'Ulgurji MChJ', 'payme_kalit': ''})
        s = OnlaynTolovSozlama.objects.get()
        self.assertEqual(s.payme_kalit, KALIT)


class HisobFakturaTest(TestCase):
    """Jo'natma hisob-fakturasi (PDF): distribyutor va qabul qiluvchi do'kon ko'radi, begona — yo'q."""
    setUp = OnlaynTolovTest.setUp

    def test_hisob_faktura(self):
        from mahsulot.models import Mahsulot
        from .hujjat import hisob_faktura_qatorlari
        from .models import JonatmaMahsulot
        self.dist.qqs_stavka = Decimal('12')
        self.dist.save()
        m = Mahsulot.objects.create(distribyutor=self.dist, nomi='Suv 1.5L', narx=Decimal('5600'), soni=Decimal('9'),
                                    ikpu='10202001001000000')
        j = Jonatma.objects.get()
        JonatmaMahsulot.objects.create(jonatma=j, mahsulot=m, mahsulot_nomi='Suv 1.5L', soni=Decimal('10'),
                                       qabul_soni=Decimal('8'), narx=Decimal('5600'))
        qatorlar, jami, qqs, _ = hisob_faktura_qatorlari(j)
        self.assertEqual((qatorlar[0]['soni'], qatorlar[0]['ikpu'], jami), (Decimal('8'), '10202001001000000', Decimal('44800.00')))
        self.assertEqual(qqs, Decimal('4800.00'))                    # 44 800 × 12/112
        for u in (self.d_user, self.e_user):
            self.client.force_login(u)
            r = self.client.get(f'/distribyutor/jonatma/{j.id}/hisob-faktura/')
            self.assertEqual(r['Content-Type'], 'application/pdf')
            self.assertTrue(r.content.startswith(b'%PDF'))
        begona = CustomUser.objects.create_user('begona', password='x', rol='dokon_egasi')
        DokonEgasiProfil.objects.create(foydalanuvchi=begona, dokon_nomi='Begona')
        self.client.force_login(begona)
        self.assertEqual(self.client.get(f'/distribyutor/jonatma/{j.id}/hisob-faktura/').status_code, 404)

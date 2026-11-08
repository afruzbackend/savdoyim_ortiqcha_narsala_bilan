# -*- coding: utf-8 -*-
"""Tarozi mahsulotlari: PLU raqami va tarozi barkodi (2X PPPPP WWWWW C)."""
import json
from decimal import Decimal

from django.test import TestCase

from mahsulot.models import Mahsulot, keyingi_plu
from users.models import CustomUser, DokonEgasiProfil
from .models import Smena
from .views import tarozi_barkodi


def ean13(birinchi12):
    yig = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(birinchi12))
    return birinchi12 + str((10 - yig % 10) % 10)


class PluTest(TestCase):

    def setUp(self):
        self.user = CustomUser.objects.create_user(username='egasi', password='x', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.user, dokon_nomi='Test')
        Smena.objects.create(dokon=self.dokon, sotuvchi=self.user, holat='ochiq')
        self.client.force_login(self.user)

    def _m(self, nomi, birlik='kg', **kw):
        return Mahsulot.objects.create(dokon=self.dokon, nomi=nomi, narx=Decimal('18000'),
                                       soni=Decimal('50'), birlik=birlik, **kw)

    def test_kg_mahsulotga_avtomatik_plu(self):
        a, b = self._m('Olma'), self._m('Nok')
        self.assertEqual((a.plu, b.plu), (100, 101))
        self.assertIsNone(self._m('Cola', birlik='dona').plu)

    def test_qolda_plu_va_oraliq_toldiriladi(self):
        self._m('Kartoshka', plu=435)
        self._m('Olma', plu=100)
        self.assertEqual(keyingi_plu(self.dokon.id), 101)

    def test_tarozi_barkodi_parse(self):
        kod = ean13('220011100750')               # PLU 111, 750 g
        self.assertEqual(tarozi_barkodi(kod), (111, Decimal('0.750')))
        self.assertIsNone(tarozi_barkodi('2200111007509' if kod[-1] != '9' else '2200111007508'))  # nazorat xato
        self.assertIsNone(tarozi_barkodi('4780069000154'))   # oddiy barkod

    def test_kassada_tarozi_barkodi_vazn_bilan_qoshiladi(self):
        m = self._m('Olma', plu=111)
        r = self.client.post('/checkout/kassa/skan/', json.dumps({'barkod': ean13('220011101250')}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['vazn'], '1.25')
        self.assertEqual(Decimal(r.json()['savatda']), Decimal('1.25'))
        # ikkinchi tortish qo'shiladi
        self.client.post('/checkout/kassa/skan/', json.dumps({'barkod': ean13('220011100500')}),
                         content_type='application/json')
        r = self.client.get('/checkout/kassa/')
        self.assertContains(r, 'Tarozi mahsulotlari')
        self.assertContains(r, 'data-plu="111"')

    def test_formada_band_plu_rad_etiladi(self):
        self._m('Olma', plu=111)
        r = self.client.post('/product/mahsulot/qoshish/', {
            'nomi': 'Nok', 'narx': '20000', 'birlik': 'kg', 'soni': '10', 'plu': '111'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('band', r.json()['error'])
        r = self.client.post('/product/mahsulot/qoshish/', {
            'nomi': 'Nok', 'narx': '20000', 'birlik': 'kg', 'soni': '10', 'plu': '222'})
        self.assertEqual(r.status_code, 200, r.content)   # rasmsiz ham saqlanadi
        self.assertEqual(r.json()['plu'], 222)


class KassaYoniTest(PluTest):
    """Kassa yonida faqat tarozi (kg/litr) mahsulotlari; dona tovarlar qidiruvda chiqadi."""

    def test_kassa_yonida_faqat_kg(self):
        self._m('Olma', plu=111)
        guruch = self._m('Guruch')
        Mahsulot.objects.filter(id=guruch.id).update(plu=None)   # PLU'siz kg ham tarozi ro'yxatida, oxirida
        Mahsulot.objects.create(dokon=self.dokon, nomi='Cola', narx=Decimal('9000'), soni=Decimal('5'), birlik='dona',
                                barkod='4780001000013')
        r = self.client.get('/checkout/kassa/')
        self.assertEqual([m.nomi for m in r.context['tarozi']], ['Olma', 'Guruch'])
        self.assertEqual([m.nomi for m in r.context['mahsulotlar']], ['Cola'])   # faqat qidiruv uchun
        self.assertContains(r, 'Kassa yonida faqat tarozi')

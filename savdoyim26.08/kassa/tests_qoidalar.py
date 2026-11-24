# -*- coding: utf-8 -*-
"""Sotuv qoidalari: sotuvdan olingan (faol emas) tovar sotilmaydi; tarozi tovarida tiyin yaxlitlanishi."""
import json
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil
from .models import Kassa, SavdoChek, Smena
from .savdo_service import SavdoXato, savdo_yarat


class SotuvQoidalariTest(TestCase):

    def setUp(self):
        self.u = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi', tasdiqlangan=True)
        self.d = DokonEgasiProfil.objects.create(foydalanuvchi=self.u, dokon_nomi='D')
        Smena.objects.create(dokon=self.d, sotuvchi=self.u, holat='ochiq')

    def test_faol_bolmagan_tovar_json_sorov_bilan_ham_sotilmaydi(self):
        m = Mahsulot.objects.create(dokon=self.d, nomi='Eski tovar', narx=Decimal('5000'), soni=Decimal('10'),
                                    faol=False)
        self.client.force_login(self.u)
        r = self.client.post('/checkout/kassa/savdo/', json.dumps({
            'mahsulotlar': [{'id': m.id, 'soni': 1}], 'tolash_turi': 'naqd'}), content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('faol emas', r.json()['error'])
        self.assertFalse(SavdoChek.objects.exists())
        m.refresh_from_db()
        self.assertEqual(m.soni, Decimal('10'))

    def test_tarozi_tovarida_chek_jami_qatorlar_yigindisiga_teng(self):
        gosht = Mahsulot.objects.create(dokon=self.d, nomi="Go'sht", narx=Decimal('12999.99'), soni=Decimal('50'),
                                        birlik='kg')
        pishloq = Mahsulot.objects.create(dokon=self.d, nomi='Pishloq', narx=Decimal('8777.77'), soni=Decimal('50'),
                                          birlik='kg')
        chek = savdo_yarat(self.d, self.u, [{'id': gosht.id, 'soni': '0.333'}, {'id': pishloq.id, 'soni': '0.455'}])
        self.assertEqual(chek.jami, Decimal('8322.89'))                  # 4329.00 + 3993.89 — aniq 2 xona
        bazada = SavdoChek.objects.get(id=chek.id)
        self.assertEqual(bazada.jami, chek.jami)                         # xotiradagi qiymat == bazadagi
        self.assertEqual(sum(q.jami for q in bazada.mahsulotlar.all()), bazada.jami)
        self.assertEqual(Kassa.objects.get(dokon=self.d).balans, bazada.jami)

    def test_faol_bolmagan_tovar_servisda_rad_etiladi(self):
        m = Mahsulot.objects.create(dokon=self.d, nomi='X', narx=Decimal('1000'), soni=Decimal('5'), faol=False)
        with self.assertRaises(SavdoXato):
            savdo_yarat(self.d, self.u, [{'id': m.id, 'soni': 1}])


class OffRasmXostiTest(TestCase):
    """Open Food Facts rasmi faqat aynan shu domendan olinadi va yo'naltirishga ergashilmaydi."""

    def test_oxshash_domen_va_http_rad_etiladi(self):
        from mahsulot.views import _off_rasmni_yukla
        with mock.patch('requests.get') as get:
            for url in ('https://evilopenfoodfacts.org/x.jpg', 'http://images.openfoodfacts.org/x.jpg',
                        'https://openfoodfacts.org.evil.uz/x.jpg', 'https://169.254.169.254/latest/meta-data/'):
                self.assertIsNone(_off_rasmni_yukla(url), url)
            get.assert_not_called()

    def test_haqiqiy_domen_yonaltirishsiz_soraladi(self):
        from mahsulot.views import _off_rasmni_yukla
        javob = mock.Mock(status_code=302, headers={'Location': 'http://127.0.0.1/'})
        with mock.patch('requests.get', return_value=javob) as get:
            self.assertIsNone(_off_rasmni_yukla('https://images.openfoodfacts.org/images/x.jpg'))
        self.assertFalse(get.call_args.kwargs['allow_redirects'])

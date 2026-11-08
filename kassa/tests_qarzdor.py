# -*- coding: utf-8 -*-
"""Qarz daftar mijoz bo'yicha: Qarzdor kartochkasi, umumiy to'lov (FIFO)."""
import json
from decimal import Decimal

from django.test import TestCase

from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil
from .models import Qarzdor, QarzDaftar, QarzTolov, Smena
from .savdo_service import savdo_yarat


class QarzdorTest(TestCase):

    def setUp(self):
        self.u = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi')
        self.d = DokonEgasiProfil.objects.create(foydalanuvchi=self.u, dokon_nomi='D')
        Smena.objects.create(dokon=self.d, sotuvchi=self.u, holat='ochiq', boshlangich_naqd=Decimal('0'))
        self.non = Mahsulot.objects.create(dokon=self.d, nomi='Non', narx=Decimal('10000'), soni=Decimal('100'))
        self.client.force_login(self.u)

    def _qarz(self, ism, tel, soni=1):
        return savdo_yarat(self.d, self.u, [{'id': self.non.id, 'soni': soni}], tolash_turi='qarz',
                           mijoz_ism=ism, mijoz_telefon=tel)

    def test_bir_telefon_bitta_qarzdor(self):
        self._qarz('Karim', '+998 90 123 45 67')
        self._qarz('Karimjon aka', '901234567', soni=2)
        self._qarz('Anvar', '')
        self._qarz('anvar', '')
        self.assertEqual(Qarzdor.objects.filter(dokon=self.d).count(), 2)
        karim = Qarzdor.objects.get(telefon_kalit='901234567')
        self.assertEqual(karim.qarzlar.count(), 2)
        r = self.client.get('/checkout/kassa/qarzlar/')
        self.assertContains(r, '30 000')            # Karimning jami qarzi bir qatorda

    def test_umumiy_tolov_eng_eskidan_yopiladi(self):
        self._qarz('Karim', '901234567', soni=1)   # 10 000 (eski)
        self._qarz('Karim', '901234567', soni=3)   # 30 000 (yangi)
        k = Qarzdor.objects.get()
        r = self.client.post(f'/checkout/kassa/qarzdor/{k.id}/tolash/', json.dumps({'summa': '15 000'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['yopildi'], r.json()['qolgan']), (1, 25000.0))
        eski, yangi = QarzDaftar.objects.order_by('yaratilgan', 'id')
        self.assertTrue(eski.to_langan)
        self.assertEqual(yangi.summa, Decimal('25000'))
        self.assertEqual(QarzTolov.objects.count(), 2)
        # ortiqcha to'lab bo'lmaydi
        r = self.client.post(f'/checkout/kassa/qarzdor/{k.id}/tolash/', json.dumps({'summa': '999999'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get(f'/checkout/kassa/qarzdor/{k.id}/').status_code, 200)

    def test_begona_dokon_qarzdori(self):
        self._qarz('Karim', '901234567')
        k = Qarzdor.objects.get()
        boshqa = CustomUser.objects.create_user('b', password='x', rol='dokon_egasi')
        DokonEgasiProfil.objects.create(foydalanuvchi=boshqa, dokon_nomi='B')
        self.client.force_login(boshqa)
        self.assertEqual(self.client.get(f'/checkout/kassa/qarzdor/{k.id}/').status_code, 404)
        r = self.client.post(f'/checkout/kassa/qarzdor/{k.id}/tolash/', json.dumps({}), content_type='application/json')
        self.assertEqual(r.status_code, 404)

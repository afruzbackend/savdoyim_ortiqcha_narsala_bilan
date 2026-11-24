# -*- coding: utf-8 -*-
"""Zavod -> Distribyutor zanjiri: buyurtma, jo'natish, qabul (kirim), qo'lda kirim."""
import json
from decimal import Decimal

from django.test import TestCase

from mahsulot.models import Mahsulot
from users.models import CustomUser, DistribyutorProfil, ZavodProfil
from .models import Kirim, ZavodBuyurtma


def _post(c, url, data):
    return c.post(url, json.dumps(data), content_type='application/json')


class ZavodZanjirTest(TestCase):

    def setUp(self):
        self.zu = CustomUser.objects.create_user('zavod1', password='parol12345', rol='zavod')
        self.z = ZavodProfil.objects.create(foydalanuvchi=self.zu, kompaniya_nomi='Bahor Sut')
        self.du = CustomUser.objects.create_user('dist1', password='parol12345', rol='distribyutor')
        self.d = DistribyutorProfil.objects.create(foydalanuvchi=self.du, kompaniya_nomi='Baraka')
        self.sut = Mahsulot.objects.create(zavod=self.z, nomi='Sut 1L', narx=Decimal('9000'),
                                           soni=Decimal('500'), barkod='4780001112223')

    def test_toliq_zanjir(self):
        self.client.force_login(self.du)
        r = _post(self.client, '/taminot/zavod-buyurtma/',
                  {'zavod_id': self.z.id, 'mahsulotlar': [{'id': self.sut.id, 'soni': 100}]})
        self.assertEqual(r.status_code, 200, r.content)
        bid = r.json()['buyurtma_id']
        self.assertEqual(ZavodBuyurtma.objects.get(id=bid).jami, Decimal('900000'))
        # jo'natilmaguncha qabul qilib bo'lmaydi
        self.assertEqual(_post(self.client, f'/taminot/zavod-buyurtma/{bid}/qabul/', {}).status_code, 400)

        self.client.force_login(self.zu)
        self.assertEqual(_post(self.client, f'/zavod/buyurtma/{bid}/holat/', {'holat': 'qabul_qilindi'}).status_code, 200)
        self.assertEqual(_post(self.client, f'/zavod/buyurtma/{bid}/holat/', {'holat': 'jonatildi'}).status_code, 200)
        self.sut.refresh_from_db()
        self.assertEqual(self.sut.soni, Decimal('400'))
        self.assertEqual(self.client.get('/zavod/').status_code, 200)

        self.client.force_login(self.du)
        r = _post(self.client, f'/taminot/zavod-buyurtma/{bid}/qabul/', {})
        self.assertEqual(r.status_code, 200, r.content)
        m = Mahsulot.objects.get(distribyutor=self.d, dokon__isnull=True, barkod='4780001112223')
        self.assertEqual((m.soni, m.sotib_olish_narxi), (Decimal('100'), Decimal('9000')))
        self.assertEqual(ZavodBuyurtma.objects.get(id=bid).holat, 'yetkazildi')
        # ikkinchi marta qabul — yo'q (ombor ikki barobar bo'lmasin)
        self.assertEqual(_post(self.client, f'/taminot/zavod-buyurtma/{bid}/qabul/', {}).status_code, 400)
        m.refresh_from_db()
        self.assertEqual(m.soni, Decimal('100'))

    def test_begona_va_yetarli_emas(self):
        boshqa = CustomUser.objects.create_user('dist2', password='parol12345', rol='distribyutor')
        DistribyutorProfil.objects.create(foydalanuvchi=boshqa, kompaniya_nomi='Raqib')
        self.client.force_login(self.du)
        bid = _post(self.client, '/taminot/zavod-buyurtma/',
                    {'zavod_id': self.z.id, 'mahsulotlar': [{'id': self.sut.id, 'soni': 9999}]}).json()['buyurtma_id']
        self.client.force_login(boshqa)
        self.assertEqual(_post(self.client, f'/taminot/zavod-buyurtma/{bid}/bekor/', {}).status_code, 404)
        self.client.force_login(self.zu)
        r = _post(self.client, f'/zavod/buyurtma/{bid}/holat/', {'holat': 'jonatildi'})
        self.assertEqual(r.status_code, 409)              # omborda 500 bor, 9999 so'ralgan
        self.sut.refresh_from_db()
        self.assertEqual(self.sut.soni, Decimal('500'))  # hech narsa kamaymadi

    def test_qolda_kirim_va_katalog_tahriri(self):
        self.client.force_login(self.du)
        r = _post(self.client, '/taminot/kirim/yangi/', {
            'yetkazib_beruvchi': 'Chorsu bazasi', 'hujjat_raqami': 'N-15',
            'qatorlar': [{'nomi': 'Shakar', 'birlik': 'kg', 'soni': '250', 'tannarx': '11000', 'barkod': '4780000250001'}]})
        self.assertEqual(r.status_code, 200, r.content)
        m = Mahsulot.objects.get(distribyutor=self.d, nomi='Shakar')
        self.assertEqual(m.soni, Decimal('250'))
        # ikkinchi kirim — o'sha tovarga qo'shiladi
        _post(self.client, '/taminot/kirim/yangi/', {'qatorlar': [{'id': m.id, 'soni': '50', 'tannarx': '11500'}]})
        m.refresh_from_db()
        self.assertEqual((m.soni, m.sotib_olish_narxi), (Decimal('300'), Decimal('11500')))
        self.assertEqual(Kirim.objects.filter(distribyutor=self.d).count(), 2)
        # barkodsiz yangi tovar omborga kirmaydi
        r = _post(self.client, '/taminot/kirim/yangi/', {'qatorlar': [{'nomi': 'Tuz', 'birlik': 'kg', 'soni': '5', 'tannarx': '1'}]})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Mahsulot.objects.filter(distribyutor=self.d, nomi='Tuz').exists())
        # distribyutor o'z katalogini tahrirlay oladi (avval faqat do'konga ochiq edi)
        r = self.client.post(f'/product/mahsulot/{m.id}/tahrir/', {
            'nomi': 'Shakar', 'narx': '13000', 'sotib_olish_narxi': '11500', 'birlik': 'kg',
            'minimum_son': '20', 'faol': 'on', 'soni': '290'})
        self.assertIn(r.status_code, (200, 302))
        m.refresh_from_db()
        self.assertEqual((m.narx, m.soni), (Decimal('13000'), Decimal('290')))
        # zavod esa begona katalogni tahrirlay olmaydi
        self.client.force_login(self.zu)
        self.assertEqual(self.client.get(f'/product/mahsulot/{m.id}/tahrir/').status_code, 404)


class ZavodTolovUsuliTest(ZavodZanjirTest):
    """Zavod jo'natishda (yoki keyin) to'lovni belgilaydi: naqd / bank o'tkazmasi / nasiya; distribyutorga xabar."""

    def test_jonatishda_va_keyin_tolov(self):
        self.client.force_login(self.du)
        bid = _post(self.client, '/taminot/zavod-buyurtma/',
                    {'zavod_id': self.z.id, 'mahsulotlar': [{'id': self.sut.id, 'soni': 10}]}).json()['buyurtma_id']
        self.client.force_login(self.zu)
        r = _post(self.client, f'/zavod/buyurtma/{bid}/holat/', {'holat': 'jonatildi', 'tolov_usuli': 'nasiya'})
        self.assertEqual(r.status_code, 200, r.content)
        b = ZavodBuyurtma.objects.get(id=bid)
        self.assertEqual((b.holat, b.tolov_usuli), ('jonatildi', 'nasiya'))
        self.assertTrue(self.du.bildirishnomalar.filter(matn__contains='Nasiya').exists())
        # keyin "bank o'tkazmasi" — holat o'zgarmaydi
        r = _post(self.client, f'/zavod/buyurtma/{bid}/holat/', {'holat': 'tolov', 'tolov_usuli': 'otkazma'})
        b.refresh_from_db()
        self.assertEqual((b.holat, b.tolov_usuli), ('jonatildi', 'otkazma'))
        self.assertEqual(_post(self.client, f'/zavod/buyurtma/{bid}/holat/', {'holat': 'tolov', 'tolov_usuli': 'x'}).status_code, 400)

    def test_tolovsiz_qabulda_zavodga_eslatma(self):
        self.client.force_login(self.du)
        bid = _post(self.client, '/taminot/zavod-buyurtma/',
                    {'zavod_id': self.z.id, 'mahsulotlar': [{'id': self.sut.id, 'soni': 5}]}).json()['buyurtma_id']
        self.client.force_login(self.zu)
        _post(self.client, f'/zavod/buyurtma/{bid}/holat/', {'holat': 'jonatildi'})
        self.client.force_login(self.du)
        _post(self.client, f'/taminot/zavod-buyurtma/{bid}/qabul/', {})
        self.assertTrue(self.zu.bildirishnomalar.filter(matn__contains="To'lov qanday bo'ldi").exists())

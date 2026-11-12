# -*- coding: utf-8 -*-
"""Jo'natma qabul (distribyutor -> do'kon ombori) uchun testlar.

Do'kon QR (barkod) orqali jo'natmani qabul qilganda mahsulotlar OMBORGA
qo'shiladi. Eng katta xavf — bir jo'natmani IKKI marta qabul qilib, omborni
ikki barobar oshirib yuborish. Bu yerda tekshiriladi:
  • yangi mahsulot omborga qo'shiladi;
  • mavjud mahsulot (barkod bo'yicha) soni to'g'ri oshadi;
  • ikkinchi marta qabul RAD etiladi va ombor o'zgarmaydi (idempotentlik).

Ishga tushirish:
    python manage.py test mahsulot
"""
import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from users.models import CustomUser, DokonEgasiProfil, DistribyutorProfil
from yetkazib_beruvchi.models import Jonatma, JonatmaMahsulot
from .models import Mahsulot


class JonatmaQabulTest(TestCase):

    def setUp(self):
        # Do'kon egasi
        self.egasi = CustomUser.objects.create_user(
            username='egasi', password='parol12345', rol='dokon_egasi'
        )
        self.dokon = DokonEgasiProfil.objects.create(
            foydalanuvchi=self.egasi, dokon_nomi='Test Do\'kon'
        )
        # Distribyutor (jo'natma manbai)
        self.distribyutor_user = CustomUser.objects.create_user(
            username='distribyutor', password='parol12345', rol='distribyutor'
        )
        self.distribyutor = DistribyutorProfil.objects.create(
            foydalanuvchi=self.distribyutor_user, kompaniya_nomi='Test Distribyutor'
        )
        self.client.force_login(self.egasi)

    def _jonatma(self, mahsulotlar):
        """mahsulotlar: [(nomi, barkod, soni, narx), ...]"""
        j = Jonatma.objects.create(distribyutor=self.distribyutor, manzil_dokon=self.dokon)
        for nomi, barkod, soni, narx in mahsulotlar:
            JonatmaMahsulot.objects.create(
                jonatma=j, mahsulot_nomi=nomi, barkod=barkod,
                soni=soni, narx=Decimal(str(narx)),
            )
        j.refresh_from_db()   # save() barkodni avto-generatsiya qiladi
        return j

    def _qabul(self, barkod):
        return self.client.post(
            reverse('jonatma_qabul_dokon_action'),
            data=json.dumps({'barkod': barkod}),
            content_type='application/json',
        )

    def test_yangi_mahsulot_omborga_qoshiladi(self):
        j = self._jonatma([('Yog\'', '111', 20, 15000)])
        resp = self._qabul(j.barkod)
        self.assertEqual(resp.status_code, 200)

        mah = Mahsulot.objects.get(dokon=self.dokon, barkod='111')
        self.assertEqual(mah.soni, 20)

        j.refresh_from_db()
        self.assertTrue(j.dokon_qabul)
        self.assertEqual(j.holat, 'yetkazildi')

    def test_mavjud_mahsulot_soni_oshadi(self):
        Mahsulot.objects.create(
            nomi='Yog\'', dokon=self.dokon, barkod='111',
            narx=Decimal('15000'), sotib_olish_narxi=Decimal('12000'), soni=5,
        )
        j = self._jonatma([('Yog\'', '111', 20, 15000)])
        self._qabul(j.barkod)

        mah = Mahsulot.objects.get(dokon=self.dokon, barkod='111')
        self.assertEqual(mah.soni, 25)                 # 5 + 20
        # Ikkita alohida yozuv yaratilmasligi kerak
        self.assertEqual(Mahsulot.objects.filter(dokon=self.dokon, barkod='111').count(), 1)

    def test_ikki_marta_qabul_omborni_ikki_barobar_oshirmaydi(self):
        j = self._jonatma([('Yog\'', '111', 20, 15000)])
        resp1 = self._qabul(j.barkod)
        resp2 = self._qabul(j.barkod)

        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(resp2.status_code, 400)        # allaqachon qabul qilingan

        mah = Mahsulot.objects.get(dokon=self.dokon, barkod='111')
        self.assertEqual(mah.soni, 20)                  # 40 EMAS

    def test_notogri_barkod_404(self):
        resp = self._qabul('YOQBUNDAY')
        self.assertEqual(resp.status_code, 404)

    def test_bir_nechta_mahsulot_qabul(self):
        j = self._jonatma([
            ('Yog\'', '111', 10, 15000),
            ('Un', '222', 30, 8000),
        ])
        resp = self._qabul(j.barkod)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Mahsulot.objects.get(dokon=self.dokon, barkod='111').soni, 10)
        self.assertEqual(Mahsulot.objects.get(dokon=self.dokon, barkod='222').soni, 30)


class MahsulotRoyxatSahifalashTest(TestCase):
    """Ro'yxat 50 tadan sahifalanadi; qidiruv va qoldiq filtri serverda ishlaydi."""

    def setUp(self):
        self.egasi = CustomUser.objects.create_user(username='egasi2', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi='Katta do\'kon')
        Mahsulot.objects.bulk_create([
            Mahsulot(dokon=self.dokon, nomi=f'Tovar {i:03d}', narx=1000, soni=100, minimum_son=5)
            for i in range(120)
        ])
        Mahsulot.objects.create(dokon=self.dokon, nomi='Coca-Cola 1.5L', narx=12000, soni=2, minimum_son=5,
                                barkod='4870001112223')
        self.client.force_login(self.egasi)

    def test_bir_sahifada_50_ta(self):
        r = self.client.get(reverse('mahsulot_royxat'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context['mahsulotlar']), 50)
        self.assertEqual(r.context['page_obj'].paginator.count, 121)
        r3 = self.client.get(reverse('mahsulot_royxat'), {'page': 3})
        self.assertEqual(len(r3.context['mahsulotlar']), 21)

    def test_qidiruv_nomi_va_barkod_boyicha(self):
        r = self.client.get(reverse('mahsulot_royxat'), {'q': 'coca'})
        self.assertEqual([m.nomi for m in r.context['mahsulotlar']], ['Coca-Cola 1.5L'])
        r = self.client.get(reverse('mahsulot_royxat'), {'q': '4870001112223'})
        self.assertEqual(r.context['page_obj'].paginator.count, 1)

    def test_kam_qolganlar_filtri(self):
        r = self.client.get(reverse('mahsulot_royxat'), {'holat': 'kam'})
        self.assertEqual([m.nomi for m in r.context['mahsulotlar']], ['Coca-Cola 1.5L'])
        r = self.client.get(reverse('mahsulot_royxat'), {'holat': 'yetarli'})
        self.assertEqual(r.context['page_obj'].paginator.count, 120)

    def test_sahifa_havolasi_qidiruvni_saqlaydi(self):
        r = self.client.get(reverse('mahsulot_royxat'), {'q': 'Tovar', 'holat': 'yetarli'})
        self.assertContains(r, '?page=2&q=Tovar&holat=yetarli')


class KattaInventarizatsiyaTest(TestCase):
    """1600 mahsulotli do'kon: sanoqni saqlash POST maydonlari cheklovidan o'tadi (oldin 400 qaytardi)."""

    def setUp(self):
        self.egasi = CustomUser.objects.create_user(username='inv_egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi='Ulgurji ombor')
        Mahsulot.objects.bulk_create([
            Mahsulot(dokon=self.dokon, nomi=f'Tovar {i:04d}', narx=1000, soni=10) for i in range(1600)])
        self.client.force_login(self.egasi)

    def test_hamma_qator_toldirilgan_saqlanadi(self):
        from .models import Inventarizatsiya
        self.client.post(reverse('inventarizatsiya_boshlash'))
        inv = Inventarizatsiya.objects.get(dokon=self.dokon)
        itemlar = list(inv.itemlar.values_list('id', flat=True))
        self.assertEqual(len(itemlar), 1600)
        data = {'action': 'saqla'}
        for i in itemlar:
            data[f'real_{i}'] = '9'
            data[f'izoh_{i}'] = 'sanaldi'
        r = self.client.post(reverse('inventarizatsiya_saqlash', args=[inv.id]), data)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(inv.itemlar.filter(real_soni=9).count(), 1600)

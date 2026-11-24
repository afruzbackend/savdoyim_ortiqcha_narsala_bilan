"""E-faktura (ESF) tayyorligi: distribyutor rekvizitlari, katalog IKPU, xaridor do'kon STIR'i.

    python manage.py test yetkazib_beruvchi.tests_efaktura
"""
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase

from buyurtma.models import Buyurtma
from mahsulot.models import Mahsulot
from users.models import Bildirishnoma, CustomUser, DistribyutorProfil, DokonEgasiProfil

from . import services as hisob


class EfakturaTayyorlikTest(TestCase):
    def setUp(self):
        cache.clear()
        self.d_user = CustomUser.objects.create_user('dist', password='x', rol='distribyutor', tasdiqlangan=True)
        self.dist = DistribyutorProfil.objects.create(foydalanuvchi=self.d_user, kompaniya_nomi='Ulgurji',
                                                      tasdiqlangan=True)
        self.dokonlar = []
        for i, stir in enumerate(('', '123456789')):
            u = CustomUser.objects.create_user(f'dokon{i}', password='x', rol='dokon_egasi', tasdiqlangan=True)
            d = DokonEgasiProfil.objects.create(foydalanuvchi=u, dokon_nomi=f"Do'kon {i}", soliq_raqami=stir)
            Buyurtma.objects.create(dokon=d, distribyutor=self.dist)      # mijoz do'kon bo'ldi
            self.dokonlar.append(d)
        Mahsulot.objects.create(nomi='Kola', distribyutor=self.dist, narx=Decimal('5000'), soni=10)
        Mahsulot.objects.create(nomi='Suv', distribyutor=self.dist, narx=Decimal('3000'), soni=10,
                                ikpu='02202001001000000')

    def test_tayyorlik_nimasi_yetishmasligini_korsatadi(self):
        e = hisob.efaktura_tayyorligi(self.dist)
        self.assertFalse(e['tayyor'])
        self.assertEqual(dict(e['rekvizit']), {"Yuridik nom (MChJ)": False, "STIR (9 xonali)": False,
                                                "Yuridik manzil": False})
        self.assertEqual((e['katalog_soni'], e['ikpusiz_soni'], [m['nomi'] for m in e['ikpusiz']]), (2, 1, ['Kola']))
        self.assertEqual((e['dokon_soni'], e['stirsiz_soni'], e['stirsiz']), (2, 1, ["Do'kon 0"]))

        DistribyutorProfil.objects.filter(id=self.dist.id).update(mchj_nomi='Ulgurji MChJ', soliq_raqami='987654321',
                                                                   manzil='Toshkent')
        Mahsulot.objects.filter(nomi='Kola').update(ikpu='02202001001000001')
        DokonEgasiProfil.objects.filter(id=self.dokonlar[0].id).update(soliq_raqami='12345678901234')   # YaTT
        self.dist.refresh_from_db()
        self.assertTrue(hisob.efaktura_tayyorligi(self.dist)['tayyor'])

    def test_stir_eslatmasi_faqat_stirsizlarga_kuniga_bir_marta(self):
        self.assertEqual(hisob.stir_eslatmasi(self.dist), 1)
        self.assertEqual(Bildirishnoma.objects.filter(foydalanuvchi=self.dokonlar[0].foydalanuvchi).count(), 1)
        self.assertFalse(Bildirishnoma.objects.filter(foydalanuvchi=self.dokonlar[1].foydalanuvchi).exists())
        with self.assertRaises(hisob.ServiceError):
            hisob.stir_eslatmasi(self.dist)

    def test_sahifada_karta_va_eslatma_tugmasi(self):
        self.client.force_login(self.d_user)
        r = self.client.get('/distribyutor/onlayn/')
        self.assertContains(r, "Elektron hisob-faktura (ESF) tayyorligi")
        self.assertContains(r, 'Kola')
        self.assertContains(r, "Do'konlarga eslatma yuborish")
        r = self.client.post('/distribyutor/onlayn/', {'amal': 'stir_eslat'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Bildirishnoma.objects.filter(foydalanuvchi=self.dokonlar[0].foydalanuvchi).exists())


class DokonStirTest(TestCase):
    def setUp(self):
        self.u = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi', tasdiqlangan=True)
        self.d = DokonEgasiProfil.objects.create(foydalanuvchi=self.u, dokon_nomi='Test')
        self.client.force_login(self.u)

    def _saqla(self, stir):
        return self.client.post('/user/settings/save/', {'action': 'stir', 'stir': stir})

    def test_dokon_stir_kiritadi_va_tekshiriladi(self):
        self.assertContains(self.client.get('/user/settings/'), 'Soliq raqami (STIR)')
        self.assertEqual(self._saqla('12345').status_code, 400)                       # uzunlik xato
        r = self._saqla('123 456 789')                                                # bo'shliq bilan ham
        self.assertEqual(r.status_code, 200, r.content)
        self.d.refresh_from_db()
        self.assertEqual(self.d.soliq_raqami, '123456789')
        boshqa = CustomUser.objects.create_user('boshqa', password='x', rol='distribyutor')
        DistribyutorProfil.objects.create(foydalanuvchi=boshqa, kompaniya_nomi='X', soliq_raqami='111111111')
        self.assertEqual(self._saqla('111111111').status_code, 400)                   # boshqa hisobniki
        self.assertEqual(self._saqla('').status_code, 200)                            # olib tashlash
        self.d.refresh_from_db()
        self.assertEqual(self.d.soliq_raqami, '')

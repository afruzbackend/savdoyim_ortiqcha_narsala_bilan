"""Mijoz buyurtmasining TO'LIQ oqimi: savat -> buyurtma -> qabul -> yig'ish -> tayyor -> olib ketildi.

Har bosqichda mijoz va do'kon sahifalari ochilib ko'riladi (500 bo'lmasin) — kasrli (kg) va dona
mahsulotlar aralash.
"""
import json
from decimal import Decimal

from django.test import TestCase

from kassa.models import SavdoChek
from mahsulot.models import Kategoriya, Mahsulot
from users.models import CustomUser, DokonEgasiProfil, MijozProfil, SotuvchiProfil
from .models import MijozBuyurtma


def _post(client, url, data=None):
    return client.post(url, data=json.dumps(data or {}), content_type='application/json')


class MijozBuyurtmaOqimTest(TestCase):

    def setUp(self):
        self.egasi = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi='Baraka',
                                                     manzil='Chilonzor', latitude=41.28, longitude=69.20)
        self.kassir = CustomUser.objects.create_user('kassir', password='parol12345', rol='sotuvchi',
                                                   tasdiqlangan=True)
        SotuvchiProfil.objects.create(foydalanuvchi=self.kassir, dokon=self.dokon, sorov_holati='tasdiqlangan')
        self.mijoz = CustomUser.objects.create_user('mijoz', password='parol12345', rol='mijoz')
        MijozProfil.objects.create(foydalanuvchi=self.mijoz)
        kat = Kategoriya.objects.filter(nomi='ichimliklar').first()
        self.cola = Mahsulot.objects.create(dokon=self.dokon, nomi='Cola 1.5 L', narx=Decimal('14000'),
                                            soni=Decimal('20'), birlik='dona', kategoriya=kat)
        self.shakar = Mahsulot.objects.create(dokon=self.dokon, nomi='Shakar', narx=Decimal('13500'),
                                              soni=Decimal('10.500'), birlik='kg')

    def _mijoz_sahifalari(self):
        self.client.force_login(self.mijoz)
        for url in ('/user/mijoz/', '/order/savat/', '/order/mening-buyurtmalarim/', '/order/sodiqlik/',
                    f'/product/mahsulot/{self.cola.id}/', f'/product/mahsulot/{self.shakar.id}/',
                    '/order/mening-buyurtmalarim/holat/'):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, f"mijoz {url}")

    def _dokon_sahifalari(self):
        for u in (self.egasi, self.kassir):
            self.client.force_login(u)
            for url in ['/order/dokon-buyurtmalari/'] + [f'/order/dokon-buyurtmalari/?holat={h}'
                                                        for h, _ in MijozBuyurtma.HOLAT]:
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200, f"{u.username} {url}")

    def test_toliq_oqim_dona_va_kg(self):
        self._mijoz_sahifalari()
        self.client.force_login(self.mijoz)
        self.assertEqual(_post(self.client, '/order/savat/qoshish/', {'mahsulot_id': self.cola.id, 'soni': 3}).status_code, 200)
        self.assertEqual(_post(self.client, '/order/savat/qoshish/', {'mahsulot_id': self.shakar.id, 'soni': '1.5'}).status_code, 200)
        self.assertEqual(self.client.get('/order/savat/').status_code, 200)
        r = _post(self.client, '/order/savat/checkout/')
        self.assertEqual(r.status_code, 201, r.content)
        b = MijozBuyurtma.objects.get(mijoz=self.mijoz)
        self.assertEqual(b.item_soni, 4)                     # 3 dona + 1 tarozi qatori
        self.assertIsInstance(b.tayyorlanish_daqiqa, int)
        self.cola.refresh_from_db()
        self.assertEqual(self.cola.soni, Decimal('17'))       # rezerv qilindi

        bosqichlar = ['qabul_qilindi', 'tayyorlanmoqda', 'tayyor', 'olib_ketildi']
        self._mijoz_sahifalari()
        self._dokon_sahifalari()
        for h in bosqichlar:
            self.client.force_login(self.kassir)
            r = _post(self.client, f'/order/mijoz-buyurtma/{b.id}/holat/', {'holat': h})
            self.assertEqual(r.status_code, 200, (h, r.content))
            b.refresh_from_db()
            self.assertEqual(b.holat, h)
            self._mijoz_sahifalari()
            self._dokon_sahifalari()
        # Bosqichlar tarixda, chek yaratildi, ombor qayta kamaymadi
        self.assertEqual(list(b.tarix.values_list('holat', flat=True)), ['yangi'] + bosqichlar)
        self.assertTrue(SavdoChek.objects.filter(dokon=self.dokon).exists())
        self.cola.refresh_from_db()
        self.assertEqual(self.cola.soni, Decimal('17'))

    def test_mijoz_sahifasida_bosqich_xabarlari(self):
        self.client.force_login(self.mijoz)
        _post(self.client, '/order/tez-buyurtma/', {'mahsulot_id': self.cola.id, 'soni': 2})
        b = MijozBuyurtma.objects.get()
        kutilgan = {
            'yangi': "konga yuborildi", 'qabul_qilindi': 'qabul qildi',
            'tayyorlanmoqda': "ilmoqda", 'tayyor': 'olib ketishingiz mumkin',
        }
        for h in ['yangi', 'qabul_qilindi', 'tayyorlanmoqda', 'tayyor']:
            MijozBuyurtma.objects.filter(id=b.id).update(holat=h)
            self.client.force_login(self.mijoz)
            html = self.client.get('/order/mening-buyurtmalarim/').content.decode()
            self.assertIn(kutilgan[h], html, h)

    def test_mijoz_faqat_qabul_qilinmagan_buyurtmani_bekor_qiladi(self):
        self.client.force_login(self.mijoz)
        _post(self.client, '/order/tez-buyurtma/', {'mahsulot_id': self.shakar.id, 'soni': '0.75'})
        b = MijozBuyurtma.objects.get()
        self.shakar.refresh_from_db()
        self.assertEqual(self.shakar.soni, Decimal('9.750'))
        # Do'kon qabul qildi — mijoz endi bekor qila olmaydi
        self.client.force_login(self.egasi)
        _post(self.client, f'/order/mijoz-buyurtma/{b.id}/holat/', {'holat': 'qabul_qilindi'})
        self.client.force_login(self.mijoz)
        self.assertEqual(_post(self.client, f'/order/mijoz-buyurtma/{b.id}/holat/', {'holat': 'bekor'}).status_code, 409)
        # Do'kon bekor qiladi — ombor qaytadi
        self.client.force_login(self.egasi)
        self.assertEqual(_post(self.client, f'/order/mijoz-buyurtma/{b.id}/holat/', {'holat': 'bekor'}).status_code, 200)
        self.shakar.refresh_from_db()
        self.assertEqual(self.shakar.soni, Decimal('10.500'))
        self._mijoz_sahifalari()
        self._dokon_sahifalari()

    def test_mijoz_yangi_buyurtmani_bekor_qiladi(self):
        self.client.force_login(self.mijoz)
        _post(self.client, '/order/tez-buyurtma/', {'mahsulot_id': self.cola.id, 'soni': 1})
        b = MijozBuyurtma.objects.get()
        self.assertEqual(_post(self.client, f'/order/mijoz-buyurtma/{b.id}/holat/', {'holat': 'bekor'}).status_code, 200)
        self.cola.refresh_from_db()
        self.assertEqual(self.cola.soni, Decimal('20'))

    def test_bosqichni_sakrab_bolmaydi_va_mijoz_oldinga_sura_olmaydi(self):
        self.client.force_login(self.mijoz)
        _post(self.client, '/order/tez-buyurtma/', {'mahsulot_id': self.cola.id, 'soni': 1})
        b = MijozBuyurtma.objects.get()
        self.assertEqual(_post(self.client, f'/order/mijoz-buyurtma/{b.id}/holat/', {'holat': 'qabul_qilindi'}).status_code, 403)
        self.client.force_login(self.kassir)
        self.assertEqual(_post(self.client, f'/order/mijoz-buyurtma/{b.id}/holat/', {'holat': 'tayyor'}).status_code, 400)

    def test_qayta_buyurtma(self):
        self.client.force_login(self.mijoz)
        _post(self.client, '/order/tez-buyurtma/', {'mahsulot_id': self.shakar.id, 'soni': '0.5'})
        b = MijozBuyurtma.objects.get()
        r = _post(self.client, f'/order/mijoz-buyurtma/{b.id}/qayta/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.client.get('/order/savat/').status_code, 200)


class YaqinDokonTest(TestCase):
    """GPS yoqilsa — eng yaqin do'kon mahsulotlari birinchi, masofa bilan."""

    def setUp(self):
        def dokon(nom, lat, lng):
            u = CustomUser.objects.create_user(nom, password='parol12345', rol='dokon_egasi')
            return DokonEgasiProfil.objects.create(foydalanuvchi=u, dokon_nomi=nom, latitude=lat, longitude=lng)
        self.uzoq = dokon('Uzoq', 41.40, 69.40)      # ~20 km
        self.yaqin = dokon('Yaqin', 41.301, 69.241)  # ~0.1 km
        for d in (self.uzoq, self.yaqin):
            Mahsulot.objects.create(dokon=d, nomi=f'Non {d.dokon_nomi}', narx=Decimal('3000'), soni=Decimal('5'))
        self.mijoz = CustomUser.objects.create_user('mijoz', password='parol12345', rol='mijoz')
        MijozProfil.objects.create(foydalanuvchi=self.mijoz)

    def _tartib(self, html):
        return html.index('Non Yaqin') < html.index('Non Uzoq')

    def test_gps_bilan_yaqini_birinchi_va_sessiyada_qoladi(self):
        self.client.force_login(self.mijoz)
        html = self.client.get('/user/mijoz/?lat=41.3&lng=69.24').content.decode()
        self.assertTrue(self._tartib(html))
        self.assertIn(' km', html)
        # Kategoriya/qidiruvga o'tganda ham (sessiyadagi joy bo'yicha)
        html = self.client.get('/user/mijoz/?q=Non').content.decode()
        self.assertTrue(self._tartib(html))

    def test_mehmon_ham_gps_bilan_tartiblanadi(self):
        html = self.client.get('/user/mehmon/?lat=41.3&lng=69.24').content.decode()
        self.assertTrue(self._tartib(html))

    def test_notogri_koordinata_hisobga_olinmaydi(self):
        self.client.force_login(self.mijoz)
        self.assertEqual(self.client.get('/user/mijoz/?lat=abc&lng=999').status_code, 200)


class RezervTozalashTest(TestCase):
    """Muddati o'tgan buyurtma rezervi yangi buyurtma kelmasa ham soatlik buyruq bilan bo'shaydi."""

    setUp = MijozBuyurtmaOqimTest.setUp

    def test_rezerv_tozala_buyrugi(self):
        from datetime import timedelta
        from django.core.management import call_command
        from django.utils import timezone
        from io import StringIO
        self.client.force_login(self.mijoz)
        _post(self.client, '/order/savat/qoshish/', {'mahsulot_id': self.cola.id, 'soni': 3})
        self.assertEqual(_post(self.client, '/order/savat/checkout/').status_code, 201)
        self.cola.refresh_from_db()
        self.assertEqual(self.cola.soni, Decimal('17'))
        MijozBuyurtma.objects.update(yaratilgan=timezone.now() - timedelta(hours=13))
        out = StringIO()
        call_command('rezerv_tozala', stdout=out)
        self.assertIn('1 ta', out.getvalue())
        self.cola.refresh_from_db()
        self.assertEqual(self.cola.soni, Decimal('20'))
        self.assertEqual(MijozBuyurtma.objects.get().holat, 'bekor')

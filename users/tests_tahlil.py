"""2026-11-23 tahlilidagi tuzatishlar uchun regressiya testlari.

  • kassada noma'lum barkodni tezkor qo'shish (500 edi, soxta 100 dona qoldiq, narx tekshiruvi yo'q edi);
  • parolni o'zgartirgan foydalanuvchi o'z qurilmasida tizimda qoladi;
  • promokod: urinishlar cheklovi, bitta xabar, bitta do'konga bitta kod, kassir faollashtira olmaydi;
  • haydovchi to'lovi: xato bergan urinish qayta yuborilganda yo'qolmaydi;
  • yangi qo'shilgan tovar "o'lik zaxira" hisoblanmaydi;
  • ikki tomonning umumiy to'lov yozuvi do'kon o'chirilganda jim yo'qolmaydi.
"""
import json
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db.models import ProtectedError
from django.test import Client, TestCase
from django.utils import timezone

from mahsulot.models import Mahsulot
from obuna.models import Obuna, Promokod
from users.models import CustomUser, DistribyutorProfil, DokonEgasiProfil, SotuvchiProfil

TEZKOR = '/checkout/kassa/tezkor-mahsulot/'


def _json(client, url, data, **kw):
    return client.post(url, data=json.dumps(data), content_type='application/json', **kw)


class _Dokon(TestCase):
    def setUp(self):
        cache.clear()
        self.egasi = CustomUser.objects.create_user('t.egasi', password='Parol#2026x', rol='dokon_egasi',
                                                    tasdiqlangan=True)
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi='Tahlil')
        self.kassir = CustomUser.objects.create_user('t.kassir', password='Parol#2026x', rol='sotuvchi',
                                                     tasdiqlangan=True)
        SotuvchiProfil.objects.create(foydalanuvchi=self.kassir, dokon=self.dokon, sorov_holati='tasdiqlangan')


class TezkorMahsulotTest(_Dokon):
    def test_yangi_tovar_qoshiladi_va_savatga_tushadi(self):
        self.client.force_login(self.kassir)
        r = _json(self.client, TEZKOR, {'barkod': '4780123456789', 'narx': '12000', 'tan_narx': '9000'})
        self.assertEqual(r.status_code, 200, r.content)
        m = Mahsulot.objects.get(dokon=self.dokon, barkod='4780123456789')
        self.assertEqual((m.narx, m.sotib_olish_narxi, m.soni), (Decimal('12000'), Decimal('9000'), Decimal('1')))
        d = r.json()
        self.assertEqual([i['id'] for i in d['cart']['items']], [m.id])

    def test_kassir_aytgan_qoldiq(self):
        self.client.force_login(self.egasi)
        r = _json(self.client, TEZKOR, {'barkod': '4780123456780', 'narx': '5000', 'soni': '24'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Mahsulot.objects.get(barkod='4780123456780').soni, Decimal('24'))

    def test_notogri_qiymatlar_rad_etiladi_va_hech_narsa_yozilmaydi(self):
        self.client.force_login(self.egasi)
        for body in ({'barkod': '', 'narx': '1'}, {'barkod': '12', 'narx': '1'},
                     {'barkod': '4780000000001', 'narx': 'Infinity'}, {'barkod': '4780000000001', 'narx': '1e15'},
                     {'barkod': '4780000000001', 'narx': '-5'}, {'barkod': '4780000000001', 'narx': '0'},
                     {'barkod': '4780000000001', 'narx': '5000', 'tan_narx': '-9000'},
                     {'barkod': ['x'], 'narx': '5000'}):
            r = _json(self.client, TEZKOR, body)
            self.assertEqual(r.status_code, 400, (body, r.content))
        self.assertFalse(Mahsulot.objects.filter(dokon=self.dokon).exists())

    def test_mavjud_tovar_narxi_ozgarmaydi(self):
        m = Mahsulot.objects.create(dokon=self.dokon, nomi='Cola', barkod='5449000000439',
                                    narx=Decimal('14000'), soni=Decimal('10'))
        self.client.force_login(self.kassir)
        r = _json(self.client, TEZKOR, {'barkod': '5449000000439', 'narx': '1'})
        self.assertEqual(r.status_code, 200, r.content)
        m.refresh_from_db()
        self.assertEqual(m.narx, Decimal('14000'))

    def test_tarif_chegarasi(self):
        from obuna.models import Tarif
        Tarif.objects.filter(kod='start').update(max_mahsulot=1)
        Obuna.objects.update_or_create(dokon=self.dokon, defaults={
            'tarif': Tarif.objects.get(kod='start'), 'tugash': timezone.now() + timedelta(days=5)})
        Mahsulot.objects.create(dokon=self.dokon, nomi='Bor', narx=1, soni=1)
        self.client.force_login(self.egasi)
        r = _json(self.client, TEZKOR, {'barkod': '4780123450000', 'narx': '1000'})
        self.assertEqual(r.status_code, 403, r.content)


class ParolOzgartirishTest(TestCase):
    def test_ozi_tizimda_qoladi_boshqa_qurilma_chiqadi(self):
        u = CustomUser.objects.create_user('t.parol', password='Eski-parol-2026', rol='mijoz')
        from users.models import MijozProfil
        MijozProfil.objects.create(foydalanuvchi=u)
        a, b = Client(), Client()
        a.force_login(u)
        b.force_login(u)
        r = a.post('/user/settings/save/', {'action': 'password', 'eski': 'Eski-parol-2026',
                                            'yangi': 'Yangi-parol-2026', 'yangi2': 'Yangi-parol-2026'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['ok'], r.content)
        self.assertEqual(a.get('/user/profil/').status_code, 200)      # o'zi qoladi
        self.assertEqual(b.get('/user/profil/').status_code, 302)      # boshqa qurilma chiqadi


class PromokodTest(_Dokon):
    URL = '/obuna/promokod/'

    def setUp(self):
        super().setUp()
        self.kod = Promokod.objects.create(kod='SV-HAQIQIY001', oylar=1)
        Promokod.objects.create(kod='SV-HAQIQIY002', oylar=3)
        Promokod.objects.create(kod='SV-ISHLATILGAN', oylar=1, ishlatildi=True)

    def _kirit(self, kod, client=None, **kw):
        return _json(client or self.client, self.URL, {'kod': kod}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', **kw)

    def test_faollashadi_va_bitta_dokonga_bitta(self):
        self.client.force_login(self.egasi)
        r = self._kirit('sv-haqiqiy001')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(Obuna.objects.get(dokon=self.dokon).tugash > timezone.now() + timedelta(days=25))
        r = self._kirit('SV-HAQIQIY002')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Promokod.objects.get(kod='SV-HAQIQIY002').ishlatildi)

    def test_bir_xil_xabar(self):
        self.client.force_login(self.egasi)
        yoq = self._kirit('SV-YOQKOD00000').json()['xato']
        ishlatilgan = self._kirit('SV-ISHLATILGAN').json()['xato']
        self.assertEqual(yoq, ishlatilgan)

    def test_tanlab_topish_bloklanadi(self):
        self.client.force_login(self.egasi)
        for i in range(5):
            self.assertEqual(self._kirit(f'SV-XATO{i:06d}').status_code, 400)
        r = self._kirit('SV-HAQIQIY001')                    # to'g'ri kod ham — blok vaqtida rad
        self.assertEqual(r.status_code, 429, r.content)
        self.assertFalse(Promokod.objects.get(kod='SV-HAQIQIY001').ishlatildi)

    def test_notogri_tur_500_bermaydi(self):
        self.client.force_login(self.egasi)
        for kod in (123, ['a'], {'a': 1}, None, True):
            self.assertIn(self._kirit(kod).status_code, (400, 429))

    def test_kassir_api_orqali_faollashtira_olmaydi(self):
        from rest_framework.test import APIClient
        c = APIClient()
        c.force_authenticate(self.kassir)
        r = c.post('/api/obuna/promokod/', {'kod': 'SV-HAQIQIY001'}, format='json')
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Promokod.objects.get(kod='SV-HAQIQIY001').ishlatildi)

    def test_buyruq_kod_yaratadi(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command('promokod_yarat', soni=3, oylar=3, stdout=out)
        kodlar = [q for q in out.getvalue().split() if q.startswith('SV-')]
        self.assertEqual(len(kodlar), 3)
        self.assertEqual(Promokod.objects.filter(kod__in=kodlar, oylar=3).count(), 3)


class OlikZaxiraTest(_Dokon):
    def test_yangi_tovar_olik_emas(self):
        from kassa.hisobot_service import olik_tovarlar
        yangi = Mahsulot.objects.create(dokon=self.dokon, nomi='Yangi', narx=1, soni=5)
        eski = Mahsulot.objects.create(dokon=self.dokon, nomi='Eski', narx=1, soni=5)
        Mahsulot.objects.filter(id=eski.id).update(yaratilgan=timezone.now() - timedelta(days=40))
        ids = {x['id'] for x in olik_tovarlar(self.dokon)}
        self.assertIn(eski.id, ids)
        self.assertNotIn(yangi.id, ids)


class UmumiyTolovHimoyaTest(_Dokon):
    def test_tolovli_dokon_jim_ochmaydi(self):
        from yetkazib_beruvchi.models import DistribyutorTolov
        du = CustomUser.objects.create_user('t.dist', password='x', rol='distribyutor', tasdiqlangan=True)
        dist = DistribyutorProfil.objects.create(foydalanuvchi=du, kompaniya_nomi='D')
        DistribyutorTolov.objects.create(distribyutor=dist, dokon=self.dokon, summa=Decimal('1000'))
        with self.assertRaises(ProtectedError):
            self.dokon.delete()
        self.assertEqual(DistribyutorTolov.objects.count(), 1)

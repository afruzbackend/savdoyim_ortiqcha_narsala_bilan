# -*- coding: utf-8 -*-
"""GPS: haydovchi yukni faqat GPS bilan oladi/yetkazadi; jonli kuzatuvni kim ko'ra oladi."""
import json
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from mahsulot.models import Mahsulot
from taminot.models import Kirim, KirimQator
from users.models import (CustomUser, DistribyutorProfil, DokonEgasiProfil, YetkazibBeruvchiProfil,
                          ZavodProfil)
from .models import HaydovchiJoylashuv, Jonatma, JonatmaMahsulot, YetkazuvchiSorov

GPS = {'lat': 41.3111, 'lng': 69.2797, 'aniqlik': 12, 'tezlik': 8.5}


def _post(client, url, data):
    return client.post(url, data=json.dumps(data), content_type='application/json')


class GpsKuzatuvTest(TestCase):

    def setUp(self):
        def u(nom, rol):
            return CustomUser.objects.create_user(nom, password='parol12345', rol=rol)
        self.d_user = u('dist', 'distribyutor')
        self.dist = DistribyutorProfil.objects.create(foydalanuvchi=self.d_user, kompaniya_nomi='Ulgurji')
        self.h_user = u('haydovchi', 'yetkazib_beruvchi')
        self.h = YetkazibBeruvchiProfil.objects.create(foydalanuvchi=self.h_user, distribyutor=self.dist,
                                                       mashina_raqami='01 A 777 AA')
        YetkazuvchiSorov.objects.create(yetkazuvchi=self.h, distribyutor=self.dist, holat='qabul_qilindi')
        self.e_user = u('egasi', 'dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.e_user, dokon_nomi='Baraka',
                                                     latitude=41.30, longitude=69.25)
        self.begona = u('begona', 'dokon_egasi')
        DokonEgasiProfil.objects.create(foydalanuvchi=self.begona, dokon_nomi='Begona')
        self.z_user = u('zavod', 'zavod')
        self.zavod = ZavodProfil.objects.create(foydalanuvchi=self.z_user, kompaniya_nomi='Suv zavodi')
        self.z2_user = u('zavod2', 'zavod')
        ZavodProfil.objects.create(foydalanuvchi=self.z2_user, kompaniya_nomi='Boshqa zavod')
        self.mijoz = u('mijoz', 'mijoz')

        self.tovar = Mahsulot.objects.create(nomi='Suv 1.5L', narx=Decimal('5000'), soni=Decimal('100'),
                                             distribyutor=self.dist)
        kirim = Kirim.objects.create(distribyutor=self.dist, zavod=self.zavod)
        KirimQator.objects.create(kirim=kirim, mahsulot=self.tovar, mahsulot_nomi='Suv 1.5L', soni=Decimal('100'))

        self.j = Jonatma.objects.create(distribyutor=self.dist, yetkazuvchi=self.h, manzil_dokon=self.dokon)
        JonatmaMahsulot.objects.create(jonatma=self.j, mahsulot=self.tovar, mahsulot_nomi='Suv 1.5L',
                                       soni=Decimal('10'), narx=Decimal('5000'))

    def _haydovchi(self):
        self.client.force_login(self.h_user)

    # ── GPS majburiy ──
    def test_gpssiz_yuk_olinmaydi(self):
        self._haydovchi()
        r = _post(self.client, f'/delivery_person/qabul/{self.j.id}/', {})
        self.assertEqual(r.status_code, 400)
        self.assertTrue(r.json()['gps_kerak'])
        self.j.refresh_from_db()
        self.assertEqual(self.j.holat, 'qabul_kutilmoqda')

    def test_gps_bilan_olinadi_va_nuqta_yoziladi(self):
        self._haydovchi()
        r = _post(self.client, f'/delivery_person/qabul/{self.j.id}/', {'gps': GPS})
        self.assertEqual(r.status_code, 200)
        self.j.refresh_from_db()
        self.assertEqual(self.j.holat, 'qabul_qilindi')
        self.assertIsNotNone(self.j.olingan_vaqt)
        self.assertEqual(HaydovchiJoylashuv.objects.filter(yetkazuvchi=self.h).count(), 1)

    def test_yolda_va_yetkazildi_gpssiz_bolmaydi(self):
        self._haydovchi()
        _post(self.client, f'/delivery_person/qabul/{self.j.id}/', {'gps': GPS})
        r = _post(self.client, f'/delivery_person/holat/{self.j.id}/', {'holat': 'yolda'})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(_post(self.client, f'/delivery_person/holat/{self.j.id}/',
                               {'holat': 'yolda', 'gps': GPS}).status_code, 200)
        self.assertEqual(_post(self.client, f'/delivery_person/holat/{self.j.id}/',
                               {'holat': 'yetkazildi'}).status_code, 400)
        self.assertEqual(_post(self.client, f'/delivery_person/holat/{self.j.id}/',
                               {'holat': 'yetkazildi', 'gps': GPS}).status_code, 200)
        self.j.refresh_from_db()
        self.assertIsNotNone(self.j.yetkazilgan_vaqt)

    def test_barkod_bilan_qabul_ham_gps_talab_qiladi(self):
        self.j.yetkazuvchi = None
        self.j.save()
        self._haydovchi()
        self.assertEqual(_post(self.client, '/delivery_person/barkod-qabul/', {'barkod': self.j.barkod}).status_code, 400)
        self.assertEqual(_post(self.client, '/delivery_person/barkod-qabul/',
                               {'barkod': self.j.barkod, 'gps': GPS}).status_code, 200)

    def test_notogri_yoki_xira_gps_rad_etiladi(self):
        self._haydovchi()
        for yomon in ({'lat': 'abc', 'lng': 1}, {'lat': 95, 'lng': 10}, {'lat': 0, 'lng': 0},
                      {'lat': 41.3, 'lng': 69.2, 'aniqlik': 50000}):
            r = _post(self.client, f'/delivery_person/qabul/{self.j.id}/', {'gps': yomon})
            self.assertEqual(r.status_code, 400, yomon)

    # ── Jonli joylashuv ──
    def test_joylashuv_faqat_faol_yuk_bolsa_va_tez_tez_emas(self):
        self._haydovchi()
        r = _post(self.client, '/delivery_person/joylashuv/', GPS)
        self.assertEqual(r.json()['faol'], 0)
        self.assertEqual(HaydovchiJoylashuv.objects.count(), 0)          # yuk yo'q — yozilmaydi
        _post(self.client, f'/delivery_person/qabul/{self.j.id}/', {'gps': GPS})
        _post(self.client, '/delivery_person/joylashuv/', GPS)            # 4 soniyadan tez — tashlanadi
        self.assertEqual(HaydovchiJoylashuv.objects.count(), 1)
        HaydovchiJoylashuv.objects.update(vaqt=timezone.now() - timedelta(seconds=30))
        _post(self.client, '/delivery_person/joylashuv/', dict(GPS, lat=41.32))
        self.assertEqual(HaydovchiJoylashuv.objects.count(), 2)

    def test_joylashuvni_faqat_haydovchi_yuboradi(self):
        self.client.force_login(self.d_user)
        self.assertEqual(_post(self.client, '/delivery_person/joylashuv/', GPS).status_code, 403)

    # ── Kim ko'radi ──
    def _kuzatuv_idlar(self, user):
        self.client.force_login(user)
        return [j['id'] for j in self.client.get('/delivery_person/kuzatuv/json/').json()['jonatmalar']]

    def test_kuzatuvni_kim_koradi(self):
        self._haydovchi()
        _post(self.client, f'/delivery_person/qabul/{self.j.id}/', {'gps': GPS})
        self.assertEqual(self._kuzatuv_idlar(self.d_user), [self.j.id])     # distribyutor
        self.assertEqual(self._kuzatuv_idlar(self.e_user), [self.j.id])     # manzil do'koni
        self.assertEqual(self._kuzatuv_idlar(self.z_user), [self.j.id])     # tovar zavodi
        self.assertEqual(self._kuzatuv_idlar(self.h_user), [self.j.id])     # haydovchi
        self.assertEqual(self._kuzatuv_idlar(self.begona), [])
        self.assertEqual(self._kuzatuv_idlar(self.z2_user), [])
        self.assertEqual(self._kuzatuv_idlar(self.mijoz), [])

    def test_kuzatuv_malumoti_joylashuv_va_manzil(self):
        self._haydovchi()
        _post(self.client, f'/delivery_person/qabul/{self.j.id}/', {'gps': GPS})
        self.client.force_login(self.e_user)
        j = self.client.get('/delivery_person/kuzatuv/json/').json()['jonatmalar'][0]
        self.assertAlmostEqual(j['oxirgi']['lat'], GPS['lat'])
        self.assertEqual(j['oxirgi']['tezlik_kmh'], round(8.5 * 3.6))
        self.assertEqual(j['manzil']['nomi'], 'Baraka')
        self.assertFalse(j['signal_yoq'])
        HaydovchiJoylashuv.objects.update(vaqt=timezone.now() - timedelta(minutes=5))
        j = self.client.get('/delivery_person/kuzatuv/json/').json()['jonatmalar'][0]
        self.assertTrue(j['signal_yoq'])
        self.assertEqual(self.client.get('/delivery_person/kuzatuv/').status_code, 200)


class GpsIshonchTest(GpsKuzatuvTest):
    """Soxta joylashuv belgilari (imkonsiz sakrash/tezlik) va "Yetkazildi" geofence."""

    def _yolga(self):
        self._haydovchi()
        _post(self.client, f'/delivery_person/qabul/{self.j.id}/', {'gps': GPS})
        _post(self.client, f'/delivery_person/holat/{self.j.id}/', {'holat': 'yolda', 'gps': GPS})

    def test_imkonsiz_sakrash_shubhali_va_xaritaga_chiqmaydi(self):
        from . import kuzatuv
        self._yolga()
        Jonatma.objects.filter(id=self.j.id).update(olingan_vaqt=timezone.now() - timedelta(hours=1))
        self.j.refresh_from_db()
        # 10 soniyadan keyin 40 km narida — ~14 000 km/soat
        HaydovchiJoylashuv.objects.filter(yetkazuvchi=self.h).update(vaqt=timezone.now() - timedelta(seconds=10))
        n = kuzatuv.joylashuv_yoz(self.h, 41.67, 69.28, 10, 9)
        self.assertIn('sakrash', n.shubhali)
        # telefon aytgan tezlik real emas
        HaydovchiJoylashuv.objects.filter(id=n.id).update(vaqt=timezone.now() - timedelta(seconds=10))
        n2 = kuzatuv.joylashuv_yoz(self.h, 41.3112, 69.2798, 10, 120)    # 120 m/s = 432 km/soat
        self.assertIn('tezligi', n2.shubhali)
        # oddiy harakat — shubhasiz
        HaydovchiJoylashuv.objects.update(vaqt=timezone.now() - timedelta(seconds=30))
        n3 = kuzatuv.joylashuv_yoz(self.h, 41.3130, 69.2800, 10, 9)
        self.assertEqual(n3.shubhali, '')
        d = kuzatuv.kuzatuv_malumot(self.j)
        self.assertEqual(d['shubhali'], 2)
        self.assertNotIn([41.67, 69.28], d['yol'])          # soxta nuqta yo'lga qo'shilmaydi

    def test_manzildan_uzoqda_yetkazildi_ogohlantiradi(self):
        self._yolga()                                       # GPS ~3 km uzoqda (do'kon 41.30, 69.25)
        r = _post(self.client, f'/delivery_person/holat/{self.j.id}/', {'holat': 'yetkazildi', 'gps': GPS})
        self.assertEqual(r.status_code, 200)               # bloklanmaydi
        self.assertIn('uzoqdasiz', r.json()['ogohlantirish'])
        self.j.refresh_from_db()
        self.assertGreater(self.j.yetkazish_masofa, 2000)
        self.assertTrue(self.d_user.bildirishnomalar.filter(matn__contains='uzoqda').exists())

    def test_manzil_yonida_yetkazildi_ogohlantirmaydi(self):
        self._yolga()
        r = _post(self.client, f'/delivery_person/holat/{self.j.id}/',
                  {'holat': 'yetkazildi', 'gps': dict(GPS, lat=41.3005, lng=69.2501)})
        self.assertNotIn('ogohlantirish', r.json())
        self.j.refresh_from_db()
        self.assertLess(self.j.yetkazish_masofa, 300)


class GpsNavbatTest(GpsKuzatuvTest):
    """Internet uzilganda telefonda to'plangan nuqtalar asl vaqti bilan yoziladi."""

    def test_oflayn_navbat(self):
        self._haydovchi()
        _post(self.client, f'/delivery_person/qabul/{self.j.id}/', {'gps': GPS})
        Jonatma.objects.filter(id=self.j.id).update(olingan_vaqt=timezone.now() - timedelta(hours=2))
        hozir = timezone.now()
        nuqtalar = [dict(GPS, lat=41.3111 + i * 0.001, vaqt=(hozir - timedelta(minutes=30 - i)).isoformat()) for i in range(3)]
        nuqtalar.append(dict(GPS, vaqt=(hozir - timedelta(days=2)).isoformat()))       # juda eski — tashlanadi
        nuqtalar.append(dict(GPS, lat=999, vaqt=hozir.isoformat()))                     # yaroqsiz — tashlanadi
        r = _post(self.client, '/delivery_person/joylashuv/navbat/', {'nuqtalar': nuqtalar})
        self.assertEqual(r.json()['yozildi'], 3)
        vaqtlar = list(HaydovchiJoylashuv.objects.filter(yetkazuvchi=self.h).order_by('vaqt').values_list('vaqt', flat=True))
        self.assertLess(vaqtlar[0], hozir - timedelta(minutes=29))                      # asl vaqti saqlandi
        self.assertFalse(HaydovchiJoylashuv.objects.exclude(shubhali='').exists())

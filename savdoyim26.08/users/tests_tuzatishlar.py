"""Audit tuzatishlari uchun regressiya testlari.

Qamrov:
  • zavod/distribyutor o'zini o'zi tasdiqlay olmaydi (admin tasdig'i kerak) + middleware;
  • sessiya bekor qilish `sessiya_nonce` orqali (butun sessiya jadvalini skanlamaydi);
  • buyurtma qatorlari/miqdori serverda cheklanadi;
  • `dokonlar_api` faqat tizimga kirgan foydalanuvchiga ochiq;
  • zaxira dumpi shifrlanadi.
"""
import json
import os
import tempfile
from unittest.mock import patch

from django.test import Client, TestCase, override_settings

from users.models import CustomUser, DistribyutorProfil, DokonEgasiProfil, MijozProfil, ZavodProfil


ROYXAT = dict(password='Bozor-2026-xyz', rozilik='on')


class RoyxatTasdiqTest(TestCase):
    def _zavod(self, **kw):
        data = dict(ROYXAT, rol='zavod', ism='Zavodchi', username='zavod.test',
                    telefon='+998901112244', kompaniya_nomi='Test Zavod')
        data.update(kw)
        return self.client.post('/user/register/', data)

    def _dist(self, **kw):
        data = dict(ROYXAT, rol='distribyutor', ism='Distrb', username='dist.test',
                    telefon='+998901112245', kompaniya_nomi='Dist MChJ')
        data.update(kw)
        return self.client.post('/user/register/', data)

    def test_zavod_ozi_tasdiqlanmaydi(self):
        r = self._zavod()
        self.assertEqual(r.status_code, 302, r.content[:300])
        u = CustomUser.objects.get(username='zavod.test')
        self.assertFalse(u.tasdiqlangan)
        self.assertFalse(u.zavod_profil.tasdiqlangan)

    def test_distribyutor_ozi_tasdiqlanmaydi(self):
        r = self._dist()
        self.assertEqual(r.status_code, 302, r.content[:300])
        u = CustomUser.objects.get(username='dist.test')
        self.assertFalse(u.tasdiqlangan)
        self.assertFalse(u.distribyutor_profil.tasdiqlangan)

    @override_settings(TASDIQ_TALAB_QILINSIN=True)
    def test_tasdiqlanmagan_hisob_kutish_sahifasida(self):
        self._zavod()
        r = self.client.get('/zavod/')
        self.assertEqual(r.status_code, 403)
        self.assertIn('kutilmoqda', r.content.decode().lower())

    @override_settings(TASDIQ_TALAB_QILINSIN=True)
    def test_tasdiqlanmagan_api_403(self):
        self._dist()
        r = self.client.get('/zavod/', HTTP_ACCEPT='application/json')
        self.assertEqual(r.status_code, 403)
        self.assertTrue(r.json().get('tasdiq_kutilmoqda'))

    @override_settings(TASDIQ_TALAB_QILINSIN=True)
    def test_tasdiqlangan_hisob_ochiladi(self):
        self._zavod()
        u = CustomUser.objects.get(username='zavod.test')
        CustomUser.objects.filter(pk=u.pk).update(tasdiqlangan=True)
        ZavodProfil.objects.filter(foydalanuvchi=u).update(tasdiqlangan=True)
        r = self.client.get('/zavod/')
        self.assertNotEqual(r.status_code, 403, r.content[:300])

    @override_settings(TASDIQ_TALAB_QILINSIN=True)
    def test_faqat_profil_tasdiqlansa_ham_ochiladi(self):
        """Admin ba'zan faqat profilni tasdiqlaydi — bu ham yetarli bo'lishi kerak."""
        self._zavod()
        u = CustomUser.objects.get(username='zavod.test')
        ZavodProfil.objects.filter(foydalanuvchi=u).update(tasdiqlangan=True)
        r = self.client.get('/zavod/')
        self.assertNotEqual(r.status_code, 403, r.content[:300])


class SessiyaBekorTest(TestCase):
    def test_boshqa_qurilma_sessiyasi_bekor_boladi(self):
        from users.services import foydalanuvchi_kirishlarini_bekor_qil
        u = CustomUser.objects.create_user('sess.egasi', password='Parol-12345', rol='mijoz')
        MijozProfil.objects.create(foydalanuvchi=u)

        a, b = Client(), Client()
        self.assertTrue(a.login(username='sess.egasi', password='Parol-12345'))
        self.assertTrue(b.login(username='sess.egasi', password='Parol-12345'))

        foydalanuvchi_kirishlarini_bekor_qil(u, joriy_sessiya=a.session.session_key)

        self.assertEqual(a.get('/user/profil/').status_code, 200)      # joriy sessiya saqlanadi
        self.assertEqual(b.get('/user/profil/').status_code, 302)      # ikkinchi qurilma chiqariladi


class BuyurtmaCheklovTest(TestCase):
    def setUp(self):
        self.egasi = CustomUser.objects.create_user('buyurtma.egasi', password='x',
                                                    rol='dokon_egasi', tasdiqlangan=True)
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi="Do'kon")
        du = CustomUser.objects.create_user('buyurtma.dist', password='x', rol='distribyutor',
                                            tasdiqlangan=True)
        self.dist = DistribyutorProfil.objects.create(foydalanuvchi=du, kompaniya_nomi='Dist',
                                                      tasdiqlangan=True)
        self.client.force_login(self.egasi)

    def _post(self, mahsulotlar):
        return self.client.post('/order/buyurtma/yuborish/',
                                data=json.dumps({'distribyutor_id': self.dist.id,
                                                 'mahsulotlar': mahsulotlar}),
                                content_type='application/json')

    def test_20_dan_ortiq_qator_rad_etiladi(self):
        qatorlar = [{'nomi': f'Tovar {i}', 'soni': 1} for i in range(21)]
        r = self._post(qatorlar)
        self.assertEqual(r.status_code, 400)

    def test_bitta_mahsulot_miqdori_jamlanadi(self):
        r = self._post([{'nomi': 'Bir xil', 'soni': 30}, {'nomi': 'bir xil', 'soni': 30}])
        self.assertEqual(r.status_code, 400)

    def test_normal_buyurtma_otadi(self):
        r = self._post([{'nomi': 'Tovar', 'soni': 2}])
        self.assertEqual(r.status_code, 200, r.content[:300])


class DokonlarApiTest(TestCase):
    def test_login_talab_qilinadi(self):
        r = self.client.get('/dokon/api/dokonlar/')
        self.assertEqual(r.status_code, 302)
        self.assertIn('/user/login/', r['Location'])

    def test_faqat_kerakli_maydonlar_va_yumaloqlangan_koordinata(self):
        from datetime import timedelta

        from django.utils import timezone

        from obuna.models import Obuna

        u = CustomUser.objects.create_user('xarita.egasi', password='x', rol='dokon_egasi',
                                           tasdiqlangan=True)
        d = DokonEgasiProfil.objects.create(foydalanuvchi=u, dokon_nomi="Ko'rinadigan do'kon",
                                            manzil='Toshkent', latitude=41.311081, longitude=69.240562)
        # Profil yaratilganda signal obunani avtomatik ochadi — muddatini uzaytiramiz.
        ob = Obuna.objects.get(dokon=d)
        ob.tugash = timezone.now() + timedelta(days=5)
        ob.boshlandi = timezone.now()
        ob.save(update_fields=['tugash', 'boshlandi'])
        self.client.force_login(u)
        r = self.client.get('/dokon/api/dokonlar/')
        self.assertEqual(r.status_code, 200)
        dokonlar = r.json()['dokonlar']
        self.assertEqual(len(dokonlar), 1)
        self.assertEqual(set(dokonlar[0]), {'id', 'dokon_nomi', 'manzil', 'latitude', 'longitude'})
        self.assertEqual(dokonlar[0]['latitude'], 41.3111)
        self.assertEqual(dokonlar[0]['longitude'], 69.2406)


class ZaxiraShifrTest(TestCase):
    def test_dump_shifrlanadi_va_ochiladi(self):
        from cryptography.fernet import Fernet
        from users.management.commands.backup_db import _shifrla

        kalit = Fernet.generate_key().decode()
        with patch.dict(os.environ, {'ZAXIRA_KALITI': kalit}):
            with tempfile.TemporaryDirectory() as papka:
                fayl = os.path.join(papka, 'sinov.sql')
                with open(fayl, 'wb') as f:
                    f.write(b"CREATE TABLE sinov (id int);")
                shifrlangan = _shifrla(__import__('pathlib').Path(fayl))
                self.assertTrue(shifrlangan.name.endswith('.sql.enc'))
                self.assertFalse(os.path.exists(fayl))                 # ochiq nusxa qolmadi
                with open(shifrlangan, 'rb') as f:
                    tarkib = Fernet(kalit.encode()).decrypt(f.read())
                self.assertEqual(tarkib, b"CREATE TABLE sinov (id int);")

# -*- coding: utf-8 -*-
"""Xavfsizlik tuzatishlari uchun regressiya testlari (audit 2026-10-16).

    python manage.py test users.tests_xavfsizlik
"""
from decimal import Decimal

from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from kassa.hisobot_service import dokon_aniqla
from kassa.models import SavdoChek, SavdoChekMahsulot, Qaytarish
from kassa.savdo_service import qaytarish_yarat, SavdoXato
from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil, SotuvchiProfil, TelegramLink
from users.services import foydalanuvchi_dokoni

KUCHLI_PAROL = 'Savdo#Kuchli2026'


class Asos(TestCase):
    def setUp(self):
        cache.clear()
        self.egasi = CustomUser.objects.create_user(
            username='egasi', password=KUCHLI_PAROL, rol='dokon_egasi',
            email='egasi@example.com', tasdiqlangan=True)
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi='Test')

    def _sotuvchi(self, holat):
        u = CustomUser.objects.create_user(
            username=f'sot_{holat}', password=KUCHLI_PAROL, rol='sotuvchi',
            tasdiqlangan=(holat == 'tasdiqlangan'))
        SotuvchiProfil.objects.create(foydalanuvchi=u, dokon=self.dokon, sorov_holati=holat)
        return u


class DokonKirishTest(Asos):
    """C1/C2: faqat tasdiqlangan sotuvchi do'kon ma'lumotini ko'radi."""

    def test_tasdiqlanmagan_sotuvchi_dokon_olmaydi(self):
        for holat in ('kutilmoqda', 'rad_etilgan'):
            u = self._sotuvchi(holat)
            self.assertIsNone(foydalanuvchi_dokoni(u))
            self.assertIsNone(dokon_aniqla(u))   # Telegram bot ham shu orqali

    def test_tasdiqlangan_sotuvchi_dokon_oladi(self):
        u = self._sotuvchi('tasdiqlangan')
        self.assertEqual(foydalanuvchi_dokoni(u), self.dokon)

    def test_rad_etilganda_sessiya_va_telegram_bekor(self):
        u = self._sotuvchi('tasdiqlangan')
        TelegramLink.objects.create(foydalanuvchi=u, chat_id=12345)
        c = self.client_class()
        c.force_login(u)
        self.assertEqual(c.get(reverse('qarz_royxat')).status_code, 200)

        self.client.force_login(self.egasi)
        sp = SotuvchiProfil.objects.get(foydalanuvchi=u)
        self.client.post(reverse('sotuvchi_ruxsat'), {'sotuvchi_id': sp.id, 'harakat': 'rad'})

        self.assertFalse(TelegramLink.objects.filter(foydalanuvchi=u).exists())
        r = c.get(reverse('qarz_royxat'))
        self.assertNotEqual(r.status_code, 200)   # sessiya o'chirilgan -> login'ga

    def test_kassir_hisobot_va_ai_ololmaydi(self):
        u = self._sotuvchi('tasdiqlangan')
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse('hisobot')).status_code, 302)
        r = self.client.post(reverse('ai_tahlil'))
        self.assertEqual(r.status_code, 403)


@override_settings(DEBUG=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class ParolTiklashTest(Asos):
    """C3/M6: kod ekranda chiqmaydi, urinishlar cheklangan, email oshkor bo'lmaydi."""

    def _kod_yubor(self, email='egasi@example.com'):
        return self.client.post(reverse('forgot_password'), {'action': 'send_code', 'email': email})

    def test_kod_ekranda_korsatilmaydi(self):
        r = self._kod_yubor()
        self.assertEqual(len(mail.outbox), 1)
        kod = [t for t in mail.outbox[0].body.split() if t.isdigit() and len(t) == 6][0]
        self.assertNotIn(kod, r.content.decode())

    def test_notogri_email_oshkor_qilinmaydi(self):
        r1 = self._kod_yubor('yoq@example.com').content.decode()
        self.assertNotIn('topilmadi', r1)
        self.assertEqual(len(mail.outbox), 0)

    def test_5_xatodan_keyin_kod_bekor(self):
        self._kod_yubor()
        kod = [t for t in mail.outbox[0].body.split() if t.isdigit() and len(t) == 6][0]
        notogri = '000000' if kod != '000000' else '111111'
        for _ in range(5):
            self.client.post(reverse('forgot_password'),
                             {'action': 'reset', 'code': notogri, 'new_password': 'Yangi#Parol2026'})
        # To'g'ri kod ham endi ishlamaydi
        self.client.post(reverse('forgot_password'),
                         {'action': 'reset', 'code': kod, 'new_password': 'Yangi#Parol2026'})
        self.egasi.refresh_from_db()
        self.assertTrue(self.egasi.check_password(KUCHLI_PAROL))

    def test_togri_kod_parolni_ozgartiradi(self):
        self._kod_yubor()
        kod = [t for t in mail.outbox[0].body.split() if t.isdigit() and len(t) == 6][0]
        self.client.post(reverse('forgot_password'),
                         {'action': 'reset', 'code': kod, 'new_password': 'Yangi#Parol2026'})
        self.egasi.refresh_from_db()
        self.assertTrue(self.egasi.check_password('Yangi#Parol2026'))

    @override_settings(TELEGRAM_BOT_TOKEN='123:soxta-token')
    def test_emailsiz_sotuvchi_login_orqali_telegramdan_tiklaydi(self):
        from unittest import mock
        u = self._sotuvchi('tasdiqlangan')          # emaili yo'q
        TelegramLink.objects.create(foydalanuvchi=u, chat_id=777)
        javob = mock.Mock(ok=True)
        javob.json.return_value = {'ok': True}
        with mock.patch('requests.post', return_value=javob) as post:
            r = self._kod_yubor(u.username.upper())  # login katta-kichik harfga sezgir emas
        self.assertEqual(post.call_count, 1)
        yuborilgan = post.call_args.kwargs['data']
        self.assertEqual(yuborilgan['chat_id'], 777)
        kod = [t for t in yuborilgan['text'].split() if t.isdigit() and len(t) == 6][0]
        self.assertNotIn(kod, r.content.decode())
        self.assertEqual(len(mail.outbox), 0)
        self.client.post(reverse('forgot_password'),
                         {'action': 'reset', 'code': kod, 'new_password': 'Yangi#Parol2026'})
        u.refresh_from_db()
        self.assertTrue(u.check_password('Yangi#Parol2026'))
        # Parol tiklangach Telegram bog'lanishi ham bekor qilinadi
        self.assertFalse(TelegramLink.objects.filter(foydalanuvchi=u).exists())

    def test_email_ham_bot_ham_yoq_hisob_oshkor_qilinmaydi(self):
        u = self._sotuvchi('tasdiqlangan')
        r = self._kod_yubor(u.username).content.decode()
        r2 = self._kod_yubor('bunday_login_yoq').content.decode()
        self.assertEqual(len(mail.outbox), 0)
        self.assertIn('murojaat qiling', r)
        self.assertIn('murojaat qiling', r2)


class FaylYuklashTest(Asos):
    """H2: rasm bo'lmagan fayl saqlanmaydi; media faqat rasmlarni beradi."""

    def test_html_fayl_rasm_sifatida_saqlanmaydi(self):
        m = Mahsulot(nomi='X', dokon=self.dokon, narx=1, soni=1)
        m.rasm = SimpleUploadedFile('evil.html', b'<script>alert(1)</script>', content_type='text/html')
        m.save()
        m.refresh_from_db()
        self.assertFalse(m.rasm)

    def test_media_html_berilmaydi(self):
        self.assertEqual(self.client.get('/media/mahsulotlar/evil.html').status_code, 404)
        self.assertEqual(self.client.get('/media/distribyutor_hujjatlar/a.pdf').status_code, 404)


class QaytarishTest(Asos):
    """M1: qaytarish soni sotilgandan oshmaydi (qayta tekshiruv qulf ostida)."""

    def test_ortiqcha_qaytarish_mumkin_emas(self):
        m = Mahsulot.objects.create(nomi='Non', dokon=self.dokon, narx=Decimal('5000'), soni=10)
        chek = SavdoChek.objects.create(dokon=self.dokon, sotuvchi=self.egasi, jami=Decimal('10000'),
                                        to_langan=Decimal('10000'), tolash_turi='naqd')
        cm = SavdoChekMahsulot.objects.create(chek=chek, mahsulot=m, mahsulot_nomi='Non',
                                              soni=2, narx=Decimal('5000'), jami=Decimal('10000'))
        qaytarish_yarat(self.dokon, self.egasi, chek, [{'cm_id': cm.id, 'soni': 2}])
        with self.assertRaises(SavdoXato):
            qaytarish_yarat(self.dokon, self.egasi, chek, [{'cm_id': cm.id, 'soni': 1}])
        self.assertEqual(Qaytarish.objects.filter(chek=chek).count(), 1)


class OnlaynBuyurtmaTest(Asos):
    """H6: mijoz bo'lmagan foydalanuvchi ombordagi tovarni band qila olmaydi."""

    def test_mijoz_emas_buyurtma_bera_olmaydi(self):
        from buyurtma.services import OrderService
        from users.services import ServiceError
        m = Mahsulot.objects.create(nomi='Non', dokon=self.dokon, narx=Decimal('5000'), soni=10)
        boshqa = self._sotuvchi('kutilmoqda')
        with self.assertRaises(ServiceError):
            OrderService.create(boshqa, self.dokon, [(m, Decimal('10'))])
        m.refresh_from_db()
        self.assertEqual(m.soni, Decimal('10'))


class OsonKirishTest(TestCase):
    """Email ixtiyoriy, login katta harf/telefon bilan, egasi kassir yaratadi."""

    def setUp(self):
        from users.models import DokonEgasiProfil
        self.egasi = CustomUser.objects.create_user('baraka', password='Kuchli-parol-77', rol='dokon_egasi',
                                                    telefon='+998 90 123 45 67')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi='Baraka')

    def test_katta_harf_va_telefon_bilan_kirish(self):
        r = self.client.post('/user/login/', {'username': 'Baraka', 'password': 'Kuchli-parol-77'})
        self.assertEqual(r.status_code, 302)
        self.client.logout()
        r = self.client.post('/user/login/', {'username': '901234567', 'password': 'Kuchli-parol-77'})
        self.assertEqual(r.status_code, 302)

    def test_emailsiz_royxatdan_otish(self):
        r = self.client.post('/user/register/', {
            'rol': 'mijoz', 'ism': 'Karim', 'username': 'karim.aka', 'password': 'Bozor-2026-xyz',
            'telefon': '+998901112233', 'rozilik': 'on'})
        u = CustomUser.objects.filter(username='karim.aka').first()
        self.assertTrue(u, r.content[:300])
        self.assertIsNotNone(u.rozilik_vaqti)

    def test_telefonsiz_va_takror_telefon_bilan_royxat_yoq(self):
        asos = {'rol': 'mijoz', 'ism': 'Karim', 'password': 'Bozor-2026-xyz', 'rozilik': 'on'}
        self.client.post('/user/register/', dict(asos, username='tel.yoq'))
        self.assertFalse(CustomUser.objects.filter(username='tel.yoq').exists())            # telefon majburiy
        self.client.post('/user/register/', dict(asos, username='tel.bir', telefon='+998 90 555 44 33'))
        self.assertEqual(CustomUser.objects.get(username='tel.bir').telefon_kalit, '905554433')
        self.client.logout()
        self.client.post('/user/register/', dict(asos, username='tel.ikki', telefon='90-555-44-33'))
        self.assertFalse(CustomUser.objects.filter(username='tel.ikki').exists())           # shu rolda takror
        # boshqa rolda shu telefon bilan ochish mumkin (do'kon egasi o'zi mijoz ham bo'la oladi)
        self.client.post('/user/register/', dict(asos, rol='dokon_egasi', username='tel.dokon',
                                                 dokon_nomi='Sinov', telefon='905554433'))
        self.assertTrue(CustomUser.objects.filter(username='tel.dokon').exists())

    def test_zavod_royxatdan_otib_tizimga_kiradi(self):
        from users.models import ZavodProfil
        r = self.client.post('/user/register/', {
            'rol': 'zavod', 'ism': 'Zavodchi', 'username': 'zavod.test', 'password': 'Bozor-2026-xyz',
            'telefon': '+998901112244', 'kompaniya_nomi': 'Test Zavod', 'rozilik': 'on'})
        self.assertEqual(r.status_code, 302, r.content[:300])      # ilgari bo'sh forma qayta ochilardi
        self.assertTrue(ZavodProfil.objects.filter(foydalanuvchi__username='zavod.test').exists())
        self.assertIn('_auth_user_id', self.client.session)

    def test_notogri_koordinata_profilsiz_foydalanuvchi_qoldirmaydi(self):
        for lat in ('abc', 'NaN', '500', 'Infinity'):
            r = self.client.post('/user/register/', {
                'rol': 'dokon_egasi', 'ism': 'Karim', 'username': 'karim.dokon', 'password': 'Bozor-2026-xyz',
                'dokon_nomi': "Karim do'koni", 'latitude': lat, 'longitude': '69.2', 'rozilik': 'on',
                'telefon': '+998901112255'})
            self.assertEqual(r.status_code, 200, lat)
            self.assertFalse(CustomUser.objects.filter(username='karim.dokon').exists(), lat)
        self.client.post('/user/register/', {
            'rol': 'dokon_egasi', 'ism': 'Karim', 'username': 'karim.dokon', 'password': 'Bozor-2026-xyz',
            'dokon_nomi': "Karim do'koni", 'latitude': '41,31', 'longitude': '69.24', 'rozilik': 'on',
            'telefon': '+998901112255'})
        self.assertEqual(DokonEgasiProfil.objects.get(foydalanuvchi__username='karim.dokon').latitude, 41.31)

    def test_profilsiz_egasi_cheksiz_aylanmaydi(self):
        u = CustomUser.objects.create_user('profilsiz', password='Kuchli-parol-77', rol='dokon_egasi')
        self.client.force_login(u)
        r = self.client.get('/user/login/')
        self.assertEqual(r.status_code, 200)                 # login sahifasi ochiladi, redirect yo'q
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_roziliksiz_royxatdan_otib_bolmaydi(self):
        self.client.post('/user/register/', {
            'rol': 'mijoz', 'ism': 'Karim', 'username': 'karim.roziliksiz', 'password': 'Bozor-2026-xyz'})
        self.assertFalse(CustomUser.objects.filter(username='karim.roziliksiz').exists())

    def test_egasi_kassir_yarata_olmaydi(self):
        """Sotuvchi faqat o'zi so'rov yuborib qo'shiladi — egasi akkaunt yaratmaydi."""
        self.client.force_login(self.egasi)
        oldin = CustomUser.objects.filter(rol='sotuvchi').count()
        r = self.client.post('/user/dokon-egasi/sotuvchilar/', {'harakat': 'yaratish', 'ism': 'Dilshod'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(CustomUser.objects.filter(rol='sotuvchi').count(), oldin)
        self.assertNotContains(self.client.get('/user/dokon-egasi/sotuvchilar/'), 'name="harakat" value="yaratish"')


class ParolTiklashKirganTest(Asos):
    def test_kirgan_foydalanuvchi_paneliga_yonaltiriladi(self):
        self.client.force_login(self.egasi)
        r = self.client.get(reverse('forgot_password'))
        self.assertEqual(r.status_code, 302)

    def test_sozlamadan_chiqib_tiklashga_otadi(self):
        """Sozlamalardagi "Eski parolni unutdingizmi?": chiqadi va tiklash sahifasiga o'tadi."""
        self.client.force_login(self.egasi)
        r = self.client.post(reverse('logout'), {'keyin': 'parol'})
        self.assertRedirects(r, reverse('forgot_password'), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.get(reverse('forgot_password')).status_code, 200)

    def test_chiqish_boshqa_manzilga_yonaltirmaydi(self):
        self.client.force_login(self.egasi)
        r = self.client.post(reverse('logout'), {'keyin': 'https://yomon.example'})
        self.assertRedirects(r, reverse('login'), fetch_redirect_response=False)


class AdminYopiqTest(TestCase):
    """Django admin internetdan yopiq: nginx orqali kelgan so'rov (X-Forwarded-For bor yoki unix-soket —
    REMOTE_ADDR bo'sh) 404 oladi; faqat serverning o'zidan (SSH tunnel, 127.0.0.1, proxy sarlavhasiz) ochiladi."""

    def setUp(self):
        from django.conf import settings
        self.url = '/' + settings.ADMIN_URL
        self.admin = CustomUser.objects.create_superuser('boss', password='Juda-Qattiq-Parol-77')

    def test_internetdan_404(self):
        for meta in ({'REMOTE_ADDR': '', 'HTTP_X_FORWARDED_FOR': '95.46.1.2'},      # nginx (unix soket)
                     {'REMOTE_ADDR': '127.0.0.1', 'HTTP_X_FORWARDED_FOR': '95.46.1.2'},  # nginx (TCP)
                     {'REMOTE_ADDR': '127.0.0.1', 'HTTP_X_REAL_IP': '95.46.1.2'},
                     {'REMOTE_ADDR': '95.46.1.2'}):
            self.assertEqual(self.client.get(self.url, **meta).status_code, 404, meta)
            self.assertEqual(self.client.get(self.url + 'login/', **meta).status_code, 404, meta)
            r = self.client.post(self.url + 'login/', {'username': 'boss', 'password': 'Juda-Qattiq-Parol-77'}, **meta)
            self.assertEqual(r.status_code, 404, meta)
        # Hatto kirgan superuser ham internetdan admin'ni ko'rmaydi
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url, REMOTE_ADDR='', HTTP_X_FORWARDED_FOR='95.46.1.2').status_code, 404)
        r = self.client.get('/product/barkodlar/', REMOTE_ADDR='', HTTP_X_FORWARDED_FOR='95.46.1.2')
        self.assertNotContains(r, self.url, status_code=r.status_code)

    def test_tunneldan_ochiladi(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)          # login sahifasiga
        self.assertEqual(self.client.get(self.url + 'login/').status_code, 200)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    @override_settings(ADMIN_INTERNETDAN=True)
    def test_favqulodda_ochiq(self):
        self.assertEqual(self.client.get(self.url + 'login/', REMOTE_ADDR='', HTTP_X_FORWARDED_FOR='1.2.3.4').status_code, 200)

    @override_settings(SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https'))
    def test_https_belgisi_faqat_admin_yolida(self):
        """Tunnel so'rovi HTTPS deb belgilanadi — lekin faqat admin/statik yo'lda: aks holda lokal
        http://localhost dagi oddiy login POST'i CSRF Origin tekshiruvidan o'tmay 403 olardi."""
        from django.test import RequestFactory
        from users.middleware import AdminFaqatIchkidan
        mw, rf = AdminFaqatIchkidan(lambda r: r), RequestFactory()
        self.assertFalse(mw(rf.post('/user/login/')).is_secure())
        self.assertTrue(mw(rf.get(self.url)).is_secure())
        self.assertTrue(mw(rf.get('/static/admin/css/base.css')).is_secure())

# -*- coding: utf-8 -*-
"""SaaS obuna: sinov muddati, muddat tugagandagi cheklovlar, TezCheck to'lovi va tarif limitlari.

    python manage.py test obuna
"""
import hashlib
import hmac
import json
import time
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from buyurtma.services import OrderService
from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil, MijozProfil, SotuvchiProfil
from users.services import ServiceError
from . import services
from .models import Obuna, ObunaTolov, Tarif

KALITLAR = dict(SAAS_TEZCHECK_API_KALIT='aps_sinov_kalit', SAAS_TEZCHECK_KASSA_KODI='cdk_sinov',
                SAAS_TEZCHECK_WEBHOOK_SIR='whsec_sinov')


class Asos(TestCase):
    def setUp(self):
        cache.clear()
        self.egasi = CustomUser.objects.create_user(username='egasi', password='Parol#2026', rol='dokon_egasi',
                                                    tasdiqlangan=True)
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi="Baraka do'koni")
        self.mahsulot = Mahsulot.objects.create(dokon=self.dokon, nomi='Choy', narx=10000, soni=20)
        self.mijoz = CustomUser.objects.create_user(username='mijoz', password='Parol#2026', rol='mijoz')
        MijozProfil.objects.get_or_create(foydalanuvchi=self.mijoz)
        self.start = Tarif.objects.get(kod='start')
        self.pro = Tarif.objects.get(kod='pro')

    def _tugat(self):
        Obuna.objects.filter(dokon=self.dokon).update(tugash=timezone.now() - timedelta(minutes=1))
        self.dokon.refresh_from_db()
        if hasattr(self.dokon, '_state'):
            self.dokon = DokonEgasiProfil.objects.get(id=self.dokon.id)


class SinovMuddatiTest(Asos):
    def test_yangi_dokonga_30_kun_sinov(self):
        ob = Obuna.objects.get(dokon=self.dokon)
        self.assertTrue(ob.sinov)
        self.assertTrue(ob.faol)
        self.assertEqual(ob.qolgan_kun, 30)

    def test_uchta_tarif_bor(self):
        self.assertEqual([t.narx for t in Tarif.objects.all()], [Decimal('99000'), Decimal('299000'), Decimal('499000')])

    def test_obuna_sahifasi_ochiladi(self):
        self.client.force_login(self.egasi)
        r = self.client.get(reverse('obuna'))
        self.assertContains(r, 'Bepul sinov')
        self.assertContains(r, 'Biznes')


class TugaganCheklovTest(Asos):
    def setUp(self):
        super().setUp()
        self._tugat()

    def test_hisobot_va_soliq_yopiq_kassa_ochiq(self):
        self.client.force_login(self.egasi)
        self.assertContains(self.client.get(reverse('hisobot')), 'Obuna muddati tugagan')
        self.assertContains(self.client.get(reverse('soliq_dashboard')), 'Obuna muddati tugagan')
        r = self.client.get(reverse('kassa'))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, '«Hisobotlar» bo\'limi')

    def test_ogohlantirish_banneri(self):
        self.client.force_login(self.egasi)
        self.assertContains(self.client.get(reverse('kassa')), "Hisobotlar, distribyutorga buyurtma va mijozlar uchun vitrina to'xtatildi")

    def test_distribyutorga_buyurtma_yopiq(self):
        self.client.force_login(self.egasi)
        self.assertContains(self.client.get(reverse('buyurtma_berish')), 'Obuna muddati tugagan')
        r = self.client.post(reverse('buyurtma_yuborish'), data=json.dumps({'mahsulotlar': []}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 402)

    def test_mijozga_mahsulot_korinmaydi(self):
        r = self.client.get(reverse('api-ommaviy-mahsulot'))
        self.assertEqual(r.json(), [])
        self.client.force_login(self.mijoz)
        self.assertEqual(self.client.get(reverse('mahsulot_detail', args=[self.mahsulot.id])).status_code, 404)
        r = self.client.get(reverse('mijoz_dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'Choy')

    def test_mijoz_buyurtma_bera_olmaydi(self):
        with self.assertRaises(ServiceError):
            OrderService.create(self.mijoz, self.dokon, [(self.mahsulot, Decimal('1'))])
        self.client.force_login(self.mijoz)
        r = self.client.post(reverse('savatga_qoshish'), {'mahsulot_id': self.mahsulot.id, 'soni': 1})
        self.assertEqual(r.status_code, 400)
        self.mahsulot.refresh_from_db()
        self.assertEqual(self.mahsulot.soni, 20)        # ombor rezerv qilinmadi

    def test_faol_dokon_mijozga_korinadi(self):
        Obuna.objects.filter(dokon=self.dokon).update(tugash=timezone.now() + timedelta(days=3))
        self.assertEqual(len(self.client.get(reverse('api-ommaviy-mahsulot')).json()), 1)


@override_settings(**KALITLAR)
class TolovTest(Asos):
    def _yarat(self, tarif=None, oylar=3):
        javob = {'bill': {'id': 'bill_1'}, 'payment_url': 'https://pay.tezcheck.uz/b/bill_1'}
        with mock.patch('obuna.tezcheck._tezcheck', return_value=javob) as tc:
            self.client.force_login(self.egasi)
            r = self.client.post(reverse('obuna_tolash'), {'tarif': (tarif or self.start).id, 'oylar': oylar})
        return r, tc

    def test_tolash_tezcheck_sahifasiga_yonaltiradi(self):
        r, tc = self._yarat()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r['Location'], 'https://pay.tezcheck.uz/b/bill_1')
        tolov = ObunaTolov.objects.get()
        self.assertEqual(tolov.summa, Decimal('297000'))           # 99 000 × 3
        body = tc.call_args.args[3]
        self.assertEqual(body['amount_minor'], 29700000)
        self.assertEqual(body['external_reference'], f'OB-{tolov.id}')
        self.assertTrue(body['return_url'].endswith(f'/obuna/?tolov={tolov.id}'))

    def test_qaytganda_tolangan_bolsa_faollashadi(self):
        self._yarat()
        tolov = ObunaTolov.objects.get()
        tugash_oldin = Obuna.objects.get(dokon=self.dokon).tugash
        tolangan = {'bill': {'paid': True, 'amount_minor': 29700000},
                    'payment': {'environment': 'live', 'amount_minor': 29700000, 'provider_code': 'click'}}
        with mock.patch('obuna.tezcheck._tezcheck', return_value=tolangan):
            self.client.get(reverse('obuna') + f'?tolov={tolov.id}')
        tolov.refresh_from_db()
        ob = Obuna.objects.get(dokon=self.dokon)
        self.assertEqual(tolov.holat, 'tolandi')
        self.assertEqual(ob.tarif, self.start)
        # Sinovning qolgan kunlari yo'qolmaydi: 30 kun + 3 oy
        self.assertGreater(ob.tugash, tugash_oldin + timedelta(days=88))

    def _webhook(self, tolov, sir='whsec_sinov', summa=29700000):
        body = json.dumps({'type': 'payment.succeeded', 'data': {
            'external_reference': f'OB-{tolov.id}', 'bill_id': 'bill_1', 'environment': 'live',
            'amount_minor': summa, 'provider_code': 'payme'}}).encode()
        ts, yid = str(int(time.time())), 'dlv_1'
        imzo = hmac.new(sir.encode(), f'{ts}.{yid}.'.encode() + body, hashlib.sha256).hexdigest()
        return self.client.post(reverse('obuna_webhook'), data=body, content_type='application/json',
                                HTTP_X_CHECKOUT_TIMESTAMP=ts, HTTP_X_CHECKOUT_DELIVERY=yid,
                                HTTP_X_CHECKOUT_SIGNATURE=f'v1={imzo}')

    def test_webhook_imzo_bilan_faollashtiradi(self):
        self._yarat()
        tolov = ObunaTolov.objects.get()
        self.assertEqual(self._webhook(tolov, sir='soxta').status_code, 401)
        self.assertTrue(Obuna.objects.get(dokon=self.dokon).sinov)          # imzosiz — faollashmadi
        self.assertEqual(self._webhook(tolov).status_code, 200)
        self.assertEqual(self._webhook(tolov).status_code, 200)     # takroriy hodisa — ikki marta uzaytirmaydi
        tolov.refresh_from_db()
        self.assertEqual(tolov.holat, 'tolandi')
        ob = Obuna.objects.get(dokon=self.dokon)
        self.assertLess(ob.tugash, timezone.now() + timedelta(days=30 + 93))

    def test_webhook_summa_mos_emas(self):
        """Summa mos kelmasa ham obuna faollashadi (pul yechilgan — xizmat berilishi kerak),
        lekin farq to'lov yozuviga `xato` sifatida belgilanadi (admin tekshiradi)."""
        self._yarat()
        tolov = ObunaTolov.objects.get()
        self._webhook(tolov, summa=100)
        tolov.refresh_from_db()
        self.assertEqual(tolov.holat, 'tolandi')
        self.assertTrue(tolov.xato)
        self.assertFalse(Obuna.objects.get(dokon=self.dokon).sinov)

    TOLANGAN = {'bill': {'paid': True, 'amount_minor': 29700000},
                'payment': {'environment': 'live', 'amount_minor': 29700000, 'provider_code': 'payme'}}

    @override_settings(SAAS_TEZCHECK_WEBHOOK_SIR='')
    def test_brauzer_yopilsa_cron_faollashtiradi(self):
        """Webhook siri yo'q, mijoz /obuna/?tolov= ga qaytmadi — soatlik buyruq baribir uzaytiradi."""
        self._yarat()
        tolov = ObunaTolov.objects.get()
        with mock.patch('obuna.tezcheck._tezcheck', return_value=self.TOLANGAN):
            from django.core.management import call_command
            call_command('obuna_avto_yechish', stdout=mock.Mock())
        tolov.refresh_from_db()
        self.assertEqual(tolov.holat, 'tolandi')
        self.assertFalse(Obuna.objects.get(dokon=self.dokon).sinov)

    def test_obuna_sahifasiga_kirganda_faollashadi(self):
        self._yarat()
        with mock.patch('obuna.tezcheck._tezcheck', return_value=self.TOLANGAN):
            self.client.get(reverse('obuna'))
        self.assertEqual(ObunaTolov.objects.get().holat, 'tolandi')

    def test_eski_tolangan_hisob_bekor_qilinmaydi(self):
        """2 soatdan keyin yangi to'lov ochilsa, eski (aslida to'langan) hisob 'bekor' bo'lib ketmasin."""
        self._yarat()
        eski = ObunaTolov.objects.get()
        ObunaTolov.objects.filter(id=eski.id).update(yaratilgan=timezone.now() - timedelta(hours=3))
        javob = {**self.TOLANGAN, 'payment_url': 'https://pay.tezcheck.uz/b/bill_2'}
        with mock.patch('obuna.tezcheck._tezcheck', return_value=javob):
            self.client.post(reverse('obuna_tolash'), {'tarif': self.start.id, 'oylar': 3})
        eski.refresh_from_db()
        self.assertEqual(eski.holat, 'tolandi')

    @override_settings(SAAS_TEZCHECK_API_KALIT='')
    def test_eski_kutilayotgan_tolov_bekor_qilinadi(self):
        """7 kundan eski "Kutilmoqda" hisob bekor bo'ladi, yangisiga tegilmaydi (TezCheck ulanmagan bo'lsa ham)."""
        eski = ObunaTolov.objects.create(dokon=self.dokon, tarif=self.start, oylar=1, summa=99000, tashqi_id='b_eski')
        yangi = ObunaTolov.objects.create(dokon=self.dokon, tarif=self.start, oylar=1, summa=99000, tashqi_id='b_yangi')
        ObunaTolov.objects.filter(id=eski.id).update(
            yaratilgan=timezone.now() - timedelta(days=services.KUTISH_TEKSHIRUV_KUN, hours=1))
        self.assertEqual(services.kutilayotganlarni_tekshir(), 0)
        eski.refresh_from_db()
        yangi.refresh_from_db()
        self.assertEqual(eski.holat, 'bekor')
        self.assertTrue(eski.xato)
        self.assertEqual(yangi.holat, 'kutilmoqda')

    @override_settings(SAAS_TEZCHECK_API_KALIT='')
    def test_kalit_yoq_tolov_ochilmaydi(self):
        self.client.force_login(self.egasi)
        r = self.client.post(reverse('obuna_tolash'), {'tarif': self.start.id, 'oylar': 1})
        self.assertRedirects(r, reverse('obuna'), fetch_redirect_response=False)
        self.assertFalse(ObunaTolov.objects.exists())


class QaytarilganTolovTest(Asos):
    """TezCheck 'payment.refunded' yuborsa — shu to'lov bergan muddat obunadan olib tashlanadi."""

    def _hodisa(self, tolov, turi):
        body = json.dumps({'type': turi, 'data': {'external_reference': f'OB-{tolov.id}',
                                                   'environment': 'live'}}).encode()
        with mock.patch('obuna.tezcheck.tezcheck_imzo_togri', return_value=True):
            return services.webhook({}, body)

    def test_refund_muddatni_qaytaradi(self):
        oldin = Obuna.objects.get(dokon=self.dokon).tugash
        tolov = ObunaTolov.objects.create(dokon=self.dokon, tarif=self.start, oylar=3, summa=297000)
        services._faollashtir(tolov.id)
        self.assertGreater(Obuna.objects.get(dokon=self.dokon).tugash, oldin + timedelta(days=80))
        self.assertEqual(self._hodisa(tolov, 'payment.refunded')[0], 200)
        tolov.refresh_from_db()
        self.assertEqual(tolov.holat, 'bekor')
        tugash = Obuna.objects.get(dokon=self.dokon).tugash
        self.assertLess(abs((tugash - oldin).total_seconds()), 5)       # sinov muddati oxiriga qaytdi
        self.assertTrue(self.egasi.bildirishnomalar.filter(matn__contains='qaytarildi').exists())
        # takror hodisa muddatni ikkinchi marta qisqartirmaydi
        self._hodisa(tolov, 'payment.refunded')
        self.assertEqual(Obuna.objects.get(dokon=self.dokon).tugash, tugash)

    def test_refund_muddatni_otgan_kunga_tushirmaydi(self):
        tolov = ObunaTolov.objects.create(dokon=self.dokon, tarif=self.start, oylar=1, summa=99000)
        services._faollashtir(tolov.id)
        Obuna.objects.filter(dokon=self.dokon).update(tugash=timezone.now() + timedelta(days=3))
        self._hodisa(tolov, 'payment.charged_back')
        tugash = Obuna.objects.get(dokon=self.dokon).tugash
        self.assertLess(abs((tugash - timezone.now()).total_seconds()), 5)


class MuddatHisobTest(Asos):
    def test_qimmat_tarifga_otganda_qolgan_kun_kamayadi(self):
        hozir = timezone.now()
        ob = Obuna(dokon=self.dokon, tarif=self.start, tugash=hozir + timedelta(days=50), boshlandi=hozir)
        yangi = services.yangi_tugash(ob, self.pro, 1, hozir=hozir)
        # 50 kun Start (99k) ≈ 9.9 kun Pro (499k) + 1 oy
        self.assertAlmostEqual((yangi - services._oy_qosh(hozir, 1)).days, 9, delta=1)

    def test_oy_qoshish_oy_oxiri(self):
        from datetime import datetime
        self.assertEqual(services._oy_qosh(datetime(2026, 1, 31), 1).day, 28)


class TarifLimitTest(Asos):
    def setUp(self):
        super().setUp()
        Obuna.objects.filter(dokon=self.dokon).update(tarif=self.start)   # Start: 1 sotuvchi
        self.client.force_login(self.egasi)

    def _sotuvchi(self, ism, holat='kutilmoqda'):
        u = CustomUser.objects.create_user(username=ism, password='Parol#2026', rol='sotuvchi')
        return SotuvchiProfil.objects.create(foydalanuvchi=u, dokon=self.dokon, sorov_holati=holat)

    def test_start_tarifda_ikkinchi_sotuvchi_tasdiqlanmaydi(self):
        self._sotuvchi('birinchi', 'tasdiqlangan')
        s2 = self._sotuvchi('ikkinchi')
        self.client.post(reverse('sotuvchi_ruxsat'), {'sotuvchi_id': s2.id, 'harakat': 'tasdiqlash'})
        s2.refresh_from_db()
        self.assertEqual(s2.sorov_holati, 'kutilmoqda')

    def test_mahsulot_chegarasi(self):
        Tarif.objects.filter(id=self.start.id).update(max_mahsulot=1)
        r = self.client.post(reverse('mahsulot_qoshish'), {'nomi': 'Shakar', 'narx': '12000', 'soni': '5'})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Mahsulot.objects.filter(nomi='Shakar').exists())

    def test_start_tarifda_ai_yoq(self):
        r = self.client.post(reverse('ai_tahlil'))
        self.assertEqual(r.status_code, 403)

    def test_start_tarifda_eksport_import_yoq(self):
        r = self.client.get(reverse('hisobot_export', args=['excel']))
        self.assertContains(r, 'Tarifingizda mavjud emas')
        self.assertContains(self.client.get(reverse('mahsulot_import')), 'Biznes tarifidan boshlab')
        self.assertContains(self.client.get(reverse('hisobot')), 'PDF / Excel')

    @override_settings(ONLAYN_TOLOV=True)
    def test_start_tarifda_ham_kassada_onlayn_tolov_bor(self):
        from obuna.services import imkoniyat
        self.assertTrue(imkoniyat(self.dokon, 'onlayn_qr'))
        r = self.client.get(reverse('kassa_onlayn_sozlama'))
        self.assertNotContains(r, 'Tarifingizda mavjud emas')

    def test_biznes_tarifda_eksport_bor(self):
        Obuna.objects.filter(dokon=self.dokon).update(tarif=Tarif.objects.get(kod='biznes'))
        r = self.client.get(reverse('hisobot_export', args=['excel']))
        self.assertEqual(r.status_code, 200)
        self.assertIn('spreadsheet', r['Content-Type'])


class VitrinaUstunTest(Asos):
    def test_pro_dokon_mahsuloti_birinchi(self):
        egasi2 = CustomUser.objects.create_user(username='egasi2', password='Parol#2026', rol='dokon_egasi',
                                                tasdiqlangan=True)
        dokon2 = DokonEgasiProfil.objects.create(foydalanuvchi=egasi2, dokon_nomi="Pro do'kon")
        Mahsulot.objects.create(dokon=dokon2, nomi='Yashil choy', narx=12000, soni=5)
        Obuna.objects.filter(dokon=self.dokon).update(tarif=self.start)
        Obuna.objects.filter(dokon=dokon2).update(tarif=self.pro)
        nomlar = [m['nomi'] for m in self.client.get(reverse('api-ommaviy-mahsulot')).json()]
        self.assertEqual(nomlar[0], 'Yashil choy')          # alifbo bo'yicha "Choy" oldin turardi


def _payme_soxta(holat='tolandi'):
    """Payme Subscribe javoblari (server tomoni) — tarmoqsiz."""
    def rpc(metod, params, timeout=20, faqat_id=False):
        if metod == 'cards.create':
            return {'card': {'number': '860049******6478', 'expire': '03/99', 'token': 'tok_1', 'recurrent': True,
                             'verify': False}}
        if metod == 'cards.get_verify_code':
            return {'sent': True, 'phone': '99890*****31', 'wait': 60000}
        if metod == 'cards.verify':
            if params.get('code') != '666666':
                raise ServiceError("SMS kod noto'g'ri", 400)
            return {'card': {'number': '860049******6478', 'token': 'tok_1', 'verify': True, 'recurrent': True}}
        if metod == 'cards.check':
            return {'card': {'number': '860049******6478', 'expire': '03/99', 'verify': True, 'recurrent': True}}
        if metod == 'receipts.create':
            return {'receipt': {'_id': 'rcp_1', 'state': 0}}
        if metod == 'receipts.pay':
            if holat != 'tolandi':
                raise ServiceError("Kartada mablag' yetarli emas", 400)
            return {'receipt': {'_id': 'rcp_1', 'state': 4}}
        return {}
    return rpc


PAYME = dict(PAYME_SUBSCRIBE_ID='kassa_sinov', PAYME_SUBSCRIBE_KALIT='kalit_sinov')


@override_settings(OBUNA_MAJBURIY=True, PAYME_SUBSCRIBE_ID='', PAYME_SUBSCRIBE_KALIT='')
class BirinchiKirishTest(TestCase):
    """Majburiy rejim: do'kon egasi tarif tanlamaguncha faqat obuna oynasini ko'radi."""

    def setUp(self):
        cache.clear()
        self.egasi = CustomUser.objects.create_user(username='yangi', password='Parol#2026', rol='dokon_egasi',
                                                    tasdiqlangan=True)
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi="Yangi do'kon")
        self.biznes = Tarif.objects.get(kod='biznes')
        self.client.force_login(self.egasi)

    def _tarif_tanla(self):
        self.client.post(reverse('obuna_boshlash'), {'amal': 'tarif', 'tarif': self.biznes.id})

    def test_tanlamaguncha_boshqa_sahifa_ochilmaydi(self):
        self.assertRedirects(self.client.get(reverse('kassa')), reverse('obuna_boshlash'))
        self.assertEqual(self.client.get('/api/me/').status_code, 402)
        self.assertEqual(self.client.get(reverse('obuna_boshlash')).status_code, 200)

    def test_payme_ulanmagan_sinov_rozilik_bilan(self):
        self._tarif_tanla()
        self.assertEqual(self.client.get(reverse('obuna_boshlash')).context['qadam'], 3)
        self.client.post(reverse('obuna_boshlash'), {'amal': 'sinov'})          # roziliksiz
        self.assertIsNone(Obuna.objects.get(dokon=self.dokon).boshlandi)
        self.client.post(reverse('obuna_boshlash'), {'amal': 'sinov', 'rozilik': '1'})
        ob = Obuna.objects.get(dokon=self.dokon)
        self.assertEqual(ob.tarif, self.biznes)
        self.assertTrue(ob.sinov)
        self.assertEqual(ob.qolgan_kun, 30)
        # Tarifdan keyin — boshlang'ich sozlash (karta, Telegram, vaqtlar); tugagach kassa ochiladi
        self.assertRedirects(self.client.get(reverse('kassa')), reverse('dokon_boshlash'), fetch_redirect_response=False)
        self.client.post(reverse('dokon_boshlash'), {'qadam': 'karta', 'amal': 'hammasi_keyin'})
        self.assertEqual(self.client.get(reverse('kassa')).status_code, 200)

    @override_settings(**PAYME)
    def test_karta_majburiy_keyin_sinov_va_avto(self):
        self._tarif_tanla()
        self.assertEqual(self.client.get(reverse('obuna_boshlash')).context['qadam'], 2)
        self.client.post(reverse('obuna_boshlash'), {'amal': 'sinov'})          # kartasiz — o'tmaydi
        self.assertIsNone(Obuna.objects.get(dokon=self.dokon).boshlandi)
        with mock.patch('obuna.payme._rpc', side_effect=_payme_soxta()) as rpc:
            r = self._post('obuna_karta_yubor', {'raqam': '8600 4954 7331 6478', 'muddat': '03/99', 'rozilik': True})
            self.assertEqual(r.json()['telefon'], '99890*****31')
            self.assertEqual(self._post('obuna_karta_tasdiq', {'kod': '111111'}).status_code, 400)
            r = self._post('obuna_karta_tasdiq', {'kod': '666666'})
        self.assertTrue(r.json()['ok'])
        # Karta raqami faqat Payme'ga uzatildi (ID bilan), bazada — faqat maska va token
        self.assertTrue(rpc.call_args_list[0].kwargs.get('faqat_id'))
        ob = Obuna.objects.get(dokon=self.dokon)
        self.assertNotIn('4954 7331', str(Obuna.objects.filter(id=ob.id).values().first()))
        self.assertEqual((ob.karta_raqam, ob.karta_token), ('860049******6478', 'tok_1'))
        self.assertIsNotNone(ob.rozilik)
        self.client.post(reverse('obuna_boshlash'), {'amal': 'sinov'})
        ob.refresh_from_db()
        self.assertTrue(ob.sinov and ob.avto_yechish)

    def _post(self, nom, data):
        return self.client.post(reverse(nom), data=json.dumps(data), content_type='application/json')

    @override_settings(**PAYME)
    def test_roziliksiz_karta_yuborilmaydi(self):
        with mock.patch('obuna.payme._rpc', side_effect=_payme_soxta()) as rpc:
            r = self._post('obuna_karta_yubor', {'raqam': '8600495473316478', 'muddat': '0399'})
        self.assertEqual(r.status_code, 400)
        rpc.assert_not_called()
        self.assertEqual(Obuna.objects.get(dokon=self.dokon).karta_token, '')

    @override_settings(**PAYME)
    def test_sms_soni_cheklangan(self):
        with mock.patch('obuna.payme._rpc', side_effect=_payme_soxta()):
            kodlar = [self._post('obuna_karta_yubor', {'raqam': '8600495473316478', 'muddat': '0399',
                                                       'rozilik': True}).status_code for _ in range(6)]
        self.assertEqual(kodlar, [200] * 5 + [429])

    @override_settings(**PAYME)
    def test_hozir_kartadan_tolash(self):
        Obuna.objects.filter(dokon=self.dokon).update(karta_token='tok_1', karta_raqam='8600 **** 6478')
        self._tarif_tanla()
        with mock.patch('obuna.payme._rpc', side_effect=_payme_soxta()):
            self.client.post(reverse('obuna_boshlash'), {'amal': 'karta_tola'})
        ob = Obuna.objects.get(dokon=self.dokon)
        self.assertFalse(ob.sinov)
        self.assertIsNotNone(ob.boshlandi)
        # Birinchi to'lov — muddat hozirdan 1 oy (bepul 30 kun qo'shilmaydi)
        self.assertLess(ob.tugash, timezone.now() + timedelta(days=32))
        tolov = ObunaTolov.objects.get()
        self.assertEqual((tolov.holat, tolov.usul, tolov.tashqi_id), ('tolandi', 'karta', 'rcp_1'))

    @override_settings(**KALITLAR)
    def test_payme_togridan_togri(self):
        self._tarif_tanla()
        javob = {'bill': {'id': 'bill_1'}, 'payment_url': 'https://pay.tezcheck.uz/b/bill_1'}
        with mock.patch('obuna.tezcheck._tezcheck', return_value=javob) as tc:
            r = self.client.post(reverse('obuna_boshlash'), {'amal': 'payme'})
        self.assertEqual(r['Location'], 'https://pay.tezcheck.uz/b/bill_1')
        self.assertEqual(tc.call_args.args[3]['allowed_provider_codes'], ['payme'])


@override_settings(**PAYME)
class AvtoYechishTest(Asos):
    def setUp(self):
        super().setUp()
        Obuna.objects.filter(dokon=self.dokon).update(
            tarif=self.start, sinov=True, karta_token='tok_1', avto_yechish=True,
            tugash=timezone.now() + timedelta(hours=2))

    def test_sinov_tugaganda_kartadan_yechiladi(self):
        with mock.patch('obuna.payme._rpc', side_effect=_payme_soxta()):
            self.assertEqual(services.avto_yechish_bajar(), (1, 0))
        ob = Obuna.objects.get(dokon=self.dokon)
        self.assertFalse(ob.sinov)
        self.assertGreater(ob.tugash, timezone.now() + timedelta(days=28))
        self.assertTrue(ObunaTolov.objects.filter(avto=True, holat='tolandi', summa=Decimal('99000')).exists())

    def test_yechilmasa_xabar_va_kuniga_bir_urinish(self):
        with mock.patch('obuna.payme._rpc', side_effect=_payme_soxta('xato')):
            self.assertEqual(services.avto_yechish_bajar(), (0, 1))
            self.assertEqual(services.avto_yechish_bajar(), (0, 0))    # 20 soat o'tmaguncha qayta urinmaydi
        self.assertEqual(Obuna.objects.get(dokon=self.dokon).urinish, 1)
        self.assertTrue(self.egasi.bildirishnomalar.filter(matn__contains='yechilmadi').exists())

    def test_kartadan_ikki_marta_yechilmaydi(self):
        """'Kartadan to'lash' ikki marta bosilsa — ikkinchisi rad etiladi."""
        dokon = DokonEgasiProfil.objects.get(id=self.dokon.id)
        with mock.patch('obuna.payme._rpc', side_effect=_payme_soxta()) as rpc:
            services.kartadan_tola(dokon, self.start, 1)
            with self.assertRaisesMessage(ServiceError, 'hozirgina'):
                services.kartadan_tola(DokonEgasiProfil.objects.get(id=dokon.id), self.start, 1)
        self.assertEqual(ObunaTolov.objects.count(), 1)
        self.assertEqual([c.args[0] for c in rpc.call_args_list].count('receipts.pay'), 1)

    def test_yechilayotgan_paytda_ikkinchisi_rad(self):
        ObunaTolov.objects.create(dokon=self.dokon, tarif=self.start, summa=99000, usul='karta')
        with mock.patch('obuna.payme._rpc', side_effect=_payme_soxta()) as rpc:
            with self.assertRaisesMessage(ServiceError, 'hozirgina'):
                services.kartadan_tola(DokonEgasiProfil.objects.get(id=self.dokon.id), self.start, 1)
        rpc.assert_not_called()

    def _uzilgan_payme(self, chek_holati):
        """receipts.pay javobi yo'qoladi (aloqa uzildi); receipts.check `chek_holati`ni qaytaradi
        (None — u ham javob bermaydi). Chaqirilgan metodlar self.chaqiruvlar da."""
        self.chaqiruvlar = []
        asl = _payme_soxta()

        def rpc(metod, params, timeout=20, faqat_id=False):
            self.chaqiruvlar.append(metod)
            if metod == 'receipts.pay':
                raise ServiceError("Payme bilan aloqa yo'q.", 502)
            if metod == 'receipts.check':
                if chek_holati is None:
                    raise ServiceError("Payme bilan aloqa yo'q.", 502)
                return {'state': chek_holati}
            return asl(metod, params, timeout, faqat_id)
        return mock.patch('obuna.payme._rpc', side_effect=rpc)

    def test_javob_yoqolsa_ham_tolangan_chek_obunani_uzaytiradi(self):
        """Pul yechildi, javob yo'lda yo'qoldi: chek holati so'raladi va obuna uzayadi (pul yo'qolmaydi)."""
        with self._uzilgan_payme(4):
            services.kartadan_tola(DokonEgasiProfil.objects.get(id=self.dokon.id), self.start, 1)
        t = ObunaTolov.objects.get()
        self.assertEqual((t.holat, t.tashqi_id), ('tolandi', 'rcp_1'))
        self.assertGreater(Obuna.objects.get(dokon=self.dokon).tugash, timezone.now() + timedelta(days=28))
        self.assertNotIn('receipts.cancel', self.chaqiruvlar)

    def test_javob_yoqolib_tolanmagan_chek_bekor_qilinadi(self):
        with self._uzilgan_payme(0):
            with self.assertRaises(ServiceError):
                services.kartadan_tola(DokonEgasiProfil.objects.get(id=self.dokon.id), self.start, 1)
        self.assertEqual(ObunaTolov.objects.get().holat, 'bekor')
        self.assertIn('receipts.cancel', self.chaqiruvlar)

    def test_natija_nomalum_tolov_keyin_aniqlanadi_va_ikki_marta_yechilmaydi(self):
        dokon = DokonEgasiProfil.objects.get(id=self.dokon.id)
        with self._uzilgan_payme(None):
            with self.assertRaises(services.TolovNoaniq):
                services.kartadan_tola(dokon, self.start, 1)
        t = ObunaTolov.objects.get()
        self.assertEqual((t.holat, t.tashqi_id), ('kutilmoqda', 'rcp_1'))     # 'bekor' emas — pul yechilgan bo'lishi mumkin
        # 10 daqiqadan keyin ham, natija aniqlanmaguncha kartadan qayta yechilmaydi
        ObunaTolov.objects.filter(id=t.id).update(yaratilgan=timezone.now() - timedelta(minutes=30))
        with self._uzilgan_payme(None):
            with self.assertRaises(services.TolovNoaniq):
                services.kartadan_tola(DokonEgasiProfil.objects.get(id=dokon.id), self.start, 1)
        self.assertNotIn('receipts.pay', self.chaqiruvlar)
        self.assertEqual(ObunaTolov.objects.count(), 1)
        # Payme qayta javob bera boshladi: chek to'langan ekan — soatlik tekshiruv obunani uzaytiradi
        with self._uzilgan_payme(4):
            self.assertEqual(services.karta_kutilayotganlarni_tekshir(), 1)
        t.refresh_from_db()
        self.assertEqual(t.holat, 'tolandi')
        self.assertGreater(Obuna.objects.get(dokon=self.dokon).tugash, timezone.now() + timedelta(days=28))

    def test_avto_yechishda_noaniq_natija_urinish_sanalmaydi(self):
        with self._uzilgan_payme(None):
            self.assertEqual(services.avto_yechish_bajar(), (0, 0))
        self.assertEqual(Obuna.objects.get(dokon=self.dokon).urinish, 0)
        self.assertFalse(self.egasi.bildirishnomalar.filter(matn__contains='yechilmadi').exists())

    def test_avto_ochiq_bolsa_yechilmaydi(self):
        Obuna.objects.filter(dokon=self.dokon).update(avto_yechish=False)
        with mock.patch('obuna.payme._rpc', side_effect=_payme_soxta()) as rpc:
            self.assertEqual(services.avto_yechish_bajar(), (0, 0))
        rpc.assert_not_called()

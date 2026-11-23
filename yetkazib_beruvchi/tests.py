# -*- coding: utf-8 -*-
"""Distribyutor oqimi: katalogdan buyurtma -> jo'natma -> do'kon qabuli -> nasiya/to'lov.

Ishga tushirish:
    python manage.py test yetkazib_beruvchi
"""
import json
from decimal import Decimal

from django.test import TestCase

from buyurtma.models import Buyurtma
from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil, DistribyutorProfil, YetkazibBeruvchiProfil
from .models import Jonatma, JonatmaMahsulot, DistribyutorTolov, YetkazuvchiSorov
from . import services as hisob


def _post(client, url, data):
    return client.post(url, data=json.dumps(data), content_type='application/json')


def _haydovchi(dist, nom='jonatma_haydovchi'):
    """Distribyutorda ishlaydigan (so'rovi qabul qilingan) yetkazuvchi."""
    u = CustomUser.objects.create_user(nom, password='parol12345', rol='yetkazib_beruvchi')
    h = YetkazibBeruvchiProfil.objects.create(foydalanuvchi=u, mashina_raqami='01 A 001 AA')
    YetkazuvchiSorov.objects.create(yetkazuvchi=h, distribyutor=dist, holat='qabul_qilindi')
    return h


def _jonatma_data(data, haydovchi):
    """Jo'natma so'roviga yetkazuvchi va skanerlangan barkodlarni qo'shadi (berilmagan bo'lsa)."""
    if not isinstance(data, dict):
        return data
    data = dict(data)
    data.setdefault('yetkazuvchi_id', haydovchi.id)
    qatorlar = []
    for it in data.get('mahsulotlar') or []:
        if isinstance(it, dict) and 'barkod' not in it:
            m = Mahsulot.objects.filter(id=it.get('id') if str(it.get('id')).isdigit() else 0).first()
            it = dict(it, barkod=(m.barkod if m else '') or '')
        qatorlar.append(it)
    data['mahsulotlar'] = qatorlar
    return data


class DistribyutorOqimTest(TestCase):

    def setUp(self):
        self.egasi = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi="Baraka do'kon")
        self.begona = CustomUser.objects.create_user('begona', password='parol12345', rol='dokon_egasi')
        self.begona_dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.begona, dokon_nomi='Begona')

        self.d_user = CustomUser.objects.create_user('dist', password='parol12345', rol='distribyutor')
        self.dist = DistribyutorProfil.objects.create(foydalanuvchi=self.d_user, kompaniya_nomi='Ulgurji MCHJ')
        self.d2_user = CustomUser.objects.create_user('dist2', password='parol12345', rol='distribyutor')
        self.dist2 = DistribyutorProfil.objects.create(foydalanuvchi=self.d2_user, kompaniya_nomi='Raqib')

        # Distribyutor katalogi (dokon=None)
        self.choy = Mahsulot.objects.create(nomi='Choy 100g', narx=Decimal('12000'), soni=Decimal('100'),
                                            distribyutor=self.dist, barkod='4780001')
        self.haydovchi = _haydovchi(self.dist)
        self.raqib_tovar = Mahsulot.objects.create(nomi='Raqib tovar', narx=Decimal('1'), soni=Decimal('10'),
                                                   distribyutor=self.dist2)
        self.dokon_tovar = Mahsulot.objects.create(nomi="Do'kon tovari", narx=Decimal('1'), soni=Decimal('5'),
                                                   dokon=self.begona_dokon)

    # ── yordamchilar ──
    def _buyurtma_ber(self, items, distribyutor=None):
        self.client.force_login(self.egasi)
        return _post(self.client, '/order/buyurtma/yuborish/', {
            'distribyutor_id': (distribyutor or self.dist).id, 'mahsulotlar': items})

    def _jonat(self, data):
        self.client.force_login(self.d_user)
        return _post(self.client, '/distribyutor/jonatish/yuborish/', _jonatma_data(data, self.haydovchi))

    # ── Yetkazuvchi va barkod majburiy ──
    def test_yetkazuvchisiz_jonatma_yaratilmaydi(self):
        bid = self._buyurtma_ber([{'id': self.choy.id, 'soni': 2}]).json()['buyurtma_id']
        self.client.force_login(self.d_user)
        r = _post(self.client, '/distribyutor/jonatish/yuborish/', {
            'buyurtma_id': bid, 'mahsulotlar': [{'id': self.choy.id, 'soni': 2, 'barkod': '4780001'}]})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Jonatma.objects.exists())
        self.choy.refresh_from_db()
        self.assertEqual(self.choy.soni, Decimal('100'))       # ombordan hech narsa chiqmadi

    def test_barkod_skanerlanmasa_tovar_chiqmaydi(self):
        bid = self._buyurtma_ber([{'id': self.choy.id, 'soni': 2}]).json()['buyurtma_id']
        for barkod in ('', '0000000'):
            r = self._jonat({'buyurtma_id': bid, 'mahsulotlar': [{'id': self.choy.id, 'soni': 2, 'barkod': barkod}]})
            self.assertEqual(r.status_code, 400)
        self.assertFalse(Jonatma.objects.exists())
        self.choy.refresh_from_db()
        self.assertEqual(self.choy.soni, Decimal('100'))

    def test_barkodsiz_katalog_tovari_jonatilmaydi(self):
        tovar = Mahsulot.objects.create(nomi='Barkodsiz', narx=Decimal('1000'), soni=Decimal('10'),
                                        distribyutor=self.dist)
        r = self._jonat({'manzil': 'Chilonzor 9', 'mahsulotlar': [{'id': tovar.id, 'soni': 1}]})
        self.assertEqual(r.status_code, 400)
        self.assertIn('barkod', r.json()['error'])

    def _qabul(self, user, barkod):
        self.client.force_login(user)
        return _post(self.client, '/product/mahsulot/jonatma-qabul/action/', {'barkod': barkod})

    # ── buyurtma ──
    def test_katalogdan_buyurtma_narx_serverdan(self):
        r = self._buyurtma_ber([{'id': self.choy.id, 'soni': 3, 'narx': 1}])
        self.assertEqual(r.status_code, 200, r.content)
        b = Buyurtma.objects.get(id=r.json()['buyurtma_id'])
        self.assertEqual(b.jami, Decimal('36000'))          # mijoz yuborgan narx=1 e'tiborsiz
        self.assertEqual(b.distribyutor, self.dist)

    def test_begona_katalog_yoki_dokon_mahsuloti_rad(self):
        for m in (self.raqib_tovar, self.dokon_tovar):
            r = self._buyurtma_ber([{'id': m.id, 'soni': 1}])
            self.assertEqual(r.status_code, 404)
        self.assertFalse(Buyurtma.objects.exists())

    def test_nan_soni_500_bermaydi(self):
        for yomon in ('NaN', 'Infinity', '1e999999', 'abc'):
            r = self._buyurtma_ber([{'id': self.choy.id, 'soni': yomon}])
            self.assertEqual(r.status_code, 400, yomon)

    def test_katalog_faqat_dokon_egasiga(self):
        self.client.force_login(self.egasi)
        r = self.client.get(f'/order/buyurtma/katalog/{self.dist.id}/')
        nomlar = [m['nomi'] for m in r.json()['mahsulotlar']]
        self.assertEqual(nomlar, ['Choy 100g'])
        self.client.force_login(self.d2_user)
        self.assertEqual(self.client.get(f'/order/buyurtma/katalog/{self.dist.id}/').status_code, 403)

    def test_dokon_holatni_oldinga_surolmaydi_faqat_bekor(self):
        b = Buyurtma.objects.get(id=self._buyurtma_ber([{'id': self.choy.id, 'soni': 1}]).json()['buyurtma_id'])
        r = _post(self.client, f'/order/buyurtma/{b.id}/holat/', {'holat': 'qabul_qilindi'})
        self.assertEqual(r.status_code, 403)
        r = _post(self.client, f'/order/buyurtma/{b.id}/holat/', {'holat': 'bekor'})
        self.assertEqual(r.status_code, 200)

    # ── to'liq zanjir ──
    def test_toliq_zanjir_buyurtma_jonatma_qabul_qarz_tolov(self):
        bid = self._buyurtma_ber([{'id': self.choy.id, 'soni': 10}]).json()['buyurtma_id']
        r = self._jonat({'buyurtma_id': bid, 'mahsulotlar': [{'id': self.choy.id, 'soni': '10'}]})
        self.assertEqual(r.status_code, 200, r.content)
        j = Jonatma.objects.get(id=r.json()['jonatma_id'])
        self.assertEqual(j.manzil_dokon, self.dokon)      # manzil buyurtmadan
        self.assertEqual(j.buyurtma_id, bid)
        self.assertEqual(Buyurtma.objects.get(id=bid).holat, 'tayyorlanmoqda')
        self.choy.refresh_from_db()
        self.assertEqual(self.choy.soni, Decimal('90'))   # distribyutor omboridan chiqdi

        # Begona do'kon barkodni bilsa ham qabul qila olmaydi
        self.assertEqual(self._qabul(self.begona, j.barkod).status_code, 403)

        r = self._qabul(self.egasi, j.barkod)
        self.assertEqual(r.status_code, 200, r.content)
        m = Mahsulot.objects.get(dokon=self.dokon, barkod='4780001')
        self.assertEqual(m.soni, Decimal('10'))
        self.assertEqual(m.sotib_olish_narxi, Decimal('12000'))
        self.assertEqual(Buyurtma.objects.get(id=bid).holat, 'yetkazildi')

        # Qarz = 120 000; to'lov qisman
        self.assertEqual(hisob.dokon_balansi(self.dist, self.dokon)['qarz'], Decimal('120000'))
        self.client.force_login(self.d_user)
        r = _post(self.client, f'/distribyutor/hisob/{self.dokon.id}/tolov/', {'summa': '50 000', 'tolov_turi': 'naqd'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(hisob.dokon_balansi(self.dist, self.dokon)['qarz'], Decimal('70000'))
        sverka = hisob.akt_sverka(self.dist, self.dokon)
        self.assertEqual(sverka[-1]['qoldiq'], Decimal('70000'))

        # Do'kon o'z hisobini ko'radi
        self.client.force_login(self.egasi)
        r = self.client.get('/order/distribyutor-hisob/')
        self.assertContains(r, 'Ulgurji MCHJ')

    def test_jonatma_faqat_mijoz_dokonga(self):
        # Hech qanday aloqasi yo'q do'konga jo'natib bo'lmaydi
        r = self._jonat({'dokon_id': self.begona_dokon.id, 'mahsulotlar': [{'id': self.choy.id, 'soni': 1}]})
        self.assertEqual(r.status_code, 404)
        # Manzilsiz jo'natma ham yo'q
        r = self._jonat({'mahsulotlar': [{'id': self.choy.id, 'soni': 1}]})
        self.assertEqual(r.status_code, 400)
        self.choy.refresh_from_db()
        self.assertEqual(self.choy.soni, Decimal('100'))

    def test_manzilsiz_jonatmani_hech_kim_qabul_qilolmaydi(self):
        j = Jonatma.objects.create(distribyutor=self.dist, manzil_txt="Chorsu, 5-qator")
        JonatmaMahsulot.objects.create(jonatma=j, mahsulot_nomi='Choy', soni=1, narx=Decimal('1'))
        self.assertEqual(self._qabul(self.egasi, j.barkod).status_code, 403)
        self.assertFalse(Mahsulot.objects.filter(dokon=self.dokon).exists())

    def test_tolov_himoyasi(self):
        self.client.force_login(self.d_user)
        # Aloqasi yo'q do'kon
        r = _post(self.client, f'/distribyutor/hisob/{self.begona_dokon.id}/tolov/', {'summa': 1000})
        self.assertEqual(r.status_code, 403)
        # Noto'g'ri summalar
        Buyurtma.objects.create(dokon=self.dokon, distribyutor=self.dist)
        for yomon in ('NaN', '-5', '0', 'abc', 'Infinity'):
            r = _post(self.client, f'/distribyutor/hisob/{self.dokon.id}/tolov/', {'summa': yomon})
            self.assertEqual(r.status_code, 400, yomon)
        # Do'kon egasi to'lov yoza olmaydi (faqat ko'radi)
        self.client.force_login(self.egasi)
        r = _post(self.client, f'/distribyutor/hisob/{self.dokon.id}/tolov/', {'summa': 1000})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(DistribyutorTolov.objects.exists())

    def test_birlik_oq_royxat(self):
        bid = self._buyurtma_ber([{'id': self.choy.id, 'soni': 1}]).json()['buyurtma_id']
        r = self._jonat({'buyurtma_id': bid, 'mahsulotlar': [
            {'id': self.choy.id, 'soni': 1, 'birlik': "x');alert(1)//"}]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(JonatmaMahsulot.objects.get().birlik, 'dona')


class XavfsizlikQoshimchaTest(TestCase):

    def setUp(self):
        self.egasi = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi='D')

    def test_media_yopiq_papka_aylanib_otilmaydi(self):
        for yol in ('/media/distribyutor_hujjatlar/a.jpg', '/media//distribyutor_hujjatlar/a.jpg',
                    '/media/./distribyutor_hujjatlar/a.jpg', '/media/x/../distribyutor_hujjatlar/a.jpg',
                    '/media/Distribyutor_Hujjatlar/a.jpg', '/media/zavod_hujjatlar/a.jpg',
                    '/media/../settings.py'):
            self.assertEqual(self.client.get(yol).status_code, 404, yol)

    def test_logout_faqat_post(self):
        self.client.force_login(self.egasi)
        self.client.get('/user/logout/')
        self.assertIn('_auth_user_id', self.client.session)
        self.client.post('/user/logout/')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_api_404_json(self):
        r = self.client.get('/api/bunday-yol-yoq/')
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r['Content-Type'], 'application/json')
        self.assertFalse(r.json()['success'])

    def test_html_404_chiroyli_sahifa(self):
        r = self.client.get('/bunday-sahifa-yoq/')
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, 'Sahifa topilmadi', status_code=404)

    def test_bot_faqat_dokon_egasiga(self):
        from users.management.commands.telegram_bot import dokon_aniqla
        from users.models import SotuvchiProfil
        sot = CustomUser.objects.create_user('sot', password='parol12345', rol='sotuvchi', tasdiqlangan=True)
        SotuvchiProfil.objects.create(foydalanuvchi=sot, dokon=self.egasi.dokon_profil, sorov_holati='tasdiqlangan')
        self.assertIsNone(dokon_aniqla(sot))
        self.assertIsNotNone(dokon_aniqla(self.egasi))

    def test_api_login_bloklanadi(self):
        for _ in range(7):
            self.client.post('/api/auth/login/', {'username': 'egasi', 'password': 'xato'})
        # To'g'ri parol bilan ham — blok muddati tugaguncha kirib bo'lmaydi
        r = self.client.post('/api/auth/login/', {'username': 'egasi', 'password': 'parol12345'})
        self.assertIn(r.status_code, (429,))


class KorikTuzatishlariTest(DistribyutorOqimTest):
    """Kod ko'rigidan keyingi tuzatishlar."""

    def test_bir_buyurtmaga_ikki_jonatma_yoq(self):
        bid = self._buyurtma_ber([{'id': self.choy.id, 'soni': 2}]).json()['buyurtma_id']
        data = {'buyurtma_id': bid, 'mahsulotlar': [{'id': self.choy.id, 'soni': 2}]}
        self.assertEqual(self._jonat(data).status_code, 200)
        self.assertEqual(self._jonat(data).status_code, 409)
        self.choy.refresh_from_db()
        self.assertEqual(self.choy.soni, Decimal('98'))

    def test_raqam_bolmagan_id_500_bermaydi(self):
        self.assertEqual(self._jonat({'buyurtma_id': 'abc', 'mahsulotlar': [{'id': 'x', 'soni': 1}]}).status_code, 404)
        self.assertEqual(self._jonat({'dokon_id': [1], 'mahsulotlar': [{'id': self.choy.id, 'soni': 1}]}).status_code, 404)
        self.assertEqual(self._jonat([1, 2]).status_code, 400)
        self.client.force_login(self.d_user)
        self.assertIn(self.client.get('/distribyutor/jonatish/?buyurtma=abc').status_code, (200,))
        r = self._buyurtma_ber([{'id': 'abc', 'soni': 1}])
        self.assertEqual(r.status_code, 404)
        self.client.force_login(self.egasi)
        r = _post(self.client, '/order/buyurtma/yuborish/', {'distribyutor_id': 'x', 'mahsulotlar': [{'nomi': 'a'}]})
        self.assertEqual(r.status_code, 404)

    def test_akt_sverka_qabul_sanasi_boyicha(self):
        bid = self._buyurtma_ber([{'id': self.choy.id, 'soni': 1}]).json()['buyurtma_id']
        j = Jonatma.objects.get(id=self._jonat({'buyurtma_id': bid, 'mahsulotlar': [{'id': self.choy.id, 'soni': 1}]}).json()['jonatma_id'])
        self._qabul(self.egasi, j.barkod)
        j.refresh_from_db()
        self.assertIsNotNone(j.qabul_sana)



class LoginBlokTest(TestCase):

    def setUp(self):
        CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')

    def test_hujumchi_egasini_qulflay_olmaydi(self):
        from users.services import login_xato_qayd, login_bloklangan
        for i in range(40):                      # turli "IP"lardan hisobga hujum
            login_xato_qayd(f'10.0.0.{i}', 'egasi')
        login_xato_qayd('10.0.0.1', 'egasi')     # shu manba 2-marta xato qildi
        self.assertTrue(login_bloklangan('10.0.0.1', 'egasi'))      # hujumchi manbasi — blok
        self.assertFalse(login_bloklangan('192.168.1.5', 'egasi'))  # egasining toza qurilmasi — ochiq


class QabulVaHaydovchiTest(DistribyutorOqimTest):
    """Qisman qabul, blok->dona, haydovchi to'lovi va kassaga topshirish."""

    def _blok_jonatma(self, soni=10):
        self.cola = Mahsulot.objects.create(nomi='Cola 1.5L', narx=Decimal('54000'), soni=Decimal('100'),
                                            distribyutor=self.dist, birlik='blok', qadoqdagi_soni=6,
                                            barkod='4780009998887')
        bid = self._buyurtma_ber([{'id': self.cola.id, 'soni': soni}]).json()['buyurtma_id']
        r = self._jonat({'buyurtma_id': bid, 'mahsulotlar': [{'id': self.cola.id, 'soni': soni, 'birlik': 'blok'}]})
        return Jonatma.objects.get(id=r.json()['jonatma_id'])

    def test_blok_donaga_aylanadi_va_mavjud_birlik_buzilmaydi(self):
        m = Mahsulot.objects.create(dokon=self.dokon, nomi='Cola 1.5L', barkod='4780009998887',
                                    birlik='dona', soni=Decimal('30'), narx=Decimal('11000'),
                                    sotib_olish_narxi=Decimal('9000'))
        j = self._blok_jonatma(10)
        self.assertEqual(self._qabul(self.egasi, j.barkod).status_code, 200)
        m.refresh_from_db()
        self.assertEqual((m.birlik, m.soni, m.sotib_olish_narxi), ('dona', Decimal('90'), Decimal('9000')))
        self.assertEqual(m.narx, Decimal('11000'))       # sotuv narxi tegilmaydi

    def test_qarzga_qabuldan_keyin_onlayn_tolash_tugmasi(self):
        from django.test import override_settings
        from .models import OnlaynTolovSozlama
        j = self._blok_jonatma(2)
        OnlaynTolovSozlama.objects.create(distribyutor=self.dist, payme_merchant_id='5e730e8e0b852a417aa49ceb',
                                          payme_kalit='payme_x')
        with override_settings(ONLAYN_TOLOV=True):
            r = self._qabul(self.egasi, j.barkod)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['tolov_url'], f'/order/distribyutor-hisob/?d={self.dist.id}')
        j2 = self._blok_jonatma(1)
        with override_settings(ONLAYN_TOLOV=False):
            r = self._qabul(self.egasi, j2.barkod)                                 # bayroq o'chiq — tugma yo'q
        self.assertEqual(r.json()['tolov_url'], '')

    def test_qisman_qabul_qarz_va_qaytish(self):
        j = self._blok_jonatma(10)
        jm = j.mahsulotlar.get()
        self.client.force_login(self.egasi)
        r = _post(self.client, '/product/mahsulot/jonatma-qabul/korish/', {'barkod': j.barkod})
        self.assertEqual(r.json()['jonatma']['qatorlar'][0]['qadoq'], 6)
        r = _post(self.client, '/product/mahsulot/jonatma-qabul/action/',
                  {'barkod': j.barkod, 'qatorlar': {str(jm.id): '8'}})     # 2 blok kam/brak
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(hisob.dokon_balansi(self.dist, self.dokon)['qarz'], Decimal('432000'))  # 8 × 54 000
        self.cola.refresh_from_db()
        self.assertEqual(self.cola.soni, Decimal('92'))   # 100 − 10 + 2 qaytdi
        yangi = Mahsulot.objects.get(dokon=self.dokon, barkod='4780009998887')
        self.assertEqual((yangi.soni, yangi.birlik), (Decimal('48'), 'dona'))
        self.assertTrue(r.json()['narx_kerak'])           # yangi tovarga narx qo'yish so'raladi

    def test_notogri_son_qabulni_buzmaydi(self):
        j = self._blok_jonatma(5)
        jm = j.mahsulotlar.get()
        self.client.force_login(self.egasi)
        r = _post(self.client, '/product/mahsulot/jonatma-qabul/action/',
                  {'barkod': j.barkod, 'qatorlar': {str(jm.id): 'NaN'}})
        self.assertEqual(r.status_code, 400)
        j.refresh_from_db()
        self.assertFalse(j.dokon_qabul)                   # claim bo'lmadi — qayta urinsa bo'ladi

    def test_haydovchi_tolov_va_kassaga_topshirish(self):
        from users.models import YetkazibBeruvchiProfil
        from .models import YetkazuvchiSorov
        hu = CustomUser.objects.create_user('haydovchi', password='parol12345', rol='yetkazib_beruvchi')
        h = YetkazibBeruvchiProfil.objects.create(foydalanuvchi=hu)
        YetkazuvchiSorov.objects.create(yetkazuvchi=h, distribyutor=self.dist, holat='qabul_qilindi')
        j = self._blok_jonatma(2)
        Jonatma.objects.filter(id=j.id).update(yetkazuvchi=h, holat='yetkazildi')
        self.client.force_login(hu)
        r = _post(self.client, f'/delivery_person/tolov/{j.id}/', {'summa': '100000', 'tolov_turi': 'naqd'})
        self.assertEqual(r.status_code, 200, r.content)
        t = DistribyutorTolov.objects.get()
        self.assertFalse(t.topshirildi)
        # begona haydovchi yozolmaydi
        bu = CustomUser.objects.create_user('begona_h', password='parol12345', rol='yetkazib_beruvchi')
        YetkazibBeruvchiProfil.objects.create(foydalanuvchi=bu)
        self.client.force_login(bu)
        self.assertEqual(_post(self.client, f'/delivery_person/tolov/{j.id}/', {'summa': '5'}).status_code, 404)
        # distribyutor kassada ko'radi va qabul qiladi
        self.client.force_login(self.d_user)
        self.assertContains(self.client.get('/distribyutor/haydovchi-kassa/'), '100 000')
        r = _post(self.client, f'/distribyutor/haydovchi-kassa/{hu.id}/topshirdi/', {})
        self.assertEqual(r.json()['soni'], 1)
        t.refresh_from_db()
        self.assertTrue(t.topshirildi)

    def test_haydovchi_tolovi_xatodan_keyin_qayta_yuborilsa_yoqolmaydi(self):
        """Oflayn navbat: birinchi urinish xato (summa noto'g'ri) — keyin o'sha uuid bilan to'g'ri yuborilsa yoziladi;
        muvaffaqiyatdan keyin takror yuborilsa ikkinchi marta yozilmaydi."""
        from django.core.cache import cache
        from users.models import YetkazibBeruvchiProfil
        from .models import YetkazuvchiSorov
        cache.clear()
        hu = CustomUser.objects.create_user('haydovchi3', password='parol12345', rol='yetkazib_beruvchi')
        h = YetkazibBeruvchiProfil.objects.create(foydalanuvchi=hu)
        YetkazuvchiSorov.objects.create(yetkazuvchi=h, distribyutor=self.dist, holat='qabul_qilindi')
        j = self._blok_jonatma(2)
        Jonatma.objects.filter(id=j.id).update(yetkazuvchi=h, holat='yetkazildi')
        self.client.force_login(hu)
        url = f'/delivery_person/tolov/{j.id}/'
        r = _post(self.client, url, {'summa': 'abc', 'tolov_turi': 'naqd', 'uuid': 'u-1'})
        self.assertEqual(r.status_code, 400, r.content)
        r = _post(self.client, url, {'summa': '100000', 'tolov_turi': 'naqd', 'uuid': 'u-1'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn('takror', r.json())
        r = _post(self.client, url, {'summa': '100000', 'tolov_turi': 'naqd', 'uuid': 'u-1'})
        self.assertTrue(r.json().get('takror'))
        self.assertEqual(DistribyutorTolov.objects.count(), 1)

    def test_haydovchi_otkazmasi_distribyutor_tasdiqlaguncha_ochiq(self):
        """Haydovchi naqd olib "o'tkazma" deb yozsa ham — to'lov distribyutor tasdiqlaguncha uning zimmasida."""
        from users.models import YetkazibBeruvchiProfil
        from .models import YetkazuvchiSorov
        hu = CustomUser.objects.create_user('haydovchi2', password='parol12345', rol='yetkazib_beruvchi')
        h = YetkazibBeruvchiProfil.objects.create(foydalanuvchi=hu)
        YetkazuvchiSorov.objects.create(yetkazuvchi=h, distribyutor=self.dist, holat='qabul_qilindi')
        j = self._blok_jonatma(2)
        Jonatma.objects.filter(id=j.id).update(yetkazuvchi=h, holat='yetkazildi')
        self.client.force_login(hu)
        r = _post(self.client, f'/delivery_person/tolov/{j.id}/', {'summa': '100000', 'tolov_turi': 'otkazma'})
        self.assertEqual(r.status_code, 200, r.content)
        t = DistribyutorTolov.objects.get()
        self.assertEqual(t.tolov_turi, 'otkazma')
        self.assertFalse(t.topshirildi)
        self.client.force_login(self.d_user)
        sahifa = self.client.get('/distribyutor/haydovchi-kassa/')
        self.assertContains(sahifa, '100 000')
        self.assertContains(sahifa, "Bank o&#x27;tkazmasi")


class NasiyaShartTest(TestCase):
    """Nasiya limiti, to'lov muddati (FIFO) va jo'natishda ogohlantirish."""

    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        self.egasi = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi='D')
        self.du = CustomUser.objects.create_user('dist', password='parol12345', rol='distribyutor')
        self.dist = DistribyutorProfil.objects.create(foydalanuvchi=self.du, kompaniya_nomi='Ulgurji')
        self.choy = Mahsulot.objects.create(nomi='Choy', narx=Decimal('10000'), soni=Decimal('100'),
                                            distribyutor=self.dist, barkod='4780055')
        self.haydovchi = _haydovchi(self.dist)
        hozir = timezone.now()
        # 20 kun oldin 100 000, 3 kun oldin 50 000 qabul qilingan
        for kun, summa in ((20, '100000'), (3, '50000')):
            Jonatma.objects.create(distribyutor=self.dist, manzil_dokon=self.dokon, dokon_qabul=True,
                                   jami_summa=Decimal(summa), qabul_sana=hozir - timedelta(days=kun))
        self.timedelta = timedelta

    def test_fifo_muddati_otgan_va_yosh(self):
        hisob.nasiya_shart_saqla(self.dist, self.dokon, '200000', 7)
        h = hisob.qarz_holati(self.dist, self.dokon)
        self.assertEqual((h['qarz'], h['muddati_otgan']), (Decimal('150000'), Decimal('100000')))
        self.assertEqual(h['yosh']['8-30'], Decimal('100000'))
        # 120 000 to'landi — eng eski jo'natma yopiladi, muddati o'tgan qolmaydi
        DistribyutorTolov.objects.create(distribyutor=self.dist, dokon=self.dokon, summa=Decimal('120000'))
        h = hisob.qarz_holati(self.dist, self.dokon)
        self.assertEqual((h['qarz'], h['muddati_otgan']), (Decimal('30000'), Decimal('0')))

    def test_jonatishda_ogohlantirish_va_bloklash(self):
        hisob.nasiya_shart_saqla(self.dist, self.dokon, '160000', 7)
        self.client.force_login(self.du)
        data = _jonatma_data({'dokon_id': self.dokon.id, 'mahsulotlar': [{'id': self.choy.id, 'soni': 2}]},
                            self.haydovchi)
        r = _post(self.client, '/distribyutor/jonatish/yuborish/', data)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(len(r.json()['ogohlantirish']), 2)    # limit + muddati o'tgan
        self.choy.refresh_from_db()
        self.assertEqual(self.choy.soni, Decimal('100'))       # ombor tegilmadi
        r = _post(self.client, '/distribyutor/jonatish/yuborish/', dict(data, majburan=True))
        self.assertEqual(r.status_code, 200)                   # distribyutor tasdiqladi
        # "Bloklash" yoqilsa — majburan ham o'tmaydi
        hisob.nasiya_shart_saqla(self.dist, self.dokon, '160000', 7, bloklash=True)
        r = _post(self.client, '/distribyutor/jonatish/yuborish/', dict(data, majburan=True))
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()['bloklangan'])

    def test_shart_sahifasi_va_endpoint(self):
        self.client.force_login(self.du)
        r = _post(self.client, f'/distribyutor/hisob/{self.dokon.id}/shart/', {'limit': '5 000 000', 'kun': 7})
        self.assertEqual(r.status_code, 200)
        r = self.client.get(f'/distribyutor/hisob/{self.dokon.id}/')
        self.assertContains(r, "Muddati o'tgan qarz")
        self.assertContains(self.client.get('/distribyutor/hisob/'), "Muddati o'tgan")
        r = _post(self.client, f'/distribyutor/hisob/{self.dokon.id}/shart/', {'limit': '-5', 'kun': 7})
        self.assertEqual(r.status_code, 400)


class JonatmaTolovUsuliTest(DistribyutorOqimTest):
    """Jo'natishda yoki yetkazilgandan keyin to'lov: naqd / bank o'tkazmasi / nasiya; birlik katalogdan."""

    def _cola(self):
        return Mahsulot.objects.create(nomi='Cola 1.5L', narx=Decimal('54000'), soni=Decimal('50'),
                                       distribyutor=self.dist, birlik='blok', qadoqdagi_soni=6, barkod='4780009998887')

    def test_birlik_katalogdan_olinadi_va_otkazma_qabulda_yoziladi(self):
        cola = self._cola()
        bid = self._buyurtma_ber([{'id': cola.id, 'soni': 2}]).json()['buyurtma_id']
        r = self._jonat({'buyurtma_id': bid, 'tolov_usuli': 'otkazma',
                         'mahsulotlar': [{'id': cola.id, 'soni': 2, 'birlik': 'kg'}]})   # kg yuborilsa ham — blok
        j = Jonatma.objects.get(id=r.json()['jonatma_id'])
        self.assertEqual((j.tolov_usuli, j.mahsulotlar.get().birlik), ('otkazma', 'blok'))
        self.assertTrue(self.egasi.bildirishnomalar.filter(matn__contains="o'tkazmasi").exists())
        self.assertEqual(self._qabul(self.egasi, j.barkod).status_code, 200)
        t = DistribyutorTolov.objects.get(jonatma=j)
        self.assertEqual((t.summa, t.tolov_turi, t.topshirildi), (Decimal('108000'), 'otkazma', True))
        self.assertEqual(hisob.dokon_balansi(self.dist, self.dokon)['qarz'], Decimal('0'))

    def test_nasiya_qarzda_qoladi_keyin_tolandi_deb_belgilanadi(self):
        cola = self._cola()
        bid = self._buyurtma_ber([{'id': cola.id, 'soni': 1}]).json()['buyurtma_id']
        j = Jonatma.objects.get(id=self._jonat({'buyurtma_id': bid, 'mahsulotlar': [{'id': cola.id, 'soni': 1}]})
                                .json()['jonatma_id'])
        self.assertEqual(j.tolov_usuli, '')
        self._qabul(self.egasi, j.barkod)
        # belgilanmagan — distribyutorga eslatma
        self.assertTrue(self.d_user.bildirishnomalar.filter(matn__contains="To'lov qanday bo'ldi").exists())
        self.assertEqual(hisob.dokon_balansi(self.dist, self.dokon)['qarz'], Decimal('54000'))
        self.client.force_login(self.d_user)
        r = _post(self.client, f'/distribyutor/jonatma/{j.id}/tolov/', {'usul': 'nasiya'})
        self.assertEqual(r.json()['tolov_yozildi'], False)
        r = _post(self.client, f'/distribyutor/jonatma/{j.id}/tolov/', {'usul': 'naqd'})
        self.assertTrue(r.json()['tolov_yozildi'])
        self.assertEqual(hisob.dokon_balansi(self.dist, self.dokon)['qarz'], Decimal('0'))
        # to'lov yozilgandan keyin boshqa turga o'zgartirib bo'lmaydi; begona distribyutor — 404
        self.assertEqual(_post(self.client, f'/distribyutor/jonatma/{j.id}/tolov/', {'usul': 'nasiya'}).status_code, 400)
        self.client.force_login(self.d2_user)
        self.assertEqual(_post(self.client, f'/distribyutor/jonatma/{j.id}/tolov/', {'usul': 'naqd'}).status_code, 404)

    def test_haydovchi_yozgan_tolov_ikki_marta_yozilmaydi(self):
        cola = self._cola()
        bid = self._buyurtma_ber([{'id': cola.id, 'soni': 1}]).json()['buyurtma_id']
        j = Jonatma.objects.get(id=self._jonat({'buyurtma_id': bid, 'tolov_usuli': 'naqd',
                                                'mahsulotlar': [{'id': cola.id, 'soni': 1}]}).json()['jonatma_id'])
        self._qabul(self.egasi, j.barkod)
        self.assertFalse(DistribyutorTolov.objects.get(jonatma=j).topshirildi)   # naqdni haydovchi topshiradi
        self.client.force_login(self.haydovchi.foydalanuvchi)
        r = _post(self.client, f'/delivery_person/tolov/{j.id}/', {'summa': '54000', 'tolov_turi': 'naqd'})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(DistribyutorTolov.objects.filter(jonatma=j).count(), 1)


class PilotKpiTest(DistribyutorOqimTest):
    """Distribyutor pilot ko'rsatkichlari va do'kon tomonida to'lov turi ko'rinishi."""
    _cola = JonatmaTolovUsuliTest._cola

    def test_kpi_va_dokon_tomoni(self):
        cola = self._cola()
        bid = self._buyurtma_ber([{'id': cola.id, 'soni': 2}]).json()['buyurtma_id']
        j = Jonatma.objects.get(id=self._jonat({'buyurtma_id': bid, 'tolov_usuli': 'nasiya',
                                                'mahsulotlar': [{'id': cola.id, 'soni': 2}]}).json()['jonatma_id'])
        # do'kon qabul oynasida to'lov turi ko'rinadi
        self.client.force_login(self.egasi)
        r = _post(self.client, '/product/mahsulot/jonatma-qabul/korish/', {'barkod': j.barkod})
        self.assertEqual(r.json()['jonatma']['tolov_usuli'], 'nasiya')
        jm = j.mahsulotlar.get()
        _post(self.client, '/product/mahsulot/jonatma-qabul/action/', {'barkod': j.barkod, 'qatorlar': {str(jm.id): '1'}})
        self.assertIn('Nasiya', hisob.akt_sverka(self.dist, self.dokon)[0]['nomi'])
        k = hisob.pilot_kpi(self.dist)
        self.assertEqual((k['jonatma_soni'], k['qisman'], k['aniqlik']), (1, 1, 0))
        self.assertEqual(k['jami_qarz'], Decimal('54000'))
        self.assertEqual(k['dso'], 30)                    # butun davr sotuvi hali qarzda
        self.assertEqual(k['faol_dokon'], 1)
        self.client.force_login(self.d_user)
        self.assertContains(self.client.get('/distribyutor/analitika/'), 'Pilot ko')


class BuyurtmaHolatQoldaTest(DistribyutorOqimTest):
    """"Yo'lda"/"Yetkazildi" qo'lda qo'yilmaydi — faqat jo'natma orqali (aks holda ombor va qarz chetlab o'tiladi)."""

    def test_qolda_yetkazildi_taqiqlangan(self):
        bid = self._buyurtma_ber([{'id': self.choy.id, 'soni': 2}]).json()['buyurtma_id']
        self.client.force_login(self.d_user)
        self.assertEqual(_post(self.client, f'/order/buyurtma/{bid}/holat/', {'holat': 'qabul_qilindi'}).status_code, 200)
        self.assertEqual(_post(self.client, f'/order/buyurtma/{bid}/holat/', {'holat': 'tayyorlanmoqda'}).status_code, 200)
        self.assertEqual(_post(self.client, f'/order/buyurtma/{bid}/holat/', {'holat': 'yolda'}).status_code, 400)
        r = self.client.get('/order/buyurtma/')
        self.assertContains(r, f'/distribyutor/jonatish/?buyurtma={bid}')
        self.assertNotContains(r, "'yetkazildi')")

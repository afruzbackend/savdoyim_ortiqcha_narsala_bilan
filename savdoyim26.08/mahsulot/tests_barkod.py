"""Barkod bazasi: fayl <-> baza, tozalash, aqlli qidiruv, skaner ma'lumoti, faqat admin boshqaruvi."""
import json
import os
import shutil
import tempfile
from decimal import Decimal
from io import BytesIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from kassa.models import Smena
from users.models import CustomUser, DokonEgasiProfil, DistribyutorProfil
from .barkod_baza import (aqlli_qidiruv, barkod_malumot, bazaga_yukla, ean_togri, faylga_yoz, katalogga_organ,
                          nomdan_hajmni_ol, qatorlarni_oqi, qidiruv_norm, tozala)
from .models import BarkodKatalog, Mahsulot, hajm_ajrat

A, B, C = '4780001000013', '4780001000020', '5000159404013'   # nazorat raqami to'g'ri EAN-13


def _jpg(nom='r.jpg'):
    from PIL import Image
    b = BytesIO()
    Image.new('RGB', (16, 16), (240, 124, 30)).save(b, 'JPEG')
    return SimpleUploadedFile(nom, b.getvalue(), content_type='image/jpeg')


class _Media(TestCase):

    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.ovr = override_settings(MEDIA_ROOT=self.media)
        self.ovr.enable()

    def tearDown(self):
        self.ovr.disable()
        shutil.rmtree(self.media, ignore_errors=True)


class BarkodBazaTest(_Media):

    def test_hajm_nomdan_ajratiladi(self):
        self.assertEqual(hajm_ajrat('Pepsi 0.5 L'), '0.5 L')
        self.assertEqual(hajm_ajrat('Suv 1,5 L (blok 6 ta)'), '1.5 L')
        self.assertEqual(hajm_ajrat('Non'), '')
        self.assertEqual(nomdan_hajmni_ol('Mamba 100g 100 g', '100 g'), 'Mamba')
        self.assertEqual(nomdan_hajmni_ol('Sut 3.2% 1 L', '1 L'), 'Sut 3.2%')
        self.assertEqual(nomdan_hajmni_ol('Pepsi 0.5 L', ''), 'Pepsi 0.5 L')   # hajm ustuni bo'sh — tegilmaydi

    def test_ean_nazorat_raqami(self):
        self.assertTrue(ean_togri(A))
        self.assertFalse(ean_togri('4780001000014'))     # nazorat raqami xato
        self.assertFalse(ean_togri('4780001'))           # uzunlik
        self.assertFalse(ean_togri('2000000088185'))     # 2x — do'kon ichki kodi
        self.assertTrue(ean_togri('46202659'))           # EAN-8

    def test_fayl_yuklash_va_saqlash(self):
        papka = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(papka, 'rasmlar'))
            with open(os.path.join(papka, 'rasmlar', f'{A}.jpg'), 'wb') as f:
                f.write(_jpg().read())
            matn = (f"barkod;nomi;hajm;birlik;kategoriya;rasm\n{A};Sut;1 L;dona;sut;{A}.jpg\n{B}.0;Tuz;;kg;;\n"
                    f";Bo'sh;;;;\n4780001;Yaroqsiz;;;;\n{C};Snickers;;;;\n")
            qatorlar = qatorlarni_oqi('b.csv', matn.encode('utf-8-sig'))
            self.assertEqual([q['barkod'] for q in qatorlar], [A, B, '4780001', C])   # .0 kesildi, bo'shi tashlandi
            n = bazaga_yukla(qatorlar, rasmlar_papka=os.path.join(papka, 'rasmlar'))
            self.assertEqual(n['qoshildi'], 3)                       # yaroqsiz kirmadi; chet el (import) kodi kiradi
            self.assertFalse(BarkodKatalog.objects.filter(barkod='4780001').exists())
            sut = BarkodKatalog.objects.get(barkod=A)
            self.assertEqual((sut.hajm, sut.kategoriya), ('1 L', 'sut'))
            self.assertTrue(sut.rasm.name)
            # Qayta yuklash (ustidan=False) — mavjud nom buzilmaydi
            bazaga_yukla([{'barkod': A, 'nomi': 'Boshqa nom'}])
            self.assertEqual(BarkodKatalog.objects.get(barkod=A).nomi, 'Sut')
            bazaga_yukla([{'barkod': A, 'nomi': 'Sut 3.2%'}], ustidan=True)
            self.assertEqual(BarkodKatalog.objects.get(barkod=A).nomi, 'Sut 3.2%')
            # Bazadan faylga — rasm ham papkaga chiqadi
            yol = os.path.join(papka, 'chiqish.csv')
            self.assertEqual(faylga_yoz(yol, os.path.join(papka, 'chiq_rasm')), 3)
            matn = open(yol, encoding='utf-8-sig').read()
            # Import qilingan rasm saqlashda WebP'ga siqiladi
            self.assertIn(f'{A};Sut 3.2%;1 L;dona;sut;{A}.webp', matn)
            self.assertTrue(os.path.exists(os.path.join(papka, 'chiq_rasm', f'{A}.webp')))
        finally:
            shutil.rmtree(papka, ignore_errors=True)

    def test_tozalash(self):
        admin = CustomUser.objects.create_user('admin', password='x', is_staff=True)
        BarkodKatalog.objects.create(barkod='4780000000011', nomi='Sut 2.5% 1 L')               # sinov akkaunti
        BarkodKatalog.objects.create(barkod='2000000088185', nomi='Chipsella')                 # do'kon ichki kodi
        BarkodKatalog.objects.create(barkod='4780001000014', nomi='Xato nazorat')
        BarkodKatalog.objects.create(barkod=C, nomi='Snickers')                                # import — qoladi
        BarkodKatalog.objects.create(barkod='5449000054227', nomi='Admin cola', qoshgan=admin)  # admin — qoladi
        BarkodKatalog.objects.create(barkod='12345', nomi='Admin kodi', qoshgan=admin)         # admin — tegilmaydi
        BarkodKatalog.objects.create(barkod=A, nomi='Milka 100 g', hajm='100 g', kategoriya='sut')
        BarkodKatalog.objects.create(barkod=B, nomi='Nesquik Shokolad', hajm='1 L', kategoriya='ichimliklar')
        n = tozala()
        self.assertEqual(n['ochirildi'], 3)
        self.assertEqual(set(BarkodKatalog.objects.values_list('barkod', flat=True)),
                         {'12345', '5449000054227', A, B, C})
        milka = BarkodKatalog.objects.get(barkod=A)
        self.assertEqual((milka.nomi, milka.kategoriya), ('Milka', 'shirinlik'))   # shokolad sut emas
        self.assertEqual(BarkodKatalog.objects.get(barkod=B).kategoriya, 'ichimliklar')   # 1 L — ichimlik qoladi

    def test_faqat_admin_bazani_boyitadi(self):
        self.assertFalse(barkod_malumot('999')['topildi'])
        dokonchi = CustomUser.objects.create_user('d', password='x', rol='dokon_egasi')
        self.assertIsNone(katalogga_organ(A, 'Choy', 'choy_qahva', user=dokonchi))
        self.assertIsNone(katalogga_organ(A, 'Choy'))
        self.assertFalse(BarkodKatalog.objects.exists())
        admin = CustomUser.objects.create_user('admin', password='x', is_staff=True)
        katalogga_organ(A, 'Choy', 'choy_qahva', birlik='dona', user=admin)
        d = barkod_malumot(A)
        self.assertEqual((d['nomi'], d['manba']), ('Choy', 'katalog'))

    def test_dokonlardagi_yangi_barkodlar_taklif_qilinadi(self):
        """Do'konlar qo'shgan yaroqli global kodli tovar (bazada yo'q, import ham) admin'ga taklif bo'ladi;
        bazada bori va nazorat raqami xato kod — yo'q. Ikki do'konda uchragani birinchi."""
        from .barkod_baza import dokonlardagi_yangi
        d1 = DokonEgasiProfil.objects.create(
            foydalanuvchi=CustomUser.objects.create_user('d1', password='x', rol='dokon_egasi'), dokon_nomi='D1')
        d2 = DokonEgasiProfil.objects.create(
            foydalanuvchi=CustomUser.objects.create_user('d2', password='x', rol='dokon_egasi'), dokon_nomi='D2')
        for d, nomi, kod in ((d1, 'Choy 100 g', A), (d2, 'Choy 100 g', A), (d1, 'Kola 1 L', B),
                             (d1, 'Pepsi', C), (d1, 'Xato kod', '4780001000014'), (d2, 'Bazada bor', '4780000000021')):
            Mahsulot.objects.create(dokon=d, nomi=nomi, narx=1000, soni=1, barkod=kod)
        BarkodKatalog.objects.create(barkod='4780000000021', nomi='Bazada bor')
        t = dokonlardagi_yangi()
        self.assertEqual([x['barkod'] for x in t], [A, B, C])
        self.assertEqual((t[0]['nomi'], t[0]['hajm'], t[0]['dokonlar']), ('Choy', '100 g', 2))
        self.client.force_login(CustomUser.objects.create_user('adm', password='x', is_staff=True))
        self.assertContains(self.client.get('/product/barkodlar/'), "Do'konlarda bor, bazada yo'q")

    def test_yangi_mahsulotga_rasm_bazadan_qoyiladi(self):
        k = BarkodKatalog.objects.create(barkod=A, nomi='Kola', rasm=_jpg())
        u = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        DokonEgasiProfil.objects.create(foydalanuvchi=u, dokon_nomi='D')
        self.client.force_login(u)
        r = self.client.post('/product/mahsulot/qoshish/', {'nomi': 'Kola', 'narx': '5000', 'birlik': 'dona',
                                                           'soni': '3', 'barkod': A})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Mahsulot.objects.get(barkod=A).rasm.name, k.rasm.name)

    def test_dokon_mahsuloti_bazaga_tushmaydi(self):
        """Do'kon qo'shgan mahsulot (nomi, rasmi) boshqa do'konlarning skaneriga chiqmaydi — bazani admin yuritadi."""
        u = CustomUser.objects.create_user('egasi', password='parol12345', rol='dokon_egasi')
        DokonEgasiProfil.objects.create(foydalanuvchi=u, dokon_nomi='D')
        self.client.force_login(u)
        self.client.post('/product/mahsulot/qoshish/', {'nomi': 'Fanta 1 L', 'narx': '9000', 'birlik': 'dona',
                                                       'soni': '1', 'barkod': B, 'rasm': _jpg()})
        self.assertTrue(Mahsulot.objects.filter(barkod=B).exists())
        self.assertFalse(BarkodKatalog.objects.filter(barkod=B).exists())
        self.assertFalse(barkod_malumot(B)['topildi'])

    def test_aqlli_qidiruv(self):
        BarkodKatalog.objects.create(barkod=A, nomi='Pepsi', hajm='0.5 L', kategoriya='ichimliklar')
        BarkodKatalog.objects.create(barkod=B, nomi='Coca-Cola', hajm='1.5 L', kategoriya='ichimliklar')
        BarkodKatalog.objects.create(barkod=C, nomi="Tog'  suti", hajm='1 L', kategoriya='sut')
        qs = BarkodKatalog.objects.all()

        def nomlar(q):
            return [k.nomi for k in aqlli_qidiruv(qs, q)]
        self.assertEqual(qidiruv_norm('Тоғ сути 1,5л'), 'tog suti 1.5 l')
        self.assertEqual(nomlar('пепси'), ['Pepsi'])                 # kirill
        self.assertEqual(nomlar('0,5 pepsi'), ['Pepsi'])             # tartib, vergul
        self.assertEqual(nomlar('pesi'), ['Pepsi'])                  # bitta harf xatosi
        self.assertEqual(nomlar('togʻ suti'), ["Tog'  suti"])        # oʻ = o'
        self.assertEqual(nomlar('cola 1.5'), ['Coca-Cola'])
        self.assertEqual(nomlar('ichimlik'), ['Coca-Cola', 'Pepsi'])  # kategoriya nomi bo'yicha
        self.assertEqual(nomlar('4780001'), ['Coca-Cola', 'Pepsi'])   # barkod boshi
        self.assertEqual(nomlar('fanta'), [])


class BarkodSahifaTest(_Media):

    def setUp(self):
        super().setUp()
        self.admin = CustomUser.objects.create_user('admin', password='parol12345', is_staff=True)
        self.dist = CustomUser.objects.create_user('dist', password='parol12345', rol='distribyutor')
        DistribyutorProfil.objects.create(foydalanuvchi=self.dist, kompaniya_nomi='A')

    def _saqla(self, **kw):
        return self.client.post('/product/barkodlar/', dict({'amal': 'saqla'}, **kw))

    def test_faqat_admin_ochadi(self):
        for rol in ('dokon_egasi', 'sotuvchi', 'mijoz', 'zavod'):
            self.client.force_login(CustomUser.objects.create_user(rol, password='parol12345', rol=rol))
            self.assertEqual(self.client.get('/product/barkodlar/').status_code, 302, rol)
            self.assertEqual(self.client.get('/product/barkodlar/eksport/').status_code, 302, rol)
        self.client.force_login(self.dist)
        self.assertEqual(self._saqla(barkod=A, nomi='Buzish').status_code, 302)
        self.assertFalse(BarkodKatalog.objects.exists())

    def test_admin_qoshadi_tahrirlaydi_ochiradi(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get('/product/barkodlar/?q=sharbat').status_code, 200)
        r = self._saqla(barkod=A, nomi='Sharbat 1 L', hajm='1 L', birlik='dona', kategoriya='ichimliklar', rasm=_jpg())
        self.assertTrue(r.json()['yangi'])
        k = BarkodKatalog.objects.get(barkod=A)
        self.assertEqual((k.nomi, k.hajm, k.qoshgan_id), ('Sharbat', '1 L', self.admin.id))   # hajm nomda takrorlanmaydi
        self.assertTrue(k.rasm.name)
        self._saqla(barkod=A, nomi='Sharbat olma', hajm='0.5 L', kategoriya='ichimliklar')
        k.refresh_from_db()
        self.assertEqual((k.nomi, k.hajm), ('Sharbat olma', '0.5 L'))
        self.assertTrue(self._saqla(barkod='4780001', nomi='X').json()['ogohlantirish'])
        self.assertEqual(self.client.post('/product/barkodlar/', {'amal': 'ochir', 'barkod': A}).status_code, 200)
        self.assertFalse(BarkodKatalog.objects.filter(barkod=A).exists())

    def test_import_va_eksport(self):
        self.client.force_login(self.admin)
        f = SimpleUploadedFile('b.csv', f"barkod;nomi;hajm\n{B};Guruch;1 kg\n".encode('utf-8'), content_type='text/csv')
        self.client.post('/product/barkodlar/', {'amal': 'import', 'fayl': f})
        self.assertEqual(BarkodKatalog.objects.get(barkod=B).hajm, '1 kg')
        r = self.client.get('/product/barkodlar/eksport/')
        self.assertIn(f'{B};Guruch;1 kg', r.content.decode('utf-8-sig'))

    def test_open_food_facts_faqat_taklif(self):
        """Tashqi bazada topilgan tovar skanerga taklif sifatida chiqadi, lekin bazaga o'zi yozilmaydi."""
        javob = mock.Mock()
        javob.json.return_value = {'status': 1, 'product': {'product_name': 'Snickers', 'quantity': '50 g'}}
        self.client.force_login(self.dist)
        with mock.patch('requests.get', return_value=javob):
            d = self.client.get(f'/product/mahsulot/barkod-info/?barkod={C}').json()
        self.assertEqual((d['nomi'], d['hajm'], d['manba']), ('Snickers', '50 g', 'openfoodfacts'))
        self.assertFalse(BarkodKatalog.objects.exists())


class KassaSkanKatalogTest(TestCase):
    """Do'konda yo'q, lekin admin bazasida bor barkod skanerlansa — kassa nima ekanini aytadi."""

    def test_kassada_bazadagi_nom_chiqadi(self):
        u = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi')
        dokon = DokonEgasiProfil.objects.create(foydalanuvchi=u, dokon_nomi='D')
        Smena.objects.create(dokon=dokon, sotuvchi=u, holat='ochiq')
        BarkodKatalog.objects.create(barkod=A, nomi='Pepsi', hajm='0.5 L')
        self.client.force_login(u)
        r = self.client.post('/checkout/kassa/skan/', json.dumps({'barkod': A}), content_type='application/json')
        self.assertEqual(r.status_code, 404)
        self.assertIn('Pepsi 0.5 L', r.json()['error'])
        self.assertIn(f'barkod={A}', r.json()['qoshish_url'])
        # Admin nomni yangiladi — keyingi skanda yangisi chiqadi
        BarkodKatalog.objects.filter(barkod=A).update(nomi='Pepsi Cola')
        r = self.client.post('/checkout/kassa/skan/', json.dumps({'barkod': A}), content_type='application/json')
        self.assertIn('Pepsi Cola', r.json()['error'])
        Mahsulot.objects.create(dokon=dokon, nomi='Pepsi', narx=Decimal('7000'), soni=Decimal('5'), barkod=A)
        r = self.client.post('/checkout/kassa/skan/', json.dumps({'barkod': A}), content_type='application/json')
        self.assertTrue(r.json()['ok'])


class CsvQoshtirnoqTest(TestCase):
    def test_qoshtirnoq_ikkilanmaydi(self):
        """'Televizor 43"' faylga yozilib qayta o'qilsa ham bitta qo'shtirnoq qoladi."""
        matn = 'barkod;nomi;hajm\n4780116040119;"Moonx Smart televizor 43""";\n4780001000013;Pepsi;0.5 L\n'
        q = qatorlarni_oqi('a.csv', matn.encode('utf-8'))
        self.assertEqual(q[0]['nomi'], 'Moonx Smart televizor 43"')
        self.assertEqual(q[1]['nomi'], 'Pepsi')


class TashqiNomTest(TestCase):
    """NarxBozor taklif fayli: nom tozalash, lotinga o'girish, kategoriya taxmini. Bazaga yozilmaydi."""

    def test_lotincha_sarlavha(self):
        from .barkod_baza import tashqi_nom_tozala
        nomi, hajm, b = tashqi_nom_tozala('Viko Shaftoli nektari, 1 l narxi — 12 900 soʻm, narx tarixi — NarxBozor')
        self.assertEqual((nomi, hajm, b), ('Viko Shaftoli nektari', '1 L', []))

    def test_shtrix_kod_va_qadoq_olib_tashlanadi(self):
        from .barkod_baza import tashqi_nom_tozala
        nomi, hajm, _ = tashqi_nom_tozala('Picanto Mayonez, 800 g (shtrix-kod 4780036864925)', '4780036864925')
        self.assertEqual((nomi, hajm), ('Picanto Mayonez', '800 g'))
        nomi, hajm, _ = tashqi_nom_tozala('Blanc Bleu, gazsiz suv, shisha 500 ml')
        self.assertEqual((nomi, hajm), ('Blanc Bleu, gazsiz suv', '500 ml'))

    def test_kirill_lotinga_va_belgi(self):
        from .barkod_baza import tashqi_nom_tozala
        nomi, hajm, b = tashqi_nom_tozala('MOLLI PLUS Йогурт питьевой банан 0,2%, 285 г')
        self.assertEqual(hajm, '285 g')
        self.assertIn('Yogurt', nomi)
        self.assertIn('kirill', b)
        nomi, hajm, _ = tashqi_nom_tozala('Air Smart Освежитель воздуха, 300 мл')
        self.assertEqual(hajm, '300 ml')     # 'мл' avval tanilmasdi

    def test_plyus_minus_va_toplam(self):
        from .barkod_baza import tashqi_nom_tozala
        self.assertEqual(tashqi_nom_tozala('Mali sirniki, 500±15 g')[1], '500 g')
        self.assertEqual(tashqi_nom_tozala('Asl Baraka kolbasasi, 450 g ± 20 g')[:2], ('Asl Baraka kolbasasi', '450 g'))
        self.assertEqual(tashqi_nom_tozala('Musaffo Kefir 2,5%, 500 g')[:2], ('Musaffo Kefir 2.5%', '500 g'))
        self.assertEqual(tashqi_nom_tozala('Sherin kolbasasi, 730 g + 20 g')[1], '730 g')
        self.assertEqual(tashqi_nom_tozala('Popkinsy taglik № 1 (2–5 kg), 18 dona')[1], '18 dona')
        self.assertEqual(tashqi_nom_tozala('Toza AssorTea, qora choy, 60×1,5 g')[:2], ('Toza AssorTea, qora choy', '60×1.5 g'))
        self.assertEqual(tashqi_nom_tozala('Nilpak Salfetkalar 24x24 sm, 100 dona')[:3],
                         ('Nilpak Salfetkalar 24×24 sm', '100 dona', []))
        self.assertIn('hajm_yoq', tashqi_nom_tozala('Ermak Tuzli qovurilgan kungaboqar urugʻi')[2])

    def test_kategoriya_taxmin(self):
        from .barkod_baza import kategoriya_taxmin
        for nomi, kat in [('Kamilka Bio kefir 2,5%', 'sut'), ('Iz Korzinki pishloqli tovuq kotletlari', 'yarim_tayyor'),
                          ('365 kun tvorogli bulochka', 'non'), ("365 kun qo'lda kir yuvish kukuni", 'maishiy_kimyo'),
                          ('Viko Shaftoli nektari', 'ichimliklar'), ('Monarch Sarimsoqli sous', 'ziravorlar'),
                          ('Sagban Krakovskaya kolbasa', 'gosht'), ('Bisyor Yer yongʻoq', 'gazaklar'),
                          ('Spice Qizil achchiq qalampir', 'ziravorlar'), ('Per La Umma Kurtka', 'boshqa'),
                          ('Gamburger uchun bulochka FM', 'non'), ('Garliki Adjikali suxarilar', 'gazaklar'),
                          ('Zarqand Shirin xamirli Classic pechene', 'shirinlik'),
                          ("MUSA Karamelli muzqaymog'i", 'muzlatilgan'),
                          ('Bayram delikates «Oltin quyma»', ''), ('Olma Tuxum, konteyner', 'tuxum'),
                          ('Akuka Saqlash uchun konteyner', 'boshqa'),
                          ('365 kun Shampinoni', 'meva_sabzavot'), ('365 kun Sgushyonka s saxarom 8.5%', 'sut'),
                          ('Noma\'lum tovar', '')]:
            self.assertEqual(kategoriya_taxmin(nomi), kat, nomi)

    def test_taklif_qatori(self):
        from .barkod_baza import taklif_qatori
        q = taklif_qatori('4780036864925', 'Picanto Mayonez, 800 g (shtrix-kod 4780036864925) narxi — 1 soʻm')
        self.assertEqual((q['nomi'], q['hajm'], q['kategoriya'], q['holat']),
                         ('Picanto Mayonez', '800 g', 'ziravorlar', 'tayyor'))
        self.assertTrue(taklif_qatori('4780000000011', 'Sahifa topilmadi — NarxBozor') is None)
        # Dori, sahifa yuklanish matni va nom o'rnidagi narx — umuman olinmaydi
        for yomon in ('Загрузка…', 'для носа НАФТОЗАЛИН, 3.500 СУМ, 1 БУТЫЛКА', 'Hayat spray, 18000 sum',
                      'Invitris C vitamini, 60 kapsula', 'Sispres, tabletkalar, №14', '4780042470554, 1.5',
                      'اته', 'hayat hayay spray, 18000'):
            self.assertIsNone(taklif_qatori('4780036864925', yomon), yomon)
        # Dori so'ziga o'xshash, lekin oddiy do'kon tovari — qoladi
        for yaxshi in ('Iz Korzinki kir yuvish kapsulalari', '365 kun Ananas v sirope kusochkami',
                       'Eco Tab idish yuvish mashinasi uchun tabletkalar', 'Slastin C vitaminli fruktoza', '7UP, PET 1 l'):
            self.assertIsNotNone(taklif_qatori('4780036864925', yaxshi), yaxshi)
        self.assertTrue(taklif_qatori('4780036864925', 'Qandaydir narsa')['holat'].startswith('tekshir'))


class SoliqKatalogTest(TestCase):
    """import_soliq_barkod: MXIK katalog yozuvi -> taklif nomi (internetsiz)."""

    def test_sarlavha_va_hajm(self):
        from mahsulot.management.commands.import_soliq_barkod import sarlavha
        sut = {'brandName': 'lactel', 'subPositionName': 'Сут', 'attributeName': 'ёғлилиги 3,2% тетра брик',
               'unitsName': 'шт. (тетра пак) 1 литр'}
        self.assertEqual(sarlavha(sut), 'Lactel sut 3.2%, 1 l')
        pishloq = {'brandName': 'NAVRUZ', 'subPositionName': 'Пишлоқлар (қаттиқ)', 'attributeName': '',
                   'unitsName': 'шт. 0.35 килограмм'}
        self.assertEqual(sarlavha(pishloq), "Navruz pishloq, 350 g")        # ko'plik, qavs; 0.35 kg -> 350 g
        brendsiz = {'brandName': None, 'subPositionName': 'Кир ювиш кукуни', 'unitsName': '900 грамм'}
        self.assertEqual(sarlavha(brendsiz), 'Kir yuvish kukuni, 900 g')

    def test_tur_xususiyat_va_kategoriya(self):
        from mahsulot.management.commands.import_soliq_barkod import qator, sarlavha
        # Choy: byurokratik tur qisqaradi, "tortib" shirinlik deb taxmin qilinmaydi
        choy = {'mxikCode': '00902001001000000', 'brandName': 'Best Tea',
                'subPositionName': 'Тортиб сотиладиган ва қадоқланган кўк чой барча турдаги (қуруқ чой)',
                'attributeName': 'Байха чойи, гилос ифори билан Картон қути 100 г.', 'unitsName': 'шт. (коробка) 100 грамм'}
        q = qator('4780000000028', choy)
        self.assertEqual((q['nomi'], q['hajm'], q['kategoriya']),
                         ("Best Tea ko'k choy bayxa gilos iforli", '100 g', 'choy_qahva'))
        # Ta'm attributeName dan olinadi, brend registri: "ZO'R" -> "Zo'r"
        yogurt = {'mxikCode': '00403001001000000', 'brandName': "ZO'R", 'subPositionName': 'Йогурт',
                  'attributeName': 'йогурт ёғлилиги 2,0% олма таъмли, пластик бутилка 0,27 кг',
                  'unitsName': 'шт. (пэт бутылка)  0.27 килограмм'}
        self.assertEqual(sarlavha(yogurt), "Zo'r yogurt olma ta'mli 2%, 270 g")
        # unitsName da vergul tushib qolgan ('27 литр') — attributeName ('2,7 л') to'g'ri
        yog = {'mxikCode': '01512001001000000', 'brandName': 'Almaz', 'subPositionName': 'Пахта ёғи (тозаланган)',
               'attributeName': 'ПЭТ баклашка 2,7 л', 'unitsName': 'шт. (пэт бутылка) 27 литр'}
        self.assertEqual(sarlavha(yog), "Almaz paxta yog'i, 2.7 l")
        # Minglik bo'sh joy: '25 000 г' -> 25 kg; umumiy tur aniq nom bilan almashadi
        guruch = {'mxikCode': '01006001001000000', 'brandName': 'Marfield', 'subPositionName': 'Гуруч (қадоқланган)',
                  'attributeName': 'Лазер Полиэтилен қоп 25 000 г', 'unitsName': 'килограмм'}
        self.assertEqual(sarlavha(guruch), 'Marfield guruch lazer, 25 kg')
        turshak = {'mxikCode': '00811001001000000', 'brandName': 'Kantak',
                   'subPositionName': 'Қуритилган мевалар (барча турдаги қуритилган мевалар)',
                   'attributeName': 'Туршак, полиэтилен пакетда 500', 'unitsName': 'шт. (пакет) 500 грамм'}
        self.assertEqual(sarlavha(turshak), 'Kantak turshak, 500 g')
        # Kategoriya tur bo'yicha: salat bargi sabzavot (yarim tayyor emas), saqich shirinlik (un emas)
        for mxik, tur, kat in (('00709001001000000', 'Салат барг', 'meva_sabzavot'),
                               ('02106001001000000', 'Шакар қўшилмаган сақич', 'shirinlik'),
                               ('02103001001000000', 'Приправалар', 'ziravorlar'),
                               ('01101001001000000', 'Олий навли буғдой уни', 'un_yorma')):
            r = {'mxikCode': mxik, 'brandName': 'Test', 'subPositionName': tur, 'attributeName': '',
                 'unitsName': '100 грамм'}
            self.assertEqual(qator('4780000000028', r)['kategoriya'], kat, tur)

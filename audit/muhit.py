"""Audit muhiti: test bazasi (xotirada), barcha rollar va ikki mustaqil "olam" (A va B) ma'lumotlari.
Dev bazaga, .cache papkasiga, media'ga tegmaydi; tashqi tarmoq so'rovlari bloklanadi."""
import os
import sys
import tempfile

LOYIHA = r'C:\Users\ISHONCH\PycharmProject\savdoyim\savdoyim26.08'
AUDIT_PAPKA = os.path.dirname(os.path.abspath(__file__))
ARGV = list(sys.argv)                       # skript argumentlari (pastda sys.argv almashtiriladi)


def natija_fayli(standart):
    nom = next((x for x in ARGV[1:] if x.endswith('.json')), standart)
    return nom if os.path.isabs(nom) else os.path.join(AUDIT_PAPKA, nom)
sys.argv = ['manage.py', 'test']            # settings.RUNNING_TESTS=True (locmem kesh, SSL redirect yo'q)
sys.path.insert(0, LOYIHA)
os.chdir(LOYIHA)
os.environ['DJANGO_SETTINGS_MODULE'] = 'settings'
os.environ.setdefault('PYTHONWARNINGS', 'ignore')
# Dev PostgreSQL'ga TEGMAYMIZ: audit xotiradagi SQLite test bazasida ishlaydi (AUDIT_DB=postgres — test_<baza>)
if os.environ.get('AUDIT_DB') != 'postgres':
    os.environ['DB_ENGINE'] = 'sqlite'

import django  # noqa: E402
django.setup()

from django.conf import settings  # noqa: E402
from django.test.utils import get_runner, setup_test_environment  # noqa: E402

settings.MEDIA_ROOT = tempfile.mkdtemp(prefix='audit_media_')
settings.TELEGRAM_BOT_TOKEN = ''
settings.TOKENROUTER_API_KEY = ''
settings.ALLOWED_HOSTS = ['*']
# AUDIT_HAQIQIY_BAZA=1 — test bazasi yaratilmaydi: .env/muhitdagi (vaqtinchalik audit) bazaga yoziladi (brauzer sinovi uchun urug')
_HAQIQIY = bool(os.environ.get('AUDIT_HAQIQIY_BAZA'))
if not _HAQIQIY:
    setup_test_environment()
    _runner = get_runner(settings)(verbosity=0)
    _old = _runner.setup_databases()

import requests  # noqa: E402


def _tarmoq_yoq(self, *a, **k):
    raise requests.ConnectionError("audit: tashqi tarmoq bloklangan")


requests.sessions.Session.request = _tarmoq_yoq


def yop():
    if not _HAQIQIY:
        _runner.teardown_databases(_old)


from decimal import Decimal  # noqa: E402
from django.utils import timezone  # noqa: E402

PAROL = 'Audit!parol2026'


def olam(belgi):
    """Bitta mustaqil 'olam': do'kon egasi, sotuvchi, distribyutor, zavod, haydovchi, mijoz + ularning ma'lumoti.
    Barcha nomlarda `belgi` (masalan ZZA / ZZB) bor — IDOR tekshiruvida begona olam belgisi qidiriladi."""
    from users.models import (CustomUser, DokonEgasiProfil, SotuvchiProfil, DistribyutorProfil, ZavodProfil,
                              YetkazibBeruvchiProfil, MijozProfil, Bildirishnoma)
    from mahsulot.models import Mahsulot, Kategoriya, Inventarizatsiya, InventarizatsiyaItem, MahsulotSharh
    from kassa.models import (Smena, Kassa, SavdoChek, SavdoChekMahsulot, Qarzdor, QarzDaftar, DokonOnlaynSozlama,
                              KassaOnlaynTolov)
    from buyurtma.models import Buyurtma, BuyurtmaMahsulot, MijozBuyurtma, MijozBuyurtmaItem, Savat, SavatItem
    from yetkazib_beruvchi.models import (Jonatma, JonatmaMahsulot, YetkazuvchiSorov, DistribyutorTolov, OnlaynTolov,
                                          OnlaynTolovSozlama, NasiyaShart)
    from taminot.models import ZavodBuyurtma, ZavodBuyurtmaQator, Kirim, KirimQator
    from chat.models import ChatXona, ChatXabar
    import uuid

    b = belgi.lower()
    o = {'belgi': belgi}

    def user(nom, rol, **k):
        return CustomUser.objects.create_user(f'{b}_{nom}', password=PAROL, rol=rol, first_name=f'{belgi}{nom}',
                                              telefon=f'+99890{abs(hash(b + nom)) % 10**7:07d}', tasdiqlangan=True, **k)

    o['egasi'] = user('egasi', 'dokon_egasi')
    o['dokon'] = DokonEgasiProfil.objects.create(foydalanuvchi=o['egasi'], dokon_nomi=f'{belgi}DOKON', manzil=f'{belgi}manzil',
                                                 latitude=41.3, longitude=69.2, soliq_raqami='')
    o['sotuvchi'] = user('sotuvchi', 'sotuvchi')
    o['sp'] = SotuvchiProfil.objects.create(foydalanuvchi=o['sotuvchi'], dokon=o['dokon'], sorov_holati='tasdiqlangan')
    o['dist_u'] = user('dist', 'distribyutor')
    o['dist'] = DistribyutorProfil.objects.create(foydalanuvchi=o['dist_u'], kompaniya_nomi=f'{belgi}DIST', mchj_nomi=f'{belgi}MCHJ')
    o['zavod_u'] = user('zavod', 'zavod')
    o['zavod'] = ZavodProfil.objects.create(foydalanuvchi=o['zavod_u'], kompaniya_nomi=f'{belgi}ZAVOD')
    o['hayd_u'] = user('hayd', 'yetkazib_beruvchi')
    o['hayd'] = YetkazibBeruvchiProfil.objects.create(foydalanuvchi=o['hayd_u'], distribyutor=o['dist'],
                                                      mashina_raqami=f'01{belgi}777', mashina_turi='Damas')
    o['mijoz'] = user('mijoz', 'mijoz')
    o['mp'] = MijozProfil.objects.create(foydalanuvchi=o['mijoz'], latitude=41.3, longitude=69.2)

    kat, _ = Kategoriya.objects.get_or_create(nomi='non')
    o['mah'] = Mahsulot.objects.create(nomi=f'{belgi}NON', dokon=o['dokon'], narx=Decimal('5000'), sotib_olish_narxi=Decimal('3000'),
                                       soni=Decimal('100'), barkod=f'478{abs(hash(b)) % 10**9:09d}', kategoriya=kat)
    o['mah_kg'] = Mahsulot.objects.create(nomi=f'{belgi}SHAKAR', dokon=o['dokon'], narx=Decimal('12000'),
                                          sotib_olish_narxi=Decimal('9000'), soni=Decimal('50.5'), birlik='kg')
    o['kat_mah'] = Mahsulot.objects.create(nomi=f'{belgi}KATALOG', distribyutor=o['dist'], narx=Decimal('40000'),
                                           sotib_olish_narxi=Decimal('30000'), soni=Decimal('500'), barkod=f'9{abs(hash(b)) % 10**11:011d}',
                                           birlik='blok', qadoqdagi_soni=10)
    o['zav_mah'] = Mahsulot.objects.create(nomi=f'{belgi}ZAVMAH', zavod=o['zavod'], narx=Decimal('25000'), soni=Decimal('1000'),
                                           barkod=f'8{abs(hash(b)) % 10**11:011d}')

    o['smena'] = Smena.objects.create(dokon=o['dokon'], sotuvchi=o['sotuvchi'], holat='ochiq')
    o['kassa'] = Kassa.objects.create(dokon=o['dokon'], balans=Decimal('100000'))
    o['chek'] = SavdoChek.objects.create(dokon=o['dokon'], sotuvchi=o['sotuvchi'], jami=Decimal('10000'), to_langan=Decimal('10000'))
    o['cm'] = SavdoChekMahsulot.objects.create(chek=o['chek'], mahsulot=o['mah'], mahsulot_nomi=o['mah'].nomi, soni=2,
                                               narx=Decimal('5000'), jami=Decimal('10000'))
    o['qarz_chek'] = SavdoChek.objects.create(dokon=o['dokon'], sotuvchi=o['sotuvchi'], jami=Decimal('15000'), tolash_turi='qarz')
    SavdoChekMahsulot.objects.create(chek=o['qarz_chek'], mahsulot=o['mah'], mahsulot_nomi=o['mah'].nomi, soni=3,
                                     narx=Decimal('5000'), jami=Decimal('15000'))
    o['qarzdor'] = Qarzdor.objects.create(dokon=o['dokon'], ism=f'{belgi}QARZDOR', telefon='+998901112233')
    o['qarz'] = QarzDaftar.objects.create(dokon=o['dokon'], qarzdor=o['qarzdor'], mijoz_ism=f'{belgi}QARZDOR',
                                          chek=o['qarz_chek'], summa=Decimal('15000'))
    DokonOnlaynSozlama.objects.create(dokon=o['dokon'], karta_raqam='8600123456789012', karta_egasi=f'{belgi}KARTAEGA',
                                      payme_merchant_id='5e730e8e0b852a417aa49ceb', payme_kalit=f'{b}kalit')
    o['kqr'] = KassaOnlaynTolov.objects.create(dokon=o['dokon'], summa=Decimal('10000'), provayder='karta', kanal='karta',
                                               token=uuid.uuid4(), karta_raqam='8600123456789012', karta_egasi=f'{belgi}KARTAEGA')
    o['inv'] = Inventarizatsiya.objects.create(dokon=o['dokon'], boshlagan=o['egasi'], izoh=f'{belgi}INV')
    o['inv_item'] = InventarizatsiyaItem.objects.create(inventarizatsiya=o['inv'], mahsulot=o['mah'], mahsulot_nomi=o['mah'].nomi,
                                                        tizim_soni=100)

    o['buyurtma'] = Buyurtma.objects.create(dokon=o['dokon'], distribyutor=o['dist'], jami=Decimal('400000'), izoh=f'{belgi}B2B')
    BuyurtmaMahsulot.objects.create(buyurtma=o['buyurtma'], mahsulot=o['kat_mah'], mahsulot_nomi=o['kat_mah'].nomi, soni=10,
                                    narx=Decimal('40000'))
    o['sorov'] = YetkazuvchiSorov.objects.create(yetkazuvchi=o['hayd'], distribyutor=o['dist'], holat='qabul_qilindi')
    o['jon'] = Jonatma.objects.create(distribyutor=o['dist'], yetkazuvchi=o['hayd'], manzil_dokon=o['dokon'],
                                      jami_summa=Decimal('400000'), izoh=f'{belgi}JON', buyurtma=o['buyurtma'])
    o['jm'] = JonatmaMahsulot.objects.create(jonatma=o['jon'], mahsulot=o['kat_mah'], mahsulot_nomi=o['kat_mah'].nomi,
                                             barkod=o['kat_mah'].barkod, soni=10, birlik='blok', narx=Decimal('40000'), qadoq=10)
    o['jon2'] = Jonatma.objects.create(distribyutor=o['dist'], yetkazuvchi=o['hayd'], manzil_dokon=o['dokon'],
                                       jami_summa=Decimal('80000'), dokon_qabul=True, holat='yetkazildi',
                                       qabul_sana=timezone.now(), tolov_usuli='nasiya')
    JonatmaMahsulot.objects.create(jonatma=o['jon2'], mahsulot=o['kat_mah'], mahsulot_nomi=o['kat_mah'].nomi, soni=2,
                                   birlik='blok', narx=Decimal('40000'), qadoq=10, qabul_soni=2)
    o['dtolov'] = DistribyutorTolov.objects.create(distribyutor=o['dist'], dokon=o['dokon'], summa=Decimal('20000'),
                                                   kiritdi=o['hayd_u'], topshirildi=False, izoh=f'{belgi}TOLOV')
    OnlaynTolovSozlama.objects.create(distribyutor=o['dist'], payme_merchant_id='5e730e8e0b852a417aa49ceb',
                                      payme_kalit=f'{b}dkalit', click_service_id='111', click_merchant_id='222',
                                      click_secret=f'{b}csecret')
    o['otolov'] = OnlaynTolov.objects.create(distribyutor=o['dist'], dokon=o['dokon'], provayder='payme', summa=Decimal('50000'))
    NasiyaShart.objects.create(distribyutor=o['dist'], dokon=o['dokon'], limit=Decimal('1000000'), kun=14)

    o['zb'] = ZavodBuyurtma.objects.create(distribyutor=o['dist'], zavod=o['zavod'], jami=Decimal('250000'), izoh=f'{belgi}ZB')
    ZavodBuyurtmaQator.objects.create(buyurtma=o['zb'], mahsulot=o['zav_mah'], mahsulot_nomi=o['zav_mah'].nomi, soni=10,
                                      narx=Decimal('25000'))
    o['kirim'] = Kirim.objects.create(distribyutor=o['dist'], yetkazib_beruvchi_nomi=f'{belgi}TAMINOTCHI', jami=Decimal('1000'),
                                      kiritdi=o['dist_u'])
    KirimQator.objects.create(kirim=o['kirim'], mahsulot=o['kat_mah'], mahsulot_nomi=o['kat_mah'].nomi, soni=1, tannarx=1000)

    o['mb'] = MijozBuyurtma.objects.create(mijoz=o['mijoz'], dokon=o['dokon'], jami=Decimal('5000'), izoh=f'{belgi}MB')
    MijozBuyurtmaItem.objects.create(buyurtma=o['mb'], mahsulot=o['mah'], mahsulot_nomi=o['mah'].nomi, soni=1, narx=Decimal('5000'))
    o['mb_tugagan'] = MijozBuyurtma.objects.create(mijoz=o['mijoz'], dokon=o['dokon'], jami=Decimal('5000'), holat='olib_ketildi')
    MijozBuyurtmaItem.objects.create(buyurtma=o['mb_tugagan'], mahsulot=o['mah'], mahsulot_nomi=o['mah'].nomi, soni=1,
                                     narx=Decimal('5000'))
    o['sharh'] = MahsulotSharh.objects.create(mahsulot=o['mah'], foydalanuvchi=o['mijoz'], buyurtma=o['mb_tugagan'], yulduz=4,
                                              izoh=f'{belgi}SHARH', xaridor_tasdiqlangan=True)
    o['savat'] = Savat.objects.create(mijoz=o['mijoz'])
    o['savat_item'] = SavatItem.objects.create(savat=o['savat'], mahsulot=o['mah'], soni=1)

    o['xona'] = ChatXona.objects.create()
    o['xona'].ishtirokchilar.add(o['egasi'], o['dist_u'])
    ChatXabar.objects.create(xona=o['xona'], yuboruvchi=o['egasi'], matn=f'{belgi}CHATXABAR')
    Bildirishnoma.objects.create(foydalanuvchi=o['egasi'], matn=f'{belgi}BILDIRISH')
    return o


def url_argumentlari(o):
    """URL kwargs nomi -> shu olamdagi obyekt id'si."""
    return {
        'mahsulot_id': o['mah'].id, 'inv_id': o['inv'].id, 'sharh_id': o['sharh'].id,
        'qarz_id': o['qarz'].id, 'qarzdor_id': o['qarzdor'].id, 'qr_id': o['kqr'].id, 'dokon_id': o['dokon'].id,
        'token': str(o['chek'].token), 'buyurtma_id': o['buyurtma'].id, 'distribyutor_id': o['dist'].id,
        'jonatma_id': o['jon'].id, 'sorov_id': o['sorov'].id, 'foydalanuvchi_id': o['hayd_u'].id,
        'xona_id': o['xona'].id, 'user_id': o['egasi'].id, 'zavod_id': o['zavod'].id, 'pk': o['mah'].id,
        'barkod': o['mah'].barkod, 'fmt': 'pdf', 'bosqich': 'prepare', 'path': 'mahsulotlar/yoq.jpg',
    }


# URL nomi bo'yicha maxsus id (umumiy kwargs nomi bir nechta modelga to'g'ri kelganda)
MAXSUS = {
    'kassa_karta_sahifa': lambda o: {'token': str(o['kqr'].token)},
    'chek_korish': lambda o: {'token': str(o['chek'].token)},
    'mijoz_buyurtma_holat': lambda o: {'buyurtma_id': o['mb'].id},
    'qayta_buyurtma': lambda o: {'buyurtma_id': o['mb_tugagan'].id},
    'api-mijoz-buyurtma-bekor': lambda o: {'buyurtma_id': o['mb'].id},
    'taminot_zavod_qabul': lambda o: {'buyurtma_id': o['zb'].id},
    'taminot_zavod_bekor': lambda o: {'buyurtma_id': o['zb'].id},
    'zavod_holat': lambda o: {'buyurtma_id': o['zb'].id},
    'chat_boshla': lambda o: {'foydalanuvchi_id': o['dist_u'].id},
    'reytinglar': lambda o: {'user_id': o['egasi'].id},
    'distribyutor_hisob_dokon': lambda o: {'dokon_id': o['dokon'].id},
    'distribyutor_tolov_qosh': lambda o: {'dokon_id': o['dokon'].id},
    'distribyutor_nasiya_shart': lambda o: {'dokon_id': o['dokon'].id},
    'haydovchi_topshirdi': lambda o: {'foydalanuvchi_id': o['hayd_u'].id},
    'api-chek-detail': lambda o: {'pk': o['chek'].id},
    'api-qarz-detail': lambda o: {'pk': o['qarz'].id},
    'api-mahsulot-detail': lambda o: {'pk': o['mah'].id},
}


def barcha_urllar():
    """[(nom, pattern_matni, kwargs_nomlari), ...] — admin'dan tashqari hamma marshrutlar."""
    from django.urls import get_resolver
    from django.urls.resolvers import URLPattern, URLResolver
    natija, korilgan = [], set()

    def yur(patterns, prefiks=''):
        for p in patterns:
            if isinstance(p, URLResolver):
                if getattr(p, 'app_name', None) == 'admin' or 'admin' in str(p.pattern):
                    continue
                yur(p.url_patterns, prefiks + str(p.pattern))
            elif isinstance(p, URLPattern):
                yol = prefiks + str(p.pattern)
                if yol in korilgan or '<format>' in yol or yol.startswith('delivery_person/'):
                    continue                      # format qo'shimchasi va takroriy prefiks (bir xil view)
                korilgan.add(yol)
                natija.append((p.name or '', yol, p))
    yur(get_resolver().url_patterns)
    return natija


def yol_yasa(yol, nom, o, buz=None):
    """Pattern matnidan haqiqiy yo'l. buz — id o'rniga qo'yiladigan qiymat (masalan 999999)."""
    import re
    kw = dict(url_argumentlari(o))
    if nom in MAXSUS:
        kw.update(MAXSUS[nom](o))

    def almash(m):
        tur, nomi = m.group(1), m.group(2)
        if buz is not None and tur in ('int', None):
            return str(buz)
        return str(kw.get(nomi, 1))
    # regex guruhlari (DRF router, media): (?P<pk>[^/.]+) -> qiymat
    y = re.sub(r'\(\?P<(\w+)>[^()]*\)', lambda m: str(buz if (buz is not None and m.group(1) == 'pk') else kw.get(m.group(1), 1)), yol)
    y = re.sub(r'<(?:(\w+):)?(\w+)>', almash, y)
    y = y.replace('^', '').replace('$', '').replace('\\.', '.').replace('\\Z', '')
    return '/' + y.lstrip('/')

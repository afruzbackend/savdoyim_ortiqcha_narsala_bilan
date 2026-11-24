"""Barkod bazasi: bitta fayl (barkodlar/barkodlar.csv) + rasmlar papkasi (barkodlar/rasmlar/).

Fayl Excel'da ochib tahrirlanadi (ustunlar: barkod; nomi; hajm; birlik; kategoriya; rasm).
`rasm` ustunida barkodlar/rasmlar/ ichidagi fayl nomi turadi (masalan 4780022620139.jpg).

    python manage.py barkodlar --yukla        # fayl -> baza (yangilarini qo'shadi, bo'sh maydonlarni to'ldiradi)
    python manage.py barkodlar --yukla --ustidan   # fayldagi qiymat bazadagini almashtiradi
    python manage.py barkodlar --saqla        # baza -> fayl (rasmlar ham papkaga ko'chiriladi)

Skaner qilinganda nom/hajm/rasm shu bazadan chiqadi (barkod_malumot).
"""
import csv
import io
import os
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile

from .models import BarkodKatalog, BIRLIKLAR, hajm_ajrat

PAPKA = Path(settings.BASE_DIR) / 'barkodlar'
FAYL = PAPKA / 'barkodlar.csv'
RASMLAR = PAPKA / 'rasmlar'
USTUNLAR = ['barkod', 'nomi', 'hajm', 'birlik', 'kategoriya', 'rasm']
_SARLAVHA = {   # Excel'da odamlar turlicha yozadi — hammasini taniymiz
    'barkod': 'barkod', 'barcode': 'barkod', 'штрихкод': 'barkod', 'shtrix kod': 'barkod', 'ean': 'barkod',
    'nomi': 'nomi', 'nom': 'nomi', 'name': 'nomi', 'название': 'nomi', 'наименование': 'nomi', 'mahsulot': 'nomi',
    'hajm': 'hajm', 'hajmi': 'hajm', 'объем': 'hajm', 'объём': 'hajm', 'size': 'hajm', 'volume': 'hajm',
    'birlik': 'birlik', 'unit': 'birlik', 'ед': 'birlik', 'единица': 'birlik',
    'kategoriya': 'kategoriya', 'category': 'kategoriya', 'категория': 'kategoriya',
    'rasm': 'rasm', 'image': 'rasm', 'photo': 'rasm', 'фото': 'rasm',
    'holat': 'holat',   # taklif fayli: "tashlandi" qatorlar yuklanmaydi
}
_RASM_KENG = ('.jpg', '.jpeg', '.png', '.webp')


def toza_barkod(v):
    s = str(v if v is not None else '').strip().replace(' ', '')
    if s.endswith('.0'):          # Excel raqamni float qiladi: 4780022620139.0
        s = s[:-2]
    return s[:50]


def ean_togri(barkod):
    """EAN-8/UPC-A/EAN-13/ITF-14 nazorat raqami to'g'rimi. 2x (do'kon ichki/tarozi) va 02/04 kodlar
    global emas — ular ham yaroqsiz hisoblanadi (har do'konda boshqa tovar bo'ladi)."""
    s = str(barkod or '')
    if not s.isdigit() or len(s) not in (8, 12, 13, 14):
        return False
    ichki = {8: '02', 12: '24', 13: '2'}.get(len(s), '')
    if s[0] in ichki or s.startswith(('02', '04')):
        return False
    raqam = [int(c) for c in s[:-1]][::-1]
    jami = sum(x * 3 if i % 2 == 0 else x for i, x in enumerate(raqam))
    return (10 - jami % 10) % 10 == int(s[-1])


def bazaga_mos(barkod):
    """Umumiy bazada saqlanadigan barkod: nazorat raqami to'g'ri global kod (EAN-8/UPC/EAN-13/ITF-14)
    va qora ro'yxatda yo'q. Faqat 478 emas — O'zbekistonda sotiladigan import tovarlar (Rossiya 460-469,
    Qozog'iston 487, Turkiya 869, Xitoy 690-699 ...) ham kerak. Do'kon ichki/tarozi kodlari (2x, 02, 04)
    ean_togri da rad etiladi — ular har do'konda boshqa tovar."""
    return barkod not in QORA_ROYXAT and ean_togri(barkod)


def ozbekmi(barkod):
    """O'zbekiston GS1 prefiksi (478)."""
    return str(barkod).startswith('478')


# Faylga tasodifan tushib qolgan yozuvlar: sinov akkauntlari (test_akkauntlar), dori/BAD, odam ismi,
# kitob va ma'nosiz nomlar. `barkodlar --tozala` ularni bazadan ham o'chiradi.
QORA_ROYXAT = {
    '4780000000011', '4780000310051', '4780000310150',          # test_akkauntlar (soxta barkod)
    '5449000000439', '5449000011527', '5449000014535',          # test_akkauntlar ("blok 6 ta" nomlari)
    '3438935010653',    # "005-2024 TN11 ..." — nom o'rniga seriya raqami
    '8906080502507',    # odam ismi
    '6320185475825',    # odam ismi
    '8002660017550',    # Kreon — dori
    '3573994002451',    # Tardaferon — dori
    '4305615619637',    # multivitamin — BAD
    '0076280047974',    # vitamin — BAD
    '5903719261784',    # protein kukuni — sport ozuqa
    '0665553123912',    # kreatin
    '8906004350016',    # "Chalk" — bo'r
    # 2026-11-05: NarxBozor importidan — BAD va dori (do'kon barkod bazasi emas)
    '4780040010172', '4780040010462', '4780040010486', '4780040010233', '4780040010141',
    '4780040010509',    # Invitris vitamin/mineral kapsulalari (BAD)
    '4780101160099',    # Sispres tabletkalari — dori
}

_KATEGORIYA_QOIDALARI = [   # (nomdagi so'z, to'g'ri kategoriya) — birinchi mos kelgani olinadi
    (r'shokolad|chocolate|schokolade|shokolat|chokolad|\bmilka\b|alpen gold|max fun|barni|bounty|baunty|snickers|'
     r'twix|kitkat|oreo|marmelad|konfet|karamel|candy|praline|pryanik|pechen|pechoniy|trident|orbit|'
     r'fruit-tella|\bumka\b|choco', 'shirinlik'),
    (r'chips|cheps|chipsi|lay\'?s|leys|kirieshki|grenki|suxarik|xrustik|flint|kartofel', 'gazaklar'),
    (r'rollton|ramyun|ramen|lapsha|noodle|tom yam|makaron', 'makaron'),
    (r'tushenka|tushonka|konserva|shprot|kilka|skumbriya', 'konserva'),
    (r'shampun|palmolive|head ?s|\bclear\b|\btish\b', 'gigiyena'),
    (r'probalance|mushuk|felix|kitekat|darling|myau|whiskas', 'hayvon_ozuqa'),
    (r'dates|xurmo|yong\'oq|miez de nuca', 'meva_sabzavot'),
]
_ICHIMLIK_EMAS = ('ichimliklar', 'sut', 'un_yorma', 'gosht', '')


def kategoriya_tuzat(nomi, kategoriya, hajm=''):
    """Nomga qarab aniq noto'g'ri kategoriyani tuzatadi (shokolad 'ichimliklar' emas, chips 'sut' emas).
    Litr/ml da o'lchanadigan tovar (shokoladli sut ichimligi) ichimlik bo'lib qoladi."""
    import re
    n = f"{nomi or ''} {hajm or ''}".lower()
    if kategoriya in ('ichimliklar', 'sut') and re.search(r'\d\s*(l|ml|л|мл)\b', n):
        return kategoriya
    for qolip, kat in _KATEGORIYA_QOIDALARI:
        if re.search(qolip, n):
            if kategoriya != kat and (kategoriya in _ICHIMLIK_EMAS or kat == 'hayvon_ozuqa'):
                return kat
            return kategoriya
    return kategoriya


def nomdan_hajmni_ol(nomi, hajm):
    """'Mamba 100g 100 g' + hajm '100 g' -> 'Mamba'. Hajm alohida ustunda turadi, nomda takrorlanmaydi
    (ekranda nom + hajm birga chiqadi). Hajm bo'lmasa yoki nom bo'shab qolsa — nom o'zgarmaydi."""
    import re
    from .models import _HAJM_RE
    if not hajm:
        return nomi
    toza = re.sub(r'\(\s*\)', ' ', _HAJM_RE.sub(' ', nomi or ''))
    toza = re.sub(r'\s{2,}', ' ', toza).strip(' ,.-')
    return toza if len(toza) >= 2 else nomi


# ── Tashqi manbadan kelgan nomni tozalash (taklif fayli uchun) ───────────────

_LOTIN = {'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'j', 'з': 'z', 'и': 'i',
          'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't',
          'у': 'u', 'ф': 'f', 'х': 'x', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'sh', 'ъ': "'", 'ы': 'i', 'ь': '',
          'э': 'e', 'ю': 'yu', 'я': 'ya', 'ў': "o'", 'қ': 'q', 'ғ': "g'", 'ҳ': 'h'}
_KIRILL_RE = None


def kirillmi(matn):
    import re
    global _KIRILL_RE
    if _KIRILL_RE is None:
        _KIRILL_RE = re.compile(r'[А-Яа-яЁёЎўҚқҒғҲҳ]')
    return bool(_KIRILL_RE.search(matn or ''))


def lotinga(matn):
    """Kirill (o'zbek va rus) -> lotin, bazadagi uslubda: 'Чёрный чай' -> 'Chyorniy chay'.
    So'z boshidagi 'е' -> 'ye'. Lotin harflarga tegilmaydi."""
    natija = []
    oldingi = ' '
    for c in matn or '':
        kichik = c.lower()
        if kichik in _LOTIN:
            t = 'ye' if kichik == 'е' and not oldingi.isalpha() else _LOTIN[kichik]
            if c != kichik and t:
                t = t[0].upper() + t[1:]
            natija.append(t)
        else:
            natija.append(c)
        oldingi = c
    return ''.join(natija)


_HAJM_BIRLIK_KORINISH = {'l': 'L', 'ml': 'ml', 'g': 'g', 'kg': 'kg'}
_QADOQ_SOZ = {'pet', 'shisha', 'tunuka', 'banka', 'tunuka banka', 'shisha banka', 'qadoq', 'paket', 'vakuumli',
              'karton', 'quti', 'butilka', 'plastik butilka', 'steklo', 'sht'}


def tashqi_nom_tozala(sarlavha, barkod=''):
    """Tashqi katalog sarlavhasi -> (nomi, hajm, belgilar).
    'Picanto Mayonez, 800 g (shtrix-kod 4780036864925) narxi — ...' -> ('Picanto Mayonez', '800 g', []).
    belgilar — ko'rib chiqishda e'tibor kerak bo'lgan holatlar: 'kirill', 'hajm_yoq'."""
    import html
    import re
    s = html.unescape(sarlavha or '').strip()
    s = re.split(r'\s+(?:narxi|нархи|цена)\s+[—-]', s, maxsplit=1)[0]
    belgilar = []
    if kirillmi(s):
        belgilar.append('kirill')
        s = lotinga(s)
    s = re.sub(r"[ʻʼ‘’`]", "'", s)
    s = re.sub(r'\((?:shtrix|shtrix-kod|shtrixkod|штрих)[^)]*\)', ' ', s, flags=re.I)
    if barkod:
        s = s.replace(barkod, ' ')
    # Og'ish hajm emas: '500±20 g' -> '500 g'; '100 g ± 5 g' -> '100 g'
    s = re.sub(r'(\d)\s*±\s*\d+(?:[.,]\d+)?(?=\s*[a-z])', r'\1', s, flags=re.I)
    s = re.sub(r'\b(kg|g|gr|ml|l)\s*[±+]\s*\d+(?:[.,]\d+)?(?:\s*(?:kg|g|gr|ml|l)\b)?', r'\1', s, flags=re.I)
    s = re.sub(r'\(\s*\d+(?:[.,]\d+)?\s*[–-]\s*\d+[^)]*\)', ' ', s)   # '(2–5 kg)' — bola vazni, hajm emas
    s = re.sub(r'(\d),(\d)', r'\1.\2', s)                          # '2,5%' vergul bo'yicha bo'linmasin
    s = re.sub(r'(\d)\s*sht\b', r'\1 dona', s, flags=re.I)       # '10 шт' -> '10 dona'
    s = re.sub(r'(\d)\s*[x×х*]\s*(\d)', r'\1×\2', s)             # o'lcham/to'plam: '24x24', '60×1.5'
    s = re.sub(r'\(\s*\)', ' ', s)
    toplam = re.search(r'(\d+)×(\d+(?:\.\d+)?)\s*(kg|g|ml|l)\b', s, flags=re.I)
    if toplam:                                                    # '60×1.5 g' — 60 ta paketcha, har biri 1.5 g
        hajm = f"{toplam.group(1)}×{toplam.group(2)} {_HAJM_BIRLIK_KORINISH.get(toplam.group(3).lower(), toplam.group(3))}"
        nomi = s[:toplam.start()] + s[toplam.end():]
    else:                                                         # '24×24 sm' — o'lcham, nomda qoladi
        hajm = hajm_ajrat(s)
        nomi = nomdan_hajmni_ol(s, hajm) if hajm else s
    if not hajm:
        belgilar.append('hajm_yoq')
    qismlar = [q.strip(' .-') for q in nomi.split(',')]
    while len(qismlar) > 1 and (not qismlar[-1] or qismlar[-1].lower() in _QADOQ_SOZ):
        qismlar.pop()
    qismlar = [q for q in qismlar if q and q.lower() not in _QADOQ_SOZ] or qismlar
    nomi = re.sub(r'\s{2,}', ' ', ', '.join(qismlar)).strip(' ,.-')
    if nomi:
        nomi = nomi[0].upper() + nomi[1:]
    return nomi[:200], hajm[:30], belgilar


# Nomdagi so'z -> kategoriya. Tartib muhim: aniqroq (kotlet, bulochka) umumiydan (tovuq, tvorog) oldin.
_KATEGORIYA_TAXMIN = [
    (r'qabartgich|razrixl|mayonez', 'ziravorlar'),        # "Xamir qabartgich", "tuxumli mayonez"
    (r'\bnon\b|\bnoni\b|\bnoncha|bulochka|bulka|baton\b|batoni\b|lavash|patir|kruassan|sushk|baranka|bagyet|'
     r'baget|xleb|chiabatt|bagel', 'non'),                 # \bnoni — "Shampinoni" non emas
    (r'kotlet|pelmen|chuchvara|manti\b|xamir\b|xamiri\b|testo\b|sirniki|blinchik|nagget|nugget|golubts|'
     r'somsa|samsa|varenik|sendvich|burger|shaurma|pitsa|pizza|salat|xot-dog|hot dog|kimbap|sushi', 'yarim_tayyor'),
    (r'muzqaymo|plombir|morojen|eskimo|muzlatilgan|zamorojen', 'muzlatilgan'),
    (r'pechen|pechenye|vafli|vafel|waffle|\btort|halva|xolva|keks|rulet|pryanik|konfet|shokolad|zefir|'
     r'marmelad|shirinlik|draje|lukum|chak-chak|cookies|kuksi|baqlava|paxlava|pahlava|novvot|murabbo|'
     r'varenye|\bdjem|\bjem\b|\basal\b|napoleon|mindalk|sladost|sweets|kurabye|ponchik|donut|trubochk|'
     r'batonchik|myod|qiyom|ekler|desert|kisel|karamel', 'shirinlik'),
    (r'kir yuvish|idish yuvish|pol yuvish|yuvish vosita|tozalagich|tozalash|kukun|poroshok|otbelivat|'
     r'osvejitel|gubk|shimgich|dezinfek|chistol|xlor|antinakip|dog\' ketkaz|streych|folga|pergament|'
     r'axlat|musor|sredstvo|vosita|skotch|\bdoka|gugurt', 'maishiy_kimyo'),
    (r'shampun|sovun|tish pasta|tish cho\'tka|dezodorant|prokladka|salfetk|vlajn|vatn|paxta tayoqcha|'
     r'hojatxona|tualet|bumag|qog\'oz sochiq|antisepti|gigiyen|krem\b|loson|soqol|dush gel', 'gigiyena'),
    (r'tagliq|taglik|podguzn|bolalar|detsk|chaqaloq|trusik', 'bolalar'),
    (r'sigaret|tamaki', 'tamaki'),
    (r'tuxum', 'tuxum'),
    (r'baliq|tunets|skumbriya|seld|losos|forel|kilka|shprot|ikra', 'baliq'),
    (r'konserva|kavurdak|qovurdoq|tushyon|tushen|tushon|oshi\b', 'konserva'),
    (r'kolbasa|sosisk|sardelka|vetchina|go\'sht|gosht|kazi|qazi|jigar|file\b|filesi|yazik|\btil\b|'
     r'dudlangan|kopchen|kopchyon|buzhenina|basturma|salyami|tovuq|kurin|kurka|indeyka|myas|govyad|govyaj|'
     r'jerki', 'gosht'),
    (r'sgush|quyultirilgan sut|kefir|qatiq|ayran|ryajenka|tvorog|smetana|qaymoq|qaymog|kaymak|yogurt|sut\b|'
     r'suti\b|moloko|pishlo|'
     r'syr\b|sir\b|sirn|brinza|feta\b|mozzarell|suluguni|suzma|sariyog|slivoch|kurt\b|qurt', 'sut'),
    (r'kungaboqar yog|paxta yog|zaytun yog|o\'simlik yog|\byog\'|\byog\b|maslo|margarin|spred', 'yog'),
    (r'makaron|lapsha|ugra|spagetti|vermishel|rollton', 'makaron'),
    (r'\bun\b|guruch|grechka|yorma|mosh\b|no\'xat|loviya|perlovka|suli|ovsyan|manka|bulg\'ur|shakar|'
     r'rafinad|saxar|fruktoza|\buni\b|panirovka', 'un_yorma'),
    (r'yong\'oq|yeryong|urug\'|semechk|semichk|pista|fistashk|findiq|bodom|araxis|arahis|popkorn|chips|'
     r'suxari|kirieshk|grenki|xrustik|krekker|snek|tayoqcha|somoni\b', 'gazaklar'),
    (r'\btuz\b|tuzi\b|sous|mayonez|ketchup|ziravor|murch|sirka|uksus|xantal|gorchits|adjika|adjeka|'
     r'tomat pasta|bulyon|perets|koriandr|\bzira\b|\bagar\b|\bsoda\b|\bsodasi\b|droj|xamirturush|vanil|dolchin|qalampir|kraxmal|jelatin', 'ziravorlar'),
    (r'\bchoy\b|choyi\b|\bchay\b|chai\b|qahva|kofe|coffee|\btea\b|fusetea|ice tea|ays tea|kakao', 'choy_qahva'),
    (r'\bsuv\b|suvi\b|ichimli|napitok|nektar|sharbat|kompot|cola|kola\b|limonad|energy|energetik|gazli|'
     r'mineral|mors|juice|\bsok\b|tonik|kvas|pivo|sprite|fanta|pepsi|7up|mirinda|voda\b|drink', 'ichimliklar'),
    (r'quritilgan|mayiz|izyum|xurmo|turshak|qoq\b|meva|sabzavot|bodring|pomidor|zaytun|ananas|mango\b|'
     r'laym|\bluk\b|piyoz|shampinon|qo\'ziqorin|marinad|gribi|kishmish|kivi\b|karam|kimchi|tuzlangan', 'meva_sabzavot'),
    (r'mushuk|it uchun|kitekat|whiskas|felix|darling', 'hayvon_ozuqa'),
]

# Oziq-ovqat do'koni bazasiga kerak bo'lmasligi mumkin bo'lgan tovarlar (kiyim, zargarlik, idish-tovoq...).
_OZIQ_EMAS = (r'kurtka|noski|mayka|trusi\b|trusisi|krossovk|futbolka|ko\'ylak|daftar|ruchka|\bqalam\b|qalami\b|\bsham\b|'
              r'shami\b|kulon|585 oltin|uzuk|sirg\'a|o\'yinchoq|o\'yinchog|igrushk|kompozitsiya|tuvak|uchun konteyner|'
              r'yumaloq konteyner|konteyner, \d|sovg\'a paket|'
              r'havo tortgich|tarelka|kastryul|batareyka|lampochka|amerikanka|libos|televizor|qo\'g\'irchoq|qolip\b|'
              r'qolipi\b')


def _taxmin_matni(nomi):
    import re
    return re.sub(r"[ʻʼ‘’`]", "'", lotinga(f"{nomi or ''}").lower())


def oziq_emasmi(nomi):
    import re
    return bool(re.search(_OZIQ_EMAS, _taxmin_matni(nomi)))


# Tashqi manbadan umuman olinmaydigan yozuvlar: sahifa yuklanish matni, nom o'rniga yozilgan narx ("3.500 sum")
# va dori/BAD (do'kon bazasi emas). Dori so'zlari kontekst bilan: "kir yuvish kapsulalari", "sirop"dagi ananas,
# "Vitamins" shampuni, "vitaminli fruktoza" — oddiy do'kon tovari, tashlanmaydi.
_TASHLA = r'zagruzka|\d[\d .]*\s*(?:sum|so.m|сўм)\b|,\s*\d{5,6}\s*$'   # "..., 18000" — oxirida narx
_DORI = (r'tabletk|kapsul|naftizin|naftozalin|naftimizin|dlya nosa|burun uchun|ingalyats|\bsirop\b|'
         r'vitamini\b|\bbad\b|\bdori\b|\bmkg\b')   # "№4" emas: taglik o'lchami, tort va choy turida ham bor
_DORI_EMAS = r'yuvish|shampun|sovun|fruktoza|sirope|siropda|konserva|tozala|hojatxona|kir\b'
TAKLIF_USTUNLAR = ['barkod', 'nomi', 'hajm', 'birlik', 'kategoriya', 'rasm', 'holat', 'asl_nomi']
_SABAB = {'kirill': "nom kirillchadan o'girildi", 'hajm_yoq': 'hajm topilmadi',
          'kategoriya_yoq': 'kategoriya topilmadi', 'oziq_emas': "oziq-ovqat emas — kerakmi?"}


def taklif_qatori(barkod, sarlavha, kategoriya=''):
    """Tashqi manba nomi -> taklif fayli qatori (dict) yoki None (nom yaroqsiz).
    `kategoriya` — manbaning o'z kategoriyasi (bo'lsa), bo'lmasa nom bo'yicha taxmin."""
    import re
    nomi, hajm, belgilar = tashqi_nom_tozala(sarlavha, barkod)
    if len(nomi) < 3 or len(re.findall(r'[A-Za-z]', nomi)) < 2 or 'topilmadi' in nomi.lower():
        return None                        # "1.5", arabcha yozuv, faqat raqam — nom emas
    # Faqat nom qismi tekshiriladi ("... narxi — 12 900 so'm" dagi narx emas)
    nom_qismi = re.split(r'\s+(?:narxi|нархи)\s+[—-]', sarlavha.strip(), maxsplit=1)[0]
    nm = _taxmin_matni(nom_qismi)
    if re.search(_TASHLA, nm) or (re.search(_DORI, nm) and not re.search(_DORI_EMAS, nm)):
        return None                        # dori/BAD, narx yozuvi, "Загрузка…" — umumiy bazaga kerak emas
    kat = kategoriya or kategoriya_taxmin(nomi, hajm)
    if oziq_emasmi(nomi):
        belgilar = ['oziq_emas']           # hajm/kategoriya muhim emas — avval kerakligini hal qilish
        kat = 'boshqa'
    elif not kat:
        belgilar.append('kategoriya_yoq')
    holat = 'tayyor' if not belgilar else 'tekshir: ' + ', '.join(_SABAB[b] for b in belgilar)
    asl = re.split(r'\s+(?:narxi|нархи)\s+[—-]', sarlavha.strip(), maxsplit=1)[0]
    return {'barkod': barkod, 'nomi': nomi, 'hajm': hajm, 'birlik': 'dona', 'kategoriya': kat, 'rasm': '',
            'holat': holat, 'asl_nomi': asl[:250]}


def kategoriya_taxmin(nomi, hajm=''):
    """Nom bo'yicha kategoriya taxmini (topilmasa ''). Taklif faylida — admin ko'rib tasdiqlaydi."""
    import re
    n = _taxmin_matni(nomi)
    if re.search(_OZIQ_EMAS, n):
        return 'boshqa'
    for qolip, kat in _KATEGORIYA_TAXMIN:
        if re.search(qolip, n):
            return kategoriya_tuzat(nomi, kat, hajm)
    return kategoriya_tuzat(nomi, '', hajm)


# ── Qidirish (skaner) ────────────────────────────────────────────────────────

def _rasm_url(f):
    try:
        return f.url if f and f.name else ''
    except Exception:
        return ''


def barkod_malumot(barkod):
    """Barkod bo'yicha {topildi, barkod, nomi, hajm, birlik, kategoriya, rasm, manba}.
    FAQAT markaziy barkod bazasidan (uni admin boshqaradi) — admin yangilasa, hamma do'kon kassasi/
    skaneri darhol yangisini ko'radi. Boshqa do'konlarning mahsulotlari bu yerga aralashmaydi."""
    barkod = toza_barkod(barkod)
    if not barkod:
        return {'topildi': False}
    k = BarkodKatalog.objects.filter(barkod=barkod).first()
    if not k:
        return {'topildi': False, 'barkod': barkod}
    return {
        'topildi': True, 'barkod': barkod, 'nomi': k.nomi,
        'hajm': k.hajm or hajm_ajrat(k.nomi),
        'birlik': k.birlik or 'dona',
        'kategoriya': k.kategoriya,
        'rasm': _rasm_url(k.rasm),
        'manba': 'katalog',
    }


def toliq_nom(d):
    """{'nomi': 'Pepsi', 'hajm': '0.5 L'} -> 'Pepsi 0.5 L' (hajm nomda bo'lsa takrorlanmaydi)."""
    nomi, hajm = (d.get('nomi') or '').strip(), (d.get('hajm') or '').strip()
    if hajm and hajm.lower().replace(' ', '') not in nomi.lower().replace(' ', ''):
        return f"{nomi} {hajm}"
    return nomi


def katalogga_organ(barkod, nomi='', kategoriya='', rasm_nomi='', birlik='', user=None, hajm=''):
    """Barkod bazasini FAQAT admin (is_staff) boyitadi: yangi barkod qo'shiladi, mavjudining faqat
    BO'SH maydonlari to'ldiriladi. Do'kon/distribyutor mahsulot qo'shganda baza o'zgarmaydi —
    aks holda sinov va xato yozuvlar hammaga tarqaladi."""
    if not (user and getattr(user, 'is_staff', False)):
        return None
    barkod = toza_barkod(barkod)
    nomi = (nomi or '').strip()[:200]
    if not barkod or not nomi:
        return None
    k, yangi = BarkodKatalog.objects.get_or_create(barkod=barkod, defaults={
        'nomi': nomi, 'kategoriya': kategoriya or '', 'birlik': birlik or 'dona', 'hajm': (hajm or '')[:30],
        'qoshgan': user if (user and user.is_authenticated) else None})
    maydon = []
    if not yangi:
        k.marta += 1
        maydon.append('marta')
        if kategoriya and not k.kategoriya:
            k.kategoriya = kategoriya
            maydon.append('kategoriya')
        if hajm and not k.hajm:
            k.hajm = hajm[:30]
            maydon.append('hajm')
    if rasm_nomi and not (k.rasm and k.rasm.name):
        k.rasm.name = rasm_nomi            # mahsulot rasmi bilan bitta faylni ulashadi
        maydon.append('rasm')
    if maydon:
        BarkodKatalog.objects.filter(id=k.id).update(
            **{f: (k.rasm.name if f == 'rasm' else getattr(k, f)) for f in maydon})
    return k


def dokonlardagi_yangi(limit=40):
    """Do'konlar o'zi qo'shgan, yaroqli global barkodli tovarlar — markaziy bazada hali yo'q.
    Admin ko'rib bir bosishda qo'shadi: baza tashqi manbalardan tashqari real ishlatishdan ham o'sadi.
    Ko'p do'konda uchraganlari birinchi (ishonchliroq). -> [{barkod, nomi, hajm, birlik, kategoriya, dokonlar}]"""
    from django.db.models import Count
    from .models import Mahsulot
    qatorlar = (Mahsulot.objects.filter(dokon__isnull=False).exclude(barkod__isnull=True).exclude(barkod='')
                .exclude(barkod__in=BarkodKatalog.objects.values('barkod'))
                .values('barkod').annotate(dokonlar=Count('dokon', distinct=True))
                .order_by('-dokonlar', 'barkod')[:limit * 3])
    sanoq = {r['barkod']: r['dokonlar'] for r in qatorlar if bazaga_mos(r['barkod'])}
    eng_yangi = {}
    for m in (Mahsulot.objects.filter(barkod__in=list(sanoq), dokon__isnull=False)
              .select_related('kategoriya').order_by('barkod', '-id')):
        eng_yangi.setdefault(m.barkod, m)          # har barkod uchun eng oxirgi qo'shilgan nom
    natija = []
    for barkod, soni in list(sanoq.items())[:limit]:
        m = eng_yangi.get(barkod)
        if not m:
            continue
        hajm = hajm_ajrat(m.nomi)
        natija.append({'barkod': barkod, 'nomi': nomdan_hajmni_ol(m.nomi, hajm), 'hajm': hajm,
                       'birlik': m.birlik or 'dona', 'kategoriya': getattr(m.kategoriya, 'nomi', '') or '',
                       'dokonlar': soni})
    return natija


def katalog_rasmi(barkod):
    """Yangi mahsulotga qo'yish uchun bazadagi rasm fayl nomi ('' — yo'q)."""
    k = BarkodKatalog.objects.filter(barkod=toza_barkod(barkod)).exclude(rasm='').exclude(rasm__isnull=True).first()
    return k.rasm.name if k else ''


# ── Fayl <-> baza ────────────────────────────────────────────────────────────

def _qatorlar_csv(matn):
    namuna = matn[:4096]
    try:
        ajratgich = csv.Sniffer().sniff(namuna, delimiters=';,\t').delimiter
    except csv.Error:
        ajratgich = ';' if namuna.count(';') >= namuna.count(',') else ','
    # Faqat ajratgichni aniqlaymiz: Sniffer ba'zan doublequote=False beradi va 'TV 43"' -> 'TV 43""' bo'ladi
    # (har yuklash/tozalashda qo'shtirnoq ikkilanib boradi). Qolgani — Excel'ning standart CSV qoidasi.
    return list(csv.reader(io.StringIO(matn), csv.excel, delimiter=ajratgich))


def _qatorlar_xlsx(baytlar):
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(baytlar), read_only=True, data_only=True)
    return [['' if c is None else c for c in r] for r in wb.active.iter_rows(values_only=True)]


def qatorlarni_oqi(nom, baytlar):
    """Fayl (csv/xlsx) -> [{barkod, nomi, hajm, birlik, kategoriya, rasm}]."""
    if str(nom).lower().endswith(('.xlsx', '.xlsm')):
        qatorlar = _qatorlar_xlsx(baytlar)
    else:
        for kod in ('utf-8-sig', 'cp1251'):
            try:
                matn = baytlar.decode(kod)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("Fayl kodirovkasi tanilmadi (UTF-8 yoki Windows-1251 bo'lsin)")
        qatorlar = _qatorlar_csv(matn)
    if not qatorlar:
        return []
    sarlavha = [_SARLAVHA.get(str(h).strip().lower(), '') for h in qatorlar[0]]
    if 'barkod' not in sarlavha:            # sarlavhasiz fayl — tartib bo'yicha
        sarlavha, boshlash = USTUNLAR, 0
    else:
        boshlash = 1
    natija = []
    for q in qatorlar[boshlash:]:
        d = {k: str(q[i]).strip() if i < len(q) and q[i] is not None else '' for i, k in enumerate(sarlavha) if k}
        d['barkod'] = toza_barkod(d.get('barkod'))
        if d['barkod'] and d.get('nomi'):
            natija.append(d)
    return natija


def _rasmni_ol(nom, rasmlar_papka):
    """rasm ustunidagi fayl nomi -> ContentFile (papkada bo'lsa)."""
    nom = os.path.basename(str(nom or '').strip())
    if not nom or not nom.lower().endswith(_RASM_KENG):
        return None
    yol = Path(rasmlar_papka) / nom
    if not yol.is_file():
        return None
    return ContentFile(yol.read_bytes(), name=nom)


def bazaga_yukla(qatorlar, ustidan=False, rasmlar_papka=RASMLAR, user=None):
    """Qatorlarni bazaga yozadi. ustidan=False — faqat yangi barkod va bo'sh maydonlar."""
    qoshildi = yangilandi = 0
    from mahsulot.models import Kategoriya
    kat_slug = set(Kategoriya.objects.values_list('nomi', flat=True))
    for d in qatorlar:
        if user is None and not bazaga_mos(d['barkod']):
            continue                     # fayldan: sinov/yaroqsiz/chet el barkodi bazaga qaytib kirmasin
        if str(d.get('holat', '')).startswith('tashlandi'):
            continue                     # taklif faylida filtr tashlagan (dori, yaroqsiz nom)
        birlik = (d.get('birlik') or '').strip().lower()
        birlik = birlik if birlik in BIRLIKLAR else ''
        kat = d.get('kategoriya', '').strip()
        kat = kat if kat in kat_slug else ''
        k = BarkodKatalog.objects.filter(barkod=d['barkod']).first()
        if not k:
            k = BarkodKatalog(barkod=d['barkod'], qoshgan=user)
            qoshildi += 1
        else:
            yangilandi += 1
        for f, v in (('nomi', d.get('nomi', '')[:200]), ('hajm', d.get('hajm', '')[:30]),
                     ('birlik', birlik), ('kategoriya', kat)):
            if v and (ustidan or not getattr(k, f) or (f == 'birlik' and k.birlik == 'dona' and not k.pk)):
                setattr(k, f, v)
        r = _rasmni_ol(d.get('rasm'), rasmlar_papka)
        if r and (ustidan or not (k.rasm and k.rasm.name)):
            r.name = f"{k.barkod}{Path(r.name).suffix.lower()}"
            k.rasm = r                   # k.save() da siqiladi (WebP) va diskka yoziladi
        k.save()
    return {'qoshildi': qoshildi, 'yangilandi': yangilandi}


def faylga_yoz(yol=FAYL, rasmlar_papka=RASMLAR):
    """Bazani faylga yozadi (Excel o'qiy oladigan UTF-8 BOM, ';' ajratgich); rasmlarni papkaga ko'chiradi."""
    Path(yol).parent.mkdir(parents=True, exist_ok=True)
    Path(rasmlar_papka).mkdir(parents=True, exist_ok=True)
    n = 0
    with open(yol, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(USTUNLAR)
        for k in BarkodKatalog.objects.order_by('nomi', 'barkod').iterator():
            rasm = ''
            if k.rasm and k.rasm.name:
                rasm = f"{k.barkod}{Path(k.rasm.name).suffix.lower() or '.jpg'}"
                manzil = Path(rasmlar_papka) / rasm
                if not manzil.exists():
                    try:
                        with k.rasm.open('rb') as src:
                            manzil.write_bytes(src.read())
                    except Exception:
                        rasm = ''
            w.writerow([k.barkod, k.nomi, k.hajm, k.birlik, k.kategoriya, rasm])
            n += 1
    return n


def csv_baytlari():
    """Yuklab olish uchun butun baza CSV ko'rinishida (rasm ustuni — fayl nomi)."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';')
    w.writerow(USTUNLAR)
    for k in BarkodKatalog.objects.order_by('nomi', 'barkod').iterator():
        rasm = f"{k.barkod}{Path(k.rasm.name).suffix.lower() or '.jpg'}" if (k.rasm and k.rasm.name) else ''
        w.writerow([k.barkod, k.nomi, k.hajm, k.birlik, k.kategoriya, rasm])
    return ('﻿' + buf.getvalue()).encode('utf-8')


# ── Tozalash (sinov/xato yozuvlar) ───────────────────────────────────────────

def tozala(qatorlar=None):
    """Bazadan yaroqsiz yozuvlarni o'chiradi va fayldagi tuzatilgan nom/hajm/kategoriyani qo'llaydi.
    Admin qo'lda qo'shgan/tahrirlagan yozuvlarga tegilmaydi (qoshgan.is_staff).
    Natija: {'ochirildi': n, 'tuzatildi': n}."""
    from django.db.models import Q
    begona = BarkodKatalog.objects.exclude(qoshgan__is_staff=True)
    ochir = [k.id for k in begona.only('id', 'barkod') if not bazaga_mos(k.barkod)]
    BarkodKatalog.objects.filter(id__in=ochir).delete()
    tuzatildi = 0
    fayldagi = {d['barkod']: d for d in (qatorlar or [])}
    for k in begona.filter(Q(barkod__in=list(fayldagi)) | Q(qoshgan__isnull=True)).iterator():
        d = fayldagi.get(k.barkod)
        nomi = (d or {}).get('nomi') or k.nomi
        hajm = (d or {}).get('hajm') or k.hajm
        kat = kategoriya_tuzat(nomi, (d or {}).get("kategoriya", k.kategoriya) or k.kategoriya, hajm)
        yangi = {'nomi': nomdan_hajmni_ol(nomi, hajm)[:200], 'hajm': hajm[:30], 'kategoriya': kat}
        if any(getattr(k, f) != v for f, v in yangi.items()):
            BarkodKatalog.objects.filter(id=k.id).update(**yangi)
            tuzatildi += 1
    return {'ochirildi': len(ochir), 'tuzatildi': tuzatildi}


# ── Aqlli qidiruv ────────────────────────────────────────────────────────────
# Lotin/kirill farq qilmaydi (кола = kola), o'/oʻ/o` bir xil, "0,5" = "0.5", "1.5л" = "1.5 l",
# so'zlar tartibi muhim emas ("0.5 pepsi"), bitta harf xatosi kechiriladi ("pesi" -> Pepsi).

_KIRILL = {'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'j', 'з': 'z', 'и': 'i',
           'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't',
           'у': 'u', 'ф': 'f', 'х': 'x', 'ц': 's', 'ч': 'ch', 'ш': 'sh', 'щ': 'sh', 'ъ': '', 'ы': 'i', 'ь': '',
           'э': 'e', 'ю': 'yu', 'я': 'ya', 'ў': 'o', 'қ': 'q', 'ғ': 'g', 'ҳ': 'h'}
_BIRLIK_SOZ = {'litr': 'l', 'lt': 'l', 'gr': 'g', 'gram': 'g', 'gramm': 'g', 'sxt': 'dona', 'ta': 'dona'}


def qidiruv_norm(matn):
    """Qidiruv uchun bir xil ko'rinish: kichik harf, lotin, tinish belgisiz, 'h'≈'x'."""
    import re
    s = str(matn or '').lower()
    s = ''.join(_KIRILL.get(c, c) for c in s)
    s = re.sub(r"[ʻʼ'`‘’]", '', s)                     # o'zbek apostroflari: oʻ = o' = o
    s = re.sub(r'(\d),(\d)', r'\1.\2', s)               # 0,5 -> 0.5
    s = re.sub(r'(\d)([a-z])', r'\1 \2', s)              # 1.5l -> 1.5 l
    s = re.sub(r'[^a-z0-9. ]+', ' ', s)
    s = s.replace('h', 'x').replace('w', 'v')
    sozlar = (t if re.fullmatch(r'\d+\.\d+', t) else t.strip('.') for t in s.split())
    return ' '.join(_BIRLIK_SOZ.get(t, t) for t in sozlar if t)


def _bitta_xato(a, b):
    """a va b orasida ko'pi bilan bitta tahrir (harf qo'shish/olib tashlash/almashtirish)."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = farq = 0
    while i < len(a) and j < len(b):
        if a[i] != b[j]:
            farq += 1
            if farq > 1:
                return False
            if len(a) == len(b):
                i += 1
            j += 1
        else:
            i += 1
            j += 1
    return farq + (len(b) - j) <= 1


def aqlli_qidiruv(qs, q, limit=None):
    """BarkodKatalog queryset'ini q bo'yicha saralab qaytaradi (eng mosi birinchi).
    Raqam bo'lsa — barkod boshi/ichi; aks holda nom+hajm+kategoriya bo'yicha har so'z mos kelishi kerak."""
    from .models import Kategoriya
    q = (q or '').strip()
    if not q:
        return list(qs[:limit] if limit else qs)
    kat_nomi = dict(Kategoriya.KATEGORIYALAR)
    sozlar = qidiruv_norm(q).split()
    if not sozlar:
        return []
    raqam = q.replace(' ', '')
    natija = []
    for k in qs.only('id', 'barkod', 'nomi', 'hajm', 'kategoriya', 'rasm', 'birlik', 'qoshgan_id', 'marta'):
        if raqam.isdigit() and len(raqam) >= 3:
            if k.barkod.startswith(raqam):
                natija.append((0, k))
            elif raqam in k.barkod:
                natija.append((1, k))
            continue
        matn = qidiruv_norm(f"{k.nomi} {k.hajm} {kat_nomi.get(k.kategoriya, '')}")
        tokenlar = matn.split()
        ball = 0
        for s in sozlar:
            if any(t.startswith(s) for t in tokenlar):
                continue
            if s in matn:
                ball += 1
            elif len(s) >= 4 and any(_bitta_xato(s, t[:len(s) + 1]) or _bitta_xato(s, t) for t in tokenlar):
                ball += 3
            else:
                break
        else:
            if not qidiruv_norm(k.nomi).startswith(sozlar[0]):
                ball += 1
            natija.append((ball, k))
    natija.sort(key=lambda x: (x[0], -x[1].marta, x[1].nomi.lower()))
    natija = [k for _, k in natija]
    return natija[:limit] if limit else natija

# -*- coding: utf-8 -*-
"""Soliq qo'mitasi MXIK (IKPU) katalogidan O'zbekistonda sotiladigan tovarlar barkodlari (478 va import) uchun TAKLIF fayli.

Bazaga YOZMAYDI. Natija — barkodlar/taklif_soliq.csv (narxbozor/OFF taklifi bilan bir xil ustunlar):
    barkod; nomi; hajm; birlik; kategoriya; rasm; holat; asl_nomi

    python manage.py import_soliq_barkod                 # taklif faylini yig'ish (~10-20 daqiqa)
    python manage.py barkodlar --yukla --fayl barkodlar/taklif_soliq.csv
    python manage.py barkodlar --saqla                   # bazani barkodlar.csv ga (deploy'da yo'qolmasin)

Manba: https://tasnif.soliq.uz — davlat tovar klassifikatori (ochiq, robots.txt hammasiga ruxsat beradi).
Ishlab chiqaruvchi tovarni ro'yxatdan o'tkazganda shtrix-kodini (internationalCode) ham yozadi —
shuning uchun bu O'zbekiston barkodlarining eng to'liq ochiq manbasi.

Qidiruv bir so'rovda 10 000 tadan ortiq natija bermaydi, shuning uchun MXIK kodi boshi (guruh 3 raqam,
sinf 5, pozitsiya 8 ...) bo'yicha kerak bo'lsa mayda bo'laklarga bo'lib yig'iladi.
Hamma guruhlar olinadi (oziq-ovqat, ichimlik, tamaki, gigiyena, maishiy kimyo, xo'jalik mollari, kiyim,
o'yinchoq ...), faqat dori (030), qurol, xizmatlar va do'konda sotilmaydigan xomashyo guruhlari bundan mustasno.
Faqat to'g'ri global kodlar (bazaga_mos: nazorat raqami, do'kon ichki kodi emas) olinadi.
"""
import csv
import json
import re
import shutil
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from mahsulot.barkod_baza import (PAPKA, TAKLIF_USTUNLAR, bazaga_mos, kategoriya_taxmin, kirillmi,
                                  lotinga, taklif_qatori)
from mahsulot.models import BarkodKatalog

URL = 'https://tasnif.soliq.uz/api/cls-api/elasticsearch/search'
HEADERS = {'User-Agent': 'Savdoyim/1.0 (barkod katalogi taklifi)'}
SAHIFA = 1000
MAYDONLAR = ('mxikCode', 'internationalCode', 'brandName', 'subPositionName', 'positionName',
             'attributeName', 'unitsName', 'name')
CHEGARA = 9000            # qidiruv 10 000 dan ortig'ini bermaydi — bundan ko'p bo'lsa bo'lakka bo'linadi

# MXIK guruhi -> (kategoriya yoki None — nom bo'yicha taxmin, ruxsat etilgan tur (subPositionName) qolipi yoki None).
# Aniqroq kategoriya tur bo'yicha (_TURLAR) beriladi — bu jadval faqat tur qoidasi topilmaganda ishlaydi.
GURUHLAR = {
    '002': ('gosht', None),
    '003': ('baliq', None),
    '004': ('sut', None),                # tuxum, asal — tur bo'yicha (_TURLAR)
    '005': ('gosht', None),              # ichak-chavoq, kalla-pocha
    '007': ('meva_sabzavot', None),
    '008': ('meva_sabzavot', None),
    '009': ('choy_qahva', None),         # ziravorlar ham shu yerda — tur bo'yicha ajratiladi
    '010': ('un_yorma', None),
    '011': ('un_yorma', None),
    '013': ('ziravorlar', None),         # pektin
    '014': ('hayvonlar', None),          # mushuk hojatxonasi to'ldiruvchisi
    '015': ('yog', None),
    '016': (None, None),                 # kolbasa, konserva
    '017': ('shirinlik', None),
    '018': ('shirinlik', None),
    '019': (None, None),                 # non, makaron, pechenye, yorma
    '020': ('konserva', None),
    '021': (None, None),                 # turli oziq-ovqat
    '022': ('ichimliklar', None),
    '023': ('hayvon_ozuqa', r'ем|озуқа|корм'),
    '024': ('tamaki', None),
    '025': ('ziravorlar', r'\bтуз|\bсоль'),
    '033': ('gigiyena', None),
    '034': ('maishiy_kimyo', r'совун|ювиш|тозала|кир |кир\b|порошок|мойчечак|идиш|шампун|гел|освежит|ҳид'),
    '048': ('gigiyena', r'салфетка|туалет|сочиқ|полотен|подгуз|таглик|гигиен'),
    '095': ('bolalar', None),            # o'yinchoqlar
}

# MXIK turi (subPositionName) -> (do'konchi tushunadigan qisqa nom yoki None, kategoriya yoki None, umumiy).
# Qolip "guruh tur" matniga qo'llanadi: '019 бошқа нон турлари'. Birinchi mos kelgani olinadi.
# Qisqa nom None bo'lsa — tur nomi umumiy qoida bilan qisqartiriladi (_turi).
# umumiy=True — tur juda keng ("Boshqa non turlari", "Quritilgan mevalar"): attributeName boshidagi aniq nom
# (sushka, turshak, vermishel) taniladigan mahsulot bo'lsa, tur o'rniga o'sha yoziladi.
_TURLAR = [
    # go'sht, baliq
    (r'^002 музлатилган суяксиз', "muzlatilgan go'sht", 'gosht', False),
    (r'^002 янги сўйилган совутилган товуқ', "tovuq go'shti", 'gosht', False),
    (r'^00[25] ', None, 'gosht', False),
    (r'^003 балиқ филеси', 'baliq filesi', 'baliq', False),
    (r'^003 бошқа музлатилган балиқ', 'muzlatilgan baliq', 'baliq', True),
    (r'^003 ', None, 'baliq', False),
    # sut guruhi: tuxum, asal, nisholda ham shu yerda
    (r'^004 .*тухум', None, 'tuxum', False),
    (r'^004 .*асал', None, 'shirinlik', False),
    (r'^004 нишолда', None, 'shirinlik', False),
    (r'^004 айрон', 'ayron', 'sut', False),
    (r'^004 қуюлтирилган', 'quyultirilgan sut', 'sut', False),
    (r'^004 ', None, 'sut', False),
    # sabzavot, meva, dukkaklilar, yong'oq
    (r'^007 (нўхат|мош|фасол|ловия|ясмиқ)', None, 'un_yorma', False),
    (r'^007 янги томат', 'pomidor', 'meva_sabzavot', False),
    (r'^007 салат барг', 'salat bargi', 'meva_sabzavot', False),
    (r'^007 қуритилган сабзавот', 'quritilgan sabzavot', 'meva_sabzavot', True),
    (r'^007 ', None, 'meva_sabzavot', False),
    (r'^008 янги узум', 'uzum', 'meva_sabzavot', True),
    (r'^008 (қуритилган (реза )?мевалар|сублимация)', 'quritilgan meva', 'meva_sabzavot', True),
    (r'^008 музлатилган', None, 'muzlatilgan', True),
    (r'^008 грек ёнғоқ', "yong'oq", 'gazaklar', False),
    (r'^008 тоғ пистаси', 'pista', 'gazaklar', False),
    (r'^008 .*(ёнғоқ|писта|бодом|фундук|кешью|арахис)', None, 'gazaklar', False),
    # choy, qahva, ziravor (009 da ikkalasi ham bor)
    (r'^009 .*кўк чой', "ko'k choy", 'choy_qahva', False),
    (r'^009 .*қора чой', 'qora choy', 'choy_qahva', False),
    (r'^009 .*(чой|кофе|қаҳва|какао|мате)', None, 'choy_qahva', False),
    (r'^009 зиравор', 'ziravor', 'ziravorlar', True),
    (r'^009 ', None, 'ziravorlar', False),
    (r'^01[01] ', None, 'un_yorma', False),
    (r'^014 ', None, 'hayvonlar', False),
    (r'^012 шакарқамиш', 'qamish shakari', 'un_yorma', False),
    (r'^012 мевалар данаги', "meva mag'zi", 'gazaklar', True),
    (r'^012 .*уруғ', None, 'gazaklar', False),
    (r'^012 .*\bуни?\b', None, 'un_yorma', False),
    # yog'
    (r'^015 ўсимлик маргарини', 'margarin', 'yog', False),
    (r'^015 ўсимлик спреди', 'spred', 'yog', False),
    (r'^015 тўлиқ ёки қисман', "o'simlik yog'i", 'yog', True),
    (r'^015 зайтун мойи', "zaytun yog'i", 'yog', False),
    # kolbasa, konserva
    (r'^016 колбаса', 'kolbasa', 'gosht', False),
    (r'^016 сосиска', 'sosiska', 'gosht', False),
    (r'^016 балиқ консерва', 'baliq konservasi', 'konserva', True),
    (r'^016 тайёр ёки консерваланган', "go'sht mahsuloti", 'konserva', True),
    (r'^016 ярим тайёр ва консерваланган паррандачилик', "parranda go'shti mahsuloti", 'konserva', True),
    (r'^016 .*(тайёр|консерва)', None, 'konserva', False),
    (r'^016 ', None, 'gosht', False),
    # shirinlik, shakar (shakar loyihada un_yorma kategoriyasida)
    (r'^017 шакардан конфет', 'konfet', 'shirinlik', False),
    (r'^017 турк локум', 'lukum', 'shirinlik', False),
    (r'^017 қадоқланган шакар-рафинад', 'rafinad', 'un_yorma', False),
    (r'^017 қадоқланган шакар', 'shakar', 'un_yorma', False),
    (r'^017 ванил', 'shakar kukuni', 'un_yorma', False),
    (r'^017 ', None, 'shirinlik', False),
    (r'^018 конфет какао', 'konfet', 'shirinlik', False),
    (r'^018 какао$', 'kakao', 'choy_qahva', False),
    (r'^018 ', None, 'shirinlik', False),
    # non, pechenye, makaron, yarim tayyor
    (r'^019 ҳар хил турдаги печенье', 'pechenye', 'shirinlik', False),
    (r'^019 ун қандолат', 'pishiriq', 'shirinlik', True),
    (r'^019 ярим тайёр ун', 'yarim tayyor mahsulot', 'yarim_tayyor', True),
    (r'^019 бошқа макарон', 'makaron', 'makaron', True),
    (r'^019 тез тайёр', 'tez tayyor lapsha', 'makaron', False),
    (r'^019 .*макарон', 'makaron', 'makaron', False),
    (r'^019 бошқа нон', 'non', 'non', True),
    (r'^019 (батон|.*\bнон\b)', None, 'non', False),
    (r'^019 бошоқли донлардан тайёрланган чипс', 'chips', 'gazaklar', False),
    (r'^019 дон ва бошоқли', 'donli gazak', 'gazaklar', True),
    (r'^019 нон-булка', 'pishiriq aralashmasi', 'un_yorma', False),
    (r'^019 қуруқ сут кашаси', "sutli bo'tqa", 'bolalar', False),
    (r'^019 .*(бўтқа|булгур)', None, 'un_yorma', False),
    (r'^019 .*беда', None, 'gazaklar', False),               # jo'xori bedasi (popkorn)
    (r'^019 ', None, 'un_yorma', False),
    # sharbat, konserva, yong'oq, murabbo
    (r'^020 мева ва сабзавот шарбат', 'sharbat', 'ichimliklar', False),
    (r'^020 қовурилган кунгабоқар', "kungaboqar urug'i", 'gazaklar', False),
    (r'^020 консерваланган ёки сирка', 'konserva', 'konserva', True),
    (r'^020 сирка ёки сирка кислотаси', 'chips', 'gazaklar', True),     # kartoshka chipsi, jo'xori tayoqchasi
    (r'^020 сиркасиз консерваланган қўзиқорин', "qo'ziqorin konservasi", 'konserva', False),
    (r'^020 сиркасиз .*помидор', 'pomidor konservasi', 'konserva', False),
    (r'^020 музлатилган сабзавот', 'muzlatilgan sabzavot', 'muzlatilgan', False),
    (r'^020 жемлар ва мураббо', 'murabbo', 'shirinlik', False),
    (r'^020 ҳиндистон ёнғоғи', 'kokos qirindisi', 'shirinlik', False),
    (r'^020 томат', None, 'ziravorlar', False),
    (r'^020 (мармелад|.*паста)', None, 'shirinlik', False),       # yeryong'oq, pista pastasi
    (r'^020 .*(ёнғоқ|уруғ|писта|бодом)', None, 'gazaklar', False),
    (r'^020 ', None, 'konserva', False),
    # turli oziq-ovqat
    (r'^021 биологик фаол', "biologik faol qo'shimcha", 'boshqa', False),
    (r'^021 .*музқаймоқ', 'muzqaymoq', 'muzlatilgan', False),
    (r'^021 приправа', 'ziravor', 'ziravorlar', False),
    (r'^021 .*сақич', 'saqich', 'shirinlik', False),
    (r'^021 фиточой', 'fitochoy', 'choy_qahva', False),
    (r'^021 сироп', 'qiyom', 'shirinlik', False),        # "sirop" so'zi dori filtriga tushadi
    (r'^021 (майонез|кетчуп|соус|аджика|хамиртуруш|пишириқ кукуни|хамирни яхшиловчи)', None, 'ziravorlar', False),
    (r'^021 шўрва ва бульон', 'bulyon', 'ziravorlar', False),
    (r'^021 .*кисель', 'kisel', 'shirinlik', False),
    (r'^021 озиқ овқат музи', 'muz', 'muzlatilgan', False),
    (r'^021 бошқа озиқ-овқат қўшимчалари', "oziq-ovqat qo'shimchasi", 'ziravorlar', False),
    (r'^021 (ўсимлик концентрати|кислородли)', None, 'boshqa', False),
    (r'^021 .*болалар', None, 'bolalar', False),
    # ichimliklar
    (r'^022 алкоголсиз ичимлик', 'ichimlik', 'ichimliklar', False),
    (r'^022 газланмаган сув', 'gazsiz suv', 'ichimliklar', False),
    (r'^022 газланган сув', 'gazli suv', 'ichimliklar', False),
    (r'^022 шарбат таркибли', 'sharbatli ichimlik', 'ichimliklar', False),
    (r'^022 совитилган чой', 'sovuq choy', 'ichimliklar', False),
    (r'^022 сутли ичимлик', 'sutli ichimlik', 'ichimliklar', False),
    (r'^022 ўсимликлардан олинган', "o'simlik ichimligi", 'ichimliklar', False),
    (r'^022 пиво алкоголсиз', 'alkogolsiz pivo', 'ichimliklar', False),
    (r'^022 квас', 'kvas', 'ichimliklar', False),
    (r'^022 ', None, 'ichimliklar', False),
    # tamaki
    (r'^024 фильтрли сигарет', 'sigaret', 'tamaki', False),
    (r'^024 фильтрсиз сигарет', 'sigaret filtrsiz', 'tamaki', False),
    (r'^024 кальян', 'kalyan tamakisi', 'tamaki', False),
    (r'^024 шимиладиган', 'snyus', 'tamaki', False),
    (r'^024 қиздириладиган', 'tamaki stiklari', 'tamaki', False),
    (r'^025 инсон истеъмоли', 'osh tuzi', 'ziravorlar', False),
    # gigiyena, maishiy kimyo
    (r'^023 озуқа ва', 'ozuqa', None, False),
    (r'^025 .*туз', 'tuz', None, False),                    # kategoriya — guruh qolipi bo'yicha
    (r'^028 .*сода', None, 'ziravorlar', False),             # ichimlik sodasi
    (r'^029 лимон кислота', None, 'ziravorlar', False),
    (r'^029 шакар ўрнини', None, 'un_yorma', False),
    (r'^029 сирка', None, 'ziravorlar', False),
    (r'^03[34] (кир|хўжалик) совун', None, 'maishiy_kimyo', False),
    (r'^03[34] .*совун', None, 'gigiyena', False),
    (r'^033 ароматик моддалар', 'atir', 'gigiyena', False),
    (r'^033 гигиеник салфетка', 'salfetka', 'gigiyena', False),
    (r'^038 дезинфек', None, 'maishiy_kimyo', False),
    (r'^056 .*пахтали таёқча', None, 'gigiyena', False),
    (r'^085 электрон сигарет', None, 'tamaki', False),
    (r'^076 .*фольга', None, 'maishiy_kimyo', False),        # oshxona folgasi
    (r'^087 юқоридагилардан', 'ehtiyot qism', 'boshqa', False),
    # texnika, qurilish, avto qismlar: nomdagi "kir yuvish", "suv", "baliq" so'zlari kategoriyani adashtirmasin
    (r'^(06[89]|07\d|08\d|09[0-4]) ', None, 'boshqa', False),
    (r'^096 аёллар учун санитария', 'prokladka', 'gigiyena', False),
]
_TURLAR = [(re.compile(q), t, k, u) for q, t, k, u in _TURLAR]

# Keng turda attributeName mazmuni kategoriyani aniqlaydi: (tur qolipi, attributeName qolipi, kategoriya)
_ATTR_KAT = [
    (r'^016 (тайёр|ярим тайёр|бошқа)', r'котлет|наггетс|фарш|қийма|пельмен|чучвара|манти|музлатилган', 'yarim_tayyor'),
    (r'^019 ярим тайёр ун', r'^\s*(булочка|булка|нон\b|батон)', 'non'),
]
_ATTR_KAT = [(re.compile(t), re.compile(a, re.I), k) for t, a, k in _ATTR_KAT]
# Ro'yxatda bo'lmagan guruh -> 'boshqa' (nom bo'yicha taxmin bilan: bolalar, gigiyena ...).
# Hamma guruhlar olinadi (dori ham) — yagona shart: to'g'ri global kod (bazaga_mos), takrorsiz.
BARCHA = [f'{i:03d}' for i in range(1, 100)]
OZIQ_GURUH = {'002', '003', '004', '007', '008', '009', '010', '011', '015', '016', '017', '018', '019', '020',
              '021', '022', '025'}
# Nom bo'yicha taxmin bu guruhlarda ishonchli emas — guruh kategoriyasi ustun
_GURUH_USTUN = {'002', '003', '004', '015', '017', '018', '022', '023', '024', '033', '034', '048'}
# ... lekin shu taxminlar guruh kategoriyasidan aniqroq (004: tuxum va asal ham sut guruhida)
TAXMIN_RUXSAT = {'004': {'tuxum', 'shirinlik'}}

# Texnika, kiyim, mebel guruhlarida attributeName dagi raqamlar ("quvvati 2 kg go'sht", "350 gr bug'",
# "hajmi 1,8 l") qadoq hajmi emas — u yerda faqat unitsName olinadi.
_HAJM_EMAS = {'061', '062', '063', '064', '073', '076', '084', '085', '087', '094'}
# Oziq-ovqat kategoriyalari — oziq-ovqat bo'lmagan guruhda nom bo'yicha taxmin bularni bermasin
# ("mineral o'g'it" ichimlik emas, "zaytunli bo'yoq" meva emas)
_OZIQ_KAT = {'ichimliklar', 'non', 'sut', 'gosht', 'baliq', 'tuxum', 'un_yorma', 'makaron', 'shirinlik', 'choy_qahva',
             'yog', 'konserva', 'muzlatilgan', 'yarim_tayyor', 'meva_sabzavot', 'ziravorlar', 'gazaklar'}
# Son: '25 000' (minglik bo'sh joy bilan), '2,5', '0.33'. Oldida raqam/±/nuqta bo'lmasin ('500±20 г' -> 20 emas)
_HAJM_RE = re.compile(r'(?<![\d.,±/])(\d{1,3}(?:[  ]\d{3})+|\d+(?:[.,]\d+)?)\s*'
                      r'(миллилитр\w*|мл|ml|литр\w*|лт|л|lt|l|килограмм\w*|кг|kg|грамм\w*|гр|gr|г|g)'
                      r'(?![а-яёўқғҳa-z])', re.I)
_BIRLIK = {'мл': 'ml', 'ml': 'ml', 'миллилитр': 'ml', 'л': 'l', 'лт': 'l', 'l': 'l', 'lt': 'l', 'литр': 'l',
           'кг': 'kg', 'kg': 'kg', 'килограмм': 'kg', 'г': 'g', 'гр': 'g', 'g': 'g', 'gr': 'g', 'грамм': 'g'}
_ASOS = {'ml': ('v', 1), 'l': ('v', 1000), 'g': ('m', 1), 'kg': ('m', 1000)}   # o'lcham turi, asosiy birlikka ko'paytma


def _hajm_top(matn):
    """Matndagi oxirgi hajm -> (son matni, birlik) yoki None. '25 000 г' -> ('25000', 'g')."""
    topilgan = list(_HAJM_RE.finditer(matn or ''))
    if not topilgan:
        return None
    m = topilgan[-1]                      # odatda qadoq hajmi oxirida yoziladi
    son = re.sub(r'[  ]', '', m.group(1)).replace(',', '.')
    birlik = m.group(2).lower()
    birlik = next((v for k, v in _BIRLIK.items() if birlik == k or (len(k) > 3 and birlik.startswith(k))), 'g')
    return (son, birlik) if float(son) > 0 else None


def _hajm_matn(son, birlik):
    """Do'konchi o'qiydigan ko'rinish: 1850 g -> 1.85 kg, 0.35 kg -> 350 g, 2000 ml -> 2 l."""
    son = float(son)
    if birlik == 'g' and son >= 1000:
        son, birlik = son / 1000, 'kg'
    elif birlik == 'ml' and son >= 1000:
        son, birlik = son / 1000, 'l'
    elif birlik == 'kg' and son < 1:
        son, birlik = son * 1000, 'g'
    return f"{f'{son:.3f}'.rstrip('0').rstrip('.')} {birlik}"


def _hajm(r):
    """unitsName 'шт. (тетра пак) 1 литр' va attributeName 'ПЭТ бутилка 1,0 л' -> '1 l' ('' — topilmasa).
    Ikkalasi farq qilsa: unitsName da vergul tushib qolgan ('27 литр' <-> '2,7 л'), o'lcham turi boshqa
    ('2000 литр' <-> '2 000 г') yoki yaxlitlangan ('0.13' <-> '0,125') bo'lsa — attributeName to'g'riroq."""
    g = str(r.get('mxikCode') or '')[:3]
    attr = r.get('attributeName') or ''
    b = _hajm_top(r.get('unitsName'))
    a = _hajm_top(attr) if g not in _HAJM_EMAS else None
    tanlov = b or a
    if a and b and a != b:
        (at, ak), (bt, bk) = _ASOS[a[1]], _ASOS[b[1]]
        av, bv = float(a[0]) * ak, float(b[0]) * bk
        raqam = lambda s: s.replace('.', '').strip('0')
        if at != bt or ('.' in a[0] and bv > av and raqam(a[0]) == raqam(b[0])) or abs(av - bv) <= 0.05 * max(av, bv):
            tanlov = a
    if not tanlov:
        # Hajm yo'q — dona soni (tuxum 30 dona, qurt 6 dona)
        m = re.search(r'(\d+)\s*(?:дона|та)\b', attr) if g in OZIQ_GURUH else None
        return f'{m.group(1)} dona' if m and int(m.group(1)) > 1 else ''
    # To'plam: "25 та фильтр пакет 1,5 г" -> '25×1.5 g' (har biri 1.5 g)
    toplam = re.search(r'(\d+)\s*(?:та|дона)\b[^,\d]{0,30}?(?:по\s*)?(\d+(?:[.,]\d+)?)\s*(?:г|гр|мл)\b', attr)
    if toplam and int(toplam.group(1)) > 1 and float(toplam.group(2).replace(',', '.')) == float(tanlov[0]) \
            and tanlov[1] in ('g', 'ml'):
        return f"{toplam.group(1)}×{_hajm_matn(*tanlov)}"
    return _hajm_matn(*tanlov)


_SHAKL = r'(?:ооо|ooo|мчж|mchj|xk|хк|ёаж|yoaj|оаж|oaj|ип|llc|ltd)'   # tashkilot shakli — brend emas


def _katta_harf(soz):
    """'ZO'R' -> "Zo'r", 'BARKAS-TEKS' -> 'Barkas-Teks' (str.title() apostrofdan keyin ham katta qiladi)."""
    return '-'.join(q[:1].upper() + q[1:].lower() for q in soz.split('-'))


def _brend(b):
    b = re.sub(r'\([^)]*\)|[«»"“”„]', ' ', str(b or ''))         # 'BARKAS-TEKS (3)', 'ООО «VGF»'
    b = re.sub(rf'^\s*{_SHAKL}\b\.?|\b{_SHAKL}\.?\s*$', ' ', b, flags=re.I)
    b = re.sub(r'\s+', ' ', b).strip(' \'.,-')
    if b.lower() in ('', 'null', 'none', '-', 'бренд йўқ', 'brendsiz', 'без бренда'):
        return ''
    if len(b) > 3 and (b.isupper() or b.islower()):
        b = ' '.join(_katta_harf(s) for s in b.split())   # 'PEPSI' -> 'Pepsi', '365 DNEY' -> '365 Dney'
    return b


def _tur_qoidasi(r):
    """MXIK turi uchun _TURLAR qoidasi: (qisqa nom, kategoriya, umumiy) yoki (None, None, False)."""
    matn = f"{str(r.get('mxikCode') or '')[:3]} {_tur_asl(r).lower()}"
    for qolip, tur, kat, umumiy in _TURLAR:
        m = qolip.search(matn)
        if m:
            return tur, kat, umumiy
    return None, None, False


def _tur_asl(r):
    return re.sub(r'\s+', ' ', str(r.get('subPositionName') or r.get('positionName') or '')).strip()


_BOSH_SOZ = ('бошқа ', 'барча турдаги ', 'ҳар хил турдаги ', 'тортиб сотиладиган ва қадоқланган ', 'қадоқланган ')


def _turi(r):
    """MXIK turi -> qisqa nom. 'Қаймоқ (ёғсиз ва ...)' -> 'Қаймоқ'; 'Пишлоқлар' -> 'Пишлоқ';
    'Тузланган ёки шўр сувдаги балиқ' -> 'Тузланган балиқ'; 'Бошқа макарон маҳсулотлари' -> 'макарон'."""
    qisqa = _tur_qoidasi(r)[0]
    if qisqa:
        return qisqa
    t = re.sub(r'\([^)]*\)', ' ', _tur_asl(r))
    t = re.split(r'[,;:]', t)[0]
    t = re.sub(r'\s+(ва унинг|шу жумладан|барча тур|бошқа сарлавҳа)\b.*', '', t, flags=re.I)
    t = re.sub(r'\s+', ' ', t).strip()
    for bosh in _BOSH_SOZ:
        if t.lower().startswith(bosh) and len(t) > len(bosh) + 2:
            t = t[len(bosh):]
    soz = [s for i, s in enumerate(t.split()) if i == 0 or s.lower() != 'бошқа']
    kichik = [s.lower() for s in soz]
    for boglovchi in ('ёки', 'ва'):
        # 'Тузланган ёки шўр сувдаги балиқ' -> 'Тузланган балиқ'; 'минерал ва кимёвий ўғит' -> 'минерал ўғит';
        # 'Бодринг ва корнишонлар' -> 'Бодринг'
        if boglovchi in kichik[1:]:
            i = kichik.index(boglovchi, 1)
            soz = soz[:i] + (soz[-1:] if len(soz) - i > 2 else [])
            break
    if len(soz) > 1 and soz[-1].lower().startswith('маҳсулот'):
        soz = soz[:-1]                                   # 'макарон маҳсулотлари' -> 'макарон'
    soz = soz[:5]
    while soz and soz[-1].lower() in ('ва', 'ёки', 'билан', 'учун', 'ҳамда'):
        soz.pop()
    if soz and len(soz[-1]) > 5 and soz[-1].lower().endswith('лар'):
        soz[-1] = soz[-1][:-3]            # ko'plik: tovar bitta dona
    return ' '.join(soz)


# attributeName dagi qadoq/texnik qism — xususiyat shu yerda tugaydi ("Апельсин, ПЭТ бутилка 1,0 л")
_QADOQ_RE = re.compile(
    r'(?<![а-яёўқғҳa-z])(?:пакет|бутил|бутыл|банка|банкада|қути|коробк|тетра|tetra|пэт|pet\b|пэ\b|пп\b|ппр\b|'
    r'пластик|пластмасс|шиша|стекл|вакуум|қадоқ|контейнер|стакан|идиш|флакон|челак|ведро|ўрам|ўралган|плёнка|'
    r'пленка|фольга|қоп\b|қопда|мешок|пачка|гофр|картон|дой|doy|флоу|flow|zip|opp|орр|bopp|бопп|ламинат|'
    r'полиэтилен|полипропилен|полимер|металл|алюмин|темир банка|тюбик|лоток|флейка|қопқоқ|твист|саше|обёртка|'
    r'блок|ящик|яшик|туба|канистр|баллон|тара\b|упаковк|артикул|модель|ўлчами|асептик|брик|крафт|термал|флакс|'
    r'пергамент|поли|ламинац|юмшоқ|ркс\b|қоғоз|ёғоч|буфлён|ичи фольга|истеъмол|фиброуз|ҳажми)', re.I)
_MUHIM_SOZ = re.compile(r'^(қайнатилган|дудланган|ярим|хом|тузланган|тузланмаган|қовурилган|қуритилган|газланган|'
                        r'газланмаган|шакарсиз|ёғсиз|аччиқ|сутли|шоколадли|йодланган|майдаланган|стерилланган|'
                        r'музлатилган|қора|оқ|кўк|яшил|қизил)$', re.I)
_SIFAT_RE = re.compile(r'(ли|лик|сиз|ган|ий|ый|ой|ая|ое|ские|ский)$', re.I)   # sifatga o'xshash so'z oxiri


def _ildiz(soz):
    return re.sub(r"[^a-z']", '', lotinga(soz).lower().replace('ʻ', "'"))


def _takror(soz, yopiq):
    """So'z tur yoki brendda allaqachon bormi: 'кефир' ~ 'kefir', 'чойи' ~ 'choy', 'пишлоғи' ~ 'pishloq'."""
    s = _ildiz(soz)
    if not s:
        return False
    for y in yopiq:
        if s == y or (min(len(s), len(y)) >= 4 and s[:5] == y[:5]) or (len(y) >= 4 and s.startswith(y)):
            return True
    return False


def _xususiyat(r, tur, brend):
    """attributeName -> qisqa xususiyat (ta'm, nav, aniq nom). 'йогурт ёғлилиги 2,0% олма таъмли, пластик
    бутилка 0,27 кг' -> 'олма таъмли'. Hajm, yog' %, nav, qadoq va tur/brendda bor so'zlar olib tashlanadi."""
    s = re.sub(r'\([^)]*\)|[«»"“”„]', ' ', str(r.get('attributeName') or ''))
    m = _QADOQ_RE.search(s)
    if m:
        s = s[:m.start()]
    s = re.sub(r'(ёғлилиг\w*|ёғлилик\s+\w+|ёғ\s+миқдори|қуввати|қўввати|кучи|алкоголли)\s*:?\s*[\d.,]*\s*%*', ' ', s,
               flags=re.I)
    s = re.sub(r'[\d.,]+\s*%+(\s*-\s*[\d.,]+\s*%+)?', ' ', s)
    s = re.sub(r'(?<![\w])\d+(?:[.,]\d+)?\s*(?:миллилитр\w*|мл|ml|литр\w*|л|килограмм\w*|кг|kg|грамм\w*|гр|г|g|мг|mg|'
               r'дона|та|шт)'
               r'(?![а-яёўқғҳa-z])\.?', ' ', s, flags=re.I)
    s = re.sub(r'±\s*[\d.,]+|(?<![\w])[\d.,]+\s*(?:мм|см|м)(?![а-яёўқғҳa-z])', ' ', s)
    s = re.sub(r'(?:олий|биринчи|иккинчи|учинчи|\d+)\s*-?\s*нав\w*|(?<![\w])нав\w*|(?<![\w])(?:сорт\w*|гост|ту)'
               r'(?![\w])|№\s*\S+|(?<![\w-])\d+(?![\w-])', ' ', s, flags=re.I)
    s = re.sub(r'таъми?\s+билан', 'таъмли', s, flags=re.I)
    s = re.sub(r'ифори?\s+билан', 'ифорли', s, flags=re.I)
    qismlar = [q.strip(' .-–—/+:') for q in re.split(r'[,;]', s)]
    sozlar = ' '.join(q for q in qismlar if q).split()
    yopiq = {_ildiz(w) for w in f'{tur} {brend}'.split()} - {''}
    # Kamida 2 harfli so'zlar ('200x300' dan qolgan 'x' kabi bo'laklar tushadi)
    sozlar = [w.strip('.-:') for w in sozlar if not _takror(w, yopiq) and len(re.findall(r'[^\W\d_]', w)) >= 2]
    while sozlar and sozlar[-1].lower() in ('ва', 'ёки', 'ҳамда', '-'):
        sozlar.pop()
    while sozlar and sozlar[0].lower() in ('ва', 'ёки', 'билан', '-'):
        sozlar.pop(0)
    if not sozlar:
        return ''
    if len(sozlar) > 4:
        # Uzun tavsif ("мол гўштидан ярим дудланган колбаса Украинская") — faqat muhimi: ta'm, ishlov, nav nomi
        matn = ' '.join(sozlar)
        tam = re.search(r'((?:\S+\s+)?\S+)\s+(таъмли|ифорли)', matn)
        tanlangan = tam.group(0).split() if tam else []
        for i, w in enumerate(sozlar):
            if len(tanlangan) >= 4:
                break
            if w in tanlangan:
                continue
            if _MUHIM_SOZ.match(w) or (i > 0 and w[:1].isupper() and not w.isupper() and kirillmi(w)):
                tanlangan.append(w)
        sozlar = tanlangan[:4]
        if not sozlar:
            return ''
    if kirillmi(sozlar[0]) and sozlar[0][1:2].islower():
        sozlar[0] = sozlar[0][:1].lower() + sozlar[0][1:]   # gap boshidagi katta harf: 'Апельсин' -> 'апельсин'
    return ' '.join(sozlar)


def _aniq_nommi(xus):
    """Umumiy tur o'rniga yozsa bo'ladimi: birinchi so'z taniladigan mahsulot ('сушка', 'Туршак', 'Вермишель'),
    sifat emas ('Гречкали', 'тузланган') va 'шакар билан' kabi qo'shimcha emas."""
    sozlar = xus.split()
    if not sozlar or _SIFAT_RE.search(sozlar[0]) or (len(sozlar) > 1 and sozlar[1].lower() in
                                                      ('билан', 'таъмли', 'ифорли', 'қиёмли', 'учун')):
        return False
    return bool(kategoriya_taxmin(lotinga(sozlar[0])))


def _foiz(r):
    """Yog'lilik / alkogol foizi: 'ёғлилиги 3,2%' -> '3.2%' (faqat oziq-ovqat va ichimlikda)."""
    g = str(r.get('mxikCode') or '')[:3]
    if g and g not in OZIQ_GURUH:          # kiyimdagi "100% paxta" foiz emas
        return ''
    for m in re.finditer(r'(\d+(?:[.,]\d+)?)\s*%', r.get('attributeName') or ''):
        son = m.group(1).replace(',', '.')
        if 0 < float(son) <= 100:
            return (son.rstrip('0').rstrip('.') if '.' in son else son) + '%'
    return ''


_NOM_UZUNLIK = 55                         # undan uzun nom do'kon ekranida sig'maydi


def _nom(r):
    """'Brend tur xususiyat foiz' (lotincha): 'PureMilky tvorog olcha ta'mli 8%'."""
    brend, turi = _brend(r.get('brandName')), _turi(r)
    umumiy = _tur_qoidasi(r)[2]
    xus = _xususiyat(r, turi, brend)
    if umumiy and xus and _aniq_nommi(xus):
        turi, xus = xus, ''               # 'Kantak quritilgan meva turshak' -> 'Kantak turshak'
    xus = xus.split()
    while True:
        qism = [brend, turi[:1].lower() + turi[1:] if brend else turi, ' '.join(xus), _foiz(r)]
        nomi = lotinga(' '.join(q for q in qism if q))
        if len(nomi) <= _NOM_UZUNLIK or len(xus) <= 1:
            break
        xus.pop()                         # juda uzun nom: xususiyatning oxirgi so'zlari tushadi
    nomi = re.sub(r"[ʻʼ‘’`]", "'", nomi)
    sozlar = []
    brend_soni = len(brend.split())       # brend ichidagi takror ('Zam Zam') tegilmaydi
    for i, s in enumerate(nomi.split()):  # yonma-yon takror: 'tomat tomat pastasi' -> 'tomat pastasi'
        if i < brend_soni or not sozlar or s.lower() != sozlar[-1].lower():
            sozlar.append(s)
    nomi = ' '.join(sozlar)
    return nomi[:1].upper() + nomi[1:]


def sarlavha(r):
    """Katalog yozuvi -> 'Lactel sut 3.2%, 1 l' (lotincha). Hajm vergul bilan alohida."""
    nomi, hajm = _nom(r), _hajm(r)
    return f'{nomi}, {hajm}' if hajm else nomi


def qator(kod, r):
    """Katalog yozuvi -> taklif fayli qatori (dict) yoki None. Kategoriya: tur qoidasi (_TURLAR) ->
    attributeName (_ATTR_KAT) -> guruh (GURUHLAR) -> nom bo'yicha taxmin."""
    g = str(r.get('mxikCode'))[:3]
    asl = sarlavha(r)
    q = taklif_qatori(kod, asl, '')
    if not q:
        # Filtr nomni rad etdi (dori, BAD, juda qisqa nom) — baribir olamiz, admin ko'rib chiqadi
        nomi = re.sub(r'\s+', ' ', lotinga(asl.split(',')[0] or str(r.get('name') or ''))).strip()[:200]
        if not nomi:
            return None
        q = {'barkod': kod, 'nomi': nomi[0].upper() + nomi[1:], 'hajm': _hajm(r), 'birlik': 'dona',
             'kategoriya': '', 'rasm': '', 'holat': 'tekshir: filtr rad etdi (dori yoki qisqa nom)', 'asl_nomi': asl}
    tur_matni = f"{g} {_tur_asl(r).lower()}"
    tur_kat = _tur_qoidasi(r)[1]
    for t, a, k in _ATTR_KAT:
        if t.search(tur_matni) and a.search(r.get('attributeName') or ''):
            tur_kat = k
            break
    if tur_kat:
        q['kategoriya'] = tur_kat
    else:
        kat, ruxsat = GURUHLAR.get(g, ('boshqa', None))
        matn = f"{r.get('subPositionName') or ''} {r.get('positionName') or ''} {r.get('name') or ''}"
        if ruxsat and not re.search(ruxsat, matn, re.I):
            kat = 'boshqa'                 # masalan 025 dagi sement, 034 dagi moylash materiali
        taxmin = q['kategoriya']
        if g not in OZIQ_GURUH:
            # Oziq-ovqat bo'lmagan guruh: taxmin faqat brend+tur bo'yicha (xususiyatdagi "zaytun iforli",
            # "suv" so'zlari chalg'itmasin) va oziq-ovqat kategoriyasi bo'lmasin
            taxmin = kategoriya_taxmin(lotinga(f"{_brend(r.get('brandName'))} {_turi(r)}"))
            taxmin = 'boshqa' if taxmin in _OZIQ_KAT else taxmin
            q['kategoriya'] = taxmin
        if g not in GURUHLAR and g not in OZIQ_GURUH and taxmin and taxmin != 'boshqa':
            pass                           # xo'jalik guruhi, lekin nomdan aniqroq (taglik -> bolalar)
        elif (g in _GURUH_USTUN or not taxmin or taxmin == 'boshqa') and taxmin not in TAXMIN_RUXSAT.get(g, ()):
            q['kategoriya'] = kat or taxmin or kategoriya_taxmin(q['nomi'], q['hajm'])
    if q['kategoriya'] and q['holat'].startswith('tekshir'):
        # kategoriya aniqlandi — "kategoriya topilmadi" belgisi endi o'rinsiz; oziq-ovqat bo'lmagan guruhda
        # (sovun, salfetka) yoki tur oziq-ovqat deb aniqlaganda "oziq-ovqat emas" ham o'rinsiz
        oziq_emas_ortiq = g not in OZIQ_GURUH or (tur_kat and tur_kat != 'boshqa')
        sabab = [b for b in q['holat'][len('tekshir: '):].split(', ')
                 if 'kategoriya' not in b and not (oziq_emas_ortiq and 'oziq-ovqat emas' in b)]
        q['holat'] = 'tekshir: ' + ', '.join(sabab) if sabab else 'tayyor'
    if g == '021' and _tur_asl(r).lower().startswith('биологик фаол'):
        q['holat'] = "tekshir: BAD (biologik faol qo'shimcha) — kerakmi?"
    q['asl_nomi'] = f"{r.get('name') or ''} [MXIK {r.get('mxikCode')}]"[:250]
    return q


class Command(BaseCommand):
    help = "Soliq MXIK katalogidan barkodlar uchun taklif CSV fayli (bazaga yozmaydi)"

    def add_arguments(self, parser):
        parser.add_argument('--guruh', nargs='*', default=BARCHA, help="MXIK guruhlari (masalan 022 004)")
        parser.add_argument('--ishchi', type=int, default=4, help="Parallel so'rovlar (1-6)")
        parser.add_argument('--kutish', type=float, default=0.2, help="Har so'rovdan keyin kutish, soniya")
        parser.add_argument('--yangidan', action='store_true', help="Keshni e'tiborsiz qoldirib qayta yuklash")
        parser.add_argument('--fayl', default=str(PAPKA / 'taklif_soliq.csv'), help="Natija fayli")

    def _sorov(self, prefiks, sahifa):
        for urinish in range(5):
            try:
                r = requests.get(URL, headers=HEADERS, timeout=60, params={
                    'search': prefiks, 'size': SAHIFA, 'page': sahifa, 'lang': 'uz'})
                if r.status_code == 200:
                    d = r.json()
                    time.sleep(self.kutish)
                    return int(d.get('recordTotal') or 0), d.get('data') or []
            except (requests.RequestException, ValueError):
                pass
            time.sleep(3 * (urinish + 1))
        raise RuntimeError(f'{prefiks} sahifa {sahifa} olinmadi')

    def _bolak(self, prefiks):
        """Bitta prefiks: ('bolak', [prefiks+0..9]) yoki ('tayyor', [yaroqli yozuvlar]). Natija diskka keshlanadi —
        uzilsa yoki qayta ishga tushirilsa, olingan bo'laklar qayta so'ralmaydi."""
        kesh = self.kesh / f'{prefiks}.json'
        if kesh.exists():
            return json.loads(kesh.read_text(encoding='utf-8'))
        jami, qatorlar = self._sorov(prefiks, 0)
        if jami >= CHEGARA and len(prefiks) < 17:
            natija = ['bolak', [prefiks + d for d in '0123456789']]   # 022 -> 0220..0229
        else:
            for sahifa in range(1, (jami + SAHIFA - 1) // SAHIFA):
                qatorlar += self._sorov(prefiks, sahifa)[1]
            yozuvlar = [{k: r.get(k) for k in MAYDONLAR} for r in qatorlar
                        if str(r.get('mxikCode') or '').startswith(prefiks)
                        and bazaga_mos(str(r.get('internationalCode') or '').strip())]
            natija = ['tayyor', yozuvlar, jami]
        kesh.write_text(json.dumps(natija, ensure_ascii=False), encoding='utf-8')
        return natija

    def _yig(self, guruhlar, ishchi):
        natija = {}
        with ThreadPoolExecutor(max_workers=ishchi) as pool:
            kutilmoqda = {pool.submit(self._bolak, g): g for g in guruhlar}
            while kutilmoqda:
                bitgan, _ = wait(kutilmoqda, return_when=FIRST_COMPLETED)
                for f in bitgan:
                    prefiks = kutilmoqda.pop(f)
                    try:
                        tur, *qolgan = f.result()
                    except Exception as e:
                        self.stderr.write(f'  ✗ {e} (qayta ishga tushirsangiz shu joydan davom etadi)')
                        continue
                    if tur == 'bolak':
                        for p in qolgan[0]:
                            kutilmoqda[pool.submit(self._bolak, p)] = p
                        continue
                    oldin = len(natija)
                    for r in qolgan[0]:
                        kod = str(r['internationalCode']).strip()
                        # Bir barkod bir nechta MXIK'da bo'lsa — brendlisi afzal
                        if kod not in natija or (not natija[kod].get('brandName') and r.get('brandName')):
                            natija[kod] = r
                    if len(natija) > oldin or len(prefiks) == 3:
                        self.stdout.write(f'  {prefiks}: +{len(natija) - oldin} barkod (jami {len(natija)})')
        return natija

    def handle(self, *args, **o):
        self.kutish = max(0.0, o['kutish'])
        self.kesh = Path(settings.BASE_DIR) / '.cache' / 'soliq_barkod'
        if o['yangidan'] and self.kesh.exists():
            shutil.rmtree(self.kesh)
        self.kesh.mkdir(parents=True, exist_ok=True)
        natija = self._yig(o['guruh'], min(max(o['ishchi'], 1), 6))

        bazada = set(BarkodKatalog.objects.values_list('barkod', flat=True))
        qatorlar, tashlandi = [], 0
        for kod, r in natija.items():
            q = qator(kod, r)
            if not q:
                tashlandi += 1
                continue
            if kod in bazada:
                q['holat'] = 'bazada bor'
            qatorlar.append(q)

        qatorlar.sort(key=lambda q: (q['holat'] != 'tayyor', q['kategoriya'] or 'zzz', q['nomi'].lower()))
        chiqish = Path(o['fayl'])
        with open(chiqish, 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, fieldnames=TAKLIF_USTUNLAR, delimiter=';')
            w.writeheader()
            w.writerows(qatorlar)
        yangi = sum(q['holat'] != 'bazada bor' for q in qatorlar)
        tayyor = sum(q['holat'] == 'tayyor' for q in qatorlar)
        self.stdout.write(self.style.SUCCESS(
            f"{len(qatorlar)} ta barkod ({yangi} ta yangi, {tayyor} tayyor; {tashlandi} ta tashlandi). Fayl: {chiqish}"))

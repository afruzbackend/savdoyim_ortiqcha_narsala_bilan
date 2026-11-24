"""FUZZ: har bir endpoint x har bir rol x noto'g'ri kiritmalar. 500 (ushlanmagan istisno) bo'lgan joylarni yig'adi.
Ishga tushirish:  python fuzz.py [natija.json]"""
import glob
import json
import re
import sys
import time
import traceback

import muhit
from django.core import signals
from django.core.cache import cache
from django.test import Client

A = muhit.olam('ZZA')
B = muhit.olam('ZZB')
from users.models import CustomUser
ADMIN = CustomUser.objects.create_superuser('zz_admin', password=muhit.PAROL)

# Kodda o'qiladigan barcha kiritma kalitlari
KALITLAR = set()
for f in glob.glob(muhit.LOYIHA + '/**/*.py', recursive=True):
    if any(x in f for x in ('migrations', 'tests', '.venv', 'staticfiles')):
        continue
    matn = open(f, encoding='utf-8', errors='ignore').read()
    KALITLAR |= set(re.findall(r"""(?:POST|GET|data|d|s|x|it|item|q|g|p|params|acc|query_params)\.get\(\s*f?['"]([A-Za-z_][\w.]*)['"]""", matn))
KALITLAR |= {'mahsulotlar', 'qatorlar', 'sotuvlar', 'gps', 'account', 'params', 'method', 'id'}
KALITLAR -= {'HTTP_AUTHORIZATION', 'REMOTE_ADDR'}

ROLLAR = [('anon', None), ('egasi', A['egasi']), ('sotuvchi', A['sotuvchi']), ('dist', A['dist_u']), ('zavod', A['zavod_u']),
          ('hayd', A['hayd_u']), ('mijoz', A['mijoz']), ('admin', ADMIN)]
import os
if os.environ.get('AUDIT_ROLLAR'):          # bir nechta jarayonga bo'lib yurgizish uchun (10 daqiqalik chegara)
    ROLLAR = [r for r in ROLLAR if r[0] in os.environ['AUDIT_ROLLAR'].split(',')]

UZUN = 'x' * 3000
QIYMATLAR = [
    ('abc', 'abc'), ('manfiy', '-1'), ('nol', '0'), ('katta', '99999999999999999999999'), ('bosh', ''),
    ('nan', 'NaN'), ('inf', 'Infinity'), ('uzun', UZUN), ('xss', '<script>alert(1)</script>${7*7}{{7*7}}'),
    ('sql', "1' OR '1'='1"), ('kasr', '1.5'), ('unicode', 'ʻoʻzbek\x00\ud83d'.encode('utf-8', 'ignore').decode()),
]
JSON_QIYMATLAR = [('royxat', []), ('lugat', {}), ('null', None), ('son', 12345), ('manfiy_son', -5), ('bool', True),
                  ('ichma_royxat', [1, 'a', None, {}, []]), ('ichma_lugat', {'id': 'abc', 'soni': 'abc', 'cm_id': None}),
                  ('lugatlar', [{'id': 'abc', 'soni': 'x'}, {'id': -1, 'soni': -1}, {'id': 10**30, 'soni': 10**30}, 'satr', 5]),
                  ('float', 1e308)]

xatolar = {}        # (istisno_joyi) -> {'tb':.., 'holatlar': [...]}
_oxirgi = {}


def _istisno(sender, request=None, **kw):
    et, ev, tb = sys.exc_info()
    kadrlar = traceback.extract_tb(tb)
    loyiha = [k for k in kadrlar if 'site-packages' not in k.filename and 'savdoyim26.08' in k.filename]
    joy = loyiha[-1] if loyiha else kadrlar[-1]
    _oxirgi['kalit'] = f"{joy.filename.split('savdoyim26.08')[-1].lstrip(chr(92))}:{joy.lineno} {et.__name__}: {str(ev)[:140]}"
    _oxirgi['tb'] = ''.join(traceback.format_exception(et, ev, tb)[-6:])


signals.got_request_exception.connect(_istisno)

soni = 0
statuslar = {}


def yubor(c, rol, metod, yol, tavsif, **kw):
    global soni
    soni += 1
    _oxirgi.clear()
    cache.clear()                      # throttle/ip cheklovlari qamrovni kamaytirmasin
    try:
        r = getattr(c, metod)(yol, **kw)
        kod = r.status_code
    except Exception as e:             # view'dan tashqaridagi (middleware) istisno
        kod = 500
        _oxirgi.setdefault('kalit', f"KLIENT {type(e).__name__}: {str(e)[:140]}")
        _oxirgi.setdefault('tb', traceback.format_exc()[-1500:])
    statuslar[kod] = statuslar.get(kod, 0) + 1
    if kod >= 500 and kod != 503:
        k = _oxirgi.get('kalit') or f'HTTP {kod} (istisnosiz)'
        x = xatolar.setdefault(k, {'tb': _oxirgi.get('tb', ''), 'holatlar': []})
        if len(x['holatlar']) < 6:
            x['holatlar'].append(f"{rol} {metod.upper()} {yol} [{tavsif}]")
    return kod


urllar = muhit.barcha_urllar()
print(f"URL: {len(urllar)}, kalitlar: {len(KALITLAR)}, rollar: {len(ROLLAR)}")
boshlandi = time.time()

for rol, user in ROLLAR:
    c = Client(raise_request_exception=False)
    if user:
        c.force_login(user)
    for nom, yol_p, _p in urllar:
        if 'logout' in yol_p:
            continue
        for buz, buz_nom in ((None, 'ozi'), (999999999, 'yoq_id'), ('0', 'nol_id')):
            yol = muhit.yol_yasa(yol_p, nom, A, buz=buz)
            if buz is not None and yol == muhit.yol_yasa(yol_p, nom, A):
                continue
            yubor(c, rol, 'get', yol, f'{buz_nom}')
            yubor(c, rol, 'get', yol, f'{buz_nom}+qs', data={k: 'abc' for k in ('q', 'page', 'holat', 'davr', 'sana', 'lat', 'lng',
                                                                             'tolov', 'd', 'z', 'j', 'kategoriya', 'barkod',
                                                                             'oxirgi_id', 'dokon', 'buyurtma', 'json', 'hammasi')})
            if buz is not None:
                yubor(c, rol, 'post', yol, f'{buz_nom}+bosh')
                continue
            yubor(c, rol, 'get', yol, 'qs-xss', data={'q': "<script>'\"`${1}", 'page': '-1', 'holat': 'x' * 300, 'davr': '0',
                                                      'sana': '2026-13-45', 'lat': 'NaN', 'lng': 'inf', 'tolov': '9' * 30,
                                                      'oxirgi_id': '9' * 40, 'buyurtma': '9' * 40, 'dokon': '-1'})
            yubor(c, rol, 'post', yol, 'bosh')
            yubor(c, rol, 'post', yol, 'buzuq-json', data='{"a":', content_type='application/json')
            yubor(c, rol, 'post', yol, 'json-royxat', data='[]', content_type='application/json')
            yubor(c, rol, 'post', yol, 'json-satr', data='"abc"', content_type='application/json')
            yubor(c, rol, 'post', yol, 'json-null', data='null', content_type='application/json')
            yubor(c, rol, 'put', yol, 'put', data='{}', content_type='application/json')
            yubor(c, rol, 'delete', yol, 'delete')
            for qn, q in QIYMATLAR:
                yubor(c, rol, 'post', yol, f'forma:{qn}', data={k: q for k in KALITLAR})
                yubor(c, rol, 'post', yol, f'json:{qn}', data=json.dumps({k: q for k in KALITLAR}), content_type='application/json',
                      HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            for qn, q in JSON_QIYMATLAR:
                yubor(c, rol, 'post', yol, f'json:{qn}', data=json.dumps({k: q for k in KALITLAR}), content_type='application/json',
                      HTTP_X_REQUESTED_WITH='XMLHttpRequest')
    print(f"  {rol}: jami {soni} so'rov, {len(xatolar)} xil 500, {time.time() - boshlandi:.0f}s", flush=True)

natija = {'sorovlar': soni, 'statuslar': statuslar, 'xatolar': xatolar}
chiqish = muhit.natija_fayli('fuzz_natija.json')
json.dump(natija, open(chiqish, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print("\nSTATUSLAR:", dict(sorted(statuslar.items())))
print(f"\n=== {len(xatolar)} XIL 500 ===")
for k, v in sorted(xatolar.items()):
    print('\n●', k)
    for h in v['holatlar'][:3]:
        print('    ', h[:170])
muhit.yop()

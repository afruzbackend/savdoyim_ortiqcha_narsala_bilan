"""IDOR/BOLA: A olami foydalanuvchilari B olami obyektlariga (URL va so'rov tanasidagi ID orqali) murojaat qiladi.
  • GET — javobda B belgisi (ZZB) chiqsa: ma'lumot sizib chiqishi nomzodi.
  • POST — B ga tegishli qator o'zgarsa/o'chsa yoki B obyektiga bog'langan yangi qator paydo bo'lsa: nomzod.
Natijani qo'lda tasniflash kerak (marketplace'da ba'zi kesishuvlar qonuniy: mijoz begona do'kondan buyurtma beradi)."""
import itertools
import json
import sys

import muhit
from django.apps import apps
from django.core.cache import cache
from django.forms.models import model_to_dict
from django.test import Client

LOYIHA_APP = {'users', 'dokon', 'mahsulot', 'buyurtma', 'kassa', 'soliq', 'chat', 'yetkazib_beruvchi', 'taminot', 'obuna',
              'authtoken'}
MODELLAR = [m for m in apps.get_models() if m._meta.app_label in LOYIHA_APP]
E_TIBORSIZ = {'last_login', 'yangilangan', 'oxirgi_faollik', 'password'}


def dump():
    d = {}
    for m in MODELLAR:
        mgr = getattr(m, 'hammasi', m._default_manager)
        for obj in mgr.all():
            try:
                q = {k: str(v) for k, v in model_to_dict(obj).items() if k not in E_TIBORSIZ}
            except Exception:
                q = {}
            d[(m._meta.label, obj.pk)] = q
    return d


A = muhit.olam('ZZA')
oldin_b = set(dump())
B = muhit.olam('ZZB')
B_QATORLAR = set(dump()) - oldin_b           # B olami yaratgan barcha qatorlar
from users.models import CustomUser
print(f"B qatorlari: {len(B_QATORLAR)}")


def b_ga_tegishli(label, pk, qator):
    return (label, pk) in B_QATORLAR


def b_ga_boglangan(label, qator):
    """Yangi qator B obyektiga FK orqali bog'langanmi."""
    model = apps.get_model(label)
    for f in model._meta.get_fields():
        if getattr(f, 'many_to_one', False) or getattr(f, 'one_to_one', False):
            if f.concrete and str(qator.get(f.name)) not in ('None', ''):
                try:
                    if (f.related_model._meta.label, int(qator[f.name])) in B_QATORLAR:
                        return f.name
                except (ValueError, TypeError):
                    pass
    return None


def tana(o, **almash):
    """B obyektlari ID'lari bilan "ishlaydigan" so'rov tanasi."""
    t = {
        'mahsulot_id': o['mah'].id, 'product_id': o['mah'].id, 'chek_id': o['chek'].id, 'qarz_id': o['qarz'].id,
        'dokon_id': o['dokon'].id, 'distribyutor_id': o['dist'].id, 'sotuvchi_id': o['sp'].id, 'tolov_id': o['kqr'].id,
        'item_id': o['savat_item'].id, 'foydalanuvchi_id': o['egasi'].id, 'baholanuvchi_id': o['egasi'].id,
        'zavod_id': o['zavod'].id, 'yetkazuvchi_id': o['hayd'].id, 'buyurtma_id': o['buyurtma'].id,
        'onlayn_id': o['kqr'].id, 'barkod': o['jon'].barkod, 'dokon_username': o['egasi'].username,
        'username': o['egasi'].username, 'tolash_turi': 'naqd', 'tolov_turi': 'naqd', 'usul': 'naqd', 'provayder': 'payme',
        'summa': '1000', 'soni': '1', 'narx': '7777', 'nomi': 'ZZAHUJUM', 'izoh': 'ZZAHUJUM', 'matn': 'ZZAHUJUM',
        'yulduz': '1', 'sabab': 'boshqa', 'kanal': 'karta', 'limit': '1', 'kun': '1', 'faol': 'on', 'first_name': 'ZZAHUJUM',
        'lat': 41.31, 'lng': 69.21, 'latitude': 41.31, 'longitude': 69.21, 'aniqlik': 10, 'savol': 'salom', 'stir': '123456789',
        'kod': '123456', 'sayt': '1', 'bot': '1', 'oylar': '1', 'tarif': '1', 'tanlov': '1|karta', 'rozilik': True,
        'boshlangich_naqd': '0', 'real_naqd': '0', 'berilgan': '100000', 'mijoz_ism': 'ZZAHUJUM', 'karta_raqam': '8600123456789012',
        'karta_egasi': 'ZZAHUJUM', 'payme_merchant_id': '5e730e8e0b852a417aa49cec', 'payme_kalit': 'zzahujum',
        'mahsulotlar': [{'id': o['mah'].id, 'soni': 1}, {'id': o['kat_mah'].id, 'soni': 1}, {'id': o['zav_mah'].id, 'soni': 1}],
        'qatorlar': [{'cm_id': o['cm'].id, 'soni': 1, 'mahsulot_id': o['kat_mah'].id, 'tannarx': 1, 'id': o['kat_mah'].id}],
        f"qty_{o['cm'].id}": '1', f"real_{o['inv_item'].id}": '7', f"izoh_{o['inv_item'].id}": 'ZZAHUJUM',
        'sotuvlar': [{'uuid': 'zzahujum-1234567', 'mahsulotlar': [{'id': o['mah'].id, 'soni': 1}], 'tolash_turi': 'naqd'}],
        'gps': {'lat': 41.31, 'lng': 69.21, 'aniqlik': 10}, 'nuqtalar': [{'lat': 41.31, 'lng': 69.21, 'aniqlik': 10}],
    }
    t.update(almash)
    return t


VARIANTLAR = {
    'holat': ['bekor', 'qabul_qilindi', 'yolda', 'yetkazildi', 'tolov', 'jonatildi', 'olib_ketildi'],
    'amal': ['', 'saqla', 'ochir', 'uzish', 'yoq', 'karta_tasdiq', 'karta_saqla', 'karta_uzish', 'payme_uzish', 'payme_saqla',
             'tarif', 'sinov', 'yashir', 'tikla', 'eslatma'],
    'action': ['add', 'clear', 'set', 'yakunla', 'bekor', 'saqla', 'notif', 'name', 'stir', 'reset', 'send_code'],
    'harakat': ['qabul', 'rad', 'tasdiqlash', 'kirim', 'chiqim'],
    'natija': ['tushdi', 'tushmadi'],
}
eng_uzun = max(len(v) for v in VARIANTLAR.values())
RAUNDLAR = [{k: v[i % len(v)] for k, v in VARIANTLAR.items()} for i in range(eng_uzun)]

ROLLAR = [('anon', None), ('egasi', A['egasi']), ('sotuvchi', A['sotuvchi']), ('dist', A['dist_u']), ('zavod', A['zavod_u']),
          ('hayd', A['hayd_u']), ('mijoz', A['mijoz'])]
import os
if os.environ.get('AUDIT_ROLLAR'):          # bir nechta jarayonga bo'lib yurgizish uchun (10 daqiqalik chegara)
    ROLLAR = [r for r in ROLLAR if r[0] in os.environ['AUDIT_ROLLAR'].split(',')]

oqish, yozish = [], []
urllar = muhit.barcha_urllar()
holat = dump()

for rol, user in ROLLAR:
    c = Client(raise_request_exception=False)
    if user:
        c.force_login(user)
    for nom, yol_p, _p in urllar:
        if 'logout' in yol_p or 'media' in yol_p:
            continue
        yol = muhit.yol_yasa(yol_p, nom, B)                 # URL'da B ning ID'lari
        # ── O'QISH ──
        for qs in ({}, {'q': 'ZZB', 'd': B['dist'].id, 'j': B['jon'].id, 'dokon': B['dokon'].id, 'buyurtma': B['buyurtma'].id,
                        'z': B['zavod'].id, 'tolov': B['kqr'].id, 'barkod': B['mah'].barkod, 'hammasi': '1', 'holat': 'hammasi'}):
            cache.clear()
            r = c.get(yol, data=qs)
            if r.status_code == 200:
                matn = r.content.decode('utf-8', 'ignore')
                if 'ZZB' in matn:
                    import re
                    topildi = sorted(set(re.findall(r'ZZB[A-Za-z_]+', matn)))[:8]
                    oqish.append((rol, nom, yol, bool(qs), topildi))
                    break
        # ── YOZISH ──
        rad405 = False
        for raund in RAUNDLAR:
            if rad405:
                break
            for ct in ('json', 'forma'):
                cache.clear()
                t = tana(B, **raund)
                if ct == 'json':
                    r = c.post(yol, data=json.dumps(t), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
                else:
                    r = c.post(yol, data={k: (v if isinstance(v, (str, int, float)) else json.dumps(v)) for k, v in t.items()})
                if r.status_code in (401, 403, 404, 405):
                    rad405 = rad405 or r.status_code == 405
                    continue
                yangi = dump()
                if yangi != holat:
                    for kalit in set(holat) | set(yangi):
                        e, y = holat.get(kalit), yangi.get(kalit)
                        if e == y:
                            continue
                        label, pk = kalit
                        if e is not None and b_ga_tegishli(label, pk, e):
                            farq = ({k: (e.get(k), y.get(k)) for k in e if y is not None and e.get(k) != y.get(k)}
                                    if y is not None else 'OCHIRILDI')
                            yozish.append((rol, nom, yol, ct, raund, r.status_code, f'B.{label}#{pk}', str(farq)[:230]))
                        elif e is None:
                            fk = b_ga_boglangan(label, y)
                            if fk:
                                yozish.append((rol, nom, yol, ct, raund, r.status_code, f'YANGI {label}#{pk} -> B.{fk}', str(y)[:200]))
                    holat = yangi
    print(f"  {rol}: o'qish nomzodlari {len(oqish)}, yozish nomzodlari {len(yozish)}", flush=True)

print("\n=== O'QISH: A foydalanuvchisi javobida B belgisi ===")
for (rol, nom), g in itertools.groupby(sorted(oqish), key=lambda x: (x[0], x[1])):
    g = list(g)
    print(f"{rol:9} {nom:32} {g[0][2][:48]:48} {'+qs' if g[0][3] else '   '} {g[0][4]}")

print("\n=== YOZISH: A foydalanuvchisi B qatorini o'zgartirdi / B ga bog'liq qator yaratdi ===")
korilgan = set()
for x in yozish:
    kalit = (x[0], x[1], x[6].split('#')[0])
    if kalit in korilgan:
        continue
    korilgan.add(kalit)
    print(f"{x[0]:9} {x[1]:30} [{x[5]}] {x[6]:55} {x[7][:150]}")
json.dump({'oqish': oqish, 'yozish': yozish}, open(muhit.natija_fayli('idor_natija.json'), 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1, default=str)
muhit.yop()

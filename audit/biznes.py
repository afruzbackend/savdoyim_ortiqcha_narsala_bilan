"""Biznes-oqim va topilma tekshiruvlari. Har qator: [OK] kutilgandek / [BUG] nuqson takrorlandi.
Tuzatishdan OLDIN va KEYIN ishga tushiriladi (regressiya)."""
import json
import sys
from decimal import Decimal
from unittest import mock

import muhit
from django.core.cache import cache
from django.test import Client

A = muhit.olam('ZZA')
natijalar = []


def qayd(kod, nom, ok, tafsilot=''):
    natijalar.append((kod, ok))
    print(f"[{'OK ' if ok else 'BUG'}] {kod}: {nom}" + (f"  -> {tafsilot}" if tafsilot else ''), flush=True)


def klient(user=None):
    c = Client(raise_request_exception=False)
    if user:
        c.force_login(user)
    return c


def jpost(c, yol, data):
    return c.post(yol, json.dumps(data), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')


from mahsulot.models import Mahsulot
from kassa.models import Kassa, SavdoChek, QarzDaftar, Qaytarish, Smena
from users.models import CustomUser

egasi, sotuvchi = klient(A['egasi']), klient(A['sotuvchi'])
m = A['mah']

# ── B1. Ombor: 100 -> 7 sotildi -> 93 -> 10 sotildi -> 83; kassa balansi mos oshadi ──
k0 = Kassa.objects.get(dokon=A['dokon']).balans
r1 = jpost(sotuvchi, '/checkout/kassa/savdo/', {'mahsulotlar': [{'id': m.id, 'soni': 7}], 'tolash_turi': 'naqd', 'berilgan': 50000})
r2 = jpost(sotuvchi, '/checkout/kassa/savdo/', {'mahsulotlar': [{'id': m.id, 'soni': 10}], 'tolash_turi': 'karta'})
m.refresh_from_db()
k1 = Kassa.objects.get(dokon=A['dokon']).balans
qayd('B1', "Sotuv: ombor 100->93->83, kassa +85 000, qaytim 15 000",
     r1.status_code == 200 and r2.status_code == 200 and m.soni == 83 and k1 - k0 == 85000 and r1.json()['qaytim'] == 15000,
     f"soni={m.soni} kassa_farq={k1 - k0} qaytim={r1.json().get('qaytim') if r1.status_code == 200 else r1.content[:80]}")

# ── B2. Ortiqcha sotish rad etiladi, ombor manfiy bo'lmaydi ──
r = jpost(sotuvchi, '/checkout/kassa/savdo/', {'mahsulotlar': [{'id': m.id, 'soni': 84}], 'tolash_turi': 'naqd'})
m.refresh_from_db()
qayd('B2', "Qoldiqdan ko'p sotish rad etiladi (400), ombor o'zgarmaydi", r.status_code == 400 and m.soni == 83, f"{r.status_code} soni={m.soni}")

# ── B3. Poyga: ikki so'rov bir xil eski qoldiqni o'qigan bo'lsa ham ombor manfiy bo'lmaydi ──
from kassa.savdo_service import savdo_yarat, SavdoXato
eski = Mahsulot.objects.get(id=m.id)          # "eski" o'qilgan nusxa: soni=83
Mahsulot.objects.filter(id=m.id).update(soni=5)   # boshqa kassa shu orada 78 ta sotdi
asl_get = Mahsulot.objects.get
try:
    with mock.patch.object(type(Mahsulot.objects), 'get', lambda self, **kw: eski if kw.get('id') == m.id else asl_get(**kw)):
        savdo_yarat(A['dokon'], A['sotuvchi'], [{'id': m.id, 'soni': 10}])
    poyga_ok = False
except SavdoXato as e:
    poyga_ok = e.code == 409
m.refresh_from_db()
qayd('B3', "Poyga: eskirgan qoldiq bilan sotuv 409 beradi, chek yozilmaydi, ombor 5 da qoladi", poyga_ok and m.soni == 5, f"soni={m.soni}")
Mahsulot.objects.filter(id=m.id).update(soni=83)

# ── B4. Bir so'rovda bitta mahsulot ikki qatorda (jami qoldiqdan ko'p) ──
cheklar0 = SavdoChek.objects.count()
r = jpost(sotuvchi, '/checkout/kassa/savdo/', {'mahsulotlar': [{'id': m.id, 'soni': 50}, {'id': m.id, 'soni': 50}], 'tolash_turi': 'naqd'})
m.refresh_from_db()
qayd('B4', "Takror qatorlar bilan ortiqcha sotish: rad, tranzaksiya to'liq qaytadi", r.status_code in (400, 409) and m.soni == 83
     and SavdoChek.objects.count() == cheklar0, f"{r.status_code} soni={m.soni}")

# ── B5. Qarz + chegirma chekini to'liq qaytarish: qaytariladigan pul chek summasidan oshmasligi kerak ──
r = jpost(egasi, '/checkout/kassa/savdo/', {'mahsulotlar': [{'id': m.id, 'soni': 20}], 'tolash_turi': 'qarz', 'chegirma': 20000,
                                           'mijoz_ism': 'Chegirma Test', 'mijoz_telefon': '+998935550011'})
chek = SavdoChek.objects.get(id=r.json()['chek_id'])
kb = Kassa.objects.get(dokon=A['dokon']).balans
cm = chek.mahsulotlar.get()
r = egasi.post('/checkout/kassa/qaytarish/qil/', {'chek_id': chek.id, f'qty_{cm.id}': '20', 'sabab': 'mijoz'})
ka = Kassa.objects.get(dokon=A['dokon']).balans
qt = Qaytarish.objects.filter(chek=chek).first()
qayd('B5', "Chegirmali (80 000) qarz chekini qaytarish: qaytarish <= 80 000 va kassadan pul chiqmaydi",
     qt is not None and qt.summa <= chek.jami and ka == kb, f"chek.jami={chek.jami} qaytarildi={qt.summa if qt else None} kassa_farq={ka - kb}")

# ── B6. Qisman qaytarishlar yig'indisi chek summasidan oshmaydi (yaxlitlash) ──
r = jpost(egasi, '/checkout/kassa/savdo/', {'mahsulotlar': [{'id': m.id, 'soni': 3}], 'tolash_turi': 'qarz', 'chegirma': 1000,
                                           'mijoz_ism': 'Yaxlit Test', 'mijoz_telefon': '+998935550012'})
chek6 = SavdoChek.objects.get(id=r.json()['chek_id'])
cm6 = chek6.mahsulotlar.get()
for _ in range(3):
    egasi.post('/checkout/kassa/qaytarish/qil/', {'chek_id': chek6.id, f'qty_{cm6.id}': '1', 'sabab': 'mijoz'})
jami_q = sum(q.summa for q in Qaytarish.objects.filter(chek=chek6))
qz = QarzDaftar.objects.get(chek=chek6)
qayd('B6', "3 marta qisman qaytarish: jami == chek summasi (14 000), qarz 0 ga tushadi", jami_q == chek6.jami and qz.summa == 0,
     f"chek={chek6.jami} qaytarilgan_jami={jami_q} qolgan_qarz={qz.summa}")

# ── B7. Qaytarish: ortiqcha son rad etiladi; ikki marta to'liq qaytarib bo'lmaydi ──
r = jpost(sotuvchi, '/checkout/kassa/savdo/', {'mahsulotlar': [{'id': m.id, 'soni': 2}], 'tolash_turi': 'naqd'})
chek7 = SavdoChek.objects.get(id=r.json()['chek_id'])
cm7 = chek7.mahsulotlar.get()
s0 = Mahsulot.objects.get(id=m.id).soni
sotuvchi.post('/checkout/kassa/qaytarish/qil/', {'chek_id': chek7.id, f'qty_{cm7.id}': '2', 'sabab': 'xato'})
sotuvchi.post('/checkout/kassa/qaytarish/qil/', {'chek_id': chek7.id, f'qty_{cm7.id}': '2', 'sabab': 'xato'})
s1 = Mahsulot.objects.get(id=m.id).soni
qayd('B7', "Bir chekni ikki marta to'liq qaytarish: faqat bir marta (ombor +2)", s1 - s0 == 2 and Qaytarish.objects.filter(chek=chek7).count() == 1,
     f"ombor_farq={s1 - s0}")

# ── B8. Qarz to'lash: qisman, ortiqcha, takror ──
qz8 = QarzDaftar.objects.filter(dokon=A['dokon'], to_langan=False, summa__gt=0).first()
qol = qz8.summa
r1 = jpost(sotuvchi, f'/checkout/kassa/qarz/{qz8.id}/tolash/', {'summa': '1000'})
r2 = jpost(sotuvchi, f'/checkout/kassa/qarz/{qz8.id}/tolash/', {'summa': str(qol)})          # qolgandan ko'p
r3 = jpost(sotuvchi, f'/checkout/kassa/qarz/{qz8.id}/tolash/', {'summa': '-5'})
r4 = jpost(sotuvchi, f'/checkout/kassa/qarz/{qz8.id}/tolash/', {})                            # hammasi
r5 = jpost(sotuvchi, f'/checkout/kassa/qarz/{qz8.id}/tolash/', {})                            # takror
qz8.refresh_from_db()
qayd('B8', "Qarz: qisman 200, ortiqcha 400, manfiy 400, to'liq 200, takror 404; qoldiq 0",
     [r1.status_code, r2.status_code, r3.status_code, r4.status_code, r5.status_code] == [200, 400, 400, 200, 404]
     and qz8.to_langan and qz8.summa == 0 and qz8.tolangan_summa == qol,
     f"{[r1.status_code, r2.status_code, r3.status_code, r4.status_code, r5.status_code]} tolangan={qz8.tolangan_summa}")

# ── B9. Smena yopiq bo'lsa sotib bo'lmaydi; ikki marta yopish xavfsiz ──
sotuvchi.post('/checkout/kassa/smena/yopish/', {'real_naqd': '0'})
r = jpost(sotuvchi, '/checkout/kassa/savdo/', {'mahsulotlar': [{'id': m.id, 'soni': 1}], 'tolash_turi': 'naqd'})
r2 = sotuvchi.post('/checkout/kassa/smena/yopish/', {})
qayd('B9', "Smena yopiq: sotuv 400; qayta yopish xatosiz", r.status_code == 400 and r2.status_code in (200, 302), f"{r.status_code}/{r2.status_code}")
sotuvchi.post('/checkout/kassa/smena/ochish/', {'boshlangich_naqd': '0'})
sotuvchi.post('/checkout/kassa/smena/ochish/', {'boshlangich_naqd': '0'})
qayd('B9b', "Ikki marta smena ochish: bitta ochiq smena", Smena.objects.filter(dokon=A['dokon'], holat='ochiq').count() == 1)

# ── B10. Hisobot sahifasidagi "jami savdo" qaytarishlarni ayiradimi (grafik va Telegram bilan bir xil) ──
from kassa.hisobot_service import kunlik_hisobot
from django.utils import timezone
sof = kunlik_hisobot(A['dokon'], timezone.localdate())['jami_savdo']
r = egasi.get('/checkout/kassa/hisobot/?davr=kunlik')
sahifa_jami = r.context['jami_savdo'] if r.context else None
qayd('B10', "Hisobot sahifasi jami savdosi = sof savdo (qaytarishlarsiz)", sahifa_jami == sof, f"sahifa={sahifa_jami} sof={sof}")

# ── B11. Soliq hisobi qaytarilgan savdoni ayiradimi ──
r = egasi.get('/tax/soliq/api/')
soliq_savdo = Decimal(str(r.json()['kunlik']['savdo']))
qayd('B11', "Soliq bazasi (kunlik) = sof savdo", soliq_savdo == sof, f"soliq={soliq_savdo} sof={sof}")

# ── B12. Ro'yxatdan o'tish: noto'g'ri koordinata 500 bermasin va profilsiz foydalanuvchi qolmasin ──
cache.clear()
c = klient()
r = c.post('/user/register/', {'username': 'zz_orphan', 'password': 'Kuchli!parol77', 'ism': 'Orphan', 'rol': 'dokon_egasi',
                               'rozilik': 'on', 'dokon_nomi': 'X', 'latitude': 'abc', 'longitude': 'def'})
u = CustomUser.objects.filter(username='zz_orphan').first()
qayd('B12', "Register lat='abc': 500 emas va profilsiz (yetim) user yaratilmaydi",
     r.status_code != 500 and (u is None or hasattr(u, 'dokon_profil')), f"status={r.status_code} user={'bor' if u else 'yoq'}"
     f" profil={'bor' if u and hasattr(u, 'dokon_profil') else 'yoq'}")

# ── B13. Profilsiz do'kon egasi: cheksiz redirect bo'lmasin ──
yetim = CustomUser.objects.create_user('zz_yetim', password=muhit.PAROL, rol='dokon_egasi', tasdiqlangan=True)
c = klient(yetim)
r = c.get('/', follow=False)
zanjir, yol = [], '/'
for _ in range(8):
    r = c.get(yol)
    if r.status_code not in (301, 302):
        break
    yol = r['Location']
    zanjir.append(yol)
qayd('B13', "Profilsiz do'kon egasi: redirect halqasi yo'q", r.status_code == 200, f"oxirgi={r.status_code} zanjir={zanjir[:5]}")

# ── B14. Saqlangan XSS: qarzdor ismi JS shablon-satri ichida bajarilmasligi kerak ──
from kassa.models import Qarzdor
qd = Qarzdor.objects.create(dokon=A['dokon'], ism='${alert(document.domain)}', telefon='+998901234599')
QarzDaftar.objects.create(dokon=A['dokon'], qarzdor=qd, mijoz_ism=qd.ism, summa=1000)
html = egasi.get(f'/checkout/kassa/qarzdor/{qd.id}/').content.decode()
import re
# <script> ichida ism oldidan backticklar soni toq bo'lsa — u ochiq template-literal ichida (bajariladi)
xavfli = any(blok[:m.start()].count('`') % 2 == 1
             for blok in re.findall(r'<script[^>]*>(.*?)</script>', html, re.S)
             for m in re.finditer(r'\$\{alert\(document\.domain\)\}', blok))
qayd('B14', "Qarzdor ismi `...${...}...` shablon-satri ichiga kod bo'lib tushmaydi", not xavfli)

# ── B15. Inventarizatsiya: 1600 mahsulotli sanoqni saqlash (maydonlar soni chegarasi) ──
from mahsulot.models import Inventarizatsiya, InventarizatsiyaItem
inv = Inventarizatsiya.objects.create(dokon=A['dokon'], boshlagan=A['egasi'])
Inventarizatsiya.objects.filter(dokon=A['dokon'], holat='ochiq').exclude(id=inv.id).update(holat='bekor')
InventarizatsiyaItem.objects.bulk_create([InventarizatsiyaItem(inventarizatsiya=inv, mahsulot=m, mahsulot_nomi=f'T{i}', tizim_soni=1)
                                          for i in range(1600)])
data = {'action': 'saqla'}
for it in inv.itemlar.all():
    data[f'real_{it.id}'] = '1'
    data[f'izoh_{it.id}'] = ''
r = egasi.post(f'/product/inventarizatsiya/{inv.id}/saqlash/', data)
qayd('B15', "1600 qatorli sanoq saqlanadi (3200 maydon)", r.status_code in (200, 302), f"status={r.status_code}")
inv.holat = 'bekor'; inv.save()

# ── B16. Ombor bashorati: juda sekin sotiladigan katta qoldiq sahifani yiqitmasin ──
from kassa.hisobot_service import _bashorat_tafsil
try:
    _bashorat_tafsil(mock.Mock(soni=Decimal('50000')), {'rate': 0.001, 'sotuv_kunlari': 1, 'trend': 'barqaror'})
    b16 = True
except OverflowError:
    b16 = False
qayd('B16', "Bashorat: 50 000 qoldiq / 0.001 kunlik talab — OverflowError yo'q", b16)

# ── B17. Joylashuv: NaN/chegaradan tashqari koordinata saqlanmaydi ──
mij = klient(A['mijoz'])
r = mij.post('/user/api/users/location/', '{"latitude": NaN, "longitude": 1e400}', content_type='application/json')
A['mijoz'].refresh_from_db()
import math
lat = A['mijoz'].latitude
qayd('B17', "update_location NaN/Infinity ni rad etadi", r.status_code == 400 and (lat is None or math.isfinite(lat)), f"status={r.status_code} lat={lat}")
r = mij.post('/user/api/users/location/', '{"latitude": 500, "longitude": -900}', content_type='application/json')
qayd('B17b', "update_location 500/-900 ni rad etadi", r.status_code == 400, f"status={r.status_code}")

# ── B18. Mahsulot: bo'sh nom va manfiy narx qabul qilinmaydi ──
n0 = Mahsulot.objects.filter(dokon=A['dokon']).count()
r1 = egasi.post('/product/mahsulot/qoshish/', {'nomi': '   ', 'narx': '1000', 'soni': '1'})
r2 = egasi.post('/product/mahsulot/qoshish/', {'nomi': 'Manfiy', 'narx': '-5000', 'soni': '1'})
qayd('B18', "Mahsulot qo'shish: bo'sh nom va manfiy narx rad etiladi", r1.status_code == 400 and r2.status_code == 400
     and Mahsulot.objects.filter(dokon=A['dokon']).count() == n0, f"{r1.status_code}/{r2.status_code}")

# ── B19. Obuna: kartadan to'lashni ikki marta bosish — pul bir marta yechiladi ──
from obuna.models import Tarif, ObunaTolov
from obuna import services as ob
tarif = Tarif.objects.filter(faol=True).order_by('narx').first()
obuna = ob.obuna_ol(A['dokon'])
obuna.karta_token = 'tok'; obuna.boshlandi = timezone.now(); obuna.tarif = tarif; obuna.save()
yechildi = []
with mock.patch('obuna.payme.yech', side_effect=lambda *a, **k: yechildi.append(1) or 'chek1'), \
        mock.patch('obuna.payme.ulanganmi', return_value=True):
    egasi.post('/obuna/tolash/', {'tanlov': f'{tarif.id}|karta', 'oylar': '1'})
    egasi.post('/obuna/tolash/', {'tanlov': f'{tarif.id}|karta', 'oylar': '1'})
qayd('B19', "Obuna: ketma-ket ikki 'kartadan to'lash' — bitta yechish", len(yechildi) == 1, f"yechishlar={len(yechildi)}")

# ── B20. Obuna: webhook kelmasa ham to'langan hisob obuna sahifasi ochilganda faollashadi ──
t = ObunaTolov.objects.create(dokon=A['dokon'], tarif=tarif, oylar=1, summa=tarif.narx, tashqi_id='link_1', yaratdi=A['egasi'])
javob = {'bill': {'paid': True, 'amount_minor': int(tarif.narx * 100), 'environment': 'live'},
         'payment': {'amount_minor': int(tarif.narx * 100), 'environment': 'live', 'provider_code': 'payme'}}
with mock.patch('obuna.tezcheck._tezcheck', return_value=javob), mock.patch('obuna.services._platforma', return_value=mock.Mock()):
    cache.clear()
    egasi.get('/obuna/')            # ?tolov= parametrisiz — foydalanuvchi to'lovdan keyin brauzerni yopib, keyin qaytgan
t.refresh_from_db()
qayd('B20', "Kutilayotgan obuna to'lovi /obuna/ ochilganda tekshiriladi (webhook'siz)", t.holat == 'tolandi', f"holat={t.holat}")

# ── B21. Parol tiklash/login: akkauntni begona odam "qulflab qo'ya" olmasin (28 xato, boshqa IP'lardan) ──
cache.clear()
for i in range(30):
    klient().post('/user/login/', {'username': A['egasi'].username, 'password': 'xato'}, REMOTE_ADDR=f'10.9.{i // 6}.{i % 6 + 1}')
r = klient().post('/user/login/', {'username': A['egasi'].username, 'password': muhit.PAROL}, REMOTE_ADDR='10.200.0.1')
qayd('B21', "Hujumchi 30 marta xato kiritgandan keyin ham egasi (toza IP'dan) kira oladi", r.status_code == 302, f"status={r.status_code}")
cache.clear()

# ── B22. API ro'yxatlari cheklangan (sahifalangan) ──
from rest_framework.test import APIClient
api = APIClient(); api.force_authenticate(A['egasi'])
SavdoChek.objects.bulk_create([SavdoChek(dokon=A['dokon'], jami=1) for _ in range(600)])
r = api.get('/api/cheklar/')
soni = len(r.json()) if isinstance(r.json(), list) else len(r.json().get('results', []))
qayd('B22', "/api/cheklar/ bitta javobda ko'pi bilan 200 ta yozuv", soni <= 200, f"qaytdi={soni}")

# ── B23. Telegram bot: bitta chat boshqa hisobga qayta bog'lansa IntegrityError bo'lmaydi ──
from users.models import TelegramLink
from django.db import IntegrityError, transaction
TelegramLink.objects.create(foydalanuvchi=A['sotuvchi'], chat_id=777)
try:
    from users.services import telegram_bogla
    telegram_bogla(A['egasi'], 777, 'tg')
    b23 = TelegramLink.objects.filter(chat_id=777).count() == 1 and TelegramLink.objects.get(chat_id=777).foydalanuvchi_id == A['egasi'].id
except ImportError:
    try:
        with transaction.atomic():
            TelegramLink.objects.update_or_create(foydalanuvchi=A['egasi'], defaults={'chat_id': 777, 'telegram_username': ''})
        b23 = True
    except IntegrityError:
        b23 = False
qayd('B23', "Bot: chat boshqa foydalanuvchiga qayta bog'lanadi (IntegrityError yo'q)", b23)

print(f"\nJAMI: {sum(1 for _, ok in natijalar if ok)} OK, {sum(1 for _, ok in natijalar if not ok)} BUG")
print("BUG:", [k for k, ok in natijalar if not ok])
muhit.yop()

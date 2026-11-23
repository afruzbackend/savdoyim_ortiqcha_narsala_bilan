"""Distribyutor ↔ do'kon hisob-kitobi (nasiya / akt-sverka).

Qoida: do'kon qarzi = do'kon QABUL QILGAN jo'natmalar summasi − to'lovlar.
Qabul qilinmagan (yo'ldagi) jo'natma qarzga kirmaydi — tovar hali do'konda emas.
"""
import logging
from decimal import Decimal, InvalidOperation

from django.db.models import Sum
from django.db.models.functions import Coalesce

from users.services import ServiceError
from .models import Jonatma, DistribyutorTolov, NasiyaShart

from mahsulot.models import BIRLIKLAR, birlik_tozala  # noqa: F401 (qayta eksport)

logger = logging.getLogger(__name__)


# Qisman qabulda qarz — haqiqatan qabul qilingan summa; to'liq qabulda — jo'natma summasi
_QARZ_SUMMA = Coalesce('qabul_summa', 'jami_summa')


def _summa(qs, maydon):
    return qs.aggregate(s=Sum(maydon))['s'] or Decimal('0')


def _qabul_qilingan(distribyutor, dokon=None):
    qs = Jonatma.objects.filter(distribyutor=distribyutor, dokon_qabul=True)
    return qs.filter(manzil_dokon=dokon) if dokon is not None else qs


def _tasdiqlangan(distribyutor, dokon=None):
    """Faqat kassaga topshirilgan/tasdiqlangan to'lovlar (qarzni kamaytiradigan)."""
    qs = DistribyutorTolov.objects.filter(distribyutor=distribyutor, topshirildi=True)
    return qs.filter(dokon=dokon) if dokon else qs


def dokon_balansi(distribyutor, dokon):
    """Bitta do'kon bo'yicha: olgan, to'lagan, qarz (faqat tasdiqlangan to'lovlar)."""
    olgan = _summa(_qabul_qilingan(distribyutor, dokon), _QARZ_SUMMA)
    tolagan = _summa(_tasdiqlangan(distribyutor, dokon), 'summa')
    return {'olgan': olgan, 'tolagan': tolagan, 'qarz': olgan - tolagan}


def _qarz_bulk(qabul_qs, tolangan_map, guruh, idlar, shartlar, bugun=None):
    """Bir nechta do'kon/distribyutor uchun qarz tafsiloti — 2 ta so'rov (N+1 emas).

    `qarz_holati()` ni har mijoz uchun alohida chaqirish 100 qarzdorda ~400 so'rov
    berardi (dashboard har ochilishida). Bu funksiya FIFO hisobini bir marta yuklangan
    ma'lumot ustida bajaradi. Natija: {id: {qarz, limit, muddati_otgan, ..., yaqin_muddat}}.
    """
    from django.utils import timezone
    from datetime import timedelta

    bugun = bugun or timezone.localdate()
    guruh_map = {}
    for r in (qabul_qs.filter(**{f'{guruh}__in': idlar})
              .values('id', guruh, 'qabul_summa', 'jami_summa', 'qabul_sana')
              .order_by('qabul_sana', 'id')):
        guruh_map.setdefault(r[guruh], []).append(r)

    natija = {}
    for oid in idlar:
        shart = shartlar.get(oid)
        kun = shart.kun if shart else 0
        tolangan = tolangan_map.get(oid) or Decimal('0')
        qolgan_tolov = tolangan
        jami_olgan = Decimal('0')
        yosh = {'0-7': Decimal('0'), '8-30': Decimal('0'), '30+': Decimal('0')}
        muddati_otgan = Decimal('0')
        eng_eski = 0
        yaqin_muddat = None
        for r in guruh_map.get(oid, []):
            summa = r['qabul_summa'] if r['qabul_summa'] is not None else r['jami_summa']
            jami_olgan += summa
            yopildi = min(summa, qolgan_tolov)
            qolgan_tolov -= yopildi
            qolgan = summa - yopildi
            if qolgan <= 0:
                continue
            olingan = timezone.localtime(r['qabul_sana']).date() if r['qabul_sana'] else bugun
            necha_kun = (bugun - olingan).days
            muddat = olingan + timedelta(days=kun) if kun else None
            if muddat:
                if yaqin_muddat is None or muddat < yaqin_muddat:
                    yaqin_muddat = muddat
                if bugun > muddat:
                    muddati_otgan += qolgan
            eng_eski = max(eng_eski, necha_kun)
            yosh['0-7' if necha_kun <= 7 else '8-30' if necha_kun <= 30 else '30+'] += qolgan
        natija[oid] = {
            'qarz': jami_olgan - tolangan,      # ortiqcha to'lov = avans
            'limit': shart.limit if shart else Decimal('0'),
            'kun': kun, 'bloklash': bool(shart and shart.bloklash),
            'muddati_otgan': muddati_otgan, 'eng_eski_kun': eng_eski,
            'yosh': yosh, 'yaqin_muddat': yaqin_muddat,
        }
    return natija


def dokonlar_balanslari(distribyutor):
    """Distribyutorning barcha mijoz do'konlari (qarzi kattasi birinchi)."""
    from users.models import DokonEgasiProfil

    olgan = {r['manzil_dokon']: r['s'] for r in _qabul_qilingan(distribyutor)
             .exclude(manzil_dokon=None).values('manzil_dokon').annotate(s=Sum(_QARZ_SUMMA))}
    tolagan = {r['dokon']: r['s'] for r in _tasdiqlangan(distribyutor)
               .values('dokon').annotate(s=Sum('summa'))}
    idlar = set(olgan) | set(tolagan) | set(mijoz_dokonlar(distribyutor).values_list('id', flat=True))
    if not idlar:
        return []
    shartlar = {s.dokon_id: s for s in NasiyaShart.objects.filter(distribyutor=distribyutor,
                                                                 dokon_id__in=idlar)}
    tafsilot = _qarz_bulk(_qabul_qilingan(distribyutor), tolagan, 'manzil_dokon', idlar, shartlar)
    natija = []
    for d in DokonEgasiProfil.objects.filter(id__in=idlar).only('id', 'dokon_nomi', 'manzil'):
        o = olgan.get(d.id) or Decimal('0')
        t = tolagan.get(d.id) or Decimal('0')
        h = tafsilot.get(d.id) or {}
        q = {'dokon': d, 'olgan': o, 'tolagan': t, 'qarz': o - t,
             'muddati_otgan': h.get('muddati_otgan', Decimal('0')), 'limit': h.get('limit') or None,
             'eng_eski_kun': h.get('eng_eski_kun', 0), 'yosh': h.get('yosh')}
        natija.append(q)
    natija.sort(key=lambda x: (x['muddati_otgan'], x['qarz']), reverse=True)
    return natija


def distribyutorlar_balanslari(dokon):
    """Do'kon tomoni: qaysi distribyutorga qancha qarzim bor."""
    from users.models import DistribyutorProfil

    olgan = {r['distribyutor']: r['s'] for r in Jonatma.objects
             .filter(manzil_dokon=dokon, dokon_qabul=True)
             .values('distribyutor').annotate(s=Sum(_QARZ_SUMMA))}
    tolagan = {r['distribyutor']: r['s'] for r in DistribyutorTolov.objects
               .filter(dokon=dokon, topshirildi=True).values('distribyutor').annotate(s=Sum('summa'))}
    idlar = set(olgan) | set(tolagan)
    if not idlar:
        return []
    shartlar = {s.distribyutor_id: s for s in NasiyaShart.objects.filter(dokon=dokon,
                                                                        distribyutor_id__in=idlar)}
    tafsilot = _qarz_bulk(Jonatma.objects.filter(manzil_dokon=dokon, dokon_qabul=True),
                          tolagan, 'distribyutor', idlar, shartlar)
    natija = []
    for d in DistribyutorProfil.objects.filter(id__in=idlar).only('id', 'kompaniya_nomi'):
        o = olgan.get(d.id) or Decimal('0')
        t = tolagan.get(d.id) or Decimal('0')
        h = tafsilot.get(d.id) or {}
        q = {'distribyutor': d, 'olgan': o, 'tolagan': t, 'qarz': o - t,
             'muddati_otgan': h.get('muddati_otgan', Decimal('0')),
             'yaqin_muddat': h.get('yaqin_muddat')}
        natija.append(q)
    natija.sort(key=lambda x: x['qarz'], reverse=True)
    return natija


def akt_sverka(distribyutor, dokon):
    """Vaqt bo'yicha harakatlar (jo'natma = qarz oshadi, to'lov = kamayadi) + qoldiq."""
    qatorlar = []
    for j in _qabul_qilingan(distribyutor, dokon).order_by('yaratilgan'):
        summa = j.qabul_summa if j.qabul_summa is not None else j.jami_summa
        nomi = (f"Jo'natma #{j.id}" + (" (qisman qabul)" if j.qabul_summa is not None and j.qabul_summa != j.jami_summa else '')
                + (f" · {j.get_tolov_usuli_display()}" if j.tolov_usuli else ''))
        qatorlar.append({'sana': j.qabul_sana or j.yangilangan, 'tur': 'jonatma', 'nomi': nomi,
                         'kirim': summa, 'chiqim': Decimal('0'), 'obj': j})
    for t in DistribyutorTolov.objects.filter(distribyutor=distribyutor, dokon=dokon):
        qatorlar.append({'sana': t.yaratilgan, 'tur': 'tolov',
                         'nomi': f"To'lov ({t.get_tolov_turi_display()})" + (f" — {t.izoh}" if t.izoh else ''),
                         'kirim': Decimal('0'), 'chiqim': t.summa, 'obj': t})
    qatorlar.sort(key=lambda q: q['sana'])
    qoldiq = Decimal('0')
    for q in qatorlar:
        qoldiq += q['kirim'] - q['chiqim']
        q['qoldiq'] = qoldiq
    return qatorlar


def mijoz_dokonlar(distribyutor):
    """Distribyutor bilan aloqasi bor do'konlar: buyurtma bergan yoki tovar olgan.
    Begona distribyutor platformadagi barcha do'konlar ro'yxatini ko'rmasin."""
    from django.db.models import Q
    from users.models import DokonEgasiProfil
    return DokonEgasiProfil.objects.filter(
        Q(buyurtmalar__distribyutor=distribyutor) | Q(kelgan_jonatmalar__distribyutor=distribyutor)
    ).distinct().order_by('dokon_nomi')


def efaktura_tayyorligi(distribyutor, korsat=8):
    """Elektron hisob-faktura (ESF: Didox/Faktura.uz) uchun ma'lumot to'liqmi.
    ESF'da majburiy: sotuvchi MChJ nomi + STIR + manzil, har tovarning IKPU (MXIK) kodi, xaridor STIR'i.
    Bo'lmasa — operatorga o'tilgan kuni to'satdan to'siq bo'ladi; shuning uchun oldindan ko'rsatamiz."""
    import re
    from mahsulot.models import Mahsulot
    stir_ok = bool(re.fullmatch(r'\d{9}|\d{14}', distribyutor.soliq_raqami or ''))
    rekvizit = [
        ("Yuridik nom (MChJ)", bool((distribyutor.mchj_nomi or '').strip())),
        ("STIR (9 xonali)", stir_ok),
        ("Yuridik manzil", bool((distribyutor.manzil or '').strip())),
    ]
    katalog = Mahsulot.objects.filter(distribyutor=distribyutor, dokon__isnull=True, faol=True)
    ikpusiz = katalog.exclude(ikpu__regex=r'^\d{17}$').order_by('nomi')
    dokonlar = mijoz_dokonlar(distribyutor)
    stirsiz = dokonlar.exclude(soliq_raqami__regex=r'^(\d{9}|\d{14})$')
    ikpusiz_soni, stirsiz_soni = ikpusiz.count(), stirsiz.count()
    return {
        'rekvizit': rekvizit,
        'katalog_soni': katalog.count(), 'ikpusiz_soni': ikpusiz_soni,
        'ikpusiz': list(ikpusiz.values('id', 'nomi')[:korsat]),
        'dokon_soni': dokonlar.count(), 'stirsiz_soni': stirsiz_soni,
        'stirsiz': list(stirsiz.values_list('dokon_nomi', flat=True)[:korsat]),
        'tayyor': all(ok for _, ok in rekvizit) and not ikpusiz_soni and not stirsiz_soni,
    }


def stir_eslatmasi(distribyutor):
    """STIR'i yo'q mijoz do'konlarga bildirishnoma (kuniga bir marta). -> yuborilganlar soni."""
    from django.core.cache import cache
    kalit = f'stir_eslatma:{distribyutor.id}'
    if cache.get(kalit):
        raise ServiceError("Eslatma bugun allaqachon yuborilgan.", code=429)
    n = 0
    for d in mijoz_dokonlar(distribyutor).exclude(soliq_raqami__regex=r'^(\d{9}|\d{14})$').select_related('foydalanuvchi'):
        _xabar(d.foydalanuvchi, f"{distribyutor.kompaniya_nomi}: elektron hisob-faktura uchun STIR'ingiz kerak — "
                                "Sozlamalar → Profil → Soliq raqami (STIR)", havola='/user/settings/')
        n += 1
    cache.set(kalit, 1, 20 * 3600)
    return n


def tolov_qayd(distribyutor, dokon, summa, tolov_turi='naqd', izoh='', kiritdi=None, jonatma=None,
               topshirildi=True):
    """To'lovni yozadi. Qarzdan ortiq to'lov ham qabul qilinadi (avans) — faqat musbat summa."""
    try:
        summa = Decimal(str(summa).replace(' ', '').replace(',', '.'))
    except (InvalidOperation, ValueError):
        raise ServiceError("Summa noto'g'ri kiritilgan")
    if not summa.is_finite():
        raise ServiceError("Summa noto'g'ri kiritilgan")
    if summa <= 0:
        raise ServiceError("Summa 0 dan katta bo'lishi kerak")
    if summa > Decimal('100000000000'):
        raise ServiceError("Summa juda katta")
    if tolov_turi not in dict(DistribyutorTolov.TOLOV_TURI):
        raise ServiceError("To'lov turi noto'g'ri")
    if not mijoz_dokonlar(distribyutor).filter(id=dokon.id).exists():
        raise ServiceError("Bu do'kon bilan hali savdo aloqangiz yo'q", code=403)
    if jonatma is not None:
        if (jonatma.distribyutor_id != distribyutor.id
                or jonatma.manzil_dokon_id != dokon.id):
            raise ServiceError("Jo'natma bu do'konga tegishli emas", code=403)
        if kiritdi and DistribyutorTolov.objects.filter(jonatma=jonatma, kiritdi=kiritdi).exists():
            raise ServiceError("Bu jo'natma uchun to'lov allaqachon kiritilgan", code=409)
    return DistribyutorTolov.objects.create(
        distribyutor=distribyutor, dokon=dokon, summa=summa, tolov_turi=tolov_turi,
        izoh=(izoh or '')[:255], kiritdi=kiritdi, jonatma=jonatma, topshirildi=topshirildi,
    )



# ─── Nasiya limiti, to'lov muddati va qarz yoshi ─────────────────────────────

def nasiya_sharti(distribyutor, dokon):
    return NasiyaShart.objects.filter(distribyutor=distribyutor, dokon=dokon).first()


def qarz_holati(distribyutor, dokon, bugun=None):
    """To'lovlar ENG ESKI jo'natmadan boshlab yopiladi (FIFO). Qaytaradi:
    qarz, limit, kun, muddati_otgan (summa), eng_eski_kun, yosh {'0-7','8-30','30+'},
    va har ochiq jo'natma: summa, qolgan, muddat (sana), kechikkan_kun."""
    from django.utils import timezone
    from datetime import timedelta
    bugun = bugun or timezone.localdate()
    shart = nasiya_sharti(distribyutor, dokon)
    kun = shart.kun if shart else 0
    tolangan = _summa(_tasdiqlangan(distribyutor, dokon), 'summa')
    ochiq, yosh = [], {'0-7': Decimal('0'), '8-30': Decimal('0'), '30+': Decimal('0')}
    muddati_otgan = Decimal('0')
    eng_eski = 0
    jami_olgan = Decimal('0')
    for j in _qabul_qilingan(distribyutor, dokon).order_by('qabul_sana', 'id'):
        summa = j.qabul_summa if j.qabul_summa is not None else j.jami_summa
        jami_olgan += summa
        yopildi = min(summa, tolangan)
        tolangan -= yopildi
        qolgan = summa - yopildi
        if qolgan <= 0:
            continue
        olingan = timezone.localtime(j.qabul_sana).date() if j.qabul_sana else bugun
        necha_kun = (bugun - olingan).days
        muddat = olingan + timedelta(days=kun) if kun else None
        kechikkan = (bugun - muddat).days if muddat and bugun > muddat else 0
        if kechikkan:
            muddati_otgan += qolgan
        eng_eski = max(eng_eski, necha_kun)
        yosh['0-7' if necha_kun <= 7 else '8-30' if necha_kun <= 30 else '30+'] += qolgan
        ochiq.append({'jonatma': j, 'summa': summa, 'qolgan': qolgan, 'muddat': muddat,
                      'kechikkan_kun': kechikkan, 'necha_kun': necha_kun})
    qarz = sum((o['qolgan'] for o in ochiq), Decimal('0')) - tolangan   # ortiqcha to'lov = avans
    return {
        'qarz': qarz, 'limit': shart.limit if shart else Decimal('0'), 'kun': kun,
        'bloklash': bool(shart and shart.bloklash),
        'muddati_otgan': muddati_otgan, 'eng_eski_kun': eng_eski, 'yosh': yosh, 'ochiq': ochiq,
    }


def nasiya_tekshir(distribyutor, dokon, yangi_summa=Decimal('0')):
    """Jo'natishdan oldin: limit oshadimi, muddati o'tgan qarz bormi. Muammo yo'q bo'lsa [] ."""
    h = qarz_holati(distribyutor, dokon)
    muammolar = []
    if h['limit'] and h['qarz'] + yangi_summa > h['limit']:
        muammolar.append(f"Nasiya limiti oshadi: qarz {h['qarz']:,.0f} + {yangi_summa:,.0f} > limit {h['limit']:,.0f}".replace(',', ' '))
    if h['muddati_otgan'] > 0:
        muammolar.append(f"Muddati o'tgan qarz: {h['muddati_otgan']:,.0f} so'm".replace(',', ' '))
    return muammolar, h


def nasiya_shart_saqla(distribyutor, dokon, limit, kun, bloklash=False):
    try:
        limit = Decimal(str(limit or 0).replace(' ', '').replace(',', '.'))
        kun = int(str(kun or 0).strip() or 0)
    except (InvalidOperation, ValueError):
        raise ServiceError("Limit yoki kun noto'g'ri")
    if not limit.is_finite() or limit < 0 or limit >= Decimal('10000000000000') or not 0 <= kun <= 365:
        raise ServiceError("Limit yoki kun noto'g'ri")
    obj, _ = NasiyaShart.objects.update_or_create(
        distribyutor=distribyutor, dokon=dokon,
        defaults={'limit': limit, 'kun': kun, 'bloklash': bool(bloklash)})
    return obj


# ─── Jo'natma to'lovi: naqd / bank o'tkazmasi / nasiya ───────────────────────

def _xabar(user, matn, havola=''):
    """Bildirishnoma asosiy oqimni hech qachon buzmasin."""
    try:
        from users.models import Bildirishnoma
        Bildirishnoma.yubor(user, matn[:255], havola=havola)
    except Exception:
        logger.warning("_xabar: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
        pass


def _pul(x):
    return f"{int(x or 0):,}".replace(',', ' ')


def _tolov_yoz(j, kiritdi=None):
    """Qabul qilingan jo'natma "to'landi"/"o'tkazma" bo'lsa — to'lov yozuvi (bir marta). Naqdni haydovchi
    olib keladi: kechqurun ofisga topshirguncha `topshirildi=False` (haydovchilar kassasida ko'rinadi)."""
    from .models import TOLOV_USULLARI  # noqa: F401
    if not j.dokon_qabul or not j.manzil_dokon_id or j.tolov_usuli not in ('naqd', 'otkazma'):
        return None
    if j.tolovlar.exists():
        return None
    summa = j.qabul_summa if j.qabul_summa is not None else j.jami_summa
    if not summa or summa <= 0:
        return None
    # Naqd pulni haydovchi olib keladi: distribyutor "haydovchi kassasi"da tasdiqlaguncha
    # `topshirildi=False` (qarz yopilmaydi). LEKIN distribyutorning O'ZI naqd deb belgilasa —
    # u pulni qabul qilgani, demak to'lov tasdiqlangan hisoblanadi.
    topshirildi = (j.tolov_usuli != 'naqd' or not j.yetkazuvchi_id
                   or getattr(kiritdi, 'rol', '') == 'distribyutor')
    return tolov_qayd(j.distribyutor, j.manzil_dokon, summa, j.tolov_usuli, izoh=f"Jo'natma #{j.id}",
                      kiritdi=kiritdi, jonatma=j, topshirildi=topshirildi)


def jonatma_tolov_belgila(j, usul, kiritdi=None):
    """Distribyutor jo'natma to'lovini belgilaydi (jo'natishda yoki yetkazilgandan keyin).
    Qabul qilingan bo'lsa va to'langan deb belgilansa — darhol to'lov yoziladi, qarz kamayadi."""
    from .models import TOLOV_USULLARI
    if usul not in dict(TOLOV_USULLARI):
        raise ServiceError("To'lov turini tanlang: naqd, bank o'tkazmasi yoki nasiya")
    if j.holat == 'bekor':
        raise ServiceError("Bekor qilingan jo'natma")
    if j.tolovlar.exists() and usul != j.tolov_usuli:
        raise ServiceError("Bu jo'natma uchun to'lov allaqachon yozilgan — hisob sahifasida ko'ring")
    j.tolov_usuli = usul
    j.save(update_fields=['tolov_usuli', 'yangilangan'])
    _tolov_yoz(j, kiritdi)
    if j.manzil_dokon_id:
        _xabar(j.manzil_dokon.foydalanuvchi,
               f"{j.distribyutor.kompaniya_nomi}: jo'natma #{j.id} ({_pul(j.qabul_summa or j.jami_summa)} so'm) — "
               f"to'lov: {dict(TOLOV_USULLARI)[usul]}", havola='/order/distribyutor-hisob/')
    return j


def jonatma_qabul_qilindi(j):
    """Do'kon qabul qilgandan keyin: to'lov yozuvi (to'langan bo'lsa) va distribyutorga xabar.
    To'lov hali belgilanmagan bo'lsa — distribyutorga "to'lov qanday bo'ldi?" eslatmasi."""
    from .models import TOLOV_USULLARI
    try:
        _tolov_yoz(j)
    except ServiceError:
        pass
    summa = _pul(j.qabul_summa if j.qabul_summa is not None else j.jami_summa)
    dokon = j.manzil_dokon.dokon_nomi if j.manzil_dokon_id else "Do'kon"
    if j.tolov_usuli:
        _xabar(j.distribyutor.foydalanuvchi,
               f"{dokon} jo'natma #{j.id} ni qabul qildi: {summa} so'm · {dict(TOLOV_USULLARI)[j.tolov_usuli]}",
               havola='/distribyutor/jonatmalar/')
    else:
        _xabar(j.distribyutor.foydalanuvchi,
               f"{dokon} jo'natma #{j.id} ni qabul qildi ({summa} so'm). To'lov qanday bo'ldi? Belgilang: "
               "naqd, bank o'tkazmasi yoki nasiya", havola='/distribyutor/jonatmalar/')


# ─── Pilot KPI: distribyutor uchun asosiy ko'rsatkichlar (oxirgi N kun) ───────

def pilot_kpi(distribyutor, kun=30, bugun=None):
    """Pilot natijasini o'lchash uchun: qarz undirish tezligi, yetkazish aniqligi, haydovchidagi naqd,
    faol do'konlar va GPS ishonchi. Hammasi mavjud ma'lumotdan (alohida yozuv kerak emas)."""
    from datetime import timedelta
    from django.db.models import Avg, DurationField, ExpressionWrapper, F
    from django.utils import timezone
    from .models import HaydovchiJoylashuv
    hozir = timezone.now()
    bosh, oldingi_bosh = hozir - timedelta(days=kun), hozir - timedelta(days=2 * kun)

    balanslar = dokonlar_balanslari(distribyutor)
    jami_qarz = sum((b['qarz'] for b in balanslar if b['qarz'] > 0), Decimal('0'))
    muddati_otgan = sum((b['muddati_otgan'] for b in balanslar), Decimal('0'))

    qabul = Jonatma.objects.filter(distribyutor=distribyutor, dokon_qabul=True)
    davr = qabul.filter(qabul_sana__gte=bosh)
    davr_sotuv = _summa(davr, _QARZ_SUMMA)
    # DSO — qarz o'rtacha necha kunda undiriladi: qarz / davr sotuvi × kun (standart formula)
    dso = round(float(jami_qarz / davr_sotuv) * kun) if davr_sotuv > 0 else None

    jonatma_soni = davr.count()
    qisman = davr.filter(qabul_summa__lt=F('jami_summa')).count()
    aniqlik = round((jonatma_soni - qisman) * 100 / jonatma_soni) if jonatma_soni else None

    yetkazish = (Jonatma.objects.filter(distribyutor=distribyutor, yetkazilgan_vaqt__gte=bosh,
                                        olingan_vaqt__isnull=False)
                 .annotate(d=ExpressionWrapper(F('yetkazilgan_vaqt') - F('olingan_vaqt'), output_field=DurationField()))
                 .aggregate(o=Avg('d'))['o'])

    faol = qabul.filter(qabul_sana__gte=bosh).values('manzil_dokon').distinct().count()
    faol_oldin = qabul.filter(qabul_sana__gte=oldingi_bosh, qabul_sana__lt=bosh).values('manzil_dokon').distinct().count()

    haydovchilar = Jonatma.objects.filter(distribyutor=distribyutor, yetkazuvchi__isnull=False) \
        .values_list('yetkazuvchi_id', flat=True).distinct()
    return {
        'kun': kun,
        'jami_qarz': jami_qarz,
        'muddati_otgan': muddati_otgan,
        'dso': dso,
        'davr_sotuv': davr_sotuv,
        'jonatma_soni': jonatma_soni,
        'qisman': qisman,
        'aniqlik': aniqlik,
        'yetkazish_soat': round(yetkazish.total_seconds() / 3600, 1) if yetkazish else None,
        'topshirilmagan': _summa(DistribyutorTolov.objects.filter(distribyutor=distribyutor, topshirildi=False), 'summa'),
        'faol_dokon': faol,
        'faol_dokon_oldin': faol_oldin,
        'tolov_belgilanmagan': qabul.filter(tolov_usuli='').count(),
        'uzoq_yetkazildi': Jonatma.objects.filter(distribyutor=distribyutor, yetkazilgan_vaqt__gte=bosh,
                                                  yetkazish_masofa__gt=300).count(),
        'shubhali_gps': HaydovchiJoylashuv.objects.filter(yetkazuvchi_id__in=list(haydovchilar), vaqt__gte=bosh)
                        .exclude(shubhali='').count(),
    }

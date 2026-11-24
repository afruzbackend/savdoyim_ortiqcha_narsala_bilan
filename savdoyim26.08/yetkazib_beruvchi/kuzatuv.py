"""Jo'natmani GPS bo'yicha jonli kuzatish.

Haydovchi yukni olishi, "yo'lda" va "yetkazildi" qilishi uchun GPS majburiy — joylashuv kelmasa
amal bajarilmaydi. Yuk yo'lda bo'lganda telefon har ~10 soniyada nuqta yuboradi. Kuzatuvni:
  • distribyutor — o'z jo'natmalarini,
  • do'kon egasi / kassiri — o'ziga kelayotgan jo'natmani,
  • zavod — o'z tovari (kirim orqali distribyutorga kelgan mahsulot) ketayotgan jo'natmani,
  • haydovchi — o'zinikini ko'radi.
"""
import math
import random
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .models import HaydovchiJoylashuv, Jonatma

FAOL_HOLATLAR = ('qabul_qilindi', 'yolda')
MIN_ORALIQ = timedelta(seconds=4)       # undan tez-tez kelgan nuqta yozilmaydi (spam/batareya)
SIGNAL_YOQ = timedelta(minutes=2)       # shundan uzoq nuqta kelmasa — "signal yo'q"
SAQLASH_KUN = 30
MAX_ANIQLIK = 2000                      # metr; bundan yomon aniqlik (Wi-Fi/IP taxmini) qabul qilinmaydi
MAX_TEZLIK_KMH = 150                    # shahar/viloyat yuk mashinasi uchun: oshsa — nuqta "shubhali"
YETKAZISH_RADIUS = 300                  # metr; "Yetkazildi" manzildan uzoqroqda bosilsa — distribyutorga xabar


def masofa_m(lat1, lng1, lat2, lng2):
    """Ikki nuqta orasidagi masofa (metr, haversine)."""
    r = math.radians
    a = (math.sin(r(lat2 - lat1) / 2) ** 2
         + math.cos(r(lat1)) * math.cos(r(lat2)) * math.sin(r(lng2 - lng1) / 2) ** 2)
    return 6371000 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def shubha_sababi(oldingi, lat, lng, tezlik, vaqt):
    """Soxta joylashuv yoki GPS xatosi belgisi: oldingi nuqtadan imkonsiz tez sakrash yoki
    telefon aytgan tezlik real emas. Bo'sh qator — nuqta normal."""
    if tezlik is not None and tezlik * 3.6 > MAX_TEZLIK_KMH * 1.5:
        return f"telefon tezligi {round(tezlik * 3.6)} km/soat"
    if oldingi:
        soniya = (vaqt - oldingi['vaqt']).total_seconds()
        metr = masofa_m(oldingi['lat'], oldingi['lng'], lat, lng)
        if metr > 200 and soniya > 0 and metr / soniya * 3.6 > MAX_TEZLIK_KMH:
            return f"sakrash: {metr / 1000:.1f} km {int(soniya)} soniyada (~{round(metr / soniya * 3.6)} km/soat)"
    return ''


class GpsXato(Exception):
    def __init__(self, matn):
        super().__init__(matn)
        self.matn = matn


def gps_ol(data):
    """So'rovdan GPS nuqtani oladi va tekshiradi: (lat, lng, aniqlik, tezlik). Xato — GpsXato."""
    if not isinstance(data, dict):
        raise GpsXato("GPS ma'lumoti kelmadi")
    g = data.get('gps') if isinstance(data.get('gps'), dict) else data
    try:
        lat, lng = float(g.get('lat')), float(g.get('lng'))
    except (TypeError, ValueError):
        raise GpsXato("GPS yoqilmagan. Telefonda joylashuvni (GPS) yoqing va ruxsat bering — "
                      "busiz yukni olib/yetkazib bo'lmaydi.")
    if not (math.isfinite(lat) and math.isfinite(lng)) or not (-90 <= lat <= 90 and -180 <= lng <= 180) \
            or (lat == 0 and lng == 0):
        raise GpsXato("GPS koordinatasi noto'g'ri")

    def son(k):
        try:
            v = float(g.get(k))
            return v if math.isfinite(v) and v >= 0 else None
        except (TypeError, ValueError):
            return None

    aniqlik, tezlik = son('aniqlik'), son('tezlik')
    if aniqlik is not None and aniqlik > MAX_ANIQLIK:
        raise GpsXato(f"GPS aniqligi juda past (~{int(aniqlik)} m). Ochiq joyga chiqing yoki "
                      "telefonda 'Yuqori aniqlik' rejimini yoqing.")
    return lat, lng, aniqlik, tezlik


def joylashuv_yoz(yetkazuvchi, lat, lng, aniqlik=None, tezlik=None, majburan=False, vaqt=None):
    """Nuqtani yozadi (MIN_ORALIQ'dan tez kelganini tashlab yuboradi, majburan=True bo'lsa yozadi).
    vaqt — internet yo'q paytda telefonda navbatda turgan nuqtaning asl vaqti (oflayn navbat)."""
    hozir = vaqt or timezone.now()
    oxirgi = (HaydovchiJoylashuv.objects.filter(yetkazuvchi=yetkazuvchi, shubhali='', vaqt__lt=hozir)
              .order_by('-vaqt').values('vaqt', 'lat', 'lng').first())
    if not majburan and oxirgi and hozir - oxirgi['vaqt'] < MIN_ORALIQ:
        return None
    n = HaydovchiJoylashuv.objects.create(yetkazuvchi=yetkazuvchi, lat=lat, lng=lng,
                                         aniqlik=aniqlik, tezlik=tezlik, vaqt=hozir,
                                         shubhali=shubha_sababi(oxirgi, lat, lng, tezlik, hozir)[:120])
    if random.random() < 0.01:   # vaqti-vaqti bilan eski nuqtalarni tozalash
        HaydovchiJoylashuv.objects.filter(vaqt__lt=hozir - timedelta(days=SAQLASH_KUN)).delete()
    return n


def korinadigan_jonatmalar(user):
    """Foydalanuvchi kuzata oladigan jo'natmalar (rolga qarab)."""
    qs = Jonatma.objects.select_related('distribyutor', 'yetkazuvchi__foydalanuvchi', 'manzil_dokon')
    if user.is_staff:
        return qs
    rol = user.rol
    if rol == 'distribyutor' and hasattr(user, 'distribyutor_profil'):
        return qs.filter(distribyutor=user.distribyutor_profil)
    if rol == 'yetkazib_beruvchi' and hasattr(user, 'yetkazuvchi_profil'):
        return qs.filter(yetkazuvchi=user.yetkazuvchi_profil)
    dokon = None
    if rol == 'dokon_egasi':
        dokon = getattr(user, 'dokon_profil', None)
    elif rol == 'sotuvchi':
        sp = getattr(user, 'sotuvchi_profil', None)
        if sp and sp.sorov_holati == 'tasdiqlangan':
            dokon = sp.dokon
    if dokon:
        return qs.filter(Q(manzil_dokon=dokon) | Q(manzil_dokon__isnull=True, mahsulotlar__mahsulot__dokon=dokon)).distinct()
    if rol == 'zavod' and hasattr(user, 'zavod_profil'):
        from taminot.models import KirimQator
        zavod_tovarlari = KirimQator.objects.filter(kirim__zavod=user.zavod_profil, mahsulot__isnull=False) \
            .values('mahsulot_id')
        return qs.filter(mahsulotlar__mahsulot_id__in=zavod_tovarlari).distinct()
    return qs.none()


def _nuqtalar(j, limit=400):
    if not j.yetkazuvchi_id or not j.olingan_vaqt:
        return []
    qs = HaydovchiJoylashuv.objects.filter(yetkazuvchi_id=j.yetkazuvchi_id, vaqt__gte=j.olingan_vaqt,
                                           shubhali='')      # shubhali nuqta xaritada mashinani "sakratmaydi"
    if j.yetkazilgan_vaqt:
        qs = qs.filter(vaqt__lte=j.yetkazilgan_vaqt)
    nuqtalar = list(qs.order_by('-vaqt').values('lat', 'lng', 'aniqlik', 'tezlik', 'vaqt')[:limit])
    nuqtalar.reverse()
    return nuqtalar


def kuzatuv_malumot(j, yol=True):
    """Bitta jo'natmaning xarita uchun ma'lumoti (JSON'ga tayyor)."""
    hozir = timezone.now()
    nuqtalar = _nuqtalar(j, 400 if yol else 1)
    oxirgi = nuqtalar[-1] if nuqtalar else None
    dokon = j._manba_dokon()
    manzil = None
    if j.lat and j.lng:
        manzil = {'lat': j.lat, 'lng': j.lng, 'nomi': j.manzil_txt or (dokon.dokon_nomi if dokon else '')}
    elif dokon and dokon.latitude and dokon.longitude:
        manzil = {'lat': dokon.latitude, 'lng': dokon.longitude, 'nomi': dokon.dokon_nomi}
    h = j.yetkazuvchi
    signal_yoq = bool(j.holat in FAOL_HOLATLAR and (not oxirgi or hozir - oxirgi['vaqt'] > SIGNAL_YOQ))
    shubhali = 0
    if j.yetkazuvchi_id and j.olingan_vaqt:
        sq = HaydovchiJoylashuv.objects.filter(yetkazuvchi_id=j.yetkazuvchi_id, vaqt__gte=j.olingan_vaqt).exclude(shubhali='')
        if j.yetkazilgan_vaqt:
            sq = sq.filter(vaqt__lte=j.yetkazilgan_vaqt)
        shubhali = sq.count()
    return {
        'id': j.id,
        'holat': j.holat,
        'holat_nomi': j.get_holat_display(),
        'distribyutor': j.distribyutor.kompaniya_nomi if j.distribyutor_id else '',
        'dokon': dokon.dokon_nomi if dokon else '',
        'haydovchi': (h.foydalanuvchi.get_full_name() or h.foydalanuvchi.username) if h else '',
        'telefon': (h.foydalanuvchi.telefon or '') if h else '',
        'mashina': ' '.join(x for x in [(h.mashina_turi if h else ''), (h.mashina_raqami if h else '')] if x),
        'manzil': manzil,
        'oxirgi': ({'lat': oxirgi['lat'], 'lng': oxirgi['lng'], 'aniqlik': oxirgi['aniqlik'],
                    'tezlik_kmh': round(oxirgi['tezlik'] * 3.6) if oxirgi['tezlik'] is not None else None,
                    'soniya_oldin': int((hozir - oxirgi['vaqt']).total_seconds())} if oxirgi else None),
        'yol': [[p['lat'], p['lng']] for p in nuqtalar] if yol else [],
        'signal_yoq': signal_yoq,
        'shubhali': shubhali,                         # soxta joylashuv belgisi bo'lgan nuqtalar soni
        'yetkazish_masofa': j.yetkazish_masofa,       # "Yetkazildi" bosilgan joydan manzilgacha, metr
        'faol': j.holat in FAOL_HOLATLAR,
    }

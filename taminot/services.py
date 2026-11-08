"""Ta'minot biznes logikasi (view'lar faqat shu yerni chaqiradi).

Ombor o'zgarishi doim atomik: transaction.atomic + filter(soni__gte).update(F(...)).
Narx doim serverdagi katalogdan olinadi — mijoz yuborgan narxga ishonilmaydi.
"""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import F

from mahsulot.models import Mahsulot, birlik_tozala
from users.services import ServiceError
from .models import ZavodBuyurtma, ZavodBuyurtmaQator, Kirim, KirimQator

MAX_QATOR = 300


def _son(v, nom='Soni'):
    try:
        d = Decimal(str(v).replace(' ', '').replace(',', '.'))
    except (InvalidOperation, ValueError, TypeError):
        raise ServiceError(f"{nom} noto'g'ri")
    if not d.is_finite() or d <= 0 or d >= Decimal('1000000000'):
        raise ServiceError(f"{nom} noto'g'ri")
    return d.quantize(Decimal('0.001'))


def _narx(v):
    if v in (None, ''):
        return Decimal('0')
    try:
        d = Decimal(str(v).replace(' ', '').replace(',', '.'))
    except (InvalidOperation, ValueError, TypeError):
        raise ServiceError("Narx noto'g'ri")
    if not d.is_finite() or d < 0 or d >= Decimal('1000000000'):
        raise ServiceError("Narx noto'g'ri")
    return d.quantize(Decimal('0.01'))


def _raqam(v):
    s = str(v).strip() if v is not None else ''
    return int(s) if s.isdigit() and len(s) < 19 else None


def zavod_katalogi(zavod):
    return Mahsulot.objects.filter(zavod=zavod, dokon__isnull=True, distribyutor__isnull=True, faol=True)


def distribyutor_katalogi(distribyutor):
    return Mahsulot.objects.filter(distribyutor=distribyutor, dokon__isnull=True)


# ─── Zavodga buyurtma ────────────────────────────────────────────────────────

@transaction.atomic
def zavod_buyurtma_yarat(distribyutor, zavod, qatorlar, izoh=''):
    if not isinstance(qatorlar, list) or not qatorlar:
        raise ServiceError("Mahsulot tanlang")
    if len(qatorlar) > MAX_QATOR:
        raise ServiceError("Qatorlar juda ko'p")
    katalog = zavod_katalogi(zavod)
    b = ZavodBuyurtma.objects.create(distribyutor=distribyutor, zavod=zavod, izoh=str(izoh or '')[:1000])
    jami = Decimal('0')
    for q in qatorlar:
        if not isinstance(q, dict):
            raise ServiceError("Qator noto'g'ri")
        m = katalog.filter(id=_raqam(q.get('id'))).first()
        if not m:
            raise ServiceError("Zavod katalogida mahsulot topilmadi", 404)
        soni = _son(q.get('soni'))
        ZavodBuyurtmaQator.objects.create(buyurtma=b, mahsulot=m, mahsulot_nomi=m.nomi,
                                          barkod=m.barkod or '', birlik=m.birlik or 'dona',
                                          soni=soni, narx=m.narx)
        jami += soni * m.narx
    if jami >= Decimal('10000000000000'):
        raise ServiceError("Buyurtma summasi juda katta")
    b.jami = jami
    b.save(update_fields=['jami'])
    return b


OQIM = ['yangi', 'qabul_qilindi', 'jonatildi', 'yetkazildi']


def zavod_tolov_belgila(b, usul):
    """Zavod buyurtma to'lovini belgilaydi: naqd / bank o'tkazmasi / nasiya (jo'natishda yoki keyin)."""
    from yetkazib_beruvchi.models import TOLOV_USULLARI
    if usul not in dict(TOLOV_USULLARI):
        raise ServiceError("To'lov turini tanlang: naqd, bank o'tkazmasi yoki nasiya")
    if b.holat == 'bekor':
        raise ServiceError("Bekor qilingan buyurtma")
    b.tolov_usuli = usul
    b.save(update_fields=['tolov_usuli', 'yangilangan'])
    return b


@transaction.atomic
def zavod_holat_ozgartir(buyurtma_id, zavod, holat, tolov_usuli=''):
    """Zavod: qabul qiladi, jo'natadi (ombori kamayadi) yoki bekor qiladi."""
    b = ZavodBuyurtma.objects.select_for_update().filter(id=_raqam(buyurtma_id), zavod=zavod).first()
    if not b:
        raise ServiceError("Buyurtma topilmadi", 404)
    if holat == 'bekor':
        if b.holat not in ('yangi', 'qabul_qilindi'):
            raise ServiceError("Jo'natilgan buyurtmani bekor qilib bo'lmaydi")
    elif holat == 'qabul_qilindi':
        if b.holat != 'yangi':
            raise ServiceError("Holat noto'g'ri")
    elif holat == 'tolov':                      # faqat to'lov turini belgilash (holat o'zgarmaydi)
        return zavod_tolov_belgila(b, tolov_usuli)
    elif holat == 'jonatildi':
        if b.holat not in ('yangi', 'qabul_qilindi'):
            raise ServiceError("Holat noto'g'ri")
        if tolov_usuli:
            zavod_tolov_belgila(b, tolov_usuli)
        for q in b.qatorlar.select_related('mahsulot'):
            if not q.mahsulot_id:
                continue
            kamaydi = Mahsulot.objects.filter(id=q.mahsulot_id, soni__gte=q.soni).update(soni=F('soni') - q.soni)
            if not kamaydi:
                raise ServiceError(f"{q.mahsulot_nomi}: omborda yetarli emas", 409)
    else:
        raise ServiceError("Holat noto'g'ri")
    b.holat = holat
    b.save(update_fields=['holat', 'yangilangan'])
    return b


def _katalogga_kirim(distribyutor, nomi, barkod, birlik, soni, tannarx, sotuv_narx=None):
    """Distribyutor katalogidagi mos tovarni topib omborini oshiradi (yo'q bo'lsa yaratadi)."""
    katalog = distribyutor_katalogi(distribyutor)
    m = (katalog.filter(barkod=barkod).first() if barkod else None) or katalog.filter(nomi__iexact=nomi).first()
    if m:
        yangilash = {'soni': F('soni') + soni, 'faol': True}
        if tannarx:
            yangilash['sotib_olish_narxi'] = tannarx
        Mahsulot.objects.filter(id=m.id).update(**yangilash)
        return m
    from mahsulot.barkod_baza import katalog_rasmi, katalogga_organ
    m = Mahsulot.objects.create(
        distribyutor=distribyutor, nomi=nomi[:200], barkod=(barkod or None), birlik=birlik_tozala(birlik),
        soni=soni, sotib_olish_narxi=tannarx or Decimal('0'),
        # Sotuv (ulgurji) narxini distribyutor keyin belgilaydi; vaqtincha tannarx
        narx=sotuv_narx if sotuv_narx is not None else (tannarx or Decimal('0')),
        rasm=(katalog_rasmi(barkod) or None) if barkod else None,   # barkod bazasidagi rasm
    )
    if barkod:
        katalogga_organ(barkod, nomi, '', m.rasm.name if m.rasm else '', m.birlik)
    return m


@transaction.atomic
def zavod_buyurtma_qabul(buyurtma_id, distribyutor, user=None):
    """Distribyutor jo'natilgan tovarni qabul qiladi -> o'z katalogiga Kirim."""
    b = ZavodBuyurtma.objects.select_for_update().filter(id=_raqam(buyurtma_id), distribyutor=distribyutor).first()
    if not b:
        raise ServiceError("Buyurtma topilmadi", 404)
    if b.holat != 'jonatildi':
        raise ServiceError("Faqat jo'natilgan buyurtmani qabul qilish mumkin")
    k = Kirim.objects.create(distribyutor=distribyutor, zavod=b.zavod, zavod_buyurtma=b,
                             hujjat_raqami=f"Z-{b.id}", kiritdi=user)
    jami = Decimal('0')
    for q in b.qatorlar.all():
        m = _katalogga_kirim(distribyutor, q.mahsulot_nomi, q.barkod, q.birlik, q.soni, q.narx)
        KirimQator.objects.create(kirim=k, mahsulot=m, mahsulot_nomi=q.mahsulot_nomi, soni=q.soni, tannarx=q.narx)
        jami += q.soni * q.narx
    k.jami = jami
    k.save(update_fields=['jami'])
    b.holat = 'yetkazildi'
    b.save(update_fields=['holat', 'yangilangan'])
    return k


@transaction.atomic
def zavod_buyurtma_bekor_dist(buyurtma_id, distribyutor):
    b = ZavodBuyurtma.objects.select_for_update().filter(id=_raqam(buyurtma_id), distribyutor=distribyutor).first()
    if not b:
        raise ServiceError("Buyurtma topilmadi", 404)
    if b.holat != 'yangi':
        raise ServiceError("Zavod qabul qilgan buyurtmani faqat zavod bekor qila oladi")
    b.holat = 'bekor'
    b.save(update_fields=['holat', 'yangilangan'])
    return b


# ─── Qo'lda kirim (platformada yo'q ta'minotchidan) ──────────────────────────

@transaction.atomic
def kirim_yarat(distribyutor, qatorlar, user=None, yetkazib_beruvchi_nomi='', hujjat_raqami='', izoh=''):
    """qatorlar: [{id?: katalog mahsuloti, nomi?: yangi tovar, soni, tannarx, birlik?, narx?}]"""
    if not isinstance(qatorlar, list) or not qatorlar:
        raise ServiceError("Kamida bitta qator kiriting")
    if len(qatorlar) > MAX_QATOR:
        raise ServiceError("Qatorlar juda ko'p")
    k = Kirim.objects.create(distribyutor=distribyutor, kiritdi=user,
                             yetkazib_beruvchi_nomi=str(yetkazib_beruvchi_nomi or '')[:200],
                             hujjat_raqami=str(hujjat_raqami or '')[:60], izoh=str(izoh or '')[:255])
    katalog = distribyutor_katalogi(distribyutor)
    jami = Decimal('0')
    for q in qatorlar:
        if not isinstance(q, dict):
            raise ServiceError("Qator noto'g'ri")
        soni = _son(q.get('soni'))
        tannarx = _narx(q.get('tannarx'))
        barkod = str(q.get('barkod') or '').strip()[:50]
        if q.get('id'):
            m = katalog.filter(id=_raqam(q.get('id'))).first()
            if not m:
                raise ServiceError("Katalogda mahsulot topilmadi", 404)
            yangilash = {'soni': F('soni') + soni, 'faol': True}
            # Barkodsiz tovar omborga kirmaydi: katalogda yo'q bo'lsa — shu kirimda yoziladi
            if not m.barkod:
                if not barkod:
                    raise ServiceError(f"{m.nomi}: barkodni skanerlang yoki yozing")
                if katalog.filter(barkod=barkod).exclude(id=m.id).exists():
                    raise ServiceError(f"{barkod} barkodi katalogingizda boshqa tovarda bor")
                yangilash['barkod'] = barkod
            if tannarx:
                yangilash['sotib_olish_narxi'] = tannarx
            Mahsulot.objects.filter(id=m.id).update(**yangilash)
            nomi = m.nomi
        else:
            nomi = str(q.get('nomi') or '').strip()[:200]
            if not nomi:
                raise ServiceError("Yangi tovar nomini kiriting")
            if not barkod:
                raise ServiceError(f"{nomi}: yangi tovarning barkodini skanerlang yoki yozing")
            sotuv = _narx(q.get('narx')) if q.get('narx') not in (None, '') else None
            m = _katalogga_kirim(distribyutor, nomi, barkod, q.get('birlik'), soni, tannarx, sotuv)
        KirimQator.objects.create(kirim=k, mahsulot=m, mahsulot_nomi=nomi, soni=soni, tannarx=tannarx)
        jami += soni * tannarx
    k.jami = jami
    k.save(update_fields=['jami'])
    return k

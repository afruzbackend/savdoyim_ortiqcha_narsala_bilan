"""Kassada onlayn to'lov (QR): mijoz ekrandagi QR kodni telefoni bilan skanerlab Click, Payme, Uzum yoki
Uzcard/Humo kartasi bilan to'laydi. Pul do'konning O'Z TezCheck kassasiga tushadi.

Oqim: kassir "QR" ni tanlaydi -> TezCheck'da hisob (bill) ochiladi -> to'lov sahifasi havolasi QR qilib ko'rsatiladi ->
kassa sahifasi har 2-3 soniyada holatni so'raydi (TezCheck API: POST /bills/{id}; webhook bo'lsa — darhol) ->
to'langach sotuv o'zi yakunlanadi (chek "karta" — naqdsiz, onlayn to'lov bilan bog'lanadi).

Webhook ixtiyoriy: holat API orqali so'raladi, shuning uchun HTTPS'siz (lokal) ham ishlaydi.
Webhook endpointi (TezCheck kabinetida qo'shiladi): POST /checkout/kassa/onlayn/tezcheck/<dokon_id>/
"""
import json
import logging
from decimal import Decimal, InvalidOperation

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from users.services import ServiceError
from yetkazib_beruvchi.onlayn_tolov import (_ruxsat_kodlari, _tezcheck, tezcheck_imzo_togri, tezcheck_kanal,
                                            tezcheck_plitkalar, yoqilgan)
from .models import DokonOnlaynSozlama, KassaOnlaynTolov

logger = logging.getLogger(__name__)

TOLANDI_HOLATLAR = ('succeeded',)
BEKOR_HOLATLAR = ('failed', 'canceled', 'expired')
SAVOL_ORALIGI = 3          # soniya: bitta to'lov holati TezCheck'dan shundan tez-tez so'ralmaydi


def sozlama(dokon):
    return DokonOnlaynSozlama.objects.filter(dokon=dokon).first()


def qr_mumkin(dokon):
    """Kassada "QR (onlayn)" tugmasi ko'rinadimi."""
    if not yoqilgan():
        return False
    s = sozlama(dokon)
    return bool(s and s.tezcheck_yoqilgan)


def plitkalar(dokon):
    """Kassada tanlanadigan tizimlar (kassada yoqilganlari): ['click', 'payme', 'karta', 'uzum']."""
    s = sozlama(dokon)
    return tezcheck_plitkalar(s) if s and s.tezcheck_yoqilgan else []


def qr_yarat(dokon, summa, user=None, qaytish_url='', kanal=''):
    """TezCheck'da hisob ochadi -> KassaOnlaynTolov (tolov_url — QR'ga). Xato bo'lsa ServiceError.
    `kanal` — mijoz to'laydigan tizim (click/payme/karta/uzum): QR skanerlansa to'g'ridan-to'g'ri o'sha tizim ochiladi."""
    s = sozlama(dokon)
    if not (yoqilgan() and s and s.tezcheck_yoqilgan):
        raise ServiceError("Onlayn to'lov ulanmagan: Sozlamalar → Onlayn to'lov (QR) bo'limida TezCheck kalitini kiriting")
    if kanal not in tezcheck_plitkalar(s):
        raise ServiceError("To'lov tizimini tanlang")
    try:
        summa = Decimal(str(summa)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError, TypeError):
        raise ServiceError("Summa noto'g'ri")
    if not summa.is_finite() or summa < Decimal('1000'):
        raise ServiceError("Onlayn to'lov kamida 1 000 so'm bo'lishi kerak")
    if summa > Decimal('1000000000'):
        raise ServiceError("Summa juda katta")
    t = KassaOnlaynTolov.objects.create(dokon=dokon, summa=summa, yaratdi=user, kanal=kanal)
    body = {
        'amount_minor': int((summa * 100).to_integral_value()),            # tiyin
        'title': f"{dokon.dokon_nomi}: xarid"[:191],
        'description': f"Savdoyim kassa #{t.id}"[:2000],
        'external_reference': f'KS-{t.id}',
    }
    if qaytish_url:
        body['return_url'] = qaytish_url[:255]
    kodlar = _ruxsat_kodlari(s, kanal)
    if kodlar:
        body['allowed_provider_codes'] = kodlar          # to'lov sahifasi shu tizimga o'zi yo'naltiradi
    try:
        data = _tezcheck(s, 'POST', '/bills', body, idempotency=f'savdoyim-ks-{t.id}')
        url = str(data.get('payment_url') or '')
        if not url.startswith('https://'):
            logger.error("Kassa TezCheck: payment_url kelmadi (KS-%s)", t.id)
            raise ServiceError("To'lov sahifasini ochib bo'lmadi. Birozdan so'ng qayta urining.", code=502)
    except ServiceError:
        t.holat = 'bekor'
        t.save(update_fields=['holat'])
        raise
    t.tashqi_id = str((data.get('bill') or {}).get('id') or '')[:64]
    t.tolov_url = url[:500]
    t.save(update_fields=['tashqi_id', 'tolov_url'])
    return t


def _natija(t, s, *, tolandi=False, bekor=False, summa_tiyin=None, muhit=None, provayder=None):
    """To'lov natijasini yozadi (webhook ham, API so'rovi ham shu yerdan). Takroriy chaqiruv xavfsiz."""
    with transaction.atomic():
        t = KassaOnlaynTolov.objects.select_for_update().get(id=t.id)
        if t.holat == 'tolandi' or (t.holat == 'bekor' and not tolandi):
            return t
        if t.holat == 'bekor':
            # Kassir QR'ni yopgan, lekin mijoz to'lab ulgurgan — pul keldi: yo'qolmasin, egasi ro'yxatda ko'radi
            logger.warning("Kassa TezCheck: bekor qilingan KS-%s to'landi — chek yozilmagan", t.id)
        if provayder:
            t.kanal = (tezcheck_kanal({'code': provayder}) or str(provayder))[:20]
        if tolandi:
            if summa_tiyin is not None and int(summa_tiyin) != int((t.summa * 100).to_integral_value()):
                logger.error("Kassa TezCheck: summa mos emas KS-%s: %s != %s", t.id, summa_tiyin, t.summa)
                return t
            if muhit and muhit != 'live' and not s.tezcheck_sinov:
                logger.info("Kassa TezCheck: sinov to'lovi e'tiborsiz (KS-%s)", t.id)
                return t
            t.holat, t.tolangan = 'tolandi', timezone.now()
        elif bekor:
            t.holat = 'bekor'
        t.save()
        return t


def holat_yangila(t):
    """Kutilayotgan to'lov holatini TezCheck'dan so'raydi (webhook kelmagan bo'lsa ham to'lov ko'rinadi)."""
    if t.holat != 'kutilmoqda' or not t.tashqi_id:
        return t
    if not cache.add(f'kassa-qr-savol:{t.id}', 1, SAVOL_ORALIGI):
        return t
    s = sozlama(t.dokon)
    if not (s and s.tezcheck_yoqilgan):
        return t
    try:
        data = _tezcheck(s, 'POST', f'/bills/{t.tashqi_id}', {}, timeout=8)
    except ServiceError:
        return t                        # tarmoq xatosi — keyingi so'rovda qayta urinadi
    hisob = data.get('bill') or {}
    tolov = data.get('payment') or {}
    holat = str(tolov.get('state') or '')
    if hisob.get('paid') and (not holat or holat in TOLANDI_HOLATLAR):
        return _natija(t, s, tolandi=True, summa_tiyin=tolov.get('amount_minor', hisob.get('amount_minor')),
                       muhit=tolov.get('environment') or hisob.get('environment'), provayder=tolov.get('provider_code'))
    if str(hisob.get('state') or '') in ('expired', 'revoked', 'exhausted') and not hisob.get('paid'):
        return _natija(t, s, bekor=True)
    return t


def bekor_qil(t):
    """Kassir QR'ni yopdi: TezCheck'da hisob ham bekor qilinadi (mijoz keyin to'lay olmasin)."""
    if t.holat != 'kutilmoqda':
        return t
    s = sozlama(t.dokon)
    if s and s.tezcheck_yoqilgan and t.tashqi_id:
        try:
            _tezcheck(s, 'POST', f'/bills/{t.tashqi_id}/cancel', {'reason': 'Kassir bekor qildi'}, timeout=8)
        except ServiceError:
            # Rad etildi: mijoz to'lovni boshlagan yoki to'lab bo'lgan — holatni tekshiramiz (pul yo'qolmasin)
            cache.delete(f'kassa-qr-savol:{t.id}')
            t = holat_yangila(t)
            if t.holat != 'kutilmoqda':
                return t
            logger.warning("Kassa TezCheck: hisobni bekor qilib bo'lmadi KS-%s (muddati o'tib o'zi yopiladi)", t.id)
    KassaOnlaynTolov.objects.filter(id=t.id, holat='kutilmoqda').update(holat='bekor')   # to'lab ulgurgan bo'lsa — tegilmaydi
    t.refresh_from_db()
    return t


def webhook(dokon, sarlavhalar, xom_body):
    """TezCheck hodisasi (do'kon kassasi) -> (http_status, javob)."""
    s = sozlama(dokon)
    if not (s and s.tezcheck_webhook_sir) or not tezcheck_imzo_togri(s.tezcheck_webhook_sir, sarlavhalar, xom_body):
        logger.warning("Kassa TezCheck webhook: imzo xato yoki ulanmagan (dokon=%s)", dokon.id)
        return 401, {'ok': False}
    try:
        hodisa = json.loads(xom_body.decode('utf-8'))
        data = hodisa['data']
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return 400, {'ok': False}
    turi, data = str(hodisa.get('type') or ''), data if isinstance(data, dict) else {}
    ref = str(data.get('external_reference') or '')
    if not ref.startswith('KS-') or not ref[3:].isdigit():
        return 200, {'ok': True, 'izoh': "boshqa hisob — e'tiborsiz"}
    if (data.get('problem') or {}).get('unknown_reason'):
        return 200, {'ok': True}
    t = KassaOnlaynTolov.objects.filter(id=int(ref[3:]), dokon=dokon).first()
    if not t or (t.tashqi_id and data.get('bill_id') and data['bill_id'] != t.tashqi_id):
        logger.warning("Kassa TezCheck: %s topilmadi yoki hisob mos emas", ref)
        return 200, {'ok': True}
    if turi == 'payment.succeeded':
        _natija(t, s, tolandi=True, summa_tiyin=data.get('amount_minor'), muhit=data.get('environment'),
                provayder=data.get('provider_code'))
    elif turi in ('payment.failed', 'payment.canceled', 'payment.expired'):
        _natija(t, s, bekor=True, provayder=data.get('provider_code'))
    elif turi in ('payment.refunded', 'payment.charged_back'):
        logger.warning("Kassa TezCheck: KS-%s qaytarildi (%s) — chekni qaytarish orqali rasmiylashtiring", t.id, turi)
    return 200, {'ok': True}

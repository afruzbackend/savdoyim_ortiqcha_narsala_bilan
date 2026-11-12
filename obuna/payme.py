"""Payme Subscribe API — kartani bog'lash (token) va undan keyinchalik avtomatik yechish.

Oqim (developer.help.paycom.uz/protokol-subscribe-api):
  • Karta (X-Auth: kassa ID): cards.create(save=true) -> cards.get_verify_code (SMS) -> cards.verify.
    Payme API brauzerdan to'g'ridan-to'g'ri so'rovga (CORS) ruxsat bermaydi, shuning uchun server orqali
    o'tadi: karta raqami faqat shu so'rov davomida xotirada — bazaga ham, log'ga ham yozilmaydi.
  • Server (X-Auth: ID:kalit): cards.check (token haqiqiyligi), receipts.create + receipts.pay (yechish),
    cards.remove (kartani uzish).
Sozlama (.env): PAYME_SUBSCRIBE_ID, PAYME_SUBSCRIBE_KALIT, PAYME_SUBSCRIBE_SINOV (test kassa).
"""
import logging

from django.conf import settings

from users.services import ServiceError

logger = logging.getLogger(__name__)

# receipt.state: 0 — yaratilgan (to'lanmagan), 1-3 — to'lov jarayonida, 4 — to'langan,
# 21 — bekor qilish navbatida, 50 — bekor qilingan
YARATILGAN = 0
TOLANGAN = 4
BEKOR = 50


class NatijaNomalum(ServiceError):
    """Payme'dan javob kelmadi yoki chek hali jarayonda: pul yechilgan-yechilmagani NOMA'LUM.
    Bunday to'lov 'bekor' qilinmaydi — keyin chek_holati() bilan aniqlanadi."""


def kassa_id():
    return (getattr(settings, 'PAYME_SUBSCRIBE_ID', '') or '').strip()


def _kalit():
    return (getattr(settings, 'PAYME_SUBSCRIBE_KALIT', '') or '').strip()


def ulanganmi():
    return bool(kassa_id() and _kalit())


def api_url():
    sinov = getattr(settings, 'PAYME_SUBSCRIBE_SINOV', False)
    return 'https://checkout.test.paycom.uz/api' if sinov else 'https://checkout.paycom.uz/api'


def _rpc(metod, params, timeout=20, faqat_id=False):
    """Payme chaqiruvi. cards.create/get_verify_code/verify — X-Auth: ID (faqat_id), qolganlari — ID:kalit.
    Xato bo'lsa — ServiceError (foydalanuvchiga tushunarli). Parametrlar (karta raqami) LOG'GA YOZILMAYDI."""
    import requests
    if not ulanganmi():
        raise ServiceError("Karta orqali to'lov hali ulanmagan.", 503)
    auth = kassa_id() if faqat_id else f'{kassa_id()}:{_kalit()}'
    try:
        r = requests.post(api_url(), json={'id': 1, 'method': metod, 'params': params}, timeout=timeout,
                          headers={'X-Auth': auth, 'Cache-Control': 'no-cache'})
        javob = r.json()
    except (requests.RequestException, ValueError):
        logger.warning("Payme %s: aloqa yo'q", metod, exc_info=True)
        raise ServiceError("Payme bilan aloqa yo'q. Birozdan so'ng qayta urining.", 502)
    if javob.get('error'):
        xato = javob['error']
        matn = xato.get('message')
        if isinstance(matn, dict):
            matn = matn.get('uz') or matn.get('ru') or matn.get('en')
        logger.warning("Payme %s xato: %s %s", metod, xato.get('code'), matn)
        raise ServiceError(matn or "Payme to'lovni rad etdi.", 400)
    return javob.get('result') or {}


def karta_yarat(raqam, muddat):
    """Kartani Payme'ga yuboradi (saqlanadigan token) va SMS kod jo'natadi -> (token, telefon_maska, kutish_ms).
    Karta raqami bizda saqlanmaydi — faqat shu so'rov davomida xotirada."""
    karta = (_rpc('cards.create', {'card': {'number': raqam, 'expire': muddat}, 'save': True},
                  faqat_id=True).get('card') or {})
    token = karta.get('token')
    if not token:
        raise ServiceError("Karta qabul qilinmadi. Raqam va muddatni tekshiring.", 400)
    sms = _rpc('cards.get_verify_code', {'token': token}, faqat_id=True)
    return token, str(sms.get('phone') or ''), int(sms.get('wait') or 60000)


def karta_tasdiqla(token, kod):
    """SMS kod bilan kartani tasdiqlaydi."""
    karta = (_rpc('cards.verify', {'token': token, 'code': kod}, faqat_id=True).get('card') or {})
    if not karta.get('verify'):
        raise ServiceError("SMS kod noto'g'ri.", 400)
    return karta


def karta_tekshir(token):
    """Token haqiqiyligini tekshiradi -> {'number': '8600 49** **** 6478', 'expire': '03/99'}.
    Faqat SMS bilan tasdiqlangan va qayta ishlatiladigan (recurrent) karta qabul qilinadi."""
    karta = (_rpc('cards.check', {'token': token}).get('card') or {})
    if not karta.get('verify'):
        raise ServiceError("Karta SMS kod bilan tasdiqlanmagan.", 400)
    if not karta.get('recurrent'):
        raise ServiceError("Bu karta avtomatik to'lovni qo'llab-quvvatlamaydi. Boshqa karta kiriting.", 400)
    return karta


def chek_holati(chek_id):
    """Chek holati Payme'dan (receipts.check) -> state. Aloqa bo'lmasa ServiceError."""
    return _rpc('receipts.check', {'id': chek_id}, timeout=10).get('state')


def chek_bekor(chek_id):
    """To'lanmagan chekni bekor qiladi -> True (bekor bo'ldi) | False (aloqa yo'q / rad etildi)."""
    try:
        _rpc('receipts.cancel', {'id': chek_id}, timeout=10)
        return True
    except ServiceError:
        return False


def _aniqlashtir(chek_id, asl_xato):
    """receipts.pay javobi yo'qoldi yoki noaniq keldi: chek holatini so'rab, natijani aniqlaydi.
    -> chek_id (to'langan); to'lanmagan bo'lsa chekni bekor qilib `asl_xato`ni ko'taradi;
    aniqlab bo'lmasa NatijaNomalum."""
    noaniq = NatijaNomalum("Payme javob bermadi — to'lov natijasi aniqlanmoqda.", 502)
    try:
        holat = chek_holati(chek_id)
    except ServiceError:
        raise noaniq
    if holat == TOLANGAN:
        return chek_id
    if holat == BEKOR:
        raise asl_xato
    if holat == YARATILGAN and chek_bekor(chek_id):
        raise asl_xato
    raise noaniq        # jarayonda (1-3, 21 ...) yoki bekor qilib bo'lmadi — pul yechilishi mumkin


def yech(token, summa, tolov_id, tavsif, chek_saqla=None):
    """Kartadan summa yechadi -> receipt ID. Muvaffaqiyatsiz bo'lsa ServiceError.
    chek_saqla(chek_id) — chek ochilgach, pul yechishdan OLDIN chaqiriladi: javob yo'qolsa yoki jarayon
    uzilsa ham chek raqami saqlanib qoladi va holati keyin Payme'dan so'raladi.
    Natija aniqlanmasa — NatijaNomalum (to'lovni 'bekor' qilmang)."""
    tiyin = int(round(float(summa) * 100))
    hisob_kaliti = getattr(settings, 'PAYME_SUBSCRIBE_ACCOUNT', 'order_id') or 'order_id'
    chek = (_rpc('receipts.create', {'amount': tiyin, 'account': {hisob_kaliti: str(tolov_id)},
                                     'description': tavsif[:200]}).get('receipt') or {})
    chek_id = chek.get('_id')
    if not chek_id:
        raise ServiceError("Payme chek yaratmadi.", 502)
    if chek_saqla:
        chek_saqla(chek_id)
    try:
        natija = (_rpc('receipts.pay', {'id': chek_id, 'token': token}).get('receipt') or {})
    except ServiceError as e:
        if e.code == 502:
            # Aloqa uzildi: so'rov Payme'ga yetib, pul yechilgan bo'lishi mumkin — "bekor" deb bo'lmaydi
            return _aniqlashtir(chek_id, e)
        chek_bekor(chek_id)             # Payme aniq rad etdi (mablag' yetmaydi, karta bloklangan ...)
        raise
    if natija.get('state') != TOLANGAN:
        return _aniqlashtir(chek_id, ServiceError("To'lov amalga oshmadi (kartada mablag' yetarlimi?).", 400))
    return chek_id


def karta_ochir(token):
    """Kartani Payme'da ham o'chiradi (xato bo'lsa jim — bizda baribir o'chiriladi)."""
    try:
        _rpc('cards.remove', {'token': token}, timeout=10)
    except ServiceError:
        pass

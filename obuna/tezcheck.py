"""TezCheck (tezcheck.uz) — FAQAT platforma obunasi uchun: do'konlar Savdoyim tarifini shu kassaga to'laydi.

Do'kon va distribyutorlarning o'z pullari (kassa QR, qarz to'lovi) bu yerdan o'tmaydi — ular o'z
Payme Business / Click hisoblariga to'g'ridan-to'g'ri ulanadi.
Hujjat: https://tezcheck.uz/api-docs. POST /bills (summa tiyinda) -> payment_url -> mijoz to'laydi ->
holat POST /bills/{id} yoki imzolangan webhook orqali.
"""
import hashlib
import hmac
import logging
import time

from django.conf import settings

from users.services import ServiceError

logger = logging.getLogger(__name__)

TEZCHECK_URL = getattr(settings, 'TEZCHECK_API_URL', 'https://api.tezcheck.uz/api/merchant/v1').rstrip('/')
TEZCHECK_IMZO_MUDDATI = 300          # soniya: eski (qayta yuborilgan/o'g'irlangan) webhook qabul qilinmaydi

_sessiya_kesh = {}


def _sessiya():
    """Jarayon bo'yicha bitta HTTP sessiya: TezCheck bilan ulanish (TLS) qayta ishlatiladi —
    har so'rov ~330 ms o'rniga ~30 ms. Ulanish uzilsa requests o'zi yangisini ochadi."""
    import os
    import requests
    pid = os.getpid()                       # gunicorn fork'dan keyin har worker o'z sessiyasini oladi
    if pid not in _sessiya_kesh:
        _sessiya_kesh.clear()
        ses = requests.Session()
        ses.mount('https://', requests.adapters.HTTPAdapter(pool_connections=2, pool_maxsize=4, max_retries=0))
        _sessiya_kesh[pid] = ses
    return _sessiya_kesh[pid]


def _tezcheck(s, metod, yol, body=None, idempotency=None, timeout=15):
    """TezCheck API so'rovi -> javobdagi `data`. Xato bo'lsa ServiceError (foydalanuvchiga tushunarli matn)."""
    import requests
    sarlavha = {'Authorization': f'Bearer {s.tezcheck_api_kalit}', 'X-Cash-Desk-Code': s.tezcheck_kassa_kodi,
                'Accept': 'application/json', 'User-Agent': 'Savdoyim/1.0'}
    if idempotency:
        sarlavha['Idempotency-Key'] = idempotency
    try:
        r = _sessiya().request(metod, f'{TEZCHECK_URL}{yol}', json=body, headers=sarlavha, timeout=timeout)
    except requests.RequestException:
        logger.warning("TezCheck: so'rov yuborilmadi (%s %s)", metod, yol, exc_info=True)
        raise ServiceError("To'lov tizimi bilan aloqa yo'q. Birozdan so'ng qayta urining.", code=502)
    try:
        javob = r.json()
    except ValueError:
        javob = {}
    if r.status_code >= 400 or 'error' in javob:
        xato = javob.get('error') or {}
        logger.warning("TezCheck xato %s: %s %s (request_id=%s)", r.status_code, xato.get('code'),
                       xato.get('message'), xato.get('request_id'))
        if r.status_code == 401:
            raise ServiceError("TezCheck kaliti yoki kassa kodi noto'g'ri.", code=502)
        raise ServiceError(f"To'lov tizimi xatosi: {xato.get('message') or r.status_code}", code=502)
    return javob.get('data') or {}


_PROVAYDER_KANAL = {'click': 'click', 'payme': 'payme', 'plum': 'karta', 'uzcard': 'karta', 'humo': 'karta',
                    'wlcm': 'uzum', 'uzum': 'uzum'}


def tezcheck_kanal(usul):
    """TezCheck usuli ({'code'/'provider_code', 'channel_code', 'name'}) -> plitka kanali yoki ''."""
    kod = str(usul.get('code') or usul.get('provider_code') or '').lower()
    if kod in _PROVAYDER_KANAL:
        return _PROVAYDER_KANAL[kod]
    matn = f"{usul.get('channel_code') or ''} {usul.get('name') or ''}".lower()
    if 'uzum' in matn:
        return 'uzum'
    if 'uzcard' in matn or 'humo' in matn:
        return 'karta'
    return ''


def tezcheck_imzo_togri(sir, sarlavhalar, xom_body, hozir=None):
    """X-Checkout-Signature: 'v1=<hex>[,v1=<hex>]' = HMAC-SHA256(sir, f'{timestamp}.{delivery_id}.{raw_body}').
    Sir almashtirilayotganda ikki qiymat keladi — bittasi mos kelsa yetadi. Eski timestamp (>300 s) — rad."""
    ts = str(sarlavhalar.get('X-Checkout-Timestamp') or '')
    yetkazish = str(sarlavhalar.get('X-Checkout-Delivery') or '')
    imzolar = [q.strip()[3:] for q in str(sarlavhalar.get('X-Checkout-Signature') or '').split(',')
               if q.strip().startswith('v1=')]
    if not (sir and ts.isdigit() and yetkazish and imzolar):
        return False
    if abs((hozir or time.time()) - int(ts)) > TEZCHECK_IMZO_MUDDATI:
        return False
    kutilgan = hmac.new(sir.encode(), f'{ts}.{yetkazish}.'.encode() + xom_body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(kutilgan, i) for i in imzolar)

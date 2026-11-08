"""Do'konning distribyutorga onlayn to'lovi: Payme (Merchant API, JSON-RPC), Click (Shop API, Prepare/Complete)
va TezCheck (bitta ulanish: Click, Payme, Uzum, Uzcard/Humo — mijoz to'lov sahifasida tanlaydi).

Oqim: do'kon "Onlayn to'lash" bosadi -> OnlaynTolov yaratiladi -> Payme/Click to'lov sahifasiga o'tadi ->
provayder bizning endpointimizni chaqiradi -> to'lov tasdiqlansa DistribyutorTolov yoziladi (qarz kamayadi).

Har distribyutorning o'z kassasi (OnlaynTolovSozlama): pul distribyutor hisobiga tushadi.
Endpointlar (distribyutor kabinetida ko'rsatiladi):
    Payme:  POST /distribyutor/onlayn/payme/<distribyutor_id>/            (hisob maydoni: tolov_id)
    Click:  POST /distribyutor/onlayn/click/<distribyutor_id>/prepare/  va  .../complete/
    TezCheck webhook: POST /distribyutor/onlayn/tezcheck/<distribyutor_id>/   (kabinetda endpoint sifatida qo'shiladi)
"""
import base64
import hashlib
import hmac
import json
import logging
import time
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from users.services import ServiceError
from .models import OnlaynTolov, OnlaynTolovSozlama
from . import services as hisob

logger = logging.getLogger(__name__)

PAYME_TIMEOUT_MS = 43_200_000            # 12 soat: yaratilib bajarilmagan tranzaksiya bekor qilinadi (sabab 4)
PAYME_HISOB_MAYDONI = 'tolov_id'          # Payme kabinetida "account" maydoni shu nom bilan sozlanadi


def _ms():
    return int(time.time() * 1000)


def sozlama(distribyutor):
    return OnlaynTolovSozlama.objects.filter(distribyutor=distribyutor).first()


def yoqilgan():
    """Onlayn to'lov platformada yoqilganmi (.env ONLAYN_TOLOV)."""
    return bool(getattr(settings, 'ONLAYN_TOLOV', False))


def dokon_tolay_oladi(distribyutor_idlar):
    """Do'kon qaysi distribyutorlarga onlayn to'lay oladi: {distribyutor_id: OnlaynTolovSozlama}.
    Bayroq o'chiq yoki distribyutor kassani ulamagan bo'lsa — ro'yxatda yo'q (tugma ko'rinmaydi)."""
    if not yoqilgan():
        return {}
    return {s.distribyutor_id: s for s in OnlaynTolovSozlama.objects.filter(distribyutor_id__in=list(distribyutor_idlar))
            if s.birortasi_yoqilgan}


# ─── To'lov yaratish (do'kon tomoni) ──────────────────────────────────────────

def tolov_yarat(dokon, distribyutor, summa, provayder, user=None):
    s = sozlama(distribyutor)
    if provayder not in ('payme', 'click', 'tezcheck'):
        raise ServiceError("To'lov usuli noto'g'ri")
    if not (s and getattr(s, f'{provayder}_yoqilgan')):
        raise ServiceError("Bu distribyutor onlayn to'lovni hali ulamagan")
    try:
        summa = Decimal(str(summa).replace(' ', '').replace(',', '.')).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        raise ServiceError("Summa noto'g'ri")
    if not summa.is_finite() or summa < Decimal('1000') or summa > Decimal('100000000000'):
        raise ServiceError("Summa 1 000 so'mdan kam bo'lmasin")
    if not hisob.mijoz_dokonlar(distribyutor).filter(id=dokon.id).exists():
        raise ServiceError("Bu distribyutor bilan savdo aloqangiz yo'q", code=403)
    return OnlaynTolov.objects.create(distribyutor=distribyutor, dokon=dokon, summa=summa,
                                      provayder=provayder, yaratdi=user)


def tolov_havolasi(ot, qaytish_url='', kanal=''):
    """Provayderning to'lov sahifasi manzili (TezCheck uchun — API orqali hisob yaratiladi;
    `kanal` — do'kon bosgan tizim plitkasi: click/payme bo'lsa to'lov sahifasi shu tizim bilan ochiladi)."""
    s = sozlama(ot.distribyutor)
    if ot.provayder == 'tezcheck':
        return tezcheck_hisob_yarat(ot, qaytish_url, kanal)
    if ot.provayder == 'payme':
        params = f"m={s.payme_merchant_id};ac.{PAYME_HISOB_MAYDONI}={ot.id};a={int(ot.summa * 100)}"
        if qaytish_url:
            params += f";c={qaytish_url}"
        asos = 'https://checkout.test.paycom.uz' if s.payme_test else 'https://checkout.paycom.uz'
        return f"{asos}/{base64.b64encode(params.encode()).decode()}"
    return 'https://my.click.uz/services/pay?' + urlencode({
        'service_id': s.click_service_id, 'merchant_id': s.click_merchant_id, 'amount': f"{ot.summa:.2f}",
        'transaction_param': ot.id, **({'return_url': qaytish_url} if qaytish_url else {})})


def _tolandi(ot):
    """To'lov tasdiqlandi: qarz kamayadi (DistribyutorTolov), ikkala tomonga xabar."""
    t = hisob.tolov_qayd(ot.distribyutor, ot.dokon, ot.summa, _tolov_turi(ot),
                         izoh=f"{ot.usul_nomi} · onlayn #{ot.id}", kiritdi=ot.yaratdi, topshirildi=True)
    ot.tolov, ot.holat, ot.tolangan = t, 'tolandi', timezone.now()
    matn = f"{ot.dokon.dokon_nomi} {ot.usul_nomi} orqali {hisob._pul(ot.summa)} so'm to'ladi"
    hisob._xabar(ot.distribyutor.foydalanuvchi, matn, havola=f'/distribyutor/hisob/{ot.dokon_id}/')
    hisob._xabar(ot.dokon.foydalanuvchi, f"{ot.distribyutor.kompaniya_nomi}ga {hisob._pul(ot.summa)} so'm to'lovingiz "
                 f"qabul qilindi ({ot.usul_nomi})", havola='/order/distribyutor-hisob/')


def _tolov_turi(ot):
    """Akt-sverkadagi to'lov turi: TezCheck orqali bo'lsa — mijoz tanlagan tizim (karta bo'lsa 'karta')."""
    if ot.provayder != 'tezcheck':
        return ot.provayder
    kanal = (ot.kanal or '').lower()
    return kanal if kanal in ('payme', 'click', 'uzum') else 'karta'


def _qaytarildi(ot):
    """Bajarilgan to'lov qaytarildi (Payme refund): qarz yozuvi bekor."""
    if ot.tolov_id:
        t = ot.tolov
        ot.tolov = None
        t.delete()
    ot.holat = 'bekor'
    hisob._xabar(ot.distribyutor.foydalanuvchi, f"{ot.dokon.dokon_nomi}: onlayn to'lov #{ot.id} qaytarildi "
                 f"({hisob._pul(ot.summa)} so'm) — qarz qayta tiklandi", havola=f'/distribyutor/hisob/{ot.dokon_id}/')


# ─── Payme Merchant API ───────────────────────────────────────────────────────

class _PaymeXato(Exception):
    def __init__(self, kod, matn, data=None):
        super().__init__(matn)
        self.kod, self.matn, self.data = kod, matn, data


def _xabar3(uz, ru=None, en=None):
    return {'uz': uz, 'ru': ru or uz, 'en': en or uz}


def payme_auth_togri(sozlama_, sarlavha):
    """Authorization: Basic base64("Paycom:<KEY>")."""
    if not sozlama_ or not sozlama_.payme_kalit or not sarlavha.startswith('Basic '):
        return False
    try:
        login, _, parol = base64.b64decode(sarlavha[6:]).decode().partition(':')
    except (ValueError, UnicodeDecodeError):
        return False
    return login == 'Paycom' and hmac.compare_digest(parol, sozlama_.payme_kalit)


def _payme_buyurtma(distribyutor, params):
    """account.tolov_id bo'yicha buyurtma (OnlaynTolov). Topilmasa — -31050."""
    acc = params.get('account') or {}
    tid = str(acc.get(PAYME_HISOB_MAYDONI, ''))
    ot = (OnlaynTolov.objects.select_for_update().filter(id=int(tid), distribyutor=distribyutor, provayder='payme').first()
          if tid.isdigit() else None)
    if not ot:
        raise _PaymeXato(-31050, _xabar3("To'lov topilmadi", 'Платёж не найден', 'Payment not found'),
                         PAYME_HISOB_MAYDONI)
    return ot


def _payme_summa_tekshir(ot, params):
    try:
        tiyin = int(params.get('amount'))
    except (TypeError, ValueError):
        raise _PaymeXato(-31001, _xabar3("Summa noto'g'ri", 'Неверная сумма', 'Invalid amount'))
    if tiyin != int(ot.summa * 100):
        raise _PaymeXato(-31001, _xabar3("Summa noto'g'ri", 'Неверная сумма', 'Invalid amount'))


def _payme_tx(distribyutor, params):
    tid = str(params.get('id') or '')
    ot = OnlaynTolov.objects.select_for_update().filter(distribyutor=distribyutor, provayder='payme',
                                                        tashqi_id=tid).first() if tid else None
    if not ot:
        raise _PaymeXato(-31003, _xabar3('Tranzaksiya topilmadi', 'Транзакция не найдена', 'Transaction not found'))
    return ot


def _payme_timeout(ot):
    """12 soatdan oshgan "yaratildi" tranzaksiya — bekor (sabab 4)."""
    if ot.payme_holat == 1 and _ms() - (ot.payme_yaratildi or 0) > PAYME_TIMEOUT_MS:
        ot.payme_holat, ot.payme_bekor, ot.bekor_sabab, ot.holat = -1, _ms(), 4, 'bekor'
        ot.save()
        return True
    return False


def _payme_holat_javob(ot):
    return {'create_time': ot.payme_yaratildi or 0, 'perform_time': ot.payme_bajarildi or 0,
            'cancel_time': ot.payme_bekor or 0, 'transaction': str(ot.id), 'state': ot.payme_holat,
            'reason': ot.bekor_sabab}


def _payme_usul(distribyutor, metod, params):
    if metod == 'CheckPerformTransaction':
        ot = _payme_buyurtma(distribyutor, params)
        if ot.holat != 'yangi':
            raise _PaymeXato(-31050, _xabar3("To'lov allaqachon bajarilgan yoki jarayonda",
                                             'Платёж уже выполняется или выполнен'), PAYME_HISOB_MAYDONI)
        _payme_summa_tekshir(ot, params)
        return {'allow': True}

    if metod == 'CreateTransaction':
        tid = str(params.get('id') or '')
        mavjud = OnlaynTolov.objects.select_for_update().filter(distribyutor=distribyutor, provayder='payme',
                                                                tashqi_id=tid).first() if tid else None
        if mavjud:
            if mavjud.payme_holat != 1 or _payme_timeout(mavjud):
                raise _PaymeXato(-31008, _xabar3("Amalni bajarib bo'lmaydi", 'Невозможно выполнить операцию'))
            return {'create_time': mavjud.payme_yaratildi, 'transaction': str(mavjud.id), 'state': 1}
        ot = _payme_buyurtma(distribyutor, params)
        if ot.holat != 'yangi':                     # boshqa Payme tranzaksiyasi band qilgan yoki tugagan
            raise _PaymeXato(-31050, _xabar3("To'lov band — boshqa tranzaksiya kutilmoqda",
                                             'Платёж занят другой транзакцией'), PAYME_HISOB_MAYDONI)
        _payme_summa_tekshir(ot, params)
        ot.tashqi_id, ot.payme_holat, ot.payme_yaratildi, ot.holat = tid, 1, _ms(), 'kutilmoqda'
        ot.save()
        return {'create_time': ot.payme_yaratildi, 'transaction': str(ot.id), 'state': 1}

    if metod == 'PerformTransaction':
        ot = _payme_tx(distribyutor, params)
        if ot.payme_holat == 2:
            return {'transaction': str(ot.id), 'perform_time': ot.payme_bajarildi, 'state': 2}
        if ot.payme_holat != 1 or _payme_timeout(ot):
            raise _PaymeXato(-31008, _xabar3("Amalni bajarib bo'lmaydi", 'Невозможно выполнить операцию'))
        ot.payme_holat, ot.payme_bajarildi = 2, _ms()
        _tolandi(ot)
        ot.save()
        return {'transaction': str(ot.id), 'perform_time': ot.payme_bajarildi, 'state': 2}

    if metod == 'CancelTransaction':
        ot = _payme_tx(distribyutor, params)
        if ot.payme_holat in (-1, -2):
            return {'transaction': str(ot.id), 'cancel_time': ot.payme_bekor, 'state': ot.payme_holat}
        try:
            sabab = int(params.get('reason'))
        except (TypeError, ValueError):
            sabab = 10
        if ot.payme_holat == 2:
            _qaytarildi(ot)
            ot.payme_holat = -2
        else:
            ot.payme_holat, ot.holat = -1, 'bekor'
        ot.payme_bekor, ot.bekor_sabab = _ms(), sabab
        ot.save()
        return {'transaction': str(ot.id), 'cancel_time': ot.payme_bekor, 'state': ot.payme_holat}

    if metod == 'CheckTransaction':
        return _payme_holat_javob(_payme_tx(distribyutor, params))

    if metod == 'GetStatement':
        try:
            dan, gacha = int(params.get('from')), int(params.get('to'))
        except (TypeError, ValueError):
            raise _PaymeXato(-32600, _xabar3("So'rov noto'g'ri", 'Неверный запрос'))
        qs = OnlaynTolov.objects.filter(distribyutor=distribyutor, provayder='payme',
                                        payme_yaratildi__gte=dan, payme_yaratildi__lte=gacha).order_by('payme_yaratildi')
        return {'transactions': [dict(_payme_holat_javob(o), id=o.tashqi_id, time=o.payme_yaratildi,
                                      amount=int(o.summa * 100), account={PAYME_HISOB_MAYDONI: str(o.id)})
                                 for o in qs]}

    raise _PaymeXato(-32601, _xabar3('Metod topilmadi', 'Метод не найден', 'Method not found'), metod)


def payme_rpc(distribyutor, auth_sarlavha, data):
    """Payme so'roviga JSON-RPC javob (dict). HTTP status doim 200 bo'lishi kerak."""
    rid = data.get('id') if isinstance(data, dict) else None
    try:
        if not payme_auth_togri(sozlama(distribyutor), auth_sarlavha or ''):
            raise _PaymeXato(-32504, _xabar3("Ruxsat yo'q", 'Недостаточно привилегий', 'Insufficient privileges'))
        if not isinstance(data, dict) or not isinstance(data.get('params'), dict) or not data.get('method'):
            raise _PaymeXato(-32600, _xabar3("So'rov noto'g'ri", 'Неверный запрос', 'Invalid request'))
        xato = None
        with transaction.atomic():
            # Protokol xatosi (masalan timeout bilan bekor qilish) javob bo'lib qaytadi, lekin shu paytgacha
            # yozilgan holat saqlanadi — shuning uchun xato atomic blok ichida ushlanadi
            try:
                natija = _payme_usul(distribyutor, str(data['method']), data['params'])
            except _PaymeXato as e:
                xato = e
        if xato:
            raise xato
        return {'jsonrpc': '2.0', 'id': rid, 'result': natija}
    except _PaymeXato as e:
        xato = {'code': e.kod, 'message': e.matn}
        if e.data is not None:
            xato['data'] = e.data
        return {'jsonrpc': '2.0', 'id': rid, 'error': xato}
    except ServiceError as e:
        logger.warning("Payme: to'lovni yozib bo'lmadi: %s", e)
        return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': -31008, 'message': _xabar3(str(e))}}


# ─── Click Shop API ───────────────────────────────────────────────────────────

def _click_imzo(s, p, prepare_id=''):
    """md5(click_trans_id + service_id + SECRET_KEY + merchant_trans_id + [merchant_prepare_id] + amount + action + sign_time)."""
    satr = (f"{p.get('click_trans_id', '')}{p.get('service_id', '')}{s.click_secret}{p.get('merchant_trans_id', '')}"
            f"{prepare_id}{p.get('amount', '')}{p.get('action', '')}{p.get('sign_time', '')}")
    return hashlib.md5(satr.encode()).hexdigest()


def _click_javob(p, xato, matn, **qosh):
    return dict({'click_trans_id': p.get('click_trans_id'), 'merchant_trans_id': p.get('merchant_trans_id'),
                 'error': xato, 'error_note': matn}, **qosh)


def _click_summa_mos(ot, p):
    try:
        return abs(Decimal(str(p.get('amount'))) - ot.summa) < Decimal('0.01')
    except (InvalidOperation, ValueError):
        return False


def click_prepare(distribyutor, p):
    s = sozlama(distribyutor)
    if not (s and s.click_yoqilgan) or str(p.get('service_id')) != s.click_service_id \
            or not hmac.compare_digest(_click_imzo(s, p), str(p.get('sign_string', ''))):
        return _click_javob(p, -1, 'SIGN CHECK FAILED')
    if str(p.get('action')) != '0':
        return _click_javob(p, -3, 'Action not found')
    tid = str(p.get('merchant_trans_id', ''))
    with transaction.atomic():
        ot = (OnlaynTolov.objects.select_for_update().filter(id=int(tid), distribyutor=distribyutor,
                                                             provayder='click').first() if tid.isdigit() else None)
        if not ot:
            return _click_javob(p, -5, 'User does not exist')
        if ot.holat == 'tolandi':
            return _click_javob(p, -4, 'Already paid')
        if ot.holat == 'bekor':
            return _click_javob(p, -9, 'Transaction cancelled')
        if not _click_summa_mos(ot, p):
            return _click_javob(p, -2, 'Incorrect parameter amount')
        ot.tashqi_id, ot.holat = str(p.get('click_trans_id', ''))[:64], 'kutilmoqda'
        ot.save(update_fields=['tashqi_id', 'holat'])
    return _click_javob(p, 0, 'Success', merchant_prepare_id=ot.id)


def click_complete(distribyutor, p):
    s = sozlama(distribyutor)
    prepare_id = str(p.get('merchant_prepare_id', ''))
    if not (s and s.click_yoqilgan) or str(p.get('service_id')) != s.click_service_id \
            or not hmac.compare_digest(_click_imzo(s, p, prepare_id), str(p.get('sign_string', ''))):
        return _click_javob(p, -1, 'SIGN CHECK FAILED')
    if str(p.get('action')) != '1':
        return _click_javob(p, -3, 'Action not found')
    with transaction.atomic():
        ot = (OnlaynTolov.objects.select_for_update().filter(id=int(prepare_id), distribyutor=distribyutor,
                                                             provayder='click').first() if prepare_id.isdigit() else None)
        if not ot or str(ot.id) != str(p.get('merchant_trans_id')):
            return _click_javob(p, -6, 'Transaction does not exist')
        if ot.holat == 'tolandi':
            return _click_javob(p, -4, 'Already paid', merchant_confirm_id=ot.tolov_id)
        if ot.holat == 'bekor':
            return _click_javob(p, -9, 'Transaction cancelled')
        try:
            click_xato = int(p.get('error') or 0)
        except (TypeError, ValueError):
            click_xato = 0
        if click_xato < 0:                          # Click tomonida to'lov o'tmadi — bekor qilamiz
            ot.holat = 'bekor'
            ot.save(update_fields=['holat'])
            return _click_javob(p, -9, 'Transaction cancelled')
        if not _click_summa_mos(ot, p):
            return _click_javob(p, -2, 'Incorrect parameter amount')
        try:
            _tolandi(ot)
        except ServiceError as e:
            logger.warning("Click: to'lovni yozib bo'lmadi: %s", e)
            return _click_javob(p, -7, 'Failed to update user')
        ot.save()
    return _click_javob(p, 0, 'Success', merchant_confirm_id=ot.tolov_id)


# ─── TezCheck (tezcheck.uz): bitta ulanish — Click, Payme, Uzum, Uzcard/Humo ──────────────────
# Hujjat: https://tezcheck.uz/api-docs. Oqim: server POST /bills (summa tiyinda) -> payment_url (FAQAT bir marta
# beriladi, saqlanadi) -> mijoz to'lov sahifasida tizimni tanlab to'laydi -> TezCheck imzolangan webhook yuboradi
# (payment.succeeded ...) -> qarz kamayadi. Webhook endpointi va uning siri TezCheck kabinetida qo'shiladi.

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


def tezcheck_isit():
    """Ulanishni oldindan ochib qo'yadi (kassir tizim tanlaguncha) — birinchi to'lov tezroq. Xato bo'lsa jim."""
    import requests
    try:
        _sessiya().get(f'{TEZCHECK_URL}/health', timeout=4)
    except requests.RequestException:
        pass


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


# Do'kon sahifasidagi plitkalar (kanal) va TezCheck provider_code'lari. Kodlar kassaning /payment-methods
# javobidan olingan: Uzcard/Humo kartalari — "plum", Uzum — "wlcm" (kanal wlcm_uzum).
TEZCHECK_KANALLAR = ('click', 'payme', 'karta', 'uzum')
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


def tezcheck_plitkalar(s):
    """Do'konga ko'rsatiladigan tizimlar. Kassa usullari ma'lum bo'lsa — faqat ular (tartib: Click, Payme, karta,
    Uzum); hali tekshirilmagan bo'lsa — Click va Payme (TezCheck hujjatida kafolatlangan)."""
    if not s.tezcheck_usullar:
        return ['click', 'payme']
    bor = {tezcheck_kanal(u) for u in s.tezcheck_usullar}
    return [k for k in TEZCHECK_KANALLAR if k in bor]


def _ruxsat_kodlari(s, kanal):
    """Tanlangan plitka -> allowed_provider_codes (to'lov sahifasi shu tizim bilan ochiladi)."""
    kodlar = [str(u.get('code')) for u in (s.tezcheck_usullar or []) if u.get('code') and tezcheck_kanal(u) == kanal]
    if not kodlar and kanal in ('click', 'payme'):
        kodlar = [kanal]
    return kodlar


def tezcheck_hisob_yarat(ot, qaytish_url='', kanal=''):
    """TezCheck'da hisob (bill) ochadi va to'lov sahifasi manzilini qaytaradi.
    Idempotency-Key — tarmoq uzilib qayta yuborilsa ikkinchi hisob ochilmaydi."""
    s = sozlama(ot.distribyutor)
    body = {
        'amount_minor': int((ot.summa * 100).to_integral_value()),       # tiyin: 1 so'm = 100
        'title': f"{ot.distribyutor.kompaniya_nomi}: qarz to'lovi"[:191],
        'description': f"{ot.dokon.dokon_nomi} — Savdoyim onlayn to'lov #{ot.id}"[:2000],
        'external_reference': f'OT-{ot.id}',
    }
    if qaytish_url:
        body['return_url'] = qaytish_url[:255]
    kodlar = _ruxsat_kodlari(s, kanal) if kanal in TEZCHECK_KANALLAR else []
    if kodlar:
        body['allowed_provider_codes'] = kodlar
    data = _tezcheck(s, 'POST', '/bills', body, idempotency=f'savdoyim-ot-{ot.id}')
    hisob_ = data.get('bill') or {}
    url = data.get('payment_url') or ''
    if not url or not str(url).startswith('https://'):
        logger.error("TezCheck: payment_url kelmadi yoki https emas (bill=%s)", hisob_.get('id'))
        raise ServiceError("To'lov sahifasini ochib bo'lmadi. Birozdan so'ng qayta urining.", code=502)
    ot.tashqi_id, ot.tolov_url, ot.holat = str(hisob_.get('id') or '')[:64], url[:500], 'kutilmoqda'
    ot.save(update_fields=['tashqi_id', 'tolov_url', 'holat'])
    return url


def tezcheck_usullar(s):
    """Ulanishni tekshirish: kassada yoqilgan to'lov usullari [{'provider_code', 'name', ...}]."""
    data = _tezcheck(s, 'POST', '/payment-methods', {}, timeout=10)
    return data if isinstance(data, list) else data.get('methods') or data.get('items') or []


def tezcheck_usullar_yangila(s):
    """Kassadagi usullarni oladi va saqlaydi (do'kon sahifasidagi logolar shundan). Xato bo'lsa — ServiceError."""
    usullar = []
    for u in tezcheck_usullar(s):
        if not isinstance(u, dict):
            continue
        usul = {'code': str(u.get('provider_code') or '')[:30], 'channel_code': str(u.get('channel_code') or '')[:40],
                'name': str(u.get('name') or u.get('provider_code') or '')[:60]}
        if tezcheck_kanal(usul) == 'uzum' and 'uzum' not in usul['name'].lower():
            usul['name'] = f"Uzum ({usul['name']})"                  # "WLCM" — Uzum to'lov kanali
        usullar.append(usul)
    s.tezcheck_usullar = usullar
    s.save(update_fields=['tezcheck_usullar', 'yangilangan'])
    return usullar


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


def tezcheck_webhook(distribyutor, sarlavhalar, xom_body):
    """TezCheck hodisasini qayta ishlaydi -> (http_status, javob_dict).
    2xx — qabul qilindi (TezCheck qayta yubormaydi); imzo xato — 401 (qayta yuboradi, lekin o'tmaydi)."""
    s = sozlama(distribyutor)
    if not (s and s.tezcheck_yoqilgan) or not tezcheck_imzo_togri(s.tezcheck_webhook_sir, sarlavhalar, xom_body):
        logger.warning("TezCheck webhook: imzo xato yoki ulanmagan (distribyutor=%s)", distribyutor.id)
        return 401, {'ok': False}
    try:
        hodisa = json.loads(xom_body.decode('utf-8'))
        data = hodisa['data']
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return 400, {'ok': False}
    turi, data = str(hodisa.get('type') or ''), data if isinstance(data, dict) else {}
    ref = str(data.get('external_reference') or '')
    if not ref.startswith('OT-') or not ref[3:].isdigit():
        return 200, {'ok': True, 'izoh': "boshqa hisob — e'tiborsiz"}
    if data.get('environment') != 'live' and not s.tezcheck_sinov:
        logger.info("TezCheck: sinov to'lovi e'tiborsiz (%s)", ref)
        return 200, {'ok': True, 'izoh': "sinov to'lovi"}
    if (data.get('problem') or {}).get('unknown_reason'):
        logger.warning("TezCheck: natija noma'lum (%s) — kutiladi", ref)          # hujjat: kutish, bekor qilmaslik
        return 200, {'ok': True}
    with transaction.atomic():
        ot = (OnlaynTolov.objects.select_for_update()
              .filter(id=int(ref[3:]), distribyutor=distribyutor, provayder='tezcheck').first())
        if not ot or (ot.tashqi_id and data.get('bill_id') and data['bill_id'] != ot.tashqi_id):
            logger.warning("TezCheck: %s topilmadi yoki hisob mos emas", ref)
            return 200, {'ok': True}
        if data.get('provider_code'):
            ot.kanal = (tezcheck_kanal({'code': data['provider_code'], 'channel_code': data.get('channel_code')})
                        or str(data['provider_code']))[:20]
        if turi == 'payment.succeeded':
            if ot.holat == 'tolandi':
                return 200, {'ok': True, 'izoh': 'allaqachon'}               # takroriy hodisa
            if data.get('amount_minor') != int((ot.summa * 100).to_integral_value()):
                logger.error("TezCheck: summa mos emas %s: %s != %s", ref, data.get('amount_minor'), ot.summa)
                return 200, {'ok': True, 'izoh': 'summa mos emas'}
            try:
                _tolandi(ot)
            except ServiceError as e:
                logger.error("TezCheck: to'lovni yozib bo'lmadi %s: %s", ref, e)
                return 500, {'ok': False}                                  # TezCheck qayta yuboradi
            ot.save()
        elif turi in ('payment.refunded', 'payment.charged_back') and ot.holat == 'tolandi':
            _qaytarildi(ot)
            ot.save()
        elif turi in ('payment.failed', 'payment.canceled', 'payment.expired') and ot.holat != 'tolandi':
            ot.holat = 'bekor'
            ot.save(update_fields=['holat', 'kanal'])
        elif turi == 'payment.partially_refunded':
            hisob._xabar(distribyutor.foydalanuvchi, f"{ot.dokon.dokon_nomi}: onlayn to'lov #{ot.id} qisman qaytarildi — "
                         "akt-sverkada to'lov summasini tekshiring", havola=f'/distribyutor/hisob/{ot.dokon_id}/')
        else:
            ot.save(update_fields=['kanal'])
    return 200, {'ok': True}


def tezcheck_holat_yangila(ot):
    """Webhook kelmagan bo'lsa ham (HTTPS yo'q, yetkazilmadi): hisob holatini TezCheck'dan so'raydi.
    Do'kon to'lov sahifasidan qaytganda chaqiriladi. Takroriy chaqiruv xavfsiz (to'langan bo'lsa — tegilmaydi)."""
    from django.core.cache import cache
    if ot.provayder != 'tezcheck' or ot.holat != 'kutilmoqda' or not ot.tashqi_id:
        return ot
    if not cache.add(f'ot-tc-savol:{ot.id}', 1, 5):
        return ot
    s = sozlama(ot.distribyutor)
    if not (s and s.tezcheck_yoqilgan):
        return ot
    try:
        data = _tezcheck(s, 'POST', f'/bills/{ot.tashqi_id}', {}, timeout=6)
    except ServiceError:
        return ot
    hisob_, tolov = data.get('bill') or {}, data.get('payment') or {}
    if not hisob_.get('paid'):
        if hisob_.get('state') in ('expired', 'revoked', 'exhausted'):
            OnlaynTolov.objects.filter(id=ot.id, holat='kutilmoqda').update(holat='bekor')
            ot.refresh_from_db()
        return ot
    muhit = tolov.get('environment') or hisob_.get('environment')
    if muhit and muhit != 'live' and not s.tezcheck_sinov:
        return ot
    summa_tiyin = tolov.get('amount_minor', hisob_.get('amount_minor'))
    with transaction.atomic():
        ot = OnlaynTolov.objects.select_for_update().get(id=ot.id)
        if ot.holat != 'kutilmoqda':
            return ot
        if summa_tiyin is not None and int(summa_tiyin) != int((ot.summa * 100).to_integral_value()):
            logger.error("TezCheck: summa mos emas OT-%s: %s != %s", ot.id, summa_tiyin, ot.summa)
            return ot
        if tolov.get('provider_code'):
            ot.kanal = (tezcheck_kanal({'code': tolov['provider_code']}) or str(tolov['provider_code']))[:20]
        try:
            _tolandi(ot)
        except ServiceError as e:
            logger.error("TezCheck: to'lovni yozib bo'lmadi OT-%s: %s", ot.id, e)
            return ot
        ot.save()
    return ot

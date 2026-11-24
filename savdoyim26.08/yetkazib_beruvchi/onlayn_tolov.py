"""Do'konning distribyutorga onlayn to'lovi: Payme (Merchant API, JSON-RPC), Click (Shop API, Prepare/Complete).
Pul to'g'ridan-to'g'ri distribyutorning o'z hisobiga tushadi. TezCheck bu yerda yo'q — u faqat platforma
obunasi uchun (obuna/tezcheck.py).

Oqim: do'kon "Onlayn to'lash" bosadi -> OnlaynTolov yaratiladi -> Payme/Click to'lov sahifasiga o'tadi ->
provayder bizning endpointimizni chaqiradi -> to'lov tasdiqlansa DistribyutorTolov yoziladi (qarz kamayadi).

Har distribyutorning o'z kassasi (OnlaynTolovSozlama): pul distribyutor hisobiga tushadi.
Endpointlar (distribyutor kabinetida ko'rsatiladi):
    Payme:  POST /distribyutor/onlayn/payme/<distribyutor_id>/            (hisob maydoni: tolov_id)
    Click:  POST /distribyutor/onlayn/click/<distribyutor_id>/prepare/  va  .../complete/
"""
import base64
import hashlib
import hmac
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
    if provayder not in ('payme', 'click'):            # TezCheck — faqat platforma obunasi uchun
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
    """Provayderning (Payme yoki Click) to'lov sahifasi manzili — distribyutorning o'z kassasi."""
    s = sozlama(ot.distribyutor)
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

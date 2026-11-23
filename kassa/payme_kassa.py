"""Kassada to'g'ridan-to'g'ri Payme: pul do'konning O'Z Payme Business kassasiga tushadi.

Oqim: kassir "Payme" ni bosadi -> KassaOnlaynTolov (provayder=payme) yaratiladi -> checkout.paycom.uz havolasi
(kassa ID + chek raqami + aniq summa) QR qilib ko'rsatiladi -> mijoz skanerlaydi va Payme'da kartasini tanlab
tasdiqlaydi -> Payme serverimizga Merchant API so'rovlarini yuboradi (CheckPerformTransaction, CreateTransaction,
PerformTransaction) -> to'lov "to'landi" bo'ladi -> kassa sahifasi buni ko'radi va chekni o'zi yopadi.

Do'kon egasi Payme Business kabinetida: kassa "billing bilan" turi, Endpoint URL —
  https://<domen>/checkout/kassa/onlayn/payme/<dokon_id>/
va hisob (account) maydoni nomi — PAYME_HISOB_MAYDONI ("order_id").
"""
import base64
import logging

from django.db import transaction
from django.utils import timezone

from users.services import ServiceError
from yetkazib_beruvchi.onlayn_tolov import _PaymeXato, _ms, _xabar3, payme_auth_togri, PAYME_TIMEOUT_MS
from .models import KassaOnlaynTolov

logger = logging.getLogger(__name__)

PAYME_HISOB_MAYDONI = 'order_id'


def checkout_havola(s, t):
    """QR ichidagi havola: kassa ID, chek raqami va aniq summa (tiyinda). Mijoz summani o'zgartira olmaydi."""
    params = f"m={s.payme_merchant_id};ac.{PAYME_HISOB_MAYDONI}={t.id};a={int(t.summa * 100)};l=uz"
    asos = 'https://checkout.test.paycom.uz' if s.payme_sinov else 'https://checkout.paycom.uz'
    return f"{asos}/{base64.b64encode(params.encode()).decode()}"


def _tolov(dokon, params):
    """account.order_id bo'yicha kassa to'lovi (faqat Payme, faqat shu do'kon). Topilmasa — -31050."""
    tid = str((params.get('account') or {}).get(PAYME_HISOB_MAYDONI, ''))
    t = (KassaOnlaynTolov.objects.select_for_update().filter(id=int(tid), dokon=dokon, provayder='payme').first()
         if tid.isdigit() else None)
    if not t:
        raise _PaymeXato(-31050, _xabar3("Chek topilmadi", 'Чек не найден', 'Order not found'), PAYME_HISOB_MAYDONI)
    return t


def _summa_tekshir(t, params):
    try:
        tiyin = int(params.get('amount'))
    except (TypeError, ValueError):
        tiyin = None
    if tiyin != int(t.summa * 100):
        raise _PaymeXato(-31001, _xabar3("Summa noto'g'ri", 'Неверная сумма', 'Invalid amount'))


def _tx(dokon, params):
    tid = str(params.get('id') or '')
    t = (KassaOnlaynTolov.objects.select_for_update().filter(dokon=dokon, provayder='payme', tashqi_id=tid).first()
         if tid else None)
    if not t:
        raise _PaymeXato(-31003, _xabar3('Tranzaksiya topilmadi', 'Транзакция не найдена', 'Transaction not found'))
    return t


def _bajarib_bolmaydi():
    return _PaymeXato(-31008, _xabar3("Amalni bajarib bo'lmaydi", 'Невозможно выполнить операцию',
                                      'Unable to perform operation'))


def _timeout(t):
    """12 soatdan oshgan "yaratildi" tranzaksiya — bekor (sabab 4)."""
    if t.payme_holat == 1 and _ms() - (t.payme_yaratildi or 0) > PAYME_TIMEOUT_MS:
        t.payme_holat, t.payme_bekor, t.bekor_sabab, t.holat = -1, _ms(), 4, 'bekor'
        t.save()
        return True
    return False


def _holat_javob(t):
    return {'create_time': t.payme_yaratildi or 0, 'perform_time': t.payme_bajarildi or 0,
            'cancel_time': t.payme_bekor or 0, 'transaction': str(t.id), 'state': t.payme_holat,
            'reason': t.bekor_sabab}


def _usul(dokon, metod, params):
    if metod == 'CheckPerformTransaction':
        t = _tolov(dokon, params)
        if t.holat != 'kutilmoqda' or t.payme_holat != 0:
            raise _PaymeXato(-31050, _xabar3("Chek to'langan, bekor qilingan yoki jarayonda",
                                             'Чек оплачен, отменён или в процессе'), PAYME_HISOB_MAYDONI)
        _summa_tekshir(t, params)
        return {'allow': True}

    if metod == 'CreateTransaction':
        tid = str(params.get('id') or '')
        mavjud = (KassaOnlaynTolov.objects.select_for_update().filter(dokon=dokon, provayder='payme', tashqi_id=tid)
                  .first() if tid else None)
        if mavjud:
            if mavjud.payme_holat != 1 or _timeout(mavjud):
                raise _bajarib_bolmaydi()
            return {'create_time': mavjud.payme_yaratildi, 'transaction': str(mavjud.id), 'state': 1}
        t = _tolov(dokon, params)
        if t.holat != 'kutilmoqda' or t.payme_holat != 0:      # kassir bekor qilgan yoki boshqa tranzaksiya band
            raise _PaymeXato(-31050, _xabar3("Chek band yoki bekor qilingan", 'Чек занят или отменён'),
                             PAYME_HISOB_MAYDONI)
        _summa_tekshir(t, params)
        t.tashqi_id, t.payme_holat, t.payme_yaratildi = tid[:64], 1, _ms()
        t.save()
        return {'create_time': t.payme_yaratildi, 'transaction': str(t.id), 'state': 1}

    if metod == 'PerformTransaction':
        t = _tx(dokon, params)
        if t.payme_holat == 2:
            return {'transaction': str(t.id), 'perform_time': t.payme_bajarildi, 'state': 2}
        if t.payme_holat != 1 or _timeout(t):
            raise _bajarib_bolmaydi()
        if t.holat == 'bekor':
            # Kassir QR'ni yopib, boshqa usulda sotgan — pul yechilmasin (Payme tranzaksiyani bekor qiladi)
            t.payme_holat, t.payme_bekor, t.bekor_sabab = -1, _ms(), 3
            t.save()
            raise _bajarib_bolmaydi()
        t.payme_holat, t.payme_bajarildi = 2, _ms()
        t.holat, t.tolangan, t.kanal = 'tolandi', timezone.now(), 'payme'
        t.save()
        return {'transaction': str(t.id), 'perform_time': t.payme_bajarildi, 'state': 2}

    if metod == 'CancelTransaction':
        t = _tx(dokon, params)
        if t.payme_holat in (-1, -2):
            return {'transaction': str(t.id), 'cancel_time': t.payme_bekor, 'state': t.payme_holat}
        try:
            sabab = int(params.get('reason'))
        except (TypeError, ValueError):
            sabab = 10
        if t.payme_holat == 2:
            t.payme_holat = -2
            _qaytarildi_xabar(t)
            if t.chek_id:
                try:
                    from .savdo_service import qaytarish_yarat
                    chek = t.chek
                    if chek:
                        foydalanuvchi = getattr(t.dokon, 'foydalanuvchi', None)
                        qatorlar = [{'cm_id': cm.id, 'soni': cm.qolgan_qaytarish}
                                    for cm in chek.mahsulotlar.all() if cm.qolgan_qaytarish > 0]
                        if qatorlar and foydalanuvchi:
                            qaytarish_yarat(t.dokon, foydalanuvchi, chek, qatorlar,
                                            sabab='boshqa', izoh=f'Payme refund KS-{t.id}')
                except Exception as e:
                    # Pul Payme orqali mijozga QAYTARILDI, lekin chek/ombor qaytarilmadi.
                    # "bekor" deb belgilash noto'g'ri bo'lardi (tovar omborga tushmagan, savdo
                    # hisobotda qolgan). Alohida holat: egasi kassada qo'lda rasmiylashtiradi.
                    import logging
                    logging.getLogger(__name__).error(f"Payme refund qaytarish_yarat xatosi KS-{t.id}: {e}")
                    t.holat = 'qaytarish_kutilmoqda'
                    t.izoh = f"Payme refund: chekni qo'lda qaytarish kerak ({e})"[:255]
                    t.save(update_fields=['holat', 'izoh'])
            if t.holat != 'qaytarish_kutilmoqda':
                t.holat = 'bekor'
        else:
            t.payme_holat, t.holat = -1, 'bekor'
        t.payme_bekor, t.bekor_sabab = _ms(), sabab
        t.save()
        return {'transaction': str(t.id), 'cancel_time': t.payme_bekor, 'state': t.payme_holat}

    if metod == 'CheckTransaction':
        return _holat_javob(_tx(dokon, params))

    if metod == 'GetStatement':
        try:
            dan, gacha = int(params.get('from')), int(params.get('to'))
        except (TypeError, ValueError):
            raise _PaymeXato(-32600, _xabar3("So'rov noto'g'ri", 'Неверный запрос'))
        qs = (KassaOnlaynTolov.objects.filter(dokon=dokon, provayder='payme', payme_yaratildi__gte=dan,
                                              payme_yaratildi__lte=gacha).order_by('payme_yaratildi'))
        return {'transactions': [dict(_holat_javob(o), id=o.tashqi_id, time=o.payme_yaratildi,
                                      amount=int(o.summa * 100), account={PAYME_HISOB_MAYDONI: str(o.id)})
                                 for o in qs]}

    raise _PaymeXato(-32601, _xabar3('Metod topilmadi', 'Метод не найден', 'Method not found'), metod)


def _qaytarildi_xabar(t):
    """Bajarilgan Payme to'lovi qaytarildi — egasiga xabar (chek bo'lsa, qaytarishni kassada rasmiylashtiradi)."""
    from users.models import Bildirishnoma
    logger.warning("Kassa Payme: KS-%s qaytarildi (refund)", t.id)
    Bildirishnoma.yubor(t.dokon.foydalanuvchi,
                        f"Payme: kassa to'lovi #{t.id} ({int(t.summa):,} so'm) mijozga qaytarildi".replace(',', ' ')
                        + (" — chekni kassada «Qaytarish» orqali rasmiylashtiring" if t.chek_id else ''),
                        havola='/checkout/kassa/onlayn/')


def rpc(dokon, sozlama_, auth_sarlavha, data):
    """Payme so'roviga JSON-RPC javob (dict). HTTP status doim 200."""
    rid = data.get('id') if isinstance(data, dict) else None
    try:
        if not (sozlama_ and sozlama_.payme_yoqilgan) or not payme_auth_togri(sozlama_, auth_sarlavha or ''):
            raise _PaymeXato(-32504, _xabar3("Ruxsat yo'q", 'Недостаточно привилегий', 'Insufficient privileges'))
        if not isinstance(data, dict) or not isinstance(data.get('params'), dict) or not data.get('method'):
            raise _PaymeXato(-32600, _xabar3("So'rov noto'g'ri", 'Неверный запрос', 'Invalid request'))
        xato = None
        with transaction.atomic():
            try:
                natija = _usul(dokon, str(data['method']), data['params'])
            except _PaymeXato as e:
                xato = e                        # holat o'zgarishi (timeout) saqlansin, xato javob bo'lib qaytsin
        if xato:
            raise xato
        return {'jsonrpc': '2.0', 'id': rid, 'result': natija}
    except _PaymeXato as e:
        xato = {'code': e.kod, 'message': e.matn}
        if e.data is not None:
            xato['data'] = e.data
        return {'jsonrpc': '2.0', 'id': rid, 'error': xato}
    except ServiceError as e:
        logger.warning("Kassa Payme: xato: %s", e)
        return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': -31008, 'message': _xabar3(str(e))}}

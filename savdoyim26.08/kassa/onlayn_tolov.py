"""Kassada onlayn to'lov (QR): pul do'konning O'Z hisobiga tushadi. Ikki usul:

1) Payme Business (rasmiy API) — kassir "Payme" ni tanlaydi -> QR (do'kon kassasi + aniq summa) -> mijoz Payme'da
   tasdiqlaydi -> Payme serverimizga xabar beradi (kassa/payme_kassa.py) -> chek o'zi yopiladi.

2) Karta (P2P, bank API'siz) — kassir "Karta" ni tanlaydi -> QR bizning ochiq to'lov sahifamizga olib boradi
   (/checkout/tolov/<token>/): do'kon kartasi, egasining F.I.Sh. va aniq summa. Mijoz Payme/Click/bank ilovasida
   kartaga o'tkazadi va "To'ladim" ni bosadi -> do'kon egasiga Telegram xabari -> egasi SMS'da pul tushganini ko'rib
   kassada (yoki "Onlayn to'lov" bo'limida) "Pul tushdi" ni bosadi -> chek o'zi yopiladi.
   Avtomatik tasdiq YO'Q: "To'ladim" — faqat mijozning so'zi, pulni faqat SMS tasdiqlaydi.

TezCheck bu yerda ISHLATILMAYDI: u faqat platforma obunasi (Savdoyim'ga to'lov) uchun — obuna/services.py.
"""
import html
import logging
import re
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from users.services import ServiceError
from yetkazib_beruvchi.onlayn_tolov import yoqilgan
from .models import DokonOnlaynSozlama, KassaOnlaynTolov

logger = logging.getLogger(__name__)

TIZIMLAR = ('payme', 'karta')  # do'konning o'z hisobiga to'g'ridan-to'g'ri tushadigan usullar

# Mijoz "To'ladim" ni shu muddat ichida bosa oladi (keyin sahifa "muddati o'tdi" deydi).
# Egasi esa "Pul tushdi" ni muddatdan keyin ham bosa oladi — pul haqiqatan tushgan bo'lsa yo'qolmasin.
KARTA_MUDDAT = timedelta(minutes=30)

# BIN (birinchi raqamlar) -> karta turi. Faqat ko'rsatish uchun; to'lovga ta'sir qilmaydi.
_KARTA_TURLARI = (('8600', 'Uzcard'), ('5614', 'Uzcard'), ('6262', 'Uzcard'), ('9860', 'Humo'))


# ─── Karta raqami ────────────────────────────────────────────────────────────────────────────────────────────

def _luhn_togri(raqam):
    """Karta raqamining oxirgi (tekshiruv) raqami mosmi — bitta raqam xato yozilganini ushlaydi."""
    jami = 0
    for i, r in enumerate(reversed(raqam)):
        n = int(r)
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        jami += n
    return jami % 10 == 0


def karta_tozala(matn):
    """'8600 1234-5678 9012' -> '8600123456789012'. Noto'g'ri bo'lsa ServiceError (pul begona kartaga ketmasin)."""
    raqam = re.sub(r'[\s\-]', '', str(matn or ''))
    if not re.fullmatch(r'\d{16}', raqam):
        raise ServiceError("Karta raqami 16 ta raqamdan iborat bo'lishi kerak")
    if not _luhn_togri(raqam):
        raise ServiceError("Karta raqamida xato bor (tekshiruv raqami mos kelmadi). Raqamni kartadan qayta ko'chiring")
    return raqam


def egasi_tozala(matn):
    ism = ' '.join(str(matn or '').split())[:100]
    if len(ism) < 3:
        raise ServiceError("Karta egasining F.I.Sh. ni kiriting (mijoz o'tkazishdan oldin shu ismni ko'radi)")
    return ism


def karta_turi(raqam):
    for bosh, nom in _KARTA_TURLARI:
        if (raqam or '').startswith(bosh):
            return nom
    return 'Karta'


def karta_formatla(raqam):
    """'8600123456789012' -> '8600 1234 5678 9012'."""
    raqam = raqam or ''
    return ' '.join(raqam[i:i + 4] for i in range(0, len(raqam), 4))


def karta_maska(raqam):
    """'8600123456789012' -> '8600 •••• •••• 9012' (kabinet va Telegram uchun)."""
    raqam = raqam or ''
    return f"{raqam[:4]} •••• •••• {raqam[-4:]}" if len(raqam) == 16 else ''


# ─── Sozlama ─────────────────────────────────────────────────────────────────────────────────────────────────

def sozlama(dokon):
    return DokonOnlaynSozlama.objects.filter(dokon=dokon).first()


def qr_mumkin(dokon):
    """Kassada "QR (onlayn)" tugmasi ko'rinadimi."""
    if not yoqilgan():
        return False
    from obuna.services import imkoniyat
    if not imkoniyat(dokon, 'onlayn_qr'):
        return False
    s = sozlama(dokon)
    return bool(s and s.birortasi_yoqilgan)


def plitkalar(dokon):
    """Kassada tanlanadigan usullar (do'kon ulaganlari)."""
    s = sozlama(dokon)
    if not s:
        return []
    return [k for k, bor in (('payme', s.payme_yoqilgan), ('karta', s.karta_yoqilgan)) if bor]


def tasdiqlay_oladimi(user, dokon, s=None):
    """"Pul tushdi" ni kim bosa oladi: do'kon egasi; sozlamada ruxsat berilgan bo'lsa — sotuvchi ham."""
    if not user or not user.is_authenticated:
        return False
    if getattr(user, 'rol', None) == 'dokon_egasi' and dokon.foydalanuvchi_id == user.id:
        return True
    s = s if s is not None else sozlama(dokon)
    if not (s and s.karta_sotuvchi_tasdiqlaydi):
        return False
    from users.services import foydalanuvchi_dokoni
    d = foydalanuvchi_dokoni(user)
    return bool(d and d.id == dokon.id)


# ─── QR yaratish ─────────────────────────────────────────────────────────────────────────────────────────────

def _summa(summa):
    try:
        summa = Decimal(str(summa)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError, TypeError):
        raise ServiceError("Summa noto'g'ri")
    if not summa.is_finite() or summa < Decimal('1000'):
        raise ServiceError("Onlayn to'lov kamida 1 000 so'm bo'lishi kerak")
    if summa > Decimal('1000000000'):
        raise ServiceError("Summa juda katta")
    return summa


def qr_yarat(dokon, summa, user=None, kanal='', sahifa_url=None):
    """To'lov yozuvi + QR havolasi. Xato bo'lsa ServiceError.
    sahifa_url(token) -> karta to'lov sahifasining to'liq manzili (view request'dan yasaydi)."""
    s = sozlama(dokon)
    if not (yoqilgan() and s and s.birortasi_yoqilgan):
        raise ServiceError("Onlayn to'lov ulanmagan: «Onlayn to'lov (QR)» bo'limida Payme yoki kartangizni ulang")
    if kanal not in plitkalar(dokon):
        raise ServiceError("To'lov usulini tanlang")
    summa = _summa(summa)

    if kanal == 'karta':
        if sahifa_url is None:
            raise ServiceError("To'lov sahifasi manzili yo'q")
        token = uuid.uuid4()
        t = KassaOnlaynTolov.objects.create(
            dokon=dokon, summa=summa, yaratdi=user, kanal='karta', provayder='karta', token=token,
            karta_raqam=s.karta_raqam, karta_egasi=s.karta_egasi)
        t.tolov_url = sahifa_url(token)
        t.save(update_fields=['tolov_url'])
        return t

    from .payme_kassa import checkout_havola
    t = KassaOnlaynTolov.objects.create(dokon=dokon, summa=summa, yaratdi=user, kanal='payme', provayder='payme')
    t.tolov_url = checkout_havola(s, t)
    t.save(update_fields=['tolov_url'])
    return t


def holat_yangila(t):
    """Payme holatini Payme o'zi (Merchant API) yozadi, karta holatini — mijoz va egasi. Bu yerda faqat o'qiladi."""
    return t


def bekor_qil(t):
    """Kassir QR'ni yopdi. Payme keyin PerformTransaction yuborsa — rad etiladi, mijozdan pul yechilmaydi.
    Karta: mijoz "To'ladim" degan bo'lsa ham kassir bekor qila oladi — yozuv tarixda qoladi (egasi SMS bilan solishtiradi)."""
    if t.holat not in ('kutilmoqda', 'tekshirilmoqda'):
        return t
    ochiq = ('kutilmoqda', 'tekshirilmoqda') if t.provayder == 'karta' else ('kutilmoqda',)
    KassaOnlaynTolov.objects.filter(id=t.id, holat__in=ochiq).update(holat='bekor')   # to'lab ulgurgan bo'lsa — tegilmaydi
    t.refresh_from_db()
    return t


# ─── Karta (P2P): mijoz "To'ladim" -> egasi "Pul tushdi" ─────────────────────────────────────────────────────

def muddati_otdimi(t):
    return t.yaratilgan + KARTA_MUDDAT < timezone.now()


def mijoz_toladim(t):
    """Mijoz ochiq sahifada "To'ladim" ni bosdi. True — holat hozir o'zgardi (egasiga bir marta xabar yuboriladi)."""
    if t.provayder != 'karta':
        raise ServiceError("Bu to'lov karta orqali emas", 400)
    if t.holat == 'kutilmoqda' and muddati_otdimi(t):
        raise ServiceError("To'lov muddati o'tgan. Kassirdan yangi QR so'rang", 410)
    if t.holat == 'bekor':
        raise ServiceError("Kassir bu to'lovni bekor qilgan. Pul o'tkazgan bo'lsangiz — kassirga ayting", 409)
    n = KassaOnlaynTolov.objects.filter(id=t.id, holat='kutilmoqda').update(
        holat='tekshirilmoqda', mijoz_toladi=timezone.now())
    t.refresh_from_db()
    return bool(n)


def pul_tushdi(t, user):
    """Egasi (yoki ruxsatli sotuvchi) SMS'da pul tushganini ko'rdi. Muddat o'tgan bo'lsa ham — pul tushgan bo'lsa."""
    if t.provayder != 'karta':
        raise ServiceError("Bu to'lov karta orqali emas", 400)
    if not tasdiqlay_oladimi(user, t.dokon):
        raise ServiceError("«Pul tushdi» ni faqat do'kon egasi tasdiqlaydi (SMS uning telefoniga keladi)", 403)
    with transaction.atomic():
        t = KassaOnlaynTolov.objects.select_for_update().get(id=t.id)
        if t.holat == 'tolandi':
            return t
        if t.holat == 'bekor':
            raise ServiceError("Bu to'lov bekor qilingan. Pul baribir tushgan bo'lsa — sotuvni kassada "
                               "«Karta» usuli bilan yakunlang", 409)
        t.holat, t.tolangan, t.tasdiqladi = 'tolandi', timezone.now(), user
        t.save(update_fields=['holat', 'tolangan', 'tasdiqladi'])
    return t


def pul_tushmadi(t, user):
    """Egasi SMS'ni tekshirdi — pul kelmagan. To'lov bekor, kassa oynasida "tushmadi" chiqadi."""
    if t.provayder != 'karta':
        raise ServiceError("Bu to'lov karta orqali emas", 400)
    if not tasdiqlay_oladimi(user, t.dokon):
        raise ServiceError("Buni faqat do'kon egasi belgilaydi", 403)
    KassaOnlaynTolov.objects.filter(id=t.id, holat__in=('kutilmoqda', 'tekshirilmoqda')).update(
        holat='bekor', tasdiqladi=user)
    t.refresh_from_db()
    return t


def egasiga_xabar(t):
    """Mijoz "To'ladim" dedi — do'kon egasiga Telegram (bot ulangan bo'lsa). Xato bo'lsa jim o'tadi."""
    try:
        from users.models import TelegramLink
        from kassa.views import _telegramga_yubor      # lazy — sikldan qochish
        link = TelegramLink.objects.filter(foydalanuvchi=t.dokon.foydalanuvchi).first()
        if not link:
            return
        summa = f"{t.summa:,.0f}".replace(',', ' ')
        matn = (f"💳 <b>Karta to'lovi — tekshiring</b>\n"
                f"Mijoz «To'ladim» ni bosdi: <b>{summa} so'm</b>\n"
                f"Karta: {karta_maska(t.karta_raqam)} ({html.escape(t.karta_egasi)})\n"
                f"Vaqt: {timezone.localtime(t.mijoz_toladi or timezone.now()):%H:%M}\n\n"
                f"SMS'da pul tushganini ko'rsangiz — kassada yoki «Onlayn to'lov (QR)» bo'limida «Pul tushdi» ni bosing.")
        _telegramga_yubor(link.chat_id, matn)
    except Exception:
        logger.warning("egasiga_xabar: Telegram xabari yuborilmadi", exc_info=True)

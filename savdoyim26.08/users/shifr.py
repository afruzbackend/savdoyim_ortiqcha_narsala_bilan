"""Maxfiy maydonlarni bazada shifrlab saqlash (to'lov kalitlari va h.k.).

Baza nusxasi (zaxira, dump) begona qo'lga tushsa ham kalitlar o'qilmaydi: qiymat Fernet (AES-128-CBC + HMAC-SHA256)
bilan shifrlanib, `enc1:` prefiksi bilan yoziladi. Kod ichida maydon oddiy matn kabi ishlaydi.

Shifr kaliti: .env MAYDON_SHIFR_KALITI (tavsiya — SECRET_KEY'dan alohida). Berilmasa SECRET_KEY'dan hosil qilinadi.
Kalitni almashtirish: yangisini MAYDON_SHIFR_KALITI ga, eskisini MAYDON_SHIFR_ESKI ga (vergul bilan) yozing —
eski yozuvlar o'qilaveradi, saqlanganda yangi kalit bilan qayta shifrlanadi.
"""
import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core import checks
from django.db import models

logger = logging.getLogger(__name__)

PREFIKS = 'enc1:'
_fernet_kesh = {}


def _kalitdan(qiymat):
    """Istalgan matndan Fernet kaliti (32 bayt, base64). Tayyor Fernet kaliti bo'lsa — o'zi."""
    qiymat = (qiymat or '').strip()
    try:
        if len(base64.urlsafe_b64decode(qiymat.encode())) == 32:
            return qiymat.encode()
    except (ValueError, TypeError):
        pass
    return base64.urlsafe_b64encode(hashlib.sha256(b'savdoyim-maydon-shifr:' + qiymat.encode()).digest())


def _fernet():
    asosiy = getattr(settings, 'MAYDON_SHIFR_KALITI', '') or settings.SECRET_KEY
    eskilar = [k for k in str(getattr(settings, 'MAYDON_SHIFR_ESKI', '') or '').split(',') if k.strip()]
    eskilar += [settings.SECRET_KEY] if getattr(settings, 'MAYDON_SHIFR_KALITI', '') else []
    eskilar += list(getattr(settings, 'SECRET_KEY_FALLBACKS', []) or [])
    kalit = (asosiy, tuple(eskilar))
    if kalit not in _fernet_kesh:
        _fernet_kesh.clear()
        _fernet_kesh[kalit] = MultiFernet([Fernet(_kalitdan(asosiy))] + [Fernet(_kalitdan(k)) for k in eskilar])
    return _fernet_kesh[kalit]


def shifrla(matn):
    if not matn or str(matn).startswith(PREFIKS):
        return matn
    return PREFIKS + _fernet().encrypt(str(matn).encode()).decode()


def ochir(qiymat):
    """Shifrlangan qiymatni ochadi. Eski (shifrlanmagan) yozuv — o'zicha qaytadi.
    Kalit mos kelmasa — bo'sh qator (kalit "ulanmagan" ko'rinadi, distribyutor qayta kiritadi), xato jurnalga."""
    if not qiymat or not str(qiymat).startswith(PREFIKS):
        return qiymat
    try:
        return _fernet().decrypt(str(qiymat)[len(PREFIKS):].encode()).decode()
    except InvalidToken:
        logger.error("Shifrlangan maydonni ochib bo'lmadi — MAYDON_SHIFR_KALITI o'zgarganmi?")
        return ''


@checks.register(checks.Tags.security, deploy=True)
def _shifr_kaliti_tekshiruv(app_configs, **kwargs):
    """`manage.py check --deploy`: production'da alohida shifr kaliti bo'lsin (SECRET_KEY almashsa kalitlar yo'qolmasin)."""
    if getattr(settings, 'MAYDON_SHIFR_KALITI', ''):
        return []
    return [checks.Warning("MAYDON_SHIFR_KALITI berilmagan — to'lov kalitlari SECRET_KEY'dan hosil qilingan kalit bilan "
                           "shifrlanmoqda. .env ga alohida kalit yozing (users/shifr.py).", id='savdoyim.W001')]


class ShifrlanganMaydon(models.TextField):
    """Bazada shifrlangan, kodda oddiy matn. max_length — faqat kiritish cheklovi (bazada matn uzunroq).
    Bu maydon bo'yicha filter/qidiruv ishlamaydi (har safar shifr boshqacha) — faqat saqlash uchun."""

    def from_db_value(self, value, expression, connection):
        return ochir(value)

    def to_python(self, value):
        return ochir(value) if isinstance(value, str) else value

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return shifrla(value) if value else value

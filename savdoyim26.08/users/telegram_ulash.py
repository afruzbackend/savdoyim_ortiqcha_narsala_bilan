"""Telegram botni BIR BOSISHDA ulash: sayt https://t.me/<bot>?start=<token> havolasini beradi,
bot "/start <token>" ni oladi va chatni shu foydalanuvchiga bog'laydi — parol botga yozilmaydi.

Token: foydalanuvchi id + vaqt + HMAC (SECRET_KEY). 15 daqiqa amal qiladi, bir marta ishlatiladi.
Telegram start parametri: <= 64 belgi, faqat [A-Za-z0-9_-] — token shunga mos."""
import hashlib
import hmac
import re
import time

from django.conf import settings
from django.core.cache import cache

MUDDAT = 15 * 60
_NAQSH = re.compile(r'u([0-9a-f]{1,12})_([0-9a-f]{1,10})_([0-9a-f]{20})')


def _imzo(uid, ts):
    return hmac.new(settings.SECRET_KEY.encode(), f'tg-ulash:{uid}:{ts}'.encode(),
                    hashlib.sha256).hexdigest()[:20]


def ulash_tokeni(user, hozir=None):
    ts = int(hozir if hozir is not None else time.time())
    return f'u{user.pk:x}_{ts:x}_{_imzo(user.pk, ts)}'


def tokendan_user(token, hozir=None):
    """Yaroqli (imzo to'g'ri, muddati o'tmagan) token egasi yoki None."""
    m = _NAQSH.fullmatch(str(token or '').strip())
    if not m:
        return None
    uid, ts = int(m[1], 16), int(m[2], 16)
    otdi = (hozir if hozir is not None else time.time()) - ts
    if not 0 <= otdi <= MUDDAT or not hmac.compare_digest(m[3], _imzo(uid, ts)):
        return None
    from .models import CustomUser
    return CustomUser.objects.filter(pk=uid, is_active=True).first()


def tokenni_ishlat(token):
    """Bir martalik: birinchi chaqiruvda True, keyin (muddat ichida) False."""
    return cache.add(f'tg_ulash_ishlatildi:{token}', 1, MUDDAT + 60)


def bot_nomi():
    """Bot username (@siz). .env TELEGRAM_BOT_USERNAME, bo'lmasa Telegram getMe (1 kun keshlanadi)."""
    nom = (getattr(settings, 'TELEGRAM_BOT_USERNAME', '') or '').strip().lstrip('@')
    if nom:
        return nom
    token = (getattr(settings, 'TELEGRAM_BOT_TOKEN', '') or '').strip()
    if not token:
        return ''
    nom = cache.get('tg_bot_nomi')
    if nom is None:
        try:
            import requests
            r = requests.get(f'https://api.telegram.org/bot{token}/getMe', timeout=5)
            nom = (r.json().get('result') or {}).get('username', '') if r.ok else ''
        except Exception:
            nom = ''
        cache.set('tg_bot_nomi', nom, 86400 if nom else 300)
    return nom


def ulash_havolasi(user):
    nom = bot_nomi()
    return f'https://t.me/{nom}?start={ulash_tokeni(user)}' if nom else ''

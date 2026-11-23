"""Umumiy servislar: xatolik turi, audit log, bildirishnoma.
Biznes logika view'lardan ajratilgan (qayta ishlatiladigan, testlanadigan)."""
import logging
from django.http import JsonResponse
from .models import Bildirishnoma, AuditLog

logger = logging.getLogger(__name__)


def json_ok(message='', data=None, status=200):
    """Bir xil JSON javob (muvaffaqiyat)."""
    return JsonResponse({'success': True, 'message': message, 'data': data or {}}, status=status)


def json_err(message='', errors=None, status=400):
    """Bir xil JSON javob (xatolik)."""
    return JsonResponse({'success': False, 'message': message, 'errors': errors or {}}, status=status)


class ServiceError(Exception):
    """Servis darajasidagi xatolik. View uni JSON envelope'ga aylantiradi."""
    def __init__(self, message, code=400, errors=None):
        self.message = message
        self.code = code
        self.errors = errors or {}
        super().__init__(message)


def tasdiqlanganmi(user):
    """Zavod/distribyutor hisobi tasdiqlanganmi.

    Admin panelda `CustomUser.tasdiqlangan` ham, profil (`ZavodProfil`/`DistribyutorProfil`)
    `tasdiqlangan` ham alohida belgilanadi; ikkalasidan biri yetarli."""
    if getattr(user, 'tasdiqlangan', False):
        return True
    rol = getattr(user, 'rol', None)
    if rol not in ('zavod', 'distribyutor'):
        return True
    nom = 'zavod_profil' if rol == 'zavod' else 'distribyutor_profil'
    return bool(getattr(getattr(user, nom, None), 'tasdiqlangan', False))


def foydalanuvchi_dokoni(user):
    """YAGONA manba: foydalanuvchining do'koni yoki None.

    Do'kon egasi -> o'z do'koni. Sotuvchi -> faqat TASDIQLANGAN bo'lsa (sorov_holati
    'tasdiqlangan', user.tasdiqlangan va is_active) biriktirilgan do'kon. Kutilayotgan yoki
    rad etilgan sotuvchi hech qayerda (web, API, Telegram bot) do'kon ma'lumotini ko'rmaydi."""
    if not user or not getattr(user, 'is_authenticated', False) or not getattr(user, 'is_active', False):
        return None
    rol = getattr(user, 'rol', None)
    if rol == 'dokon_egasi':
        try:
            return user.dokon_profil
        except Exception:
            return None
    if rol == 'sotuvchi':
        if not getattr(user, 'tasdiqlangan', False):
            return None
        try:
            sp = user.sotuvchi_profil
        except Exception:
            return None
        if sp.sorov_holati == 'tasdiqlangan':
            return sp.dokon
    return None


def client_ip(request):
    """Mijoz IP manzili. X-Forwarded-For faqat TRUST_X_FORWARDED_FOR=True (nginx orqasida)
    bo'lganda ishlatiladi va uning OXIRGI qiymati olinadi (uni proxy qo'shadi; boshidagi
    qiymatlarni mijoz o'zi yozib yuborishi mumkin)."""
    if not request:
        return None
    from django.conf import settings
    if getattr(settings, 'TRUST_X_FORWARDED_FOR', False):
        xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
        oxirgi = xff.split(',')[-1].strip() if xff else ''
        if oxirgi:
            return oxirgi
    return request.META.get('REMOTE_ADDR')


def foydalanuvchi_kirishlarini_bekor_qil(user, joriy_sessiya=None):
    """Foydalanuvchining barcha kirishlarini bekor qiladi: web sessiyalar, API token
    va Telegram bog'lanishi. Sotuvchi rad etilganda / parol tiklanganda chaqiriladi.
    `joriy_sessiya` — saqlab qolinadigan sessiya kaliti (parol o'zgartirgan o'zi).

    Sessiyalar `sessiya_nonce` orqali bekor qilinadi (CustomUser.get_session_auth_hash):
    bitta UPDATE — `django_session` jadvalini skanlab, har yozuvni dekodlash shart emas
    (ilgari har parol o'zgarishida butun jadval Python'da ochilardi)."""
    from .models import TelegramLink, uuid_hex
    try:
        from rest_framework.authtoken.models import Token
        Token.objects.filter(user=user).delete()
    except Exception:
        logger.warning("yon amal bajarilmadi (asosiy oqim davom etadi)", exc_info=True)
    TelegramLink.objects.filter(foydalanuvchi=user).delete()

    user.sessiya_nonce = uuid_hex()
    user.save(update_fields=['sessiya_nonce'])
    if joriy_sessiya:
        # Joriy (o'z) sessiyasi ishlashda davom etadi — uning hash'i yangi nonce bilan yangilanadi.
        try:
            from importlib import import_module
            from django.conf import settings
            store = import_module(settings.SESSION_ENGINE).SessionStore(session_key=joriy_sessiya)
            if store.exists(joriy_sessiya):
                store.update({'_auth_user_hash': user.get_session_auth_hash()})
                store.save()
        except Exception:
            logger.warning("joriy sessiya hash'i yangilanmadi", exc_info=True)


class AuditService:
    """Muhim amallarni qayd etadi. Audit hech qachon asosiy oqimni buzmaydi."""
    @staticmethod
    def log(user, amal, obj=None, tafsilot='', request=None):
        try:
            AuditLog.objects.create(
                foydalanuvchi=user if (user and getattr(user, 'is_authenticated', False)) else None,
                amal=amal,
                obyekt_turi=obj.__class__.__name__ if obj is not None else '',
                obyekt_id=getattr(obj, 'id', None),
                tafsilot=(tafsilot or '')[:255],
                ip=client_ip(request),
            )
        except Exception:
            logger.warning("yon amal bajarilmadi (asosiy oqim davom etadi)", exc_info=True)


class NotificationService:
    """Bildirishnomalarni markazlashgan yaratish. View'lar to'g'ridan-to'g'ri
    Bildirishnoma yaratmaydi — shu servisdan foydalanadi."""
    HAVOLA = '/order/mening-buyurtmalarim/'

    @staticmethod
    def _send(user, matn, havola=''):
        return Bildirishnoma.yubor(user, matn, havola)

    @classmethod
    def send_order_created(cls, buyurtma):
        return cls._send(buyurtma.mijoz, f"Buyurtma {buyurtma.raqam} do'konga yuborildi.", cls.HAVOLA)

    @classmethod
    def send_order_accepted(cls, buyurtma):
        return cls._send(buyurtma.mijoz, f"{buyurtma.dokon.dokon_nomi} buyurtmangizni qabul qildi.", cls.HAVOLA)

    @classmethod
    def send_order_preparing(cls, buyurtma):
        return cls._send(buyurtma.mijoz, "Buyurtmangiz yig'ilmoqda.", cls.HAVOLA)

    @classmethod
    def send_order_ready(cls, buyurtma):
        return cls._send(buyurtma.mijoz, "Buyurtmangiz tayyor. Kelib olib ketishingiz mumkin.", cls.HAVOLA)

    @classmethod
    def send_order_completed(cls, buyurtma):
        return cls._send(buyurtma.mijoz, "Buyurtmangiz olib ketildi. Mahsulotni baholashni unutmang.", cls.HAVOLA)

    @classmethod
    def send_order_cancelled(cls, buyurtma):
        return cls._send(buyurtma.mijoz, "Buyurtmangiz bekor qilindi.", cls.HAVOLA)

    @classmethod
    def send_review_reply(cls, sharh, matn=''):
        return cls._send(sharh.foydalanuvchi, matn or "Sharhingizga javob berildi.", '')

    @classmethod
    def send_sotuvchi_tasdiq(cls, sotuvchi_profil, tasdiqlandi):
        """Sotuvchiga so'rovi natijasini yetkazadi: sayt bildirishnomasi + email +
        Telegram (bog'langan bo'lsa). Sotuvchi tasdiqgacha login qilolmaydi —
        shu sabab email eng muhim ("qaytib kiring" signali)."""
        user = sotuvchi_profil.foydalanuvchi
        dokon = getattr(sotuvchi_profil, 'dokon', None)
        nomi = getattr(dokon, 'dokon_nomi', '') or "do'kon"
        if tasdiqlandi:
            matn = (f"Tabriklaymiz! \"{nomi}\" do'koniga sotuvchi sifatida "
                    f"tasdiqlandingiz. Endi tizimga kirishingiz mumkin.")
            havola = '/user/sotuvchi/'
            mavzu = "Sotuvchi so'rovingiz tasdiqlandi"
        else:
            matn = f"\"{nomi}\" do'koniga qo'shilish so'rovingiz rad etildi."
            havola = ''
            mavzu = "Sotuvchi so'rovingiz rad etildi"
        cls._send(user, matn, havola)          # 1) sayt (keyingi loginda ko'rinadi)
        cls._email_xabar(user, mavzu, matn)    # 2) email (qaytib kirishga chorlaydi)
        cls._telegram_xabar(user, matn)        # 3) Telegram (bog'langan bo'lsa)

    @staticmethod
    def _email_xabar(user, mavzu, matn):
        if not getattr(user, 'email', ''):
            return
        try:
            from django.core.mail import send_mail
            from django.conf import settings
            send_mail(mavzu, matn, settings.DEFAULT_FROM_EMAIL, [user.email],
                      fail_silently=True)
        except Exception:
            logger.warning("yon amal bajarilmadi (asosiy oqim davom etadi)", exc_info=True)

    @staticmethod
    def _telegram_xabar(user, matn):
        try:
            from .models import TelegramLink
            link = TelegramLink.objects.filter(foydalanuvchi=user).first()
            if link:
                from kassa.views import _telegramga_yubor   # lazy — sikldan qochish
                _telegramga_yubor(link.chat_id, matn)
        except Exception:
            logger.warning("yon amal bajarilmadi (asosiy oqim davom etadi)", exc_info=True)

    @classmethod
    def send_order_status(cls, buyurtma, holat):
        mapping = {
            'yangi': cls.send_order_created,
            'qabul_qilindi': cls.send_order_accepted,
            'tayyorlanmoqda': cls.send_order_preparing,
            'tayyor': cls.send_order_ready,
            'olib_ketildi': cls.send_order_completed,
            'bekor': cls.send_order_cancelled,
        }
        fn = mapping.get(holat)
        return fn(buyurtma) if fn else None


# ── Login brute-force himoyasi: web, API va Telegram bot uchun YAGONA hisoblagich ──
# Kalitlar users.views.login_view dagi bilan bir xil — qaysi kanaldan urinilmasin,
# bitta hisobga xato urinishlar umumiy sanaladi.
LOGIN_MAX_URINISH = 7          # bitta manba (IP / Telegram chat) uchun
LOGIN_BLOK_DAQIQA = 15


def _login_kalitlar(manba, username):
    u = (username or '').strip().lower()
    return f"login_fail:{manba}:{u}", f"login_fail_user:{u}"


def login_bloklangan(manba, username):
    """Manba (IP/chat) 7 marta xato qilsa — bloklanadi.
    Hisob bo'yicha umumiy 28+ xato bo'lsa — faqat O'ZI HAM xato qilgan manbalar bloklanadi.
    Shu bilan hujumchi IP almashtirib parol tanlay olmaydi, lekin do'kon egasini
    (o'z qurilmasidan, xatosiz) tizimdan "qulflab" qo'ya olmaydi."""
    from django.core.cache import cache
    k1, k2 = _login_kalitlar(manba, username)
    manba_xato = cache.get(k1, 0)
    if manba_xato >= LOGIN_MAX_URINISH:
        return True
    return cache.get(k2, 0) >= LOGIN_MAX_URINISH * 4 and manba_xato >= 2


def _oshir(kalit, ttl):
    """Atomik +1 (bir vaqtdagi so'rovlarda ham kam sanamaydi)."""
    from django.core.cache import cache
    if cache.add(kalit, 1, ttl):
        return 1
    try:
        return cache.incr(kalit)
    except ValueError:          # kalit shu orada muddati tugagan
        cache.set(kalit, 1, ttl)
        return 1


def login_xato_qayd(manba, username):
    import logging
    for k in _login_kalitlar(manba, username):
        _oshir(k, LOGIN_BLOK_DAQIQA * 60)
    logging.getLogger('savdoyim.xavfsizlik').warning(
        "Login xato: user=%r manba=%s", (username or '')[:150], manba)


def login_tozala(manba, username):
    from django.core.cache import cache
    cache.delete_many(list(_login_kalitlar(manba, username)))


def ip_cheklov(request, nom, limit, soniya):
    """Oddiy IP bo'yicha cheklov (anonim endpointlar uchun). True = limitdan oshdi."""
    from django.core.cache import cache
    kalit = f"ipc:{nom}:{client_ip(request)}"
    if cache.get(kalit, 0) >= limit:
        return True
    _oshir(kalit, soniya)
    return False


def telegram_bogla(user, chat_id, tg_username=''):
    """Telegram chatini foydalanuvchiga bog'laydi. Shu chat oldin boshqa hisobga bog'langan bo'lsa —
    o'sha bog'lanish olib tashlanadi (chat_id unique: aks holda IntegrityError va bot javobsiz qolardi)."""
    from django.db import transaction
    from .models import TelegramLink
    with transaction.atomic():
        TelegramLink.objects.filter(chat_id=chat_id).exclude(foydalanuvchi=user).delete()
        link, _ = TelegramLink.objects.update_or_create(
            foydalanuvchi=user, defaults={'chat_id': chat_id, 'telegram_username': (tg_username or '')[:150]})
    return link

import json
import logging
import time
import secrets
import hashlib
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.http import JsonResponse
from django.conf import settings
from django.core.mail import send_mail
from django.core.cache import cache
from django.utils import timezone
from django.db import transaction
from django.db.models import Avg
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from .services import client_ip, foydalanuvchi_kirishlarini_bekor_qil
logger = logging.getLogger(__name__)

from .models import (
    CustomUser, DokonEgasiProfil, SotuvchiProfil,
    DistribyutorProfil, ZavodProfil, YetkazibBeruvchiProfil, MijozProfil, Reyting, Bildirishnoma, TelegramLink
)
from users.sana import kun_boshi, kun_oxiri

# ── Email tasdiqlash sozlamalari (#ro'yxatdan o'tish) ──
EMAIL_KOD_TTL = 300       # kod 5 daqiqa amal qiladi (email 60 soniyada yetib kelmasligi mumkin)
REG_CODE_TTL = EMAIL_KOD_TTL
KOD_MUDDAT_MATN = f"{EMAIL_KOD_TTL // 60} daqiqa"   # xabar matnlari uchun
REG_MAX_SEND = 4          # bir email uchun maksimal 4 marta yuborish
REG_BLOCK_TTL = 3600      # 4 martadan keyin 1 soat blok

def _reg_keys(email):
    return (f'reg_code:{email}', f'reg_attempts:{email}', f'reg_block:{email}')


def _sorov_lugati(request):
    """JSON tanasi (faqat obyekt bo'lsa) yoki forma maydonlari. Buzuq JSON / ro'yxat / null -> forma (bo'sh)."""
    if request.content_type and 'json' in request.content_type:
        try:
            d = json.loads(request.body or b'{}')
        except (ValueError, TypeError):
            d = None
        if isinstance(d, dict):
            return d
    return request.POST


def _sorov_matni(request, kalit, uzunlik=300):
    """So'rovdagi matn maydoni. Matn bo'lmasa (son, ro'yxat, obyekt, null) — bo'sh satr (500 emas)."""
    v = _sorov_lugati(request).get(kalit, '')
    return v.strip()[:uzunlik] if isinstance(v, str) else ''


_PAROL_XATO = {
    'password_too_short': "Parol juda qisqa (kamida 8 ta belgi).",
    'password_too_common': "Parol juda oddiy — hamma ishlatadigan parollardan.",
    'password_entirely_numeric': "Parol faqat raqamlardan iborat bo'lmasin.",
    'password_too_similar': "Parol login, ism yoki emailga juda o'xshash.",
}


def _parol_xatolari(e):
    """Django parol validatori xatolarini o'zbekchaga o'giradi."""
    return " ".join(_PAROL_XATO.get(getattr(x, 'code', ''), x.messages[0] if hasattr(x, 'messages') else str(x))
                    for x in e.error_list)


def test_rejimi():
    """Email sozlanmagan LOKAL rejim: kod ekranda ko'rsatiladi. Productionda (DEBUG=False)
    hech qachon True bo'lmaydi — kodni so'ragan odamga ko'rsatish akkauntni egallashga olib keladi."""
    return settings.DEBUG and 'console' in settings.EMAIL_BACKEND


def _kod_yarat():
    return f"{secrets.randbelow(900000) + 100000}"


def _qolgan_ttl(yozuv):
    """Xato urinishdan keyin yozuv qayta saqlanganda muddat UZAYMASLIGI uchun qolgan soniyalar."""
    return max(1, int(yozuv.get('tugash', time.time() + EMAIL_KOD_TTL) - time.time()))


def _email_sozlanmagan_prod():
    return 'console' in settings.EMAIL_BACKEND and not settings.DEBUG


def _send_email_code(email, code, maqsad="Tasdiqlash"):
    """Emailga kod yuboradi. Xatoda exception ko'tariladi.
    Qaytaradi: True (lokal test rejimi) yoki False (haqiqiy yuborildi)."""
    if _email_sozlanmagan_prod():
        raise RuntimeError("Email sozlanmagan (EMAIL_HOST_PASSWORD yo'q)")
    send_mail(
        subject=f"Savdoyim — {maqsad} kodi",
        message=(
            f"Assalomu alaykum!\n\n"
            f"Savdoyim uchun {maqsad.lower()} kodingiz: {code}\n"
            f"Kod {KOD_MUDDAT_MATN} amal qiladi.\n\n"
            f"Agar bu so'rovni siz yubormagan bo'lsangiz, ushbu xabarni e'tiborsiz qoldiring.\n\n"
            f"Savdoyim jamoasi"
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
        fail_silently=False,
    )
    return test_rejimi()


@require_POST
def send_register_code(request):
    """Ro'yxatdan o'tishda email tasdiqlash kodi (60s amal, 4 marta limit, 1 soat blok)."""
    email = _sorov_matni(request, 'email', 254).lower()

    if not email or '@' not in email or len(email) > 254:
        return JsonResponse({'ok': False, 'error': "To'g'ri email manzil kiriting."}, status=400)
    from .services import ip_cheklov
    if ip_cheklov(request, 'reg_check', 30, 3600):
        return JsonResponse({'ok': False, 'error': "Juda ko'p urinish. Birozdan so'ng qayta urining."}, status=429)
    if CustomUser.objects.filter(email__iexact=email).exists():
        return JsonResponse({'ok': False, 'error': "Bu email allaqachon ro'yxatdan o'tilgan."}, status=400)

    code_key, attempts_key, block_key = _reg_keys(email)

    # 1) Email bloklanganmi?
    block_until = cache.get(block_key)
    if block_until:
        qolgan = max(0, int(block_until - time.time()))
        return JsonResponse({
            'ok': False, 'blocked': True, 'block_seconds': qolgan,
            'error': "Juda ko'p urinish. Bu email vaqtincha bloklandi.",
        }, status=429)

    # 2) Urinishlar limiti (maksimal 4 marta)
    attempts = cache.get(attempts_key, 0)
    if attempts >= REG_MAX_SEND:
        cache.set(block_key, time.time() + REG_BLOCK_TTL, REG_BLOCK_TTL)
        cache.delete(code_key)
        return JsonResponse({
            'ok': False, 'blocked': True, 'block_seconds': REG_BLOCK_TTL,
            'error': "4 marta urinish tugadi. Bu email 1 soatga bloklandi.",
        }, status=429)

    # 3) Yangi kod — eski kod avtomatik bekor bo'ladi (faqat oxirgisi ishlaydi)
    attempts += 1
    cache.set(attempts_key, attempts, REG_BLOCK_TTL)
    # IP bo'yicha ham cheklov (turli emaillar bilan email kvotasini tugatishdan himoya)
    ip_kalit = f"reg_ip:{client_ip(request)}"
    if cache.get(ip_kalit, 0) >= 20:
        return JsonResponse({'ok': False, 'error': "Juda ko'p urinish. Birozdan so'ng qayta urining."}, status=429)
    cache.set(ip_kalit, cache.get(ip_kalit, 0) + 1, 3600)
    code = _kod_yarat()
    cache.set(code_key, code, REG_CODE_TTL)
    try:
        test_rejim = _send_email_code(email, code, "Ro'yxatdan o'tish")
    except Exception:
        logger.exception("Ro'yxatdan o'tish kodi emailga yuborilmadi (%s)", email)
        cache.delete(code_key)
        return JsonResponse({'ok': False, 'error': "Email yuborilmadi. Birozdan so'ng qayta urinib ko'ring."}, status=500)

    resp = {
        'ok': True,
        'test': test_rejim,
        'ttl': REG_CODE_TTL,
        'attempts_left': REG_MAX_SEND - attempts,
    }
    if test_rejim:
        resp['code'] = code   # faqat lokal (DEBUG) rejimda, email sozlanmagan bo'lsa
    return JsonResponse(resp)


import re as _re

# Username: kichik harf, raqam, nuqta, pastki chiziq (Instagram uslubi)
_USERNAME_RE = _re.compile(r'^[a-z0-9._]{3,30}$')
# Ism: faqat harflar (lotin + kirill + o'zbek apostrofi), bo'sh joy, chiziqcha
_ISM_RE = _re.compile(r"^[A-Za-zÀ-ÿА-Яа-яЎўҚқҒғҲҳʼ'’\- ]+$")


def username_xatosi(username):
    """Username formatini tekshiradi. Xato bo'lsa xabar matni, to'g'ri bo'lsa None."""
    u = (username or '').strip()
    if not u:
        return "Username kiriting"
    if len(u) < 3:
        return "Kamida 3 ta belgi bo'lsin"
    if len(u) > 30:
        return "Ko'pi bilan 30 ta belgi"
    if not _USERNAME_RE.match(u):
        return "Faqat kichik harf, raqam, nuqta va pastki chiziq (a-z, 0-9, . _)"
    if u.startswith('.') or u.endswith('.'):
        return "Nuqta bilan boshlanmasin va tugamasin"
    if '..' in u:
        return "Ketma-ket ikki nuqta bo'lmasin"
    return None


def ism_xatosi(ism):
    """Ism faqat harflardan iboratligini tekshiradi. Xato bo'lsa xabar, aks holda None."""
    i = (ism or '').strip()
    if not i:
        return "Ism kiriting"
    if not _ISM_RE.match(i):
        return "Ismda faqat harflar bo'lishi mumkin (raqam va belgilarsiz)"
    return None


@require_POST
def check_dokon(request):
    """Sotuvchi ro'yxatida egasi username'ini live tekshiradi -> do'kon nomini qaytaradi."""
    uname = _sorov_matni(request, 'username', 150).lower()
    if not uname:
        return JsonResponse({'ok': False, 'reason': "Username kiriting"})
    from .services import ip_cheklov
    if ip_cheklov(request, 'check_dokon', 30, 60):
        return JsonResponse({'ok': False, 'reason': "Juda ko'p so'rov — biroz kuting"}, status=429)
    owner = CustomUser.objects.filter(username__iexact=uname, rol='dokon_egasi').first()
    if not owner:
        return JsonResponse({'ok': False, 'reason': "Bunday do'kon egasi topilmadi"})
    dokon = DokonEgasiProfil.objects.filter(foydalanuvchi=owner).first()
    if not dokon:
        return JsonResponse({'ok': False, 'reason': "Do'kon profili topilmadi"})
    return JsonResponse({'ok': True, 'dokon_nomi': dokon.dokon_nomi or owner.username})


@require_POST
def check_username(request):
    """Live username tekshiruvi (Instagram-dek): format + bandligi. JSON qaytaradi."""
    username = _sorov_matni(request, 'username', 150).lower()
    xato = username_xatosi(username)
    if xato:
        return JsonResponse({'ok': False, 'available': False, 'reason': xato})
    from .services import ip_cheklov
    if ip_cheklov(request, 'check_username', 60, 60):
        return JsonResponse({'ok': False, 'available': False, 'reason': "Juda ko'p so'rov — biroz kuting"}, status=429)
    if CustomUser.objects.filter(username__iexact=username).exists():
        return JsonResponse({'ok': False, 'available': False, 'reason': "Bu username band"})
    return JsonResponse({'ok': True, 'available': True, 'reason': "Bo'sh — foydalanish mumkin"})


@require_POST
def check_password(request):
    """Ro'yxatdan o'tishning 1-qadamida parolni server qoidalari (AUTH_PASSWORD_VALIDATORS) bilan
    tekshiradi — oddiy/faqat raqam/username'ga o'xshash parol 2-qadamdan keyin emas, darhol aytiladi."""
    from .services import ip_cheklov
    if ip_cheklov(request, 'check_password', 60, 60):
        return JsonResponse({'ok': False, 'reason': "Juda ko'p so'rov — biroz kuting"}, status=429)
    parol = _sorov_lugati(request).get('password')
    parol = parol[:128] if isinstance(parol, str) else ''
    if len(parol) < 8:
        return JsonResponse({'ok': False, 'reason': "Parol kamida 8 ta belgidan iborat bo'lishi kerak."})
    try:
        validate_password(parol, CustomUser(username=_sorov_matni(request, 'username', 30),
                                            first_name=_sorov_matni(request, 'ism', 60)))
    except ValidationError as e:
        return JsonResponse({'ok': False, 'reason': _parol_xatolari(e)})
    return JsonResponse({'ok': True})


def _redirect_by_role(user):
    urls = {
        'dokon_egasi': 'dokon_egasi_dashboard',
        'sotuvchi': 'sotuvchi_dashboard',
        'distribyutor': 'distribyutor_dashboard',
        'zavod': 'zavod_dashboard',
        'mijoz': 'mijoz_dashboard',
        'yetkazib_beruvchi': 'yetkazuvchi_dashboard',
    }
    if user.rol not in urls and user.is_staff:
        return redirect('barkod_bazasi')     # rolsiz admin: login <-> login aylanib qolmasin
    return redirect(urls.get(user.rol, 'login'))


_ROL_PROFILI = {
    'dokon_egasi': 'dokon_profil', 'sotuvchi': 'sotuvchi_profil', 'distribyutor': 'distribyutor_profil',
    'zavod': 'zavod_profil', 'yetkazib_beruvchi': 'yetkazuvchi_profil', 'mijoz': 'mijoz_profil',
}


def _profilsiz_chiqar(request):
    """Rolining profili yo'q foydalanuvchi (eski xato yoki o'chirilgan profil): dashboard -> login -> dashboard
    cheksiz aylanmasligi uchun tizimdan chiqariladi. -> True bo'lsa chiqarildi."""
    from django.core.exceptions import ObjectDoesNotExist
    user = request.user
    nom = _ROL_PROFILI.get(getattr(user, 'rol', None))
    if not nom:
        return False
    try:
        getattr(user, nom)
        return False
    except ObjectDoesNotExist:
        logger.warning("Profilsiz foydalanuvchi tizimdan chiqarildi: id=%s rol=%s", user.id, user.rol)
        logout(request)
        messages.error(request, "Hisobingiz profili topilmadi. Qo'llab-quvvatlash xizmatiga murojaat qiling "
                                "yoki boshqa hisob bilan kiring.")
        return True


# ── Login brute-force himoyasi (parolni cheksiz tanlashni to'sadi) ──
LOGIN_MAX_URINISH = 7          # necha marta xato -> bloklanadi
LOGIN_BLOK_DAQIQA = 15         # necha daqiqaga bloklanadi


def _login_kalit(request, username):
    return f"login_fail:{client_ip(request)}:{(username or '').lower()}"


def _login_hisob_kaliti(username):
    # IP'dan qat'i nazar bitta hisobga urinishlar (IP almashtirib tanlashdan himoya)
    return f"login_fail_user:{(username or '').lower()}"


def login_nomini_aniqla(kiritilgan):
    """Kirishda yozilgan matndan haqiqiy username: katta-kichik harf farqlanmaydi
    (telefon klaviaturasi birinchi harfni katta qiladi), telefon raqami bilan ham kirish mumkin."""
    k = (kiritilgan or '').strip()
    if not k:
        return k
    u = CustomUser.objects.filter(username__iexact=k).values_list('username', flat=True).first()
    if u:
        return u
    from .validators import telefon_kaliti
    kalit = telefon_kaliti(k)   # +998 90 123 45 67 / 901234567 — oxirgi 9 raqam bo'yicha (indeksli maydon)
    if kalit:
        mos = list(CustomUser.objects.filter(telefon_kalit=kalit, is_active=True)
                   .values_list('username', flat=True)[:2])
        if len(mos) == 1:
            return mos[0]
    return k


def login_view(request):
    if request.user.is_authenticated and not _profilsiz_chiqar(request):
        return _redirect_by_role(request.user)
    if request.method == 'POST':
        username = login_nomini_aniqla(request.POST.get('username', ''))
        password = request.POST.get('password', '')
        # Juda ko'p xato urinishdan keyin vaqtincha bloklaymiz. YAGONA qoida (API, bot, admin bilan bir xil):
        # shu IP 7 marta xato qilgan bo'lsa yoki hisobga jami 28+ xato bo'lib, shu IP ham xato qilgan bo'lsa.
        # Ilgari bu yerda "hisobga 28 xato = hamma uchun blok" edi — begona odam egasini o'z do'konidan
        # 15 daqiqaga (takrorlab — doimiy) "qulflab" qo'ya olardi.
        from .services import login_bloklangan, login_tozala
        ip = client_ip(request)
        if login_bloklangan(ip, username):
            messages.error(request, f"Juda ko'p urinish. {LOGIN_BLOK_DAQIQA} daqiqadan keyin qayta urining.")
            return render(request, 'login.html')
        user = authenticate(request, username=username, password=password)
        if user:
            if not user.tasdiqlangan and user.rol in ['sotuvchi']:
                messages.error(request, "Hisobingiz hali tasdiqlanmagan!")
                return render(request, 'login.html')
            login_tozala(ip, username)   # muvaffaqiyatli kirish -> hisoblagichni tozalaymiz
            login(request, user)
            return _redirect_by_role(user)
        # Xato urinishni qayd qilamiz (va xavfsizlik jurnaliga yozamiz)
        from .services import login_xato_qayd
        login_xato_qayd(client_ip(request), username)
        messages.error(request, "Login yoki parol noto'g'ri!")
    return render(request, 'login.html')


def register_view(request):
    if request.user.is_authenticated and not _profilsiz_chiqar(request):
        return _redirect_by_role(request.user)

    if request.method == 'POST':
        data = request.POST
        username = data.get('username', '').strip().lower()
        password = data.get('password', '')
        ism = data.get('ism', '').strip()
        telefon = data.get('telefon', '').strip()
        rol = data.get('rol', '')

        email = data.get('email', '').strip().lower()
        soliq_raqami = data.get('soliq_raqami', '').strip()
        mashina_raqami = data.get('mashina_raqami', '').strip()

        if not username or not password or not rol:
            messages.error(request, "Barcha maydonlarni to'ldiring!")
            return render(request, 'register.html')
        if data.get('rozilik') != 'on':
            messages.error(request, "Ro'yxatdan o'tish uchun maxfiylik siyosati va foydalanish shartlariga rozilik bering.")
            return render(request, 'register.html')
        if rol not in ('dokon_egasi', 'sotuvchi', 'distribyutor', 'zavod', 'yetkazib_beruvchi', 'mijoz'):
            messages.error(request, "Noto'g'ri rol tanlandi!")
            return render(request, 'register.html')

        # Telefon majburiy (formada ham shunday): parolni tiklash, telefon bilan kirish va bitta odam
        # qayta-qayta ro'yxatdan o'tib bepul sinovni cheksiz olmasligi uchun
        from .validators import telefon_kaliti
        tel_kalit = telefon_kaliti(telefon)
        if not tel_kalit:
            messages.error(request, "Telefon raqamini to'liq kiriting (masalan: +998 90 123 45 67).")
            return render(request, 'register.html')

        # Ism — faqat harflar
        _ism_xato = ism_xatosi(ism)
        if _ism_xato:
            messages.error(request, _ism_xato)
            return render(request, 'register.html')

        # Username — Instagram uslubidagi format
        _uname_xato = username_xatosi(username)
        if _uname_xato:
            messages.error(request, f"Username: {_uname_xato}")
            return render(request, 'register.html')

        # Parol kamida 8 ta belgi (settings.AUTH_PASSWORD_VALIDATORS)
        if len(password) < 8:
            messages.error(request, "Parol kamida 8 ta belgidan iborat bo'lishi kerak!")
            return render(request, 'register.html')
        try:
            validate_password(password, CustomUser(username=username, email=email, first_name=ism))
        except ValidationError as e:
            messages.error(request, _parol_xatolari(e))
            return render(request, 'register.html')

        if CustomUser.objects.filter(username__iexact=username).exists():
            messages.error(request, "Bu username band!")
            return render(request, 'register.html')

        # Email IXTIYORIY (bozordagi do'konchida ko'pincha email yo'q). Kiritilsa — kod bilan
        # tasdiqlanadi va parolni tiklash uchun ishlatiladi. Spamdan IP cheklovi himoya qiladi.
        from .services import ip_cheklov
        if ip_cheklov(request, 'register', 10, 3600):
            messages.error(request, "Bu tarmoqdan juda ko'p ro'yxatdan o'tildi. Birozdan so'ng urining.")
            return render(request, 'register.html')
        if email and CustomUser.objects.filter(email__iexact=email).exists():
            messages.error(request, "Bu email allaqachon ro'yxatdan o'tilgan!")
            return render(request, 'register.html')
        if CustomUser.objects.filter(telefon_kalit=tel_kalit, rol=rol).exists():
            messages.error(request, "Bu telefon raqami bilan shu turdagi hisob allaqachon ochilgan. "
                                    "Parolni unutgan bo'lsangiz — «Parolni tiklash» dan foydalaning.")
            return render(request, 'register.html')

        # Takroriy ro'yxatdan o'tishni oldini olish (#9)
        # (Pasport/JSHSHR endi so'ralmaydi — POS uchun kerak emas, shaxsiy ma'lumot xavfi.)
        if soliq_raqami and (
            DokonEgasiProfil.objects.filter(soliq_raqami=soliq_raqami).exists()
            or DistribyutorProfil.objects.filter(soliq_raqami=soliq_raqami).exists()
            or ZavodProfil.objects.filter(soliq_raqami=soliq_raqami).exists()
        ):
            messages.error(request, "Bu INN (soliq raqami) allaqachon ro'yxatdan o'tilgan!")
            return render(request, 'register.html')
        if rol == 'yetkazib_beruvchi' and mashina_raqami and \
                YetkazibBeruvchiProfil.objects.filter(mashina_raqami__iexact=mashina_raqami).exists():
            messages.error(request, "Bu avtomobil raqami allaqachon ro'yxatdan o'tilgan!")
            return render(request, 'register.html')

        # Do'kon egasi uchun joylashuv majburiy (#7)
        if rol in ('distribyutor', 'zavod') and not data.get('kompaniya_nomi', '').strip():
            messages.error(request, "Distribyutor (kompaniya) nomini kiriting!")
            return render(request, 'register.html')
        # Do'kon joylashuvi ixtiyoriy (keyin profil/sozlamalardan qo'shsa bo'ladi), lekin berilsa — to'g'ri son.
        # Tekshiruv foydalanuvchi yaratilishidan OLDIN (aks holda profilsiz foydalanuvchi qolib ketardi).
        from .validators import koordinata
        try:
            lat = koordinata(data.get('latitude'), 90)
            lng = koordinata(data.get('longitude'), 180)
        except ValueError:
            messages.error(request, "Joylashuv noto'g'ri. Xaritadan qayta tanlang yoki bo'sh qoldiring.")
            return render(request, 'register.html')
        if lat is None or lng is None:
            lat = lng = None

        # Email tasdiqlash (faqat email kiritilgan bo'lsa): faqat oxirgi kod ishlaydi
        tasdiq_kodi = data.get('tasdiq_kodi', '').strip()
        code_key, attempts_key, block_key = _reg_keys(email)
        cached_code = cache.get(code_key) if email else None
        if email and not cached_code:
            messages.error(request, "Tasdiqlash kodi muddati tugagan yoki yuborilmagan. Kod yuboring "
                                    "yoki emailni bo'sh qoldiring.")
            return render(request, 'register.html')
        if email and (not tasdiq_kodi or not secrets.compare_digest(tasdiq_kodi, str(cached_code))):
            xato_kalit = f"reg_verify_fail:{email}"
            xatolar = cache.get(xato_kalit, 0) + 1
            cache.set(xato_kalit, xatolar, REG_BLOCK_TTL)
            if xatolar >= 5:
                cache.delete(code_key)
                cache.delete(xato_kalit)
                messages.error(request, "Kod 5 marta noto'g'ri kiritildi. Yangi kod so'rang.")
            else:
                messages.error(request, "Tasdiqlash kodi noto'g'ri!")
            return render(request, 'register.html')
        cache.delete(f"reg_verify_fail:{email}")
        # Muvaffaqiyatli tasdiqlandi — cache tozalanadi
        cache.delete(code_key)
        cache.delete(attempts_key)
        cache.delete(block_key)

        # Foydalanuvchi va profil birga yaratiladi: biror xato bo'lsa — hech narsa qolmaydi
        with transaction.atomic():
            user = CustomUser.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=ism,
                telefon=telefon,
                rol=rol,
                tasdiqlangan=False,
                rozilik_vaqti=timezone.now(),
            )

            if rol == 'dokon_egasi':
                user.tasdiqlangan = True
                user.save()

                DokonEgasiProfil.objects.create(
                    foydalanuvchi=user,
                    dokon_nomi=data.get('dokon_nomi', ''),
                    soliq_raqami=data.get('soliq_raqami', ''),
                    manzil=data.get('manzil', ''),
                    latitude=lat,
                    longitude=lng,
                )
                messages.success(request, "Muvaffaqiyatli ro'yxatdan o'tdingiz!")
                login(request, user)
                return _redirect_by_role(user)

            elif rol == 'sotuvchi':
                # So'rov FAQAT do'kon egasining username'i orqali yuboriladi (#22)
                dokon_username = data.get('dokon_username', '').strip()
                dokon = None
                if dokon_username:
                    owner = CustomUser.objects.filter(
                        username__iexact=dokon_username, rol='dokon_egasi'
                    ).first()
                    if owner:
                        dokon = DokonEgasiProfil.objects.filter(foydalanuvchi=owner).first()
                if not dokon:
                    user.delete()
                    messages.error(request, "Bunday username bilan do'kon egasi topilmadi! Do'kon egasining username'ini to'g'ri kiriting.")
                    return render(request, 'register.html')
                SotuvchiProfil.objects.create(
                    foydalanuvchi=user,
                    dokon=dokon,
                    sorov_holati='kutilmoqda',
                )
                messages.success(request, "So'rov yuborildi! Dokon egasi tasdiqlashini kuting.")

            elif rol == 'zavod':
                # O'zini zavod deb ro'yxatdan o'tkazish — administrator tasdiqlamaguncha
                # B2B bozorda ko'rinmaydi va panelga kirmaydi (users.middleware.TasdiqKutilmoqda).
                ZavodProfil.objects.create(
                    foydalanuvchi=user,
                    kompaniya_nomi=data.get('kompaniya_nomi', '').strip(),
                    soliq_raqami=soliq_raqami,
                    mahsulot_turi=data.get('mahsulot_turi', ''),
                    manzil=data.get('manzil', ''),
                    telefon=telefon,
                    tasdiqlangan=False,
                )
                messages.info(request, "Arizangiz qabul qilindi. Administrator tasdiqlagach panel ochiladi.")
                login(request, user)
                return _redirect_by_role(user)

            elif rol == 'distribyutor':
                zp = DistribyutorProfil.objects.create(
                    foydalanuvchi=user,
                    kompaniya_nomi=data.get('kompaniya_nomi', ''),
                    soliq_raqami=data.get('soliq_raqami', ''),
                    mchj_nomi=data.get('mchj_nomi', ''),
                    mahsulot_turi=data.get('mahsulot_turi', ''),
                    tasdiqlangan=False,
                )
                if 'hujjat' in request.FILES:
                    from .validators import hujjat_kengaytma, hujjat_hajmi
                    fayl = request.FILES['hujjat']
                    try:
                        hujjat_kengaytma(fayl)
                        hujjat_hajmi(fayl)
                        zp.hujjatlar = fayl
                        zp.save()
                    except ValidationError as e:
                        messages.warning(request, "Hujjat qabul qilinmadi: " + " ".join(e.messages))
                messages.info(request, "Arizangiz qabul qilindi. Administrator tasdiqlagach panel ochiladi.")
                login(request, user)
                return _redirect_by_role(user)

            elif rol == 'yetkazib_beruvchi':
                mashina_raqami = data.get('mashina_raqami', '').strip()
                if not mashina_raqami:
                    user.delete()
                    messages.error(request, "Davlat raqamini kiriting!")
                    return render(request, 'register.html')
                user.tasdiqlangan = True
                user.save()
                YetkazibBeruvchiProfil.objects.create(
                    foydalanuvchi=user,
                    mashina_raqami=mashina_raqami,
                    mashina_turi=data.get('mashina_turi', ''),
                )
                messages.success(request, "Muvaffaqiyatli ro'yxatdan o'tdingiz!")
                login(request, user)
                return _redirect_by_role(user)

            elif rol == 'mijoz':
                user.tasdiqlangan = True
                user.save()
                MijozProfil.objects.create(foydalanuvchi=user)
                messages.success(request, "Muvaffaqiyatli ro'yxatdan o'tdingiz!")
                login(request, user)
                return _redirect_by_role(user)

    return render(request, 'register.html')


def logout_view(request):
    # Faqat POST (CSRF bilan) — begona sayt <img src="/user/logout/"> orqali
    # foydalanuvchini tizimdan chiqarib yubora olmasin.
    if request.method != 'POST':
        return redirect('home')
    logout(request)
    # Sozlamalardagi "Eski parolni unutdingizmi?" — chiqib, parolni tiklash sahifasiga (manzil qat'iy, ochiq redirect yo'q)
    if request.POST.get('keyin') == 'parol':
        return redirect('forgot_password')
    return redirect('login')


PW_KOD_TTL = EMAIL_KOD_TTL  # tiklash kodi ham 5 daqiqa amal qiladi
PW_MAX_XATO = 5           # 5 ta noto'g'ri urinishdan keyin kod bekor qilinadi
PW_MAX_YUBORISH = 3       # bir hisobga soatiga 3 ta kod
PW_IP_MAX = 10            # bir IP'dan soatiga 10 ta so'rov


def _kod_hash(code):
    return hashlib.sha256(f"{settings.SECRET_KEY}:{code}".encode()).hexdigest()


def _telegram_kod_yubor(chat_id, matn):
    """Kodni foydalanuvchining Telegram botdagi chatiga yuboradi. Muvaffaqiyatli bo'lsa True."""
    token = (getattr(settings, 'TELEGRAM_BOT_TOKEN', '') or '').strip()
    if not token or not chat_id:
        return False
    try:
        import requests
        r = requests.post(f'https://api.telegram.org/bot{token}/sendMessage',
                          data={'chat_id': chat_id, 'text': matn}, timeout=8)
        return r.ok and r.json().get('ok') is True
    except Exception:
        logger.warning("Parol tiklash kodi Telegramga yuborilmadi (chat=%s)", chat_id, exc_info=True)
        return False


def forgot_password_view(request):
    """Parolni tiklash: email YOKI login -> kod (email va/yoki Telegram bot) -> kod + yangi parol.

    Bozordagi sotuvchida ko'pincha email yo'q — Telegram botga ulangan bo'lsa kod botga boradi.
    Xavfsizlik: kod serverda (keshda) foydalanuvchi bo'yicha HASH ko'rinishida saqlanadi,
    5 daqiqa amal qiladi va 5 ta xato urinishdan keyin bekor bo'ladi; yuborish soni
    cheklangan; hisob bor-yo'qligi oshkor qilinmaydi; kod faqat lokal (DEBUG) rejimda
    ekranda ko'rsatiladi."""
    umumiy_xabar = ("Agar bunday hisob bo'lsa, tasdiqlash kodi unga ulangan email va/yoki Telegram botga "
                    "yuborildi. Email ham, bot ham ulanmagan bo'lsa — do'kon egasi yoki administratorga murojaat qiling.")

    # Kirgan foydalanuvchi parolni Sozlamalar sahifasida o'zgartiradi (bu sahifa faqat mehmon uchun)
    if request.user.is_authenticated and not _profilsiz_chiqar(request):
        return _redirect_by_role(request.user)

    if request.method == 'POST':
        action = request.POST.get('action', 'send_code')

        if action == 'send_code':
            kirish = request.POST.get('email', '').strip()[:254]
            ip_kalit = f"pw_ip:{client_ip(request)}"
            if cache.get(ip_kalit, 0) >= PW_IP_MAX:
                messages.error(request, "Juda ko'p urinish. Birozdan so'ng qayta urining.")
                return render(request, 'forgot_password.html', {'step': 'email'})
            cache.set(ip_kalit, cache.get(ip_kalit, 0) + 1, 3600)

            user = None
            if kirish:
                qs = CustomUser.objects.filter(is_active=True)
                user = (qs.filter(email__iexact=kirish).first() if '@' in kirish
                        else qs.filter(username__iexact=kirish).first())
            request.session['pw_reset_uid'] = user.id if user else None
            if user:
                tg = TelegramLink.objects.filter(foydalanuvchi=user).first()
                yub_kalit = f"pw_send:{user.id}"
                if (user.email or tg) and cache.get(yub_kalit, 0) < PW_MAX_YUBORISH:
                    cache.set(yub_kalit, cache.get(yub_kalit, 0) + 1, 3600)
                    code = _kod_yarat()
                    cache.set(f"pw_code:{user.id}", {'h': _kod_hash(code), 'xato': 0,
                                                      'tugash': time.time() + PW_KOD_TTL}, PW_KOD_TTL)
                    yuborildi = False
                    if user.email:
                        try:
                            if _email_sozlanmagan_prod():
                                raise RuntimeError("Email sozlanmagan")
                            send_mail(
                                subject="Savdoyim — Parolni tiklash kodi",
                                message=(
                                    f"Assalomu alaykum!\n\n"
                                    f"Sizning login (username): {user.username}\n"
                                    f"Parolni tiklash kodi: {code} ({KOD_MUDDAT_MATN} amal qiladi)\n\n"
                                    f"Agar bu so'rovni siz yubormagan bo'lsangiz, ushbu xabarni e'tiborsiz qoldiring.\n\n"
                                    f"Savdoyim jamoasi"
                                ),
                                from_email=settings.DEFAULT_FROM_EMAIL,
                                recipient_list=[user.email],
                                fail_silently=False,
                            )
                            yuborildi = True
                            if test_rejimi():
                                messages.info(request, f"LOKAL TEST REJIMI (email sozlanmagan). Kod: {code}")
                        except Exception:
                            logger.exception("Parol tiklash kodi emailga yuborilmadi (user=%s)", user.id)
                    if tg and _telegram_kod_yubor(tg.chat_id, (
                            f"🔑 Savdoyim — parolni tiklash\n\n"
                            f"Login: {user.username}\n"
                            f"Kod: {code} ({KOD_MUDDAT_MATN} amal qiladi)\n\n"
                            f"Bu so'rovni siz yubormagan bo'lsangiz, xabarni e'tiborsiz qoldiring.")):
                        yuborildi = True
                    if not yuborildi:
                        # Javob baribir umumiy xabar: aks holda "yuborilmadi" xabari hisob borligini oshkor qiladi
                        cache.delete(f"pw_code:{user.id}")
                        logger.error("Parol tiklash kodi hech bir kanal orqali yuborilmadi (user=%s)", user.id)
            messages.success(request, umumiy_xabar)
            return render(request, 'forgot_password.html', {'step': 'code', 'ttl': PW_KOD_TTL})

        elif action == 'reset':
            code = request.POST.get('code', '').strip()
            new_password = request.POST.get('new_password', '')
            uid = request.session.get('pw_reset_uid')
            user = CustomUser.objects.filter(id=uid, is_active=True).first() if uid else None
            yozuv = cache.get(f"pw_code:{user.id}") if user else None
            if not yozuv:
                messages.error(request, "Kod noto'g'ri yoki muddati tugagan. Qaytadan kod oling.")
                return render(request, 'forgot_password.html', {'step': 'email'})
            if not secrets.compare_digest(yozuv['h'], _kod_hash(code)):
                yozuv['xato'] += 1
                if yozuv['xato'] >= PW_MAX_XATO:
                    cache.delete(f"pw_code:{user.id}")
                    messages.error(request, "Juda ko'p noto'g'ri urinish. Qaytadan kod oling.")
                    return render(request, 'forgot_password.html', {'step': 'email'})
                cache.set(f"pw_code:{user.id}", yozuv, _qolgan_ttl(yozuv))
                messages.error(request, "Kod noto'g'ri!")
                return render(request, 'forgot_password.html',
                              {'step': 'code', 'ttl': _qolgan_ttl(yozuv)})
            try:
                validate_password(new_password, user)
            except ValidationError as e:
                messages.error(request, "Yangi parol: " + _parol_xatolari(e))
                return render(request, 'forgot_password.html',
                              {'step': 'code', 'ttl': _qolgan_ttl(yozuv)})
            cache.delete(f"pw_code:{user.id}")
            user.set_password(new_password)
            user.save()
            # Parol tiklandi -> eski sessiyalar, API token va Telegram bog'lanishi bekor
            foydalanuvchi_kirishlarini_bekor_qil(user)
            request.session.pop('pw_reset_uid', None)
            messages.success(request, "Parol muvaffaqiyatli o'zgartirildi! Endi kirishingiz mumkin.")
            return redirect('login')

    return render(request, 'forgot_password.html', {'step': 'email'})


def _onboarding_qur(sarlavha, izoh, qadamlar):
    """Onboarding checklist dict'ini quradi. Progress qadamlarning `bajarildi`
    holatidan hisoblanadi; barcha `majburiy` qadam tugagach `korsat` False bo'ladi
    (karta o'zi yashiriladi). Migratsiya kerak emas — hammasi ma'lumotdan."""
    bajarilgan = sum(1 for q in qadamlar if q['bajarildi'])
    majburiy_tugadi = all(q['bajarildi'] for q in qadamlar if q.get('majburiy'))
    return {
        'sarlavha': sarlavha, 'izoh': izoh, 'qadamlar': qadamlar,
        'bajarilgan': bajarilgan, 'jami': len(qadamlar),
        'foiz': int(bajarilgan / len(qadamlar) * 100) if qadamlar else 0,
        'korsat': not majburiy_tugadi,
    }


@login_required
def dokon_egasi_dashboard(request):
    try:
        profil = request.user.dokon_profil
    except DokonEgasiProfil.DoesNotExist:
        messages.error(request, "Dokon profil topilmadi!")
        return redirect('login')

    from kassa.models import Kassa, QarzDaftar
    from mahsulot.models import Mahsulot

    kassa = Kassa.objects.filter(dokon=profil).first()
    # Butun katalogни xotiraga yuklamaymiz: 5 000+ mahsulotli do'konda har sahifa ochilishida
    # o'nlab MB Python obyekti yaratilardi. Faqat SONI va "tugayotgan" RO'YXATI (15 ta) kerak.
    from django.db.models import F
    _mahsulot = Mahsulot.objects.filter(dokon=profil)
    mahsulot_soni = _mahsulot.count()
    # "Tugayotgan" stat kartasi uchun — faqat FAOL (sotiladigan) mahsulotlar
    # (nofaol/yashirilgan mahsulot bejiz sanalmasligi uchun).
    _tugayotgan = _mahsulot.filter(faol=True, soni__lte=F('minimum_son'))
    tugayotgan = list(_tugayotgan.order_by('soni').only('id', 'nomi', 'soni', 'birlik', 'minimum_son')[:15])
    tugayotgan_soni = _tugayotgan.count()
    qarzlar = QarzDaftar.objects.filter(dokon=profil, to_langan=False)
    qarzlar_soni = qarzlar.count()
    qarzlar = list(qarzlar.only('mijoz_ism', 'mijoz_telefon', 'summa', 'yaratilgan').order_by('-yaratilgan')[:8])

    kutilmoqda_soni = SotuvchiProfil.objects.filter(
        dokon=profil, sorov_holati='kutilmoqda'
    ).count()

    # Yillik savdo (12 oy) — trading chart uchun. 30 mln = to'la (100%).
    # BITTA so'rov: 12 marta alohida SUM() yuborilmaydi (har biri jadvalni skanlaydi).
    from kassa.models import SavdoChek
    from django.db.models import Sum
    from django.db.models.functions import TruncMonth
    from datetime import date
    _OY = ['Yan', 'Fev', 'Mar', 'Apr', 'May', 'Iyn', 'Iyl', 'Avg', 'Sen', 'Okt', 'Noy', 'Dek']
    bugun = timezone.localdate()
    oylik = {}
    for r in (SavdoChek.objects.filter(dokon=profil, yaratilgan__year=bugun.year)
              .annotate(oy=TruncMonth('yaratilgan')).values('oy').annotate(s=Sum('jami'))):
        if r['oy']:
            oylik[r['oy'].month] = float(r['s'] or 0)
    yillik_data = []
    for oy in range(1, 13):
        if date(bugun.year, oy, 1) > bugun:
            summa = None  # kelgusi oy
        else:
            summa = oylik.get(oy, 0.0)
        foiz = min(round(summa / 30_000_000 * 100, 1), 100) if summa else 0
        yillik_data.append({'nom': _OY[oy - 1], 'summa': summa, 'foiz': foiz})

    # Distribyutorlarga qarzim — bosh sahifada ko'rinadi (onlayn to'lash mumkin bo'lsa — tugma)
    from decimal import Decimal
    from yetkazib_beruvchi import services as d_hisob, onlayn_tolov
    d_qarzlar = [q for q in d_hisob.distribyutorlar_balanslari(profil) if q['qarz'] > 0]
    dist_qarz = {
        'jami': sum((q['qarz'] for q in d_qarzlar), Decimal('0')),
        'muddati_otgan': sum((q['muddati_otgan'] for q in d_qarzlar), Decimal('0')),
        'soni': len(d_qarzlar),
        'onlayn': bool(onlayn_tolov.dokon_tolay_oladi(q['distribyutor'].id for q in d_qarzlar)),
        'bitta': d_qarzlar[0]['distribyutor'] if len(d_qarzlar) == 1 else None,
    }

    # AI agent (bepul) — anomaliya ogohlantirishlari
    from kassa.anomaliya_service import anomaliyalar
    ogohlantirishlar = anomaliyalar(profil)

    # ── Onboarding checklist (yangi do'kon 5 daqiqada ishga tushsin) ──
    # Progress to'g'ridan-to'g'ri ma'lumotdan hisoblanadi — MIGRATSIYA KERAK EMAS.
    # Majburiy qadamlar (mahsulot + savdo) tugagach checklist o'zi yo'qoladi.
    _mahsulot_bor = mahsulot_soni > 0
    _savdo_bor = SavdoChek.objects.filter(dokon=profil).exists()
    _manzil_bor = bool((profil.manzil or '').strip())
    _sotuvchi_bor = SotuvchiProfil.objects.filter(
        dokon=profil, sorov_holati='tasdiqlangan'
    ).exists()
    onboarding = _onboarding_qur(
        "Do'koningizni ishga tushiring",
        "Bir necha qadamda tizimni to'liq faollashtiring",
        [
            {'nomi': "Do'kon ma'lumotlari", 'tavsif': "Manzil va logotip qo'shing",
             'bajarildi': _manzil_bor, 'url': reverse('profil'),
             'icon': 'fa-store', 'majburiy': False},
            {'nomi': "Birinchi mahsulot", 'tavsif': "Omborga mahsulot qo'shing",
             'bajarildi': _mahsulot_bor, 'url': reverse('mahsulot_qoshish'),
             'icon': 'fa-box', 'majburiy': True},
            {'nomi': "Birinchi savdo", 'tavsif': "Kassadan sinov savdosini o'tkazing",
             'bajarildi': _savdo_bor, 'url': reverse('kassa'),
             'icon': 'fa-cash-register', 'majburiy': True},
            {'nomi': "Sotuvchi qo'shish", 'tavsif': "Xodimingiz ro'yxatdan o'tib so'rov yuboradi, siz tasdiqlaysiz (ixtiyoriy)",
             'bajarildi': _sotuvchi_bor, 'url': reverse('sotuvchi_ruxsat'),
             'icon': 'fa-user-plus', 'majburiy': False},
        ],
    )

    return render(request, 'dokon_egasi/dashboard.html', {
        'onboarding': onboarding,
        'profil': profil,
        'kassa': kassa,
        'mahsulot_soni': mahsulot_soni,
        'tugayotgan': tugayotgan,
        'tugayotgan_soni': tugayotgan_soni,
        'qarzlar': qarzlar,
        'qarzlar_soni': qarzlar_soni,
        'kutilmoqda_soni': kutilmoqda_soni,
        'yillik_data': yillik_data,
        'ogohlantirishlar': ogohlantirishlar,
        'dist_qarz': dist_qarz,
    })


@login_required
def sotuvchi_dashboard(request):
    try:
        profil = request.user.sotuvchi_profil
    except SotuvchiProfil.DoesNotExist:
        return redirect('login')

    if profil.sorov_holati != 'tasdiqlangan':
        return render(request, 'sotuvchi/kutish.html', {'holat': profil.sorov_holati})

    from mahsulot.models import Mahsulot
    from kassa.models import Kassa, QarzDaftar

    dokon = profil.dokon
    from django.db.models import F
    _mahsulot = Mahsulot.objects.filter(dokon=dokon) if dokon else Mahsulot.objects.none()
    mahsulot_soni = _mahsulot.count()
    # Faqat KAM QOLGANLAR (butun katalog xotiraga yuklanmaydi)
    kam_qoldilar = (list(_mahsulot.filter(faol=True, soni__lte=F('minimum_son'))
                         .only('id', 'nomi', 'soni', 'birlik')[:20]) if dokon else [])
    kassa = Kassa.objects.filter(dokon=dokon).first() if dokon else None
    _qarzlar = QarzDaftar.objects.filter(dokon=dokon, to_langan=False) if dokon else QarzDaftar.objects.none()
    qarzlar_soni = _qarzlar.count()

    return render(request, 'sotuvchi/dashboard.html', {
        'profil': profil,
        'mahsulot_soni': mahsulot_soni,
        'kam_qoldilar': kam_qoldilar,
        'kassa': kassa,
        'qarzlar_soni': qarzlar_soni,
    })


@login_required
def distribyutor_dashboard(request):
    try:
        profil = request.user.distribyutor_profil
    except DistribyutorProfil.DoesNotExist:
        return redirect('login')

    from decimal import Decimal
    from mahsulot.models import Mahsulot
    from buyurtma.models import Buyurtma
    from yetkazib_beruvchi.models import Jonatma
    from yetkazib_beruvchi import services as hisob

    # Faqat o'z ombori (katalog) — do'konlarga o'tgan nusxalar emas
    from django.db.models import F
    katalog = Mahsulot.objects.filter(distribyutor=profil, dokon__isnull=True)
    mahsulot_soni = katalog.count()
    kam_mahsulotlar = list(katalog.filter(faol=True, soni__lte=F('minimum_son'))
                           .order_by('soni')
                           .only('id', 'nomi', 'soni', 'birlik', 'minimum_son')[:15])
    buyurtmalar = (Buyurtma.objects.filter(distribyutor=profil).select_related('dokon')
                   .order_by('-yaratilgan')[:15])
    yangi_buyurtmalar = Buyurtma.objects.filter(distribyutor=profil, holat='yangi').count()
    faol_jonatmalar = Jonatma.objects.filter(
        distribyutor=profil, dokon_qabul=False).exclude(holat='bekor').count()
    balanslar = hisob.dokonlar_balanslari(profil)
    jami_qarz = sum((q['qarz'] for q in balanslar if q['qarz'] > 0), Decimal('0'))
    muddati_otgan = sum((q['muddati_otgan'] for q in balanslar), Decimal('0'))
    qarzdorlar = [q for q in balanslar if q['qarz'] > 0][:8]

    _malumot_bor = bool((profil.mchj_nomi or '').strip() or (profil.mahsulot_turi or '').strip())
    onboarding = _onboarding_qur(
        "Distribyutorlik faoliyatini boshlang",
        "Katalog qo'shing, do'konlar buyurtma bersin, jo'nating va to'lovni yuriting",
        [
            {'nomi': "Kompaniya ma'lumotlari", 'tavsif': "MCHJ va mahsulot turini to'ldiring",
             'bajarildi': _malumot_bor, 'url': reverse('profil'),
             'icon': 'fa-building', 'majburiy': False},
            {'nomi': "Katalog", 'tavsif': "Mahsulotlarni ulgurji narx bilan qo'shing (Excel import ham bor)",
             'bajarildi': mahsulot_soni > 0, 'url': reverse('mahsulot_qoshish'),
             'icon': 'fa-box', 'majburiy': True},
            {'nomi': "Birinchi jo'natma", 'tavsif': "Do'kon buyurtmasi asosida jo'nating",
             'bajarildi': Jonatma.objects.filter(distribyutor=profil).exists(),
             'url': reverse('buyurtmalar'), 'icon': 'fa-truck', 'majburiy': True},
        ],
    )

    return render(request, 'distribyutor/dashboard.html', {
        'profil': profil,
        'mahsulot_soni': mahsulot_soni,
        'buyurtmalar': buyurtmalar,
        'yangi_buyurtmalar': yangi_buyurtmalar,
        'faol_jonatmalar': faol_jonatmalar,
        'kam_mahsulotlar': kam_mahsulotlar,
        'jami_qarz': jami_qarz,
        'muddati_otgan': muddati_otgan,
        'qarzdorlar': qarzdorlar,
        'onboarding': onboarding,
    })


@login_required
def yetkazuvchi_dashboard(request):
    try:
        profil = request.user.yetkazuvchi_profil
    except YetkazibBeruvchiProfil.DoesNotExist:
        return redirect('login')

    from django.db.models import Avg, Count, Q, Sum
    from yetkazib_beruvchi.models import Jonatma
    from .models import Reyting

    # Faol jo'natmalar — hammasi; tugaganlardan — oxirgi 50 tasi (tarix yillar bo'yi o'sadi, panel sekinlashmasin).
    # select_related/prefetch — har qator uchun alohida so'rov bo'lmasin (N+1).
    faol_holatlar = ('qabul_kutilmoqda', 'qabul_qilindi', 'yolda')
    hammasi = (Jonatma.objects.filter(yetkazuvchi=profil)
               .select_related('distribyutor', 'manzil_dokon')
               .prefetch_related('mahsulotlar__mahsulot__dokon')
               .order_by('-yaratilgan'))
    jonatmalar = (list(hammasi.filter(holat__in=faol_holatlar))
                  + list(hammasi.exclude(holat__in=faol_holatlar)[:50]))

    # Kunlik hisobot (yetkazilgan vaqt bo'yicha; eski yozuvlarda — oxirgi o'zgarish) + reyting
    bugun = timezone.localdate()
    kun_stat = Jonatma.objects.filter(
        Q(yetkazilgan_vaqt__gte=kun_boshi(bugun), yetkazilgan_vaqt__lt=kun_oxiri(bugun)) | Q(yetkazilgan_vaqt__isnull=True, yangilangan__gte=kun_boshi(bugun), yangilangan__lt=kun_oxiri(bugun)),
        yetkazuvchi=profil, holat='yetkazildi').aggregate(n=Count('id'), summa=Sum('jami_summa'))
    faol_soni = sum(1 for j in jonatmalar if j.holat in ('qabul_qilindi', 'yolda'))
    reyting_agg = Reyting.objects.filter(baholanuvchi=request.user).aggregate(o=Avg('yulduz'), n=Count('id'))

    # Aqlli xarita/marshrut uchun — yetkazilishi kerak bo'lgan (yakunlanmagan)
    # jo'natmalarning manzil koordinatalari
    manzillar = []
    for j in jonatmalar:
        if j.holat in faol_holatlar and j.xaritada_bormi:
            manzillar.append({
                'id': j.id,
                'nomi': j.manzil_nomi or f"Jo'natma #{j.id}",
                'manzil': j.manzil_matn,
                'lat': j.manzil_lat,
                'lng': j.manzil_lng,
                'holat': j.holat,
            })

    _jonatma_bor = len(jonatmalar) > 0
    _yetkazdi = hammasi.filter(holat='yetkazildi').exists()
    _transport_bor = bool((profil.mashina_turi or '').strip())
    onboarding = _onboarding_qur(
        "Ishga tayyorlaning",
        "Transport ma'lumotini to'ldiring va birinchi yetkazishni bajaring",
        [
            {'nomi': "Transport ma'lumotlari", 'tavsif': "Mashina turini ko'rsating",
             'bajarildi': _transport_bor, 'url': reverse('profil'),
             'icon': 'fa-truck', 'majburiy': False},
            {'nomi': "Birinchi jo'natma", 'tavsif': "Sizga biriktirilgan jo'natmani ko'ring",
             'bajarildi': _jonatma_bor, 'url': reverse('yetkazuvchi_jonatmalar'),
             'icon': 'fa-box', 'majburiy': False},
            {'nomi': "Birinchi yetkazish", 'tavsif': "Jo'natmani yetkazib yakunlang",
             'bajarildi': _yetkazdi, 'url': reverse('yetkazuvchi_jonatmalar'),
             'icon': 'fa-flag-checkered', 'majburiy': True},
        ],
    )

    return render(request, 'yetkazib_beruvchi/dashboard.html', {
        'profil': profil,
        'jonatmalar': jonatmalar,
        'manzillar': manzillar,
        'onboarding': onboarding,
        'kun_yetkazildi': kun_stat['n'] or 0,
        'kun_daromad': kun_stat['summa'] or 0,
        'faol_soni': faol_soni,
        'reyting': round(reyting_agg['o'], 1) if reyting_agg['n'] else None,
        'reyting_n': reyting_agg['n'] or 0,
    })


def _masofa_km(lat1, lng1, lat2, lng2):
    import math
    dlat, dlng = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = (math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(dlng / 2) ** 2)
    return 6371 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _foydalanuvchi_joyi(request):
    """Mijoz/mehmonning joylashuvi: GPS yoqilganda ?lat=&lng= keladi va sessiyada saqlanadi;
    mijozda profildagi oxirgi joylashuv ham ishlatiladi. Yo'q bo'lsa None."""
    try:
        lat, lng = float(request.GET.get('lat')), float(request.GET.get('lng'))
        if -90 <= lat <= 90 and -180 <= lng <= 180 and (lat or lng):
            request.session['joy'] = [round(lat, 5), round(lng, 5)]
            return lat, lng
    except (TypeError, ValueError):
        pass
    joy = request.session.get('joy')
    if isinstance(joy, list) and len(joy) == 2:
        return joy[0], joy[1]
    p = getattr(request.user, 'mijoz_profil', None) if request.user.is_authenticated else None
    if p is not None and p.latitude and p.longitude:
        return p.latitude, p.longitude
    return None


def _masofa_qoy(mahsulotlar, joy):
    """Har mahsulotga m.masofa_km (do'kongacha) qo'yadi va eng yaqinidan boshlab tartiblaydi."""
    royxat = list(mahsulotlar)
    if not joy:
        return royxat
    for m in royxat:
        d = m.dokon
        m.masofa_km = (round(_masofa_km(joy[0], joy[1], d.latitude, d.longitude), 1)
                       if d and d.latitude and d.longitude else None)
    # Pro tarif do'konlari (ustun) — birinchi; ichida eng yaqini birinchi
    royxat.sort(key=lambda m: (-getattr(m, 'ustun', 0), m.masofa_km is None, m.masofa_km or 0))
    return royxat


def _mahsulot_browse_context(request):
    """Marketplace mahsulot ro'yxati/qidiruv/kategoriya konteksti.
    Ham mijoz (dashboard), ham mehmon (guest) sahifalari uchun umumiy."""
    from mahsulot.models import Mahsulot, Kategoriya

    from django.db.models import Count, Q
    qidiruv = request.GET.get('q', '').strip()
    kategoriya_nomi = request.GET.get('kategoriya', '').strip()

    # Faqat DO'KON mahsulotlari marketplace'da ko'rinadi. Distribyutor o'z katalogiga
    # qo'shgan mahsulot (dokon=None) mijoz/mehmonga chiqmaydi.
    from obuna.services import faol_dokon_q, vitrina_ustun_ann
    # Pro tarifdagi do'konlar mahsulotlari mijozlarga birinchi ko'rsatiladi (ustun=1)
    baza = Mahsulot.objects.filter(
        faol_dokon_q(), soni__gt=0, faol=True, dokon__isnull=False
    ).select_related('dokon').annotate(ustun=vitrina_ustun_ann())
    # Yagona kategoriya qatori: faqat mahsuloti bor turlar (ko'pi birinchi) + soni; tanlangani doim ko'rinadi
    kategoriyalar = [k for k in Kategoriya.objects.annotate(soni=Count('mahsulot', filter=Q(
        faol_dokon_q('mahsulot__dokon'), mahsulot__soni__gt=0, mahsulot__faol=True,
        mahsulot__dokon__isnull=False))).order_by('-soni', 'id')
        if k.soni or k.nomi == kategoriya_nomi]
    tavsiya = False

    joy = _foydalanuvchi_joyi(request)
    if qidiruv:
        # Nom bo'yicha qidiruv (GPS yoqilgan bo'lsa — eng yaqin do'kon birinchi)
        mahsulotlar = _masofa_qoy(baza.filter(nomi__icontains=qidiruv).order_by('-ustun', '-yaratilgan')[:200], joy)
    elif kategoriya_nomi:
        # Faqat tanlangan kategoriya mahsulotlari (#17)
        mahsulotlar = _masofa_qoy(baza.filter(kategoriya__nomi=kategoriya_nomi).order_by('-ustun', '-yaratilgan')[:200], joy)
    else:
        # Kirganda — kategoriyalar bo'yicha bo'limlar (har birida yangi mahsulotlar, rasmi bilan)
        mahsulotlar = baza.order_by('-ustun', '-yaratilgan')[:24]
        tavsiya = True

    bolimlar = []
    if tavsiya:
        guruhlar = {}
        for m in _masofa_qoy(baza.select_related('kategoriya').order_by('-ustun', '-yaratilgan')[:400], joy):
            guruhlar.setdefault(m.kategoriya_id, []).append(m)
        kat_map = {k.id: k for k in kategoriyalar}
        for kid, royxat in sorted(guruhlar.items(), key=lambda x: (x[0] is None, -len(x[1]))):
            bolimlar.append({'kategoriya': kat_map.get(kid), 'mahsulotlar': royxat[:12], 'soni': len(royxat)})

    return {
        'mahsulotlar': mahsulotlar,
        'bolimlar': bolimlar,
        'qidiruv': qidiruv,
        'kategoriyalar': kategoriyalar,
        'tanlangan_kategoriya': kategoriya_nomi,
        'tavsiya': tavsiya,
        'joy': joy,
    }


def home_redirect(request):
    """Bosh sahifa: kirgan foydalanuvchi -> o'z paneliga, mehmon -> ochiq marketplace."""
    if request.user.is_authenticated and not _profilsiz_chiqar(request):
        return _redirect_by_role(request.user)
    return redirect('mehmon_dashboard')


def mehmon_dashboard(request):
    """Guest (mehmon) marketplace — tizimga kirmasdan mahsulotlarni ko'rish/qidirish.
    Kirgan foydalanuvchi bo'lsa o'z paneliga yo'naltiriladi (mijoz -> dashboard)."""
    if request.user.is_authenticated and not _profilsiz_chiqar(request):
        return _redirect_by_role(request.user)

    ctx = _mahsulot_browse_context(request)
    ctx.update({
        'mehmon': True,                             # base.html guest chrome'ini yoqadi
        'bosh_url': reverse('mehmon_dashboard'),    # "Hammasi" chip / kategoriya bazasi
    })
    return render(request, 'mijoz/dashboard.html', ctx)


@login_required
def mijoz_dashboard(request):
    try:
        profil = request.user.mijoz_profil
    except MijozProfil.DoesNotExist:
        return redirect('login')

    ctx = _mahsulot_browse_context(request)
    ctx.update({
        'profil': profil,
        'bosh_url': reverse('mijoz_dashboard'),
    })
    return render(request, 'mijoz/dashboard.html', ctx)


@login_required
def sotuvchi_ruxsat(request):
    if request.user.rol != 'dokon_egasi':
        return redirect('login')
    try:
        dokon = request.user.dokon_profil
    except DokonEgasiProfil.DoesNotExist:
        return redirect('login')

    if request.method == 'POST':
        sotuvchi_id = request.POST.get('sotuvchi_id')
        harakat = request.POST.get('harakat')
        try:
            s = SotuvchiProfil.objects.get(id=sotuvchi_id if str(sotuvchi_id or '').isdigit() else 0, dokon=dokon)
            from obuna.services import sotuvchi_qoshsa_boladimi, limit as _tarif_limit, tarif_matni
            if harakat == 'tasdiqlash' and s.sorov_holati != 'tasdiqlangan' and not sotuvchi_qoshsa_boladimi(dokon):
                messages.error(request, tarif_matni(_tarif_limit(dokon, 'max_sotuvchi'), 'sotuvchi'))
            elif harakat == 'tasdiqlash':
                s.sorov_holati = 'tasdiqlangan'
                s.foydalanuvchi.tasdiqlangan = True
                s.foydalanuvchi.save()
                s.save()
                # Sotuvchiga xabar: sayt + email + Telegram
                from .services import NotificationService
                NotificationService.send_sotuvchi_tasdiq(s, True)
                messages.success(request, f"✅ {s.foydalanuvchi.first_name or s.foydalanuvchi.username} tasdiqlandi! Sotuvchiga xabar yuborildi.")
            elif harakat == 'rad':
                s.sorov_holati = 'rad_etilgan'
                s.foydalanuvchi.tasdiqlangan = False
                s.foydalanuvchi.save()
                s.save()
                from .services import NotificationService
                NotificationService.send_sotuvchi_tasdiq(s, False)
                # Rad etilgan sotuvchining barcha kirishlari (sessiya, API token, Telegram) bekor
                foydalanuvchi_kirishlarini_bekor_qil(s.foydalanuvchi)
                messages.success(request, f"❌ {s.foydalanuvchi.first_name or s.foydalanuvchi.username} rad etildi.")
            else:
                s.save()
        except SotuvchiProfil.DoesNotExist:
            messages.error(request, "Sotuvchi topilmadi!")
        return redirect('sotuvchi_ruxsat')

    sotuvchilar = SotuvchiProfil.objects.filter(
        dokon=dokon
    ).select_related('foydalanuvchi').order_by('-yaratilgan')

    kutilmoqda_soni = sotuvchilar.filter(sorov_holati='kutilmoqda').count()

    return render(request, 'dokon_egasi/sotuvchilar.html', {
        'sotuvchilar': sotuvchilar,
        'kutilmoqda_soni': kutilmoqda_soni,
    })


@login_required
def profil_view(request):
    """Foydalanuvchi profili — roliga qarab turli maydonlar (#3)."""
    user = request.user
    rol = user.rol
    fields = []

    if rol == 'dokon_egasi':
        p = DokonEgasiProfil.objects.filter(foydalanuvchi=user).first()
        fields = [
            ('Username', user.username),
            ('Kompaniya (MCHJ) nomi', (p.dokon_nomi if p else '') or '—'),
        ]
    elif rol == 'zavod':
        p = ZavodProfil.objects.filter(foydalanuvchi=user).first()
        fields = [
            ('Username', user.username),
            ('Zavod nomi', (p.kompaniya_nomi if p else '') or '—'),
        ]
    elif rol == 'distribyutor':
        p = DistribyutorProfil.objects.filter(foydalanuvchi=user).first()
        kompaniya = ''
        if p:
            kompaniya = p.mchj_nomi or p.kompaniya_nomi
        fields = [
            ('Username', user.username),
            ('Kompaniya (MCHJ) nomi', kompaniya or '—'),
        ]
    elif rol in ('mijoz', 'sotuvchi'):
        fields = [
            ('Ism', user.first_name or '—'),
            ('Telefon raqami', user.telefon or '—'),
        ]
    elif rol == 'yetkazib_beruvchi':
        p = YetkazibBeruvchiProfil.objects.filter(foydalanuvchi=user).first()
        rusum = ''
        if p and p.mashina_turi:
            rusum = p.get_mashina_turi_display()
        fields = [
            ('Mashina rusumi', rusum or '—'),
            ('Avtomobil raqami', (p.mashina_raqami if p else '') or '—'),
        ]
    else:
        fields = [('Username', user.username)]

    return render(request, 'profil.html', {
        'profil_user': user,
        'rol_display': user.get_rol_display() if user.rol else ('Administrator' if user.is_staff else ''),
        'fields': fields,
    })


# ═══════════════════════════════════════════════
#  SOZLAMALAR (Settings) — theme, bildirishnoma, profil tahrirlash
# ═══════════════════════════════════════════════
# Tayyor ranglar (birinchisi — standart). Istalgan boshqa rangni rang g'ildiragidan tanlash mumkin.
ACCENT_KOMBOLAR = [
    ('#f07c1e', 'Sabzi'),
    ('#3b82f6', "Ko'k"),
    ('#10b981', 'Zumrad'),
    ('#8b5cf6', 'Siyohrang'),
    ('#f43f6e', 'Marjon'),
    ('#0ea5e9', 'Moviy'),
]


def _bot_ulangan(user):
    from .models import TelegramLink
    return TelegramLink.objects.filter(foydalanuvchi=user).exists()


def settings_view(request):
    """Sozlamalar sahifasi — theme, bildirishnoma, profil.
    Mehmon (tizimga kirmagan) ham ochadi: faqat ko'rinish (rejim + rang) — ular brauzerda saqlanadi."""
    if not request.user.is_authenticated:
        return render(request, 'settings.html', {
            'accent_kombolar': ACCENT_KOMBOLAR, 'mehmon': True, 'bosh_url': reverse('mehmon_dashboard')})
    user = request.user
    bot_yoq = None
    dokon_stir = None
    if user.rol == 'dokon_egasi':
        from kassa.models import AvtoHisobotSozlama
        p = DokonEgasiProfil.objects.filter(foydalanuvchi=user).first()
        if p:
            avto, _ = AvtoHisobotSozlama.objects.get_or_create(dokon=p)
            bot_yoq = avto.kunlik_yoq
            dokon_stir = p.soliq_raqami
    return render(request, 'settings.html', {
        'accent_kombolar': ACCENT_KOMBOLAR,
        'dokon_rejim': user.rol == 'dokon_egasi',
        'dokon_stir': dokon_stir,
        'sayt_bildirishnoma': user.sayt_bildirishnoma,
        'bot_yoq': bot_yoq,
        'bot_ulangan': _bot_ulangan(user),
    })


@login_required
@require_POST
def settings_action(request):
    """Sozlamalarni saqlash — 'action' bo'yicha yo'naltiradi (AJAX/JSON)."""
    user = request.user
    action = request.POST.get('action', '')

    # ── Sayt/bot bildirishnoma toggle ──
    if action == 'notif':
        user.sayt_bildirishnoma = request.POST.get('sayt') == '1'
        user.save(update_fields=['sayt_bildirishnoma'])
        if user.rol == 'dokon_egasi' and 'bot' in request.POST:
            from kassa.models import AvtoHisobotSozlama
            p = DokonEgasiProfil.objects.filter(foydalanuvchi=user).first()
            if p:
                avto, _ = AvtoHisobotSozlama.objects.get_or_create(dokon=p)
                avto.kunlik_yoq = request.POST.get('bot') == '1'
                avto.ombor_yoq = avto.kunlik_yoq
                avto.save(update_fields=['kunlik_yoq', 'ombor_yoq'])
        return JsonResponse({'ok': True, 'message': 'Bildirishnoma sozlamalari saqlandi.'})

    # ── Do'kon STIR'i (e-faktura uchun: xaridor STIR'i majburiy) ──
    if action == 'stir' and user.rol == 'dokon_egasi':
        p = DokonEgasiProfil.objects.filter(foydalanuvchi=user).first()
        if not p:
            return JsonResponse({'ok': False, 'message': "Do'kon profili topilmadi."}, status=400)
        stir = ''.join(ch for ch in request.POST.get('stir', '') if ch.isdigit())
        if stir and len(stir) not in (9, 14):
            return JsonResponse({'ok': False, 'message': "STIR 9 xonali (YaTT uchun JShShIR — 14 xonali) bo'lsin."},
                                status=400)
        if stir and (DokonEgasiProfil.objects.filter(soliq_raqami=stir).exclude(id=p.id).exists()
                     or DistribyutorProfil.objects.filter(soliq_raqami=stir).exists()
                     or ZavodProfil.objects.filter(soliq_raqami=stir).exists()):
            return JsonResponse({'ok': False, 'message': "Bu STIR boshqa hisobda ro'yxatdan o'tgan."}, status=400)
        p.soliq_raqami = stir
        p.save(update_fields=['soliq_raqami'])
        return JsonResponse({'ok': True, 'message': 'STIR saqlandi.' if stir else "STIR olib tashlandi.",
                             'value': stir or "— kiritilmagan —"})

    # ── Ism o'zgartirish ──
    if action == 'name':
        yangi = request.POST.get('first_name', '').strip()
        if not yangi:
            return JsonResponse({'ok': False, 'message': 'Ism bo\'sh bo\'lishi mumkin emas.'}, status=400)
        user.first_name = yangi[:150]
        user.save(update_fields=['first_name'])
        return JsonResponse({'ok': True, 'message': 'Ism yangilandi.', 'value': user.first_name})

    # ── Parol o'zgartirish (eski + yangi x2) ──
    if action == 'password':
        eski = request.POST.get('eski', '')
        yangi = request.POST.get('yangi', '')
        yangi2 = request.POST.get('yangi2', '')
        if not user.check_password(eski):
            return JsonResponse({'ok': False, 'message': 'Eski parol noto\'g\'ri.'}, status=400)
        if len(yangi) < 8:
            return JsonResponse({'ok': False, 'message': 'Yangi parol kamida 8 belgidan iborat bo\'lsin.'}, status=400)
        if yangi != yangi2:
            return JsonResponse({'ok': False, 'message': 'Yangi parollar mos kelmadi.'}, status=400)
        try:
            validate_password(yangi, user)
        except ValidationError as e:
            return JsonResponse({'ok': False, 'message': _parol_xatolari(e)}, status=400)
        user.set_password(yangi)
        user.save(update_fields=['password'])
        # Boshqa qurilmalardagi sessiyalar, API token va Telegram bog'lanishi bekor qilinadi (yangi nonce),
        # KEYIN joriy sessiya yangi hash bilan yangilanadi — aks holda o'zi ham tizimdan chiqib ketardi.
        foydalanuvchi_kirishlarini_bekor_qil(user)
        from django.contrib.auth import update_session_auth_hash
        update_session_auth_hash(request, user)
        return JsonResponse({'ok': True, 'message': 'Parol muvaffaqiyatli o\'zgartirildi.'})

    # ── Email o'zgartirish: 1) kod yuborish ──
    if action == 'email_code':
        yangi = request.POST.get('email', '').strip().lower()
        if '@' not in yangi:
            return JsonResponse({'ok': False, 'message': 'To\'g\'ri email kiriting.'}, status=400)
        if CustomUser.objects.filter(email__iexact=yangi).exclude(id=user.id).exists():
            return JsonResponse({'ok': False, 'message': 'Bu email allaqachon ro\'yxatdan o\'tgan.'}, status=400)
        yub_kalit = f'email_change_send:{user.id}'
        if cache.get(yub_kalit, 0) >= 3:
            return JsonResponse({'ok': False, 'message': "Juda ko'p so'rov. 1 soatdan keyin urining."}, status=429)
        cache.set(yub_kalit, cache.get(yub_kalit, 0) + 1, 3600)
        kod = _kod_yarat()
        cache.set(f'email_change:{user.id}', {'email': yangi, 'kod': kod, 'xato': 0,
                                               'tugash': time.time() + EMAIL_KOD_TTL}, EMAIL_KOD_TTL)
        try:
            send_mail('Savdoyim — email tasdiqlash',
                      f'Yangi email tasdiqlash kodi: {kod}\nKod {KOD_MUDDAT_MATN} amal qiladi.',
                      settings.DEFAULT_FROM_EMAIL, [yangi], fail_silently=False)
        except Exception:
            logger.exception("Email tasdiqlash kodi yuborilmadi (user=%s)", user.id)
            cache.delete(f'email_change:{user.id}')
            return JsonResponse({'ok': False, 'message': 'Kod yuborilmadi. Keyinroq urinib ko\'ring.'}, status=500)
        return JsonResponse({'ok': True, 'ttl': EMAIL_KOD_TTL,
                             'message': f'Tasdiqlash kodi {yangi} ga yuborildi ({KOD_MUDDAT_MATN} amal qiladi).'})

    # ── Email o'zgartirish: 2) kodni tasdiqlash ──
    if action == 'email_verify':
        kiritilgan = request.POST.get('kod', '').strip()
        data = cache.get(f'email_change:{user.id}')
        if not data:
            return JsonResponse({'ok': False, 'message': 'Kod muddati tugagan. Qaytadan yuboring.'}, status=400)
        if not secrets.compare_digest(kiritilgan, str(data['kod'])):
            data['xato'] = data.get('xato', 0) + 1
            if data['xato'] >= 5:
                cache.delete(f'email_change:{user.id}')
                return JsonResponse({'ok': False, 'message': "Kod 5 marta noto'g'ri. Qaytadan yuboring."}, status=400)
            cache.set(f'email_change:{user.id}', data, _qolgan_ttl(data))
            return JsonResponse({'ok': False, 'message': 'Kod noto\'g\'ri.'}, status=400)
        if CustomUser.objects.filter(email__iexact=data['email']).exclude(id=user.id).exists():
            return JsonResponse({'ok': False, 'message': 'Bu email band qilingan.'}, status=400)
        user.email = data['email']
        user.save(update_fields=['email'])
        cache.delete(f'email_change:{user.id}')
        return JsonResponse({'ok': True, 'message': 'Email yangilandi.', 'value': user.email})

    return JsonResponse({'ok': False, 'message': 'Noma\'lum amal.'}, status=400)


# Kim kimni baholay oladi (#5)
#   Mijoz -> do'kon egasi, sotuvchi
#   Do'kon egasi -> distribyutor, yetkazib beruvchi
REYTING_RUXSAT = {
    'mijoz': ['dokon_egasi', 'sotuvchi'],
    'dokon_egasi': ['distribyutor', 'yetkazib_beruvchi'],
}


def _reyting_nomi(user):
    """Baholanuvchining ko'rinadigan nomi (kompaniya bo'lsa kompaniya)."""
    dp = DokonEgasiProfil.objects.filter(foydalanuvchi=user).first()
    if dp:
        return dp.dokon_nomi
    zp = DistribyutorProfil.objects.filter(foydalanuvchi=user).first()
    if zp:
        return zp.mchj_nomi or zp.kompaniya_nomi
    return user.first_name or user.username


def _baholanuvchi_dokoni(baholanuvchi):
    """Baholanuvchi (do'kon egasi yoki sotuvchi) tegishli bo'lgan DokonEgasiProfil."""
    if baholanuvchi.rol == 'dokon_egasi':
        return DokonEgasiProfil.objects.filter(foydalanuvchi=baholanuvchi).first()
    if baholanuvchi.rol == 'sotuvchi':
        sp = SotuvchiProfil.objects.filter(foydalanuvchi=baholanuvchi).first()
        return sp.dokon if sp else None
    return None


def _mijoz_xarid_qilganmi(mijoz, baholanuvchi):
    """Mijoz shu do'kondan (baholanuvchi do'koni) buyurtma qilib, OLIB KETGANmi.
    Mahsulot sharhi bilan bir xil tamoyil: faqat yakunlangan xariddan keyin baho.
    """
    dokon = _baholanuvchi_dokoni(baholanuvchi)
    if not dokon:
        return False
    from buyurtma.models import MijozBuyurtma
    return MijozBuyurtma.objects.filter(
        mijoz=mijoz, dokon=dokon, holat='olib_ketildi'
    ).exists()


@login_required
def reytinglar(request, user_id):
    """Foydalanuvchining reytinglari — hamma ko'ra oladi (#5)."""
    baholanuvchi = get_object_or_404(CustomUser, id=user_id)
    qs = Reyting.objects.filter(baholanuvchi=baholanuvchi).select_related('baholovchi')
    agg = qs.aggregate(o=Avg('yulduz'))
    ortacha = round(agg['o'], 1) if agg['o'] else 0
    mening = qs.filter(baholovchi=request.user).first()
    can_rate = (
        request.user.id != baholanuvchi.id
        and baholanuvchi.rol in REYTING_RUXSAT.get(request.user.rol, [])
    )
    # Mijoz faqat XARID QILGAN (olib ketgan) do'kon/sotuvchini baholay oladi
    xarid_kerak = False
    if can_rate and request.user.rol == 'mijoz' and not mening:
        if not _mijoz_xarid_qilganmi(request.user, baholanuvchi):
            can_rate = False
            xarid_kerak = True
    return render(request, 'reyting/reytinglar.html', {
        'baholanuvchi': baholanuvchi,
        'baholanuvchi_nomi': _reyting_nomi(baholanuvchi),
        'baholanuvchi_rol': baholanuvchi.get_rol_display() if baholanuvchi.rol else '',
        'reytinglar': qs,
        'ortacha': ortacha,
        'soni': qs.count(),
        'mening': mening,
        'can_rate': can_rate,
        'xarid_kerak': xarid_kerak,
        'yulduzlar': [5, 4, 3, 2, 1],
    })


def _dokon_hamkorlikmi(egasi, hamkor):
    """Do'kon egasi bilan distribyutor/yetkazuvchi o'rtasida yetkazilgan jo'natma bormi."""
    from yetkazib_beruvchi.models import Jonatma
    dokon = getattr(egasi, 'dokon_profil', None)
    if not dokon:
        return False
    qs = Jonatma.objects.filter(manzil_dokon=dokon, dokon_qabul=True)
    if hamkor.rol == 'distribyutor':
        return qs.filter(distribyutor__foydalanuvchi=hamkor).exists()
    if hamkor.rol == 'yetkazib_beruvchi':
        return qs.filter(yetkazuvchi__foydalanuvchi=hamkor).exists()
    return False


@login_required
@require_POST
def reyting_berish(request):
    """Baho qo'yish/yangilash (#5)."""
    bid = request.POST.get('baholanuvchi_id')
    baholanuvchi = get_object_or_404(CustomUser, id=bid if str(bid or '').isdigit() else 0)
    try:
        yulduz = int(request.POST.get('yulduz', 0))
    except (TypeError, ValueError):
        yulduz = 0
    izoh = request.POST.get('izoh', '').strip()[:1000]

    if request.user.id == baholanuvchi.id or \
            baholanuvchi.rol not in REYTING_RUXSAT.get(request.user.rol, []):
        messages.error(request, "Siz bu foydalanuvchini baholay olmaysiz.")
        return redirect('reytinglar', user_id=baholanuvchi.id)
    if yulduz < 1 or yulduz > 5:
        messages.error(request, "Iltimos, 1 dan 5 gacha yulduz tanlang.")
        return redirect('reytinglar', user_id=baholanuvchi.id)

    # Mijoz faqat xarid qilgan (olib ketgan) do'konini baholay oladi.
    # Mavjud bahoni tahrirlashga ruxsat (eski ma'lumotlar buzilmasin).
    mavjud = Reyting.objects.filter(
        baholovchi=request.user, baholanuvchi=baholanuvchi
    ).first()
    if request.user.rol == 'mijoz' and not mavjud and \
            not _mijoz_xarid_qilganmi(request.user, baholanuvchi):
        messages.error(
            request,
            "Faqat xarid qilib, buyurtmangizni olib ketgan do'koningizni baholay olasiz."
        )
        return redirect('reytinglar', user_id=baholanuvchi.id)

    # Do'kon egasi faqat haqiqatan ishlagan distribyutor/yetkazuvchini baholaydi
    if (request.user.rol == 'dokon_egasi' and not mavjud
            and not _dokon_hamkorlikmi(request.user, baholanuvchi)):
        messages.error(request, "Faqat sizga tovar yetkazgan hamkorni baholay olasiz.")
        return redirect('reytinglar', user_id=baholanuvchi.id)

    Reyting.objects.update_or_create(
        baholovchi=request.user,
        baholanuvchi=baholanuvchi,
        defaults={'yulduz': yulduz, 'izoh': izoh},
    )
    messages.success(request, "Bahoyingiz saqlandi. Rahmat!")
    return redirect('reytinglar', user_id=baholanuvchi.id)


HUQUQIY_SANA = '4-noyabr, 2026'


def maxfiylik_view(request):
    """Maxfiylik siyosati — ochiq sahifa (mehmon ham ko'radi)."""
    return render(request, 'huquqiy/maxfiylik.html', {
        'yangilangan': HUQUQIY_SANA, 'aloqa': getattr(settings, 'SAVDOYIM_ALOQA', ''),
        'mehmon': not request.user.is_authenticated})


def shartlar_view(request):
    """Foydalanish shartlari — ochiq sahifa."""
    return render(request, 'huquqiy/shartlar.html', {
        'yangilangan': HUQUQIY_SANA, 'mehmon': not request.user.is_authenticated})


_EKSPORTSIZ = {'password', 'groups', 'user_permissions', 'is_superuser', 'is_staff'}


def _obyekt_dict(obj):
    from django.forms.models import model_to_dict
    d = model_to_dict(obj)
    return {k: (str(v) if v is not None and not isinstance(v, (int, float, bool, str, list)) else v)
            for k, v in d.items() if k not in _EKSPORTSIZ}


@login_required
def malumotlarim_eksport(request):
    """Foydalanuvchi o'zi haqidagi shaxsiy ma'lumotlarni JSON fayl qilib yuklab oladi (huquq: ko'rish/olish)."""
    from django.http import HttpResponse
    user = request.user
    natija = {'eksport_vaqti': timezone.now().isoformat(), 'hisob': _obyekt_dict(user), 'profillar': {}}
    for nom in ('dokon_profil', 'sotuvchi_profil', 'distribyutor_profil', 'zavod_profil',
                'yetkazuvchi_profil', 'mijoz_profil'):
        p = getattr(user, nom, None) if hasattr(user, nom) else None
        if p is not None:
            natija['profillar'][nom] = _obyekt_dict(p)
    natija['mijoz_buyurtmalari'] = [_obyekt_dict(b) for b in user.mijoz_buyurtmalar.all()[:1000]]
    natija['sharhlar'] = [_obyekt_dict(s) for s in user.mahsulot_sharhlari.all()[:1000]]
    natija['bildirishnomalar'] = list(user.bildirishnomalar.order_by('-yaratilgan')
                                      .values('matn', 'havola', 'yaratilgan')[:500])
    javob = HttpResponse(json.dumps(natija, ensure_ascii=False, indent=2, default=str),
                         content_type='application/json; charset=utf-8')
    javob['Content-Disposition'] = f'attachment; filename="savdoyim-{user.username}.json"'
    return javob


@login_required
@require_POST
def ochirish_sorovi(request):
    """Hisob va shaxsiy ma'lumotlarni o'chirish so'rovi (yoki bekor qilish). Admin ko'rib chiqadi —
    savdo/hisob-kitob hujjatlari qonun talabi bilan saqlanishi mumkin, shuning uchun avtomatik o'chirilmaydi."""
    user = request.user
    if request.POST.get('bekor') == '1':
        CustomUser.objects.filter(id=user.id).update(ochirish_sorovi=None)
        messages.success(request, "Hisobni o'chirish so'rovingiz bekor qilindi.")
        return redirect('settings')
    if not user.ochirish_sorovi:
        CustomUser.objects.filter(id=user.id).update(ochirish_sorovi=timezone.now())
        for admin in CustomUser.objects.filter(is_staff=True, is_active=True):
            Bildirishnoma.yubor(admin, f"Hisobni o'chirish so'rovi: {user.username} ({user.get_rol_display() or 'rolsiz'})",
                                havola=reverse('admin:users_customuser_change', args=[user.id]))
    messages.success(request, "So'rovingiz qabul qilindi — administrator ko'rib chiqadi va siz bilan bog'lanadi.")
    return redirect('settings')


def about_view(request):
    """Biz haqimizda — ochiq sahifa (login shart emas)."""
    return render(request, 'about.html')


# ═══════════════════════════════════════════════
#  PWA — telefonga o'rnatiladigan ilova + offline
# ═══════════════════════════════════════════════
_PWA_MANIFEST = {
    "name": "Savdoyim", "short_name": "Savdoyim",
    "description": "Do'kon boshqaruv tizimi",
    "start_url": "/", "scope": "/", "display": "standalone",
    "orientation": "portrait", "background_color": "#ffffff", "theme_color": "#f07c1e",
    "icons": [
        {"src": "/static/logo2.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
        {"src": "/static/logo3.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    ],
}

_PWA_SW = """
// v3: OFLAYN KASSA. Faqat /checkout/kassa/ sahifasi (va unga kerakli CDN fayllar) keshlanadi —
// internet uzilsa kassir sotishda davom etadi, sotuvlar qurilmada navbatga yoziladi.
// Boshqa shaxsiy sahifalar (hisobot, qarzlar) KESHLANMAYDI. Tizimdan chiqilganda yoki login
// sahifasida kassa keshi o'chiriladi (boshqa odam shu qurilmada ko'rmasin).
const CACHE='savdoyim-v12';  // v12: kassada to'g'ridan-to'g'ri Payme
const KASSA_CACHE='savdoyim-kassa';
const CORE=['/static/i18n.js','/static/logod.png','/static/logol.png','/static/favicon.png','/static/logo_keng.png'];
const CDN=['cdnjs.cloudflare.com','fonts.googleapis.com','fonts.gstatic.com','unpkg.com','cdn.jsdelivr.net'];
// Aloqa yo'q sahifasi. Sabab aniq aytiladi: qurilmada internet yo'qmi (navigator.onLine)
// yoki server vaqtincha javob bermayaptimi (qayta ishga tushmoqda / o'chiq). Server qaytishi bilan
// sahifa o'zi yangilanadi. "Kassani ochish" faqat shu qurilmada kassa saqlangan bo'lsa ko'rinadi.
const OFFLINE_HTML=kassa=>`<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Aloqa yo&#39;q — Savdoyim</title><link rel=icon type=image/png href=/static/favicon.png>
<body style="margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;font-family:system-ui,sans-serif;background:#f6f7fb;color:#1f2937;text-align:center;padding:24px;box-sizing:border-box">
<div style="max-width:400px"><img src=/static/logo_keng.png alt=Savdoyim style="width:220px;max-width:70%;margin-bottom:18px">
<h2 id=sarlavha style="margin:0 0 8px">Server javob bermayapti</h2>
<p id=izoh style="color:#4b5563">Server qayta ishga tushayotgan yoki o&#39;chiq bo&#39;lishi mumkin. Javob berishi bilan sahifa o&#39;zi ochiladi.</p>
${kassa?`<p style="color:#4b5563">Kassa oflayn ishlaydi — sotuvlar saqlanadi va aloqa tiklanganda yuboriladi.</p><p><a href=/checkout/kassa/ style="display:inline-block;background:#f07c1e;color:#fff;padding:12px 22px;border-radius:12px;text-decoration:none;font-weight:700">Kassani ochish</a></p>`:''}
<p id=holat style="color:#9ca3af;font-size:13px">Qayta ulanilmoqda...</p>
<p><a href="" onclick="location.reload();return false" style="color:#f07c1e;font-weight:600">Qayta urinish</a></p></div>
<script>
(function(){
  function sabab(){
    if(!navigator.onLine){
      document.getElementById('sarlavha').textContent="Internet aloqasi yo'q";
      document.getElementById('izoh').textContent="Qurilmangiz internetga ulanmagan. Wi-Fi yoki mobil internetni tekshiring.";
    }
  }
  sabab(); window.addEventListener('offline', sabab); window.addEventListener('online', tekshir);
  var n=0;
  function tekshir(){
    n++; document.getElementById('holat').textContent='Qayta ulanilmoqda... ('+n+')';
    fetch('/healthz',{cache:'no-store'}).then(function(r){ if(r.ok) location.reload(); }).catch(function(){});
  }
  setInterval(tekshir, 3000);
})();
</script></body>`;
// Server qisqa uzilsa (runserver qayta yuklanishi, gunicorn restart) — darhol xato sahifasi emas, 2 marta qayta urinamiz
const tarmoqdan=(req,urinish=2)=>fetch(req).catch(err=>urinish>0
  ? new Promise(r=>setTimeout(r,1500)).then(()=>tarmoqdan(req,urinish-1))
  : Promise.reject(err));
const oflaynJavob=()=>caches.open(KASSA_CACHE).then(c=>c.match('/checkout/kassa/')).catch(()=>null)
  .then(k=>new Response(OFFLINE_HTML(!!k),{headers:{'Content-Type':'text/html; charset=utf-8'}}));
self.addEventListener('install',e=>{e.waitUntil(caches.open(CACHE).then(c=>c.addAll(CORE)).catch(()=>{}));self.skipWaiting();});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==CACHE&&k!==KASSA_CACHE).map(k=>caches.delete(k)))));self.clients.claim();});
self.addEventListener('message',e=>{ if(e.data==='kassa-tozala') caches.delete(KASSA_CACHE); });
self.addEventListener('fetch',e=>{
  const req=e.request; if(req.method!=='GET')return;
  const url=new URL(req.url);
  // Ikonka/shrift/kutubxona CDN'lari — keshdan, fonda yangilanadi
  if(url.origin!==location.origin){
    if(CDN.includes(url.hostname)){
      e.respondWith(caches.open(CACHE).then(c=>c.match(req).then(r=>{
        const f=fetch(req).then(res=>{ if(res&&(res.ok||res.type==='opaque')) c.put(req,res.clone()); return res; }).catch(()=>r);
        return r||f;
      })));
    }
    return;
  }
  // Statik/media: avval tarmoq (deploy'dan keyin eski JS/CSS qolib ketmasin), uzilsa — keshdan
  if(url.pathname.startsWith('/static/')||url.pathname.startsWith('/media/')){
    e.respondWith(fetch(req).then(res=>{if(res.ok){const cl=res.clone();caches.open(CACHE).then(c=>c.put(req,cl));}return res;})
      .catch(()=>caches.match(req)));
    return;
  }
  if(req.mode==='navigate'){
    // Kassa: avval tarmoq (eng yangi narx/qoldiq), uzilsa — oxirgi saqlangan kassa sahifasi
    if(url.pathname==='/checkout/kassa/'){
      e.respondWith(tarmoqdan(req,1).then(res=>{
        if(res.ok&&!res.redirected){ const cl=res.clone(); caches.open(KASSA_CACHE).then(c=>c.put('/checkout/kassa/',cl)); }
        return res;
      }).catch(()=>caches.open(KASSA_CACHE).then(c=>c.match('/checkout/kassa/')).then(r=>r||oflaynJavob())));
      return;
    }
    e.respondWith(tarmoqdan(req).catch(oflaynJavob));
  }
});
"""


def pwa_manifest(request):
    return JsonResponse(_PWA_MANIFEST, content_type='application/manifest+json')


def pwa_service_worker(request):
    from django.http import HttpResponse
    resp = HttpResponse(_PWA_SW, content_type='application/javascript')
    resp['Service-Worker-Allowed'] = '/'
    return resp


@login_required
def bildirishnomalar(request):
    """Ilova ichidagi bildirishnomalar — ochilganda o'qilgan deb belgilanadi."""
    royxat = list(request.user.bildirishnomalar.all()[:100])
    request.user.bildirishnomalar.filter(oqilgan=False).update(oqilgan=True)
    return render(request, 'bildirishnoma/royxat.html', {'bildirishnomalar': royxat})

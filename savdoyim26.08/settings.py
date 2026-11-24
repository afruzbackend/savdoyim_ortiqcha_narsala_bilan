import os
from pathlib import Path
import sys
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")

TOKENROUTER_API_KEY = os.getenv("TOKENROUTER_API_KEY")
# AI (hisobot yordamchisi) — TokenRouter OpenAI-mos endpoint.
#   AI_MODEL: .env da modelni tanlash. Kimi uchun masalan:
#             AI_MODEL=moonshotai/kimi-k2   (yoki TokenRouter bergan aniq nom)
#   Standart "auto:balance" — router eng mos modelni o'zi tanlaydi.
# Standart: Novita AI (Kimi K3 shu yerda). Boshqa provayderga o'tish uchun .env da o'zgartiring.
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.novita.ai/v3/openai")
AI_MODEL = os.getenv("AI_MODEL", "moonshotai/kimi-k3")
# API uslubi: "chat" — Novita/OpenAI/Moonshot; "responses" — TokenRouter.
AI_API = os.getenv("AI_API", "chat")

def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ('1', 'true', 'yes', 'on')


# `manage.py test` - test muhiti (production tekshiruvlari o'chadi)
RUNNING_TESTS = len(sys.argv) > 1 and sys.argv[1] == 'test'

# Zavod/distribyutor hisobi admin tasdiqlamaguncha ishlamaydi (users.middleware.TasdiqKutilmoqda).
# Testlarda o'chirilgan — mavjud testlar foydalanuvchini to'g'ridan-to'g'ri yaratadi.
TASDIQ_TALAB_QILINSIN = not RUNNING_TESTS

# Standart — PRODUCTION (xavfsiz). Lokal ishlab chiqishda .env da DJANGO_DEBUG=True qiling.
DEBUG = env_bool('DJANGO_DEBUG', False)
_DEV = DEBUG or RUNNING_TESTS

# Maxfiy kalit FAQAT .env dan. Productionda bo'lmasa — server ishga tushmaydi.
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '').strip()
if not SECRET_KEY:
    if not _DEV:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY .env da berilmagan. "
            "Lokal kompyuterda ishlayotgan bo'lsangiz .env fayliga DJANGO_DEBUG=True yozing. "
            "Serverda esa kalit yarating: "
            "python -c \"import secrets; print(secrets.token_urlsafe(50))\""
        )
    SECRET_KEY = 'dev-faqat-lokal-' + 'x' * 40

# Productionda .env da DJANGO_ALLOWED_HOSTS=domen.uz,www.domen.uz,IP ko'rinishida bering.
_hosts = os.environ.get('DJANGO_ALLOWED_HOSTS', '').strip()
ALLOWED_HOSTS = [h.strip() for h in _hosts.split(',') if h.strip()]
if not ALLOWED_HOSTS:
    if not _DEV:
        raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS .env da berilmagan (masalan: savdoyim.uz,www.savdoyim.uz).")
    ALLOWED_HOSTS = ['*']   # faqat lokal/telefon testi uchun
else:
    # Serverning o'zidan monitoring (curl http://127.0.0.1/healthz) uchun
    for _h in ('127.0.0.1', 'localhost'):
        if _h not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(_h)

# HTTPS orqali POST ishlashi uchun ishonchli manzillar (.env dan).
CSRF_TRUSTED_ORIGINS = [
    x.strip() for x in os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',') if x.strip()
]


def _mahalliy_iplar():
    import socket
    iplar = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            ip = info[4][0]
            if ':' not in ip and not ip.startswith('127.'):
                iplar.add(ip)
    except Exception:
        pass
    return iplar


# Lokal (DEBUG) rejimda telefon testi uchun kompyuterning LAN IP'lari avtomatik qo'shiladi.
# Productionda qo'shilmaydi.
if DEBUG:
    for _ip in _mahalliy_iplar():
        # Host sarlavhasi tekshiruvi `*` bilan o'chirilmasin: lokal IP'lar aniq qo'shiladi.
        if _ip not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(_ip)
        for _port in ('8000', '8010'):
            CSRF_TRUSTED_ORIGINS.append(f'https://{_ip}:{_port}')
            CSRF_TRUSTED_ORIGINS.append(f'http://{_ip}:{_port}')

# Server nginx/proxy orqasida bo'lsa True: mijoz IP'si X-Forwarded-For'ning OXIRGI
# (proxy qo'shgan) qiymatidan olinadi. Proxy yo'q bo'lsa False — aks holda IP soxtalashtiriladi.
TRUST_X_FORWARDED_FOR = env_bool('TRUST_X_FORWARDED_FOR', False)

# Telegram bot tokeni (.env dan)
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
# Bot username (@siz) — "Botni ulash" havolasi uchun. Bo'sh bo'lsa Telegram getMe'dan olinadi.
TELEGRAM_BOT_USERNAME = os.environ.get('TELEGRAM_BOT_USERNAME', '').strip().lstrip('@')

# Server (runserver) ishga tushganda Telegram bot ham avtomatik fon oqimida ishga tushsin.
# O'chirish uchun .env da: RUN_BOT_WITH_SERVER=False
RUN_BOT_WITH_SERVER = env_bool('RUN_BOT_WITH_SERVER', True)

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'rest_framework.authtoken',
    'corsheaders',
    'users.apps.UsersConfig',
    'dokon.apps.DokonConfig',
    'mahsulot.apps.MahsulotConfig',
    'buyurtma.apps.BuyurtmaConfig',
    'kassa.apps.KassaConfig',
    'soliq.apps.SoliqConfig',
    'chat.apps.ChatConfig',
    'yetkazib_beruvchi',
    'api.apps.ApiConfig',
    'taminot.apps.TaminotConfig',
    'obuna.apps.ObunaConfig',
]

MIDDLEWARE = [
    # Django admin internetdan yopiq — faqat serverning o'zidan (SSH tunnel). ENG BIRINCHI turadi.
    'users.middleware.AdminFaqatIchkidan',
    'django.middleware.security.SecurityMiddleware',
    # Juda katta so'rovni (fayl) Django o'qishidan oldin rad etish
    'users.middleware.YuklamaChegarasi',
    # WhiteNoise — statik fayllarni (logo, i18n.js) DEBUG=False da ham xizmat qiladi
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    # O'zini zavod/distribyutor qilib ro'yxatdan o'tkazgan, hali tasdiqlanmagan hisob —
    # faqat kutish sahifasi (testlarda o'chirilgan: TASDIQ_TALAB_QILINSIN).
    'users.middleware.TasdiqKutilmoqda',
    # Do'kon egasi obunani boshlamaguncha (tarif + karta) faqat obuna oynasini ko'radi
    'obuna.middleware.ObunaTanlash',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'users.middleware.XavfsizlikSarlavhalari',
]

ROOT_URLCONF = 'urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'users.context_processors.bildirishnoma_soni',
                'obuna.context_processors.obuna_holat',
            ],
        },
    },
]

WSGI_APPLICATION = 'wsgi.application'

# Maxfiylik siyosatidagi aloqa (email/telefon). Bo'sh bo'lsa — sahifa Sozlamalardagi so'rovga yo'naltiradi.
SAVDOYIM_ALOQA = os.environ.get('SAVDOYIM_ALOQA', '').strip()

# Onlayn to'lov (Payme, Click, TezCheck). 1-bosqichda (pilot) o'chiq: to'lovlar qo'lda yoziladi (naqd, o'tkazma,
# nasiya). True bo'lsa — distribyutor kalitlarni kiritadi, do'kon qarzini onlayn to'laydi. Kod va ma'lumot saqlanadi.
ONLAYN_TOLOV = env_bool('ONLAYN_TOLOV', False)

# SaaS obuna to'lovi — PLATFORMANING (Savdoyim) TezCheck kassasi. Do'konlar oylik obunani shu kassaga to'laydi.
# Berilmasa obuna sahifasi "to'lov hali ulanmagan" deydi (admin paneldan muddatni qo'lda uzaytirish mumkin).
SAAS_TEZCHECK_API_KALIT = os.environ.get('SAAS_TEZCHECK_API_KALIT', '').strip()
SAAS_TEZCHECK_KASSA_KODI = os.environ.get('SAAS_TEZCHECK_KASSA_KODI', '').strip()
SAAS_TEZCHECK_WEBHOOK_SIR = os.environ.get('SAAS_TEZCHECK_WEBHOOK_SIR', '').strip()
SAAS_TEZCHECK_SINOV = env_bool('SAAS_TEZCHECK_SINOV', False)   # True — sinov (test) to'lovlari ham qabul qilinadi

# Kartani bog'lash va har oy avtomatik yechish — Payme Subscribe API (Payme Business'da alohida kassa:
# ID va kalit). SINOV=True — checkout.test.paycom.uz (test kartalar, SMS kod 666666).
PAYME_SUBSCRIBE_ID = os.environ.get('PAYME_SUBSCRIBE_ID', '').strip()
PAYME_SUBSCRIBE_KALIT = os.environ.get('PAYME_SUBSCRIBE_KALIT', '').strip()
PAYME_SUBSCRIBE_SINOV = env_bool('PAYME_SUBSCRIBE_SINOV', False)
PAYME_SUBSCRIBE_ACCOUNT = os.environ.get('PAYME_SUBSCRIBE_ACCOUNT', 'order_id').strip() or 'order_id'
# Do'kon egasi kirganda tarif tanlash (va karta bog'lash) majburiy. Testlarda o'chiq — mavjud testlar
# do'konni "tanlangan" holda oladi; obuna testlari buni o'zi yoqadi.
OBUNA_MAJBURIY = env_bool('OBUNA_MAJBURIY', True) and not RUNNING_TESTS

# To'lov kalitlari bazada shifrlanadi (users/shifr.py). Berilmasa SECRET_KEY'dan hosil qilinadi — production'da
# alohida bering: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Almashtirishda eskisini MAYDON_SHIFR_ESKI ga yozing (vergul bilan), aks holda saqlangan kalitlar o'qilmaydi.
MAYDON_SHIFR_KALITI = os.environ.get('MAYDON_SHIFR_KALITI', '').strip()
MAYDON_SHIFR_ESKI = os.environ.get('MAYDON_SHIFR_ESKI', '').strip()

# DB_ENGINE=postgres bo'lsa PostgreSQL, aks holda SQLite.
if os.environ.get('DB_ENGINE', 'sqlite').strip().lower() in ('postgres', 'postgresql'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('DB_NAME', 'savdoyim1'),
            'USER': os.environ.get('DB_USER', 'postgres'),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', 'localhost'),
            'PORT': os.environ.get('DB_PORT', '5432'),
            # Ulanish har so'rovda qayta ochilmaydi (PostgreSQL'da har ulanish — alohida jarayon,
            # ochish ~5-20 ms va CPU). 60 s qayta ishlatiladi; uzilgan bo'lsa — tekshirib yangilanadi.
            'CONN_MAX_AGE': int(os.environ.get('DB_CONN_MAX_AGE', 60)),
            'CONN_HEALTH_CHECKS': True,
            # Osilib qolgan og'ir so'rov bazani bloklab qo'ymasin (30 s dan keyin to'xtatiladi).
            # Migratsiya uchun deploy skriptlari DB_STATEMENT_TIMEOUT=0 beradi (cheklovsiz).
            'OPTIONS': {'options': f"-c statement_timeout={int(os.environ.get('DB_STATEMENT_TIMEOUT', 30000))}"},
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_USER_MODEL = 'users.CustomUser'

# Parol xavfsizligi — zaif parolларni (masalan "123", "parol") taqiqlaydi.
# Pul va shaxsiy ma'lumot bo'lgani uchun majburiy.
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
     'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Guest (mehmon) tizimga kirmagan foydalanuvchi cheklangan amal (buyurtma, sharh, ...)
# bajarmoqchi bo'lsa — login sahifasiga yo'naltiriladi (?next=... bilan qaytadi).
LOGIN_URL = 'login'

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'api.auth.MuddatliToken',       # TokenAuthentication + muddat (API_TOKEN_KUN)
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '120/min',
        'user': '600/min',
        'login': '10/min',
    },
    # Proxy (nginx) orqasida mijoz IP'sini to'g'ri aniqlash uchun
    'NUM_PROXIES': 1 if TRUST_X_FORWARDED_FOR else 0,
    # Xato javoblari yagona formatda: {"success": false, "error": "...", ...}
    'EXCEPTION_HANDLER': 'users.xatolar.drf_xato',
}

# API tokeni shuncha kundan keyin eskiradi (yo'qolgan/sotilgan telefonda token abadiy ishlab qolmasin).
# Muddat tugasa ilova qayta login so'raydi.
API_TOKEN_KUN = int(os.environ.get('API_TOKEN_KUN', 30))

# CSRF xatosida tushunarli sahifa (yoki AJAX uchun JSON), Django'ning inglizcha sahifasi emas
CSRF_FAILURE_VIEW = 'users.xatolar.csrf_failure'

# ── So'rov / yuklama chegaralari ──
MAX_SOROV_HAJMI = 15 * 1024 * 1024            # 15 MB — rasm/Excel uchun yetarli (nginx bilan bir xil)
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # fayl bo'lmagan POST tanasi (JSON) uchun
DATA_UPLOAD_MAX_NUMBER_FIELDS = 20000          # inventarizatsiya: har mahsulotga 2 maydon (bo'shlari yuborilmaydi)
FILE_UPLOAD_PERMISSIONS = 0o644

# CORS: standart — YOPIQ (faqat bir xil origin). Flutter ilova dart:http orqali ishlaydi va CORS
# tekshiruvidan o'tmaydi, shuning uchun unga ochiq CORS kerak emas. Brauzerdan boshqa domendan
# API chaqirish kerak bo'lsa — .env CORS_ALLOWED_ORIGINS (vergul bilan) yoki ongli ravishda
# CORS_ALLOW_ALL=True (tavsiya etilmaydi: cookie'li sessiyani begona sayt o'qiy oladi).
CORS_ALLOW_ALL_ORIGINS = env_bool('CORS_ALLOW_ALL', False) and not _DEV
CORS_ALLOWED_ORIGINS = [
    x.strip() for x in os.environ.get('CORS_ALLOWED_ORIGINS', '').split(',') if x.strip()
]
if DEBUG:
    # Lokal telefon/kompyuter testi: LAN IP'lari o'z-o'zidan ruxsat etiladi (productionga ta'sir qilmaydi).
    for _ip in _mahalliy_iplar():
        for _port in ('8000', '8010'):
            for _sxema in ('http', 'https'):
                _origin = f'{_sxema}://{_ip}:{_port}'
                if _origin not in CORS_ALLOWED_ORIGINS:
                    CORS_ALLOWED_ORIGINS.append(_origin)
CORS_ALLOW_CREDENTIALS = False

# Kesh: login/kod cheklovlari barcha gunicorn worker'larda umumiy bo'lishi uchun.
# REDIS_URL bo'lsa Redis, aks holda fayl kesh (bitta serverda umumiy). Testda — xotira.
if RUNNING_TESTS:
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
elif os.environ.get('REDIS_URL'):
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.redis.RedisCache',
                          'LOCATION': os.environ['REDIS_URL']}}
else:
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
                          'LOCATION': BASE_DIR / '.cache',
                          # Standart 300 — hujumchi keraksiz yozuvlar bilan login/kod
                          # hisoblagichlarini "siqib chiqarmasin"
                          'OPTIONS': {'MAX_ENTRIES': 200000, 'CULL_FREQUENCY': 10}}}

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
# Serverda nginx o'qiy oladigan alohida papka (.env STATIC_ROOT=/srv/savdoyim/static)
STATIC_ROOT = Path(os.environ.get('STATIC_ROOT') or (BASE_DIR / 'staticfiles'))

# WhiteNoise: statik fayllarni siqib xizmat qiladi (manifestsiz — deploy'da xato bermaydi)
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'},
}
# Statik fayllar (i18n.js, CSS) o'zgarganda brauzer tez yangilashi uchun qisqa kesh.
# (Manifest o'rniga — DEBUG=True dev'ni buzmaydi.)
WHITENOISE_MAX_AGE = 60
# Lokal kompyuterda DEBUG=False bilan ishlaganda collectstatic qilinmagan bo'lsa ham statik fayllar berilsin
WHITENOISE_USE_FINDERS = env_bool('WHITENOISE_USE_FINDERS', DEBUG)

# Xato hisobotida (debug sahifa, admin email) maxfiy qiymatlar yashirilsin — Django standarti
# SMTP_PAROL kabi o'zbekcha nomlarni tanimaydi
DEFAULT_EXCEPTION_REPORTER_FILTER = 'users.xatolar.MaxfiyFiltr'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# ═════════════════════════════════════════════
# PRODUCTION XAVFSIZLIGI — faqat DEBUG=False bo'lganda yoqiladi
# (lokal/telefon testiga xalaqit bermaydi)
# ═════════════════════════════════════════════
if not _DEV:
    # HTTPS orqasidagi proxy (nginx/PaaS) HTTPS'ni to'g'ri aniqlashi uchun
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    # Cookie'lar faqat HTTPS orqali (sniffing'dan himoya)
    SESSION_COOKIE_SECURE = env_bool('SECURE_COOKIES', True)
    CSRF_COOKIE_SECURE = env_bool('SECURE_COOKIES', True)
    # Brauzer himoyasi
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = 'DENY'
    # HTTP -> HTTPS yo'naltirish (server HTTPS bo'lsa). HTTPS yo'q bo'lsa .env:
    #   SECURE_SSL_REDIRECT=False  qo'ying (aks holda sayt ochilmaydi)
    SECURE_SSL_REDIRECT = env_bool('SECURE_SSL_REDIRECT', True)
    # Lokal monitoring (curl http://127.0.0.1/healthz) HTTPS'ga yo'naltirilmasin
    SECURE_REDIRECT_EXEMPT = [r'^healthz$']
    # HSTS — brauzerga "doim HTTPS ishlat" deydi (faqat HTTPS ishlaganда yoqing)
    # Standart YOQIQ: sarlavha faqat HTTPS javobida yuboriladi, HTTPS hali ulanmagan serverda ta'sir qilmaydi.
    # O'chirish: ENABLE_HSTS=False
    if env_bool('ENABLE_HSTS', True):
        SECURE_HSTS_SECONDS = 31536000
        # Subdomenlarga ham qo'llash (va brauzerlarning preload ro'yxati) — alohida: HTTPS'siz bitta subdomen
        # bo'lsa, u bir yilga ochilmay qoladi. Barcha subdomenlar HTTPS'da bo'lsa: HSTS_SUBDOMENLAR=True
        SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_PRELOAD = env_bool('HSTS_SUBDOMENLAR', False)
    # Sessiya 7 kun (standart 2 hafta o'rniga)
    SESSION_COOKIE_AGE = 7 * 24 * 3600
    # Admin manzili standart 'admin/' qolsa — ogohlantiramiz (bot'lar aynan shuni qidiradi)
    if os.environ.get('ADMIN_URL', 'admin/').strip('/') == 'admin':
        import warnings
        warnings.warn("ADMIN_URL standart 'admin/' — .env da tasodifiy manzil bering "
                      "(masalan ADMIN_URL=boshqaruv-7f3k2/).", RuntimeWarning)

# Har doim (DEBUG'da ham). Django standarti 'same-origin' boshqa saytlarga Referer yubormaydi —
# OpenStreetMap esa Referer'siz xarita so'rovlarini 403 bilan bloklaydi ("osm.wiki/Blocked").
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# ── Har doim yoqilgan (DEBUG'da ham) brauzer himoyasi ──
# DEBUG'da o'chirib qo'yilsa, lokal tarmoqdagi begona qurilma saytni iframe'ga solib
# clickjacking qilishi mumkin edi (telefon testi LAN orqali ishlaydi).
X_FRAME_OPTIONS = 'DENY'
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin'
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False   # JS fetch ba'zi sahifalarda token'ni cookie'dan o'qiydi

# Content-Security-Policy — XSS'ga qarshi ikkinchi himoya qatlami: skript/uslub/shrift faqat o'z sayt va
# ishlatiladigan CDN'lardan (ular SRI bilan), ma'lumot faqat o'z saytga va xarita xizmatlariga yuboriladi,
# formalar faqat o'z saytga va to'lov tizimlariga (Payme/Click) ketadi, sayt begona iframe'ga joylanmaydi.
# Inline skriptlar ko'p (onclick=...) — shuning uchun 'unsafe-inline'; begona domendan skript yuklab bo'lmaydi.
# Muammo bo'lsa .env: CSP=off
_CDN = 'https://cdnjs.cloudflare.com https://unpkg.com'
CONTENT_SECURITY_POLICY = '' if os.environ.get('CSP', '').strip().lower() == 'off' else '; '.join([
    "default-src 'self'",
    f"script-src 'self' 'unsafe-inline' {_CDN}",
    f"style-src 'self' 'unsafe-inline' {_CDN} https://fonts.googleapis.com",
    f"font-src 'self' data: {_CDN} https://fonts.gstatic.com",
    "img-src 'self' data: blob: https://cdnjs.cloudflare.com https://cdn.jsdelivr.net https://tile.openstreetmap.org "
    "https://*.tile.openstreetmap.org https://images.openfoodfacts.org https://static.openfoodfacts.org",
    "connect-src 'self' https://router.project-osrm.org https://nominatim.openstreetmap.org",
    "media-src 'self' blob:",
    "worker-src 'self' blob:",
    "manifest-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "frame-ancestors 'none'",
    "form-action 'self' https://checkout.paycom.uz https://checkout.test.paycom.uz https://my.click.uz "
    "https://tezcheck.uz https://*.tezcheck.uz",
])

LANGUAGE_CODE = 'uz'
TIME_ZONE = 'Asia/Tashkent'
USE_I18N = True
USE_TZ = True

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

MESSAGE_STORAGE = 'django.contrib.messages.storage.session.SessionStorage'

# ═════════════════════════════════════════════
# EMAIL (parolni tiklash kodi uchun) — #1
#
# Gmail "App Password" ko'p hisoblarda ishlamaydi ("Bu sozlama hisobingizda
# ishlamaydi"). Shuning uchun ISTALGAN SMTP provayder bilan ishlaydi.
#
#  ✅ ENG OSON YO'L — Brevo (bepul, kuniga 300 email):
#     1) https://www.brevo.com da ro'yxatdan o'ting
#     2) Chapdagi menyu -> "SMTP & API" -> "SMTP" bo'limi
#     3) U yerdagi ma'lumotlarni pastdagi 4 qatorga qo'ying:
#          SMTP_HOST  = "smtp-relay.brevo.com"
#          SMTP_LOGIN = "...@smtp-brevo.com"   (Brevo bergan login)
#          SMTP_PAROL = "xxxxxxxxxxxxx"         (Brevo "SMTP key")
#          SMTP_FROM  = "sizning@email.com"     (Brevo'da tasdiqlangan yuboruvchi)
#     4) Serverni QAYTA ISHGA TUSHIRING (Ctrl+C -> python manage.py runserver)
#
#  (Gmail app password ishlagan bo'lsa: SMTP_HOST="smtp.gmail.com",
#   SMTP_LOGIN va SMTP_FROM = gmail manzilingiz, SMTP_PAROL = 16 belgili parol.)
#
#  SMTP_PAROL bo'sh bo'lsa -> kod EMAILGA BORMAYDI, faqat terminalga chiqadi (test).
# ═════════════════════════════════════════════

# SMTP ma'lumotlari .env faylidan olinadi (git'ga tushmaydi).
# Diqqat: parol settings nomida saqlanmaydi (DEBUG xato sahifasida ko'rinib qolmasligi uchun).
EMAIL_HOST = os.environ.get('EMAIL_HOST', os.environ.get('SMTP_HOST', 'smtp-relay.brevo.com'))
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', os.environ.get('SMTP_LOGIN', ''))
EMAIL_HOST_PASSWORD = (os.environ.get('EMAIL_HOST_PASSWORD', '') or os.environ.get('SMTP_PAROL', '')).replace(' ', '')
_email_from = (os.environ.get('EMAIL_FROM') or os.environ.get('SMTP_FROM') or EMAIL_HOST_USER
               or 'noreply@savdoyim.local')

# Parol bor -> haqiqiy SMTP; yo'q -> konsol (faqat lokal test rejimi).
# Productionda konsol rejimi kodlarni hech qachon ekranga chiqarmaydi (users/views.py: test_rejimi()).
if EMAIL_HOST_PASSWORD:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# Yuboruvchi "Savdoyim" nomi bilan ko'rinadi
DEFAULT_FROM_EMAIL = 'Savdoyim <{}>'.format(_email_from)
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# Admin panel manzili (.env ADMIN_URL bilan o'zgartiring — taxmin qilinmasin)
ADMIN_URL = os.environ.get('ADMIN_URL', 'admin/').strip('/') + '/'
# Django admin INTERNETDAN YOPIQ (users.middleware.AdminFaqatIchkidan): tashqaridan 404.
# Kirish — SSH tunnel: ssh -L 8001:127.0.0.1:8001 savdoyim  ->  http://localhost:8001/<ADMIN_URL>
# (gunicorn shu port'ni faqat 127.0.0.1 da tinglaydi: deploy/gunicorn.conf.py, ADMIN_TUNNEL_PORT).
# Favqulodda internetdan ochish kerak bo'lsa: ADMIN_INTERNETDAN=True (tavsiya etilmaydi).
ADMIN_INTERNETDAN = env_bool('ADMIN_INTERNETDAN', False)
ADMIN_TUNNEL_PORT = os.environ.get('ADMIN_TUNNEL_PORT', '8001').strip()
if ADMIN_TUNNEL_PORT:
    for _h in ('localhost', '127.0.0.1'):
        CSRF_TRUSTED_ORIGINS.append(f'http://{_h}:{ADMIN_TUNNEL_PORT}')

# ═════════════════════════════════════════════
# LOGLAR
#   • konsol — gunicorn/systemd jurnaliga (journalctl -u savdoyim)
#   • logs/savdoyim.log — fayl (logrotate kunlik aylantiradi, 14 kun saqlanadi)
#   • logs/xavfsizlik.log — login xatolari, CSRF rad etilishi, ruxsatsiz urinishlar
# 500 xatoda foydalanuvchiga xato_id ko'rsatiladi — shu id bo'yicha log'dan qidiring:
#   grep XATO_ID logs/savdoyim.log
# ═════════════════════════════════════════════
LOG_DIR = Path(os.environ.get('LOG_DIR', BASE_DIR / 'logs'))
_LOG_FAYL = not RUNNING_TESTS and env_bool('LOG_FAYLGA', not DEBUG)
if _LOG_FAYL:
    LOG_DIR.mkdir(parents=True, exist_ok=True)

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'oddiy': {'format': '%(asctime)s %(levelname)s %(name)s: %(message)s'},
    },
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'oddiy'},
        **({
            # Bir nechta jarayon (gunicorn worker'lar, bot, timer) bitta faylga yozadi —
            # aylantirishni logrotate qiladi (deploy/logrotate-savdoyim), handler faqat kuzatadi.
            'fayl': {
                'class': 'logging.handlers.WatchedFileHandler', 'formatter': 'oddiy',
                'filename': str(LOG_DIR / 'savdoyim.log'), 'encoding': 'utf-8', 'delay': True,
            },
            'xavfsizlik_fayl': {
                'class': 'logging.handlers.WatchedFileHandler', 'formatter': 'oddiy',
                'filename': str(LOG_DIR / 'xavfsizlik.log'), 'encoding': 'utf-8', 'delay': True,
            },
        } if _LOG_FAYL else {}),
    },
    'root': {'handlers': ['console'] + (['fayl'] if _LOG_FAYL else []),
             'level': os.environ.get('LOG_LEVEL', 'WARNING')},
    'loggers': {
        # 500 traceback'larini handler500 (xato_id bilan) yozadi — ikki marta yozilmasin
        'django.request': {'level': 'ERROR', 'handlers': [], 'propagate': False},
        'django.security': {'level': 'WARNING', 'propagate': True,
                            'handlers': ['xavfsizlik_fayl'] if _LOG_FAYL else []},
        'savdoyim.xavfsizlik': {'level': 'WARNING', 'propagate': True,
                                'handlers': ['xavfsizlik_fayl'] if _LOG_FAYL else []},
    },
}

"""Umumiy middleware: so'rov hajmi chegarasi va qo'shimcha xavfsizlik sarlavhalari."""
from django.conf import settings


_LOOPBACK = ('127.0.0.1', '::1')
_PROXY_SARLAVHALAR = ('HTTP_X_FORWARDED_FOR', 'HTTP_X_REAL_IP', 'HTTP_CF_CONNECTING_IP', 'HTTP_FORWARDED')


def admin_ichkimi(request):
    """So'rov serverning O'ZIDAN (SSH tunnel) keldimi. Internetdan kelgan har bir so'rov nginx orqali
    o'tadi: nginx unix-soket orqali ulanadi (REMOTE_ADDR bo'sh) va har doim X-Forwarded-For/X-Real-IP
    qo'yadi — demak bu shartni tashqaridan soxtalashtirib bo'lmaydi (fail-closed)."""
    meta = request.META
    return meta.get('REMOTE_ADDR') in _LOOPBACK and not any(meta.get(s) for s in _PROXY_SARLAVHALAR)


class AdminFaqatIchkidan:
    """Django admin internetdan TO'LIQ yopiq: tashqaridan uning manzili (ADMIN_URL) oddiy 404 —
    skanerlar uni boshqa yo'q sahifalardan ajrata olmaydi. Kirish faqat serverning o'zidan, SSH tunnel
    orqali (deploy/aws/AWS.md → «Admin panel»). SSH tunnel shifrlangan, shuning uchun bunday so'rov
    HTTPS deb belgilanadi (aks holda SECURE_SSL_REDIRECT localhost'ni https'ga otib yuborardi).
    MIDDLEWARE ro'yxatida ENG BIRINCHI turishi kerak."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.prefiks = '/' + settings.ADMIN_URL.lstrip('/')

    def __call__(self, request):
        ichki = admin_ichkimi(request)
        request.admin_ichki = ichki or getattr(settings, 'ADMIN_INTERNETDAN', False)
        if request.path.startswith(self.prefiks) and not request.admin_ichki:
            from .xatolar import page_not_found
            return page_not_found(request)
        # Faqat admin va uning statik fayllari: boshqa yo'llarda (masalan lokal http://localhost:8000)
        # HTTPS deb belgilash CSRF Origin tekshiruvini buzadi (http Origin != kutilgan https).
        if (ichki and getattr(settings, 'SECURE_PROXY_SSL_HEADER', None)
                and request.path.startswith((self.prefiks, settings.STATIC_URL))):
            request.META[settings.SECURE_PROXY_SSL_HEADER[0]] = settings.SECURE_PROXY_SSL_HEADER[1]
        return self.get_response(request)


def karta_skaner_csp(javob):
    """Karta raqamini kamerada o'qish (static/js/karta_skaner.js, Tesseract OCR — qurilmaning O'ZIDA,
    rasm serverga yuborilmaydi) uchun shu sahifaning CSP'sini kengaytiradi: WebAssembly va jsDelivr'dan
    OCR yadrosi/til fayli. Boshqa sahifalarning CSP'si o'zgarmaydi."""
    csp = getattr(settings, 'CONTENT_SECURITY_POLICY', '')
    if csp:
        cdn = 'https://cdn.jsdelivr.net'
        csp = csp.replace("script-src 'self'", f"script-src 'self' 'wasm-unsafe-eval' {cdn}", 1)
        csp = csp.replace("connect-src 'self'", f"connect-src 'self' data: {cdn}", 1)   # wasm yadrosi data: URI
        javob.headers['Content-Security-Policy'] = csp
    return javob


class YuklamaChegarasi:
    """Juda katta so'rovni (masalan 500 MB "rasm") Django o'qishidan OLDIN rad etadi.
    nginx'dagi client_max_body_size bilan bir xil bo'lsin (deploy/nginx/savdoyim.conf)."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.chegara = getattr(settings, 'MAX_SOROV_HAJMI', 15 * 1024 * 1024)

    def __call__(self, request):
        try:
            hajm = int(request.META.get('CONTENT_LENGTH') or 0)
        except (TypeError, ValueError):
            hajm = 0
        if hajm > self.chegara:
            from .xatolar import _javob
            mb = self.chegara // (1024 * 1024)
            return _javob(request, 413, f"Fayl juda katta (ko'pi bilan {mb} MB).")
        return self.get_response(request)


class XavfsizlikSarlavhalari:
    """Brauzerga qo'shimcha himoya ko'rsatmalari.
    Kamera — barkod skaneri uchun, geolokatsiya — do'kon/yetkazish xaritasi uchun (faqat o'z sayt)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        resp = self.get_response(request)
        resp.headers.setdefault(
            'Permissions-Policy',
            'camera=(self), geolocation=(self), microphone=(), payment=(), usb=(), interest-cohort=()')
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        # CSP faqat HTML sahifalarga (JSON/rasmga ma'nosiz). sw.js'ga qo'yilmaydi: u CDN fayllarini
        # oflayn kassa uchun o'zi yuklab keshlaydi.
        csp = getattr(settings, 'CONTENT_SECURITY_POLICY', '')
        if csp and 'html' in resp.headers.get('Content-Type', ''):
            resp.headers.setdefault('Content-Security-Policy', csp)
        # Shaxsiy sahifalar (kassa, hisobot) umumiy proxy/CDN keshida saqlanmasin
        # Faqat allaqachon yuklangan foydalanuvchi (qo'shimcha DB so'rovi yo'q, baza
        # ishlamay qolganda ham bu yer yiqilmaydi)
        if getattr(getattr(request, '_cached_user', None), 'is_authenticated', False):
            resp.headers.setdefault('Cache-Control', 'private')
        return resp

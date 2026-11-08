"""Umumiy middleware: so'rov hajmi chegarasi va qo'shimcha xavfsizlik sarlavhalari."""
from django.conf import settings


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

"""Xato sahifalari va xatolarni boshqarish (handler400/403/404/500, CSRF, DRF).

Qoidalar:
  • /api/ va AJAX (fetch) so'rovlariga — doim JSON (JS sinmaydi, mobil ilova tushunadi).
  • Brauzerga — chiroyli HTML sahifa (templates/<kod>.html).
  • 500 da xato_id beriladi va log'ga traceback bilan yoziladi — foydalanuvchi shu kodni
    aytsa, `journalctl`/log'dan aniq topiladi. Ichki tafsilot hech qachon ko'rsatilmaydi.
  • Xato sahifasini chizish o'zi yiqilsa — oddiy matnli javob (ikkinchi xato yo'q).
"""
import logging
import re

from django.views.debug import SafeExceptionReporterFilter


class MaxfiyFiltr(SafeExceptionReporterFilter):
    """Xato hisobotida (debug sahifa, email) maxfiy qiymatlarni yashiradi. Django standarti
    'PAROL' (o'zbekcha parol), 'LOGIN', 'DSN' kabi nomlarni tanimaydi — SMTP_PAROL ochiq chiqardi."""
    hidden_settings = re.compile(
        'API|TOKEN|KEY|SECRET|PASS|PAROL|SIGNATURE|LOGIN|DSN|CREDENTIAL|SESSION|COOKIE|AUTH', flags=re.I)
import sys
import uuid

from django.http import HttpResponse, JsonResponse
from django.template import loader

log = logging.getLogger('savdoyim.xato')

XABARLAR = {
    400: "So'rov noto'g'ri.",
    403: "Ruxsat yo'q.",
    404: "Topilmadi.",
    429: "Juda ko'p so'rov. Birozdan keyin qayta urining.",
    500: "Serverda xatolik. Birozdan keyin qayta urinib ko'ring.",
}


def json_kerakmi(request):
    if request is None:
        return False
    if request.path.startswith('/api/'):
        return True
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return True
    accept = request.headers.get('Accept', '')
    return 'application/json' in accept and 'text/html' not in accept


def _javob(request, kod, xabar=None, shablon=None, kontekst=None):
    xabar = xabar or XABARLAR.get(kod, 'Xatolik')
    if json_kerakmi(request):
        data = {'success': False, 'status': 'error', 'error': xabar, 'message': xabar}
        if kontekst and kontekst.get('xato_id'):
            data['xato_id'] = kontekst['xato_id']
        return JsonResponse(data, status=kod)
    try:
        # request berilmaydi: kontekst protsessorlari (DB so'rovi) xato paytida yiqilmasin
        html = loader.get_template(shablon or f'{kod}.html').render(kontekst or {})
    except Exception:
        log.exception("Xato sahifasini chizib bo'lmadi (%s)", kod)
        return HttpResponse(xabar, status=kod, content_type='text/plain; charset=utf-8')
    return HttpResponse(html, status=kod)


def bad_request(request, exception=None):
    return _javob(request, 400)


def permission_denied(request, exception=None):
    return _javob(request, 403)


def page_not_found(request, exception=None):
    return _javob(request, 404)


def server_error(request):
    xato_id = uuid.uuid4().hex[:10].upper()
    # request.user ga tegmaymiz: baza ishlamayotgan bo'lsa sessiya so'rovi ham yiqiladi
    foyd = getattr(getattr(request, '_cached_user', None), 'pk', None)
    log.error("500 xato_id=%s %s %s user=%s", xato_id,
              getattr(request, 'method', '-'), getattr(request, 'path', '-'), foyd,
              exc_info=sys.exc_info()[0] is not None)
    return _javob(request, 500, kontekst={'xato_id': xato_id})


def csrf_failure(request, reason=''):
    """CSRF tekshiruvi o'tmadi — odatda sahifa eskirgan yoki cookie o'chirilgan."""
    log.warning("CSRF rad etildi: %s %s (%s)", request.method, request.path, reason)
    return _javob(request, 403, "Sahifa eskirgan — sahifani yangilab, qaytadan urining.",
                  shablon='csrf_xato.html')


def drf_xato(exc, context):
    """DRF javoblariga `error` va `success` maydonlarini qo'shadi (mobil/JS uchun yagona format).
    Kutilmagan istisno bo'lsa — None qaytaradi va Django handler500 (JSON) ishlaydi."""
    from rest_framework.views import exception_handler
    resp = exception_handler(exc, context)
    if resp is None:
        return None
    data = resp.data
    if isinstance(data, dict):
        if 'detail' in data and 'error' not in data:
            data['error'] = str(data['detail'])
        elif 'error' not in data:
            # Maydon xatolari: {"narx": ["..."]} -> birinchi xabar
            birinchi = next(iter(data.values()), '')
            if isinstance(birinchi, (list, tuple)) and birinchi:
                birinchi = birinchi[0]
            data['error'] = str(birinchi) or XABARLAR.get(resp.status_code, 'Xatolik')
        data.setdefault('success', False)
    elif isinstance(data, list):
        resp.data = {'success': False, 'error': str(data[0]) if data else 'Xatolik', 'errors': data}
    return resp


def healthz(request):
    """Monitoring uchun: server va baza ishlayaptimi. Ichki tafsilot bermaydi."""
    from django.db import connection
    try:
        with connection.cursor() as c:
            c.execute('SELECT 1')
        return JsonResponse({'status': 'ok'})
    except Exception:
        log.exception("healthz: baza javob bermadi")
        return JsonResponse({'status': 'error'}, status=503)

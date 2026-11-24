from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic import RedirectView
from django.views.static import serve
from users.views import home_redirect, pwa_manifest, pwa_service_worker
from users.xatolar import healthz
from taminot.urls import zavod_urlpatterns

_admin_asl_login = admin.site.login


def _admin_login(request, extra_context=None):
    """Admin login ham web/API/bot bilan umumiy brute-force hisoblagichi ostida."""
    if request.method != 'POST':
        return _admin_asl_login(request, extra_context)
    from django.http import HttpResponse
    from users.services import (client_ip, login_bloklangan, login_xato_qayd, login_tozala,
                                LOGIN_BLOK_DAQIQA)
    username = request.POST.get('username', '')
    ip = client_ip(request)
    if login_bloklangan(ip, username):
        return HttpResponse(f"Juda ko'p urinish. {LOGIN_BLOK_DAQIQA} daqiqadan keyin qayta urining.",
                            status=429, content_type='text/plain; charset=utf-8')
    javob = _admin_asl_login(request, extra_context)
    if request.user.is_authenticated and request.user.is_staff:
        login_tozala(ip, username)
    else:
        login_xato_qayd(ip, username)
    return javob


admin.site.login = _admin_login
admin.site.site_header = "Savdoyim boshqaruvi"
admin.site.site_title = "Savdoyim admin"
admin.site.index_title = "Boshqaruv paneli"

urlpatterns = [
    path('', home_redirect, name='home'),
    path('healthz', healthz, name='healthz'),
    # Brauzer va botlar /favicon.ico ni o'zi so'raydi — 404 jurnalni to'ldirmasin
    path('favicon.ico', RedirectView.as_view(url='/static/favicon.ico', permanent=True)),
    # PWA — root scope'да bo'lishi shart (offline + ilova o'rnatish)
    path('sw.js', pwa_service_worker, name='pwa_sw'),
    path('manifest.webmanifest', pwa_manifest, name='pwa_manifest'),
    path(settings.ADMIN_URL, admin.site.urls),
    path('delivery_person/', include('yetkazib_beruvchi.urls')),
    path('distribyutor/', include('yetkazib_beruvchi.urls')),
    # Zavod (ishlab chiqaruvchi) paneli va distribyutor ta'minoti (zavoddan buyurtma, kirim)
    path('zavod/', include(zavod_urlpatterns)),
    path('taminot/', include('taminot.urls')),
    path('user/', include('users.urls')),
    path('dokon/', include('dokon.urls')),
    path('product/', include('mahsulot.urls')),
    path('checkout/', include('kassa.urls')),
    path('tax/', include('soliq.urls')),
    path('order/', include('buyurtma.urls')),
    path('chat/', include('chat.urls')),
    path('api/', include('api.urls')),
    path('obuna/', include('obuna.urls')),
]

# Yuklangan media — faqat RASMLAR ochiq beriladi (mahsulot, logo, avatar, sharh).
# Boshqa fayllar (HTML, skript, distribyutor hujjatlari) ochiq berilmaydi: XSS va maxfiylik himoyasi.
_OCHIQ_RASM = ('.jpg', '.jpeg', '.png', '.webp', '.gif')


_YOPIQ_PAPKALAR = ('distribyutor_hujjatlar', 'zavod_hujjatlar')


def media_serve(request, path):
    import os
    import posixpath
    from urllib.parse import unquote
    from django.http import Http404
    # Avval yo'lni normallashtiramiz: '//', './', 'a/../', '\\', katta-kichik harf
    # orqali yopiq papka tekshiruvini aylanib o'tib bo'lmasin.
    toza = posixpath.normpath(unquote(path).replace('\\', '/')).lstrip('/')
    if toza in ('', '.') or toza.startswith('..') or '\x00' in toza:
        raise Http404()
    birinchi = toza.split('/', 1)[0].lower()
    ext = os.path.splitext(toza)[1].lower()
    if birinchi in _YOPIQ_PAPKALAR:
        if not (request.user.is_authenticated and request.user.is_staff):
            raise Http404()
    elif ext not in _OCHIQ_RASM:
        raise Http404()
    resp = serve(request, toza, document_root=settings.MEDIA_ROOT)
    resp['X-Content-Type-Options'] = 'nosniff'
    if birinchi in _YOPIQ_PAPKALAR:
        # Maxfiy hujjat hech qachon CDN/proxy keshiga tushmasin (Cloudflare!)
        resp['Cache-Control'] = 'private, no-store'
    else:
        resp['Cache-Control'] = 'public, max-age=86400'
    if ext not in _OCHIQ_RASM:
        resp['Content-Disposition'] = 'attachment'
    return resp


urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', media_serve),
]
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

# Xato sahifalari: brauzerga HTML (templates/<kod>.html), /api/ va AJAX'ga JSON.
handler400 = 'users.xatolar.bad_request'
handler403 = 'users.xatolar.permission_denied'
handler404 = 'users.xatolar.page_not_found'
handler500 = 'users.xatolar.server_error'

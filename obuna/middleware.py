"""Do'kon egasi obunani boshlamaguncha (tarif + karta + sinov/to'lov) faqat obuna oynasini ko'radi.
Eski hisoblar ham — keyingi kirishda shu oynadan o'tadi."""
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect

OCHIQ = ('/obuna/', '/static/', '/media/', '/user/logout/', '/user/about/', '/user/maxfiylik/',
         '/user/shartlar/', '/sw.js', '/manifest.webmanifest', '/healthz', '/favicon')


class ObunaTanlash:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if (user is not None and user.is_authenticated and getattr(user, 'rol', None) == 'dokon_egasi'
                and not request.path.startswith(OCHIQ + ('/' + settings.ADMIN_URL,))):
            from users.models import DokonEgasiProfil
            from .services import majburiymi, tanlash_kerakmi
            try:
                dokon = user.dokon_profil
            except DokonEgasiProfil.DoesNotExist:
                dokon = None
            if dokon is not None and tanlash_kerakmi(dokon):
                if request.path.startswith('/api/') or 'application/json' in request.headers.get('Accept', ''):
                    return JsonResponse({'success': False, 'error': "Avval obuna tarifini tanlang (/obuna/boshlash/).",
                                         'obuna_tanlash': True}, status=402)
                return redirect('obuna_boshlash')
            # Tarifdan keyin — boshlang'ich sozlash (karta, Telegram bot, vaqtlar). Faqat sahifa ochilganda
            # (GET, HTML): API, AJAX va formalar to'xtatilmaydi. Har qadamni o'tkazib yuborsa bo'ladi.
            if (dokon is not None and not dokon.sozlash_tugadi and majburiymi() and request.method == 'GET'
                    and not request.path.startswith(('/api/', '/dokon/boshlash/'))
                    and 'application/json' not in request.headers.get('Accept', '')
                    and request.headers.get('X-Requested-With') != 'XMLHttpRequest'):
                return redirect('dokon_boshlash')
        return self.get_response(request)

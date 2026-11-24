"""Do'kon egasi obunani boshlamaguncha (tarif + karta + sinov/to'lov) faqat obuna oynasini ko'radi.
Eski hisoblar ham — keyingi kirishda shu oynadan o'tadi.

Ishlash tezligi: bu middleware HAR so'rovda ishlaydi, shuning uchun holat keshda
(`obuna.services.holat_kaliti`) saqlanadi. Kesh sovuq bo'lgandagina 2 ta so'rov ketadi.
"""
from django.conf import settings
from django.core.cache import cache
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
            from .services import holat_kaliti, holat_keshla, majburiymi, tanlash_kerakmi

            dokon_id = request.session.get('dokon_id')
            if dokon_id is None:
                # Sessiyada do'kon id'si yo'q — bir marta aniqlanadi va sessiyaga yoziladi
                # (keyingi so'rovlarda qo'shimcha JOIN bo'lmaydi).
                from users.models import DokonEgasiProfil
                dokon_id = (DokonEgasiProfil.objects.filter(foydalanuvchi_id=user.pk)
                            .values_list('id', flat=True).first())
                if dokon_id is None:
                    return self.get_response(request)
                request.session['dokon_id'] = dokon_id

            holat = cache.get(holat_kaliti(dokon_id))
            # "Sozlash tugadi" holati keshlanadi, LEKIN tugamagan holat har safar bazadan
            # tekshiriladi: tugatish `.update()` bilan ham yozilishi mumkin (signallar ishlamaydi)
            # va 180 soniya davomida foydalanuvchini sozlash sahifasiga qaytarib yubormasligi kerak.
            # Do'konlar ko'pchiligi sozlashni tugatgan — ular uchun qo'shimcha so'rov ketmaydi.
            if holat is None or not holat['sozlash_tugadi']:
                from users.models import DokonEgasiProfil
                dokon = (DokonEgasiProfil.objects.filter(pk=dokon_id)
                         .only('id', 'sozlash_tugadi').first())
                if dokon is None:                      # do'kon o'chirilgan — eski sessiya tozalanadi
                    request.session.pop('dokon_id', None)
                    return self.get_response(request)
                holat = holat_keshla(dokon_id, tanlash_kerakmi(dokon), dokon.sozlash_tugadi)

            if holat['tanlash']:
                if request.path.startswith('/api/') or 'application/json' in request.headers.get('Accept', ''):
                    return JsonResponse({'success': False, 'error': "Avval obuna tarifini tanlang (/obuna/boshlash/).",
                                         'obuna_tanlash': True}, status=402)
                return redirect('obuna_boshlash')
            # Tarifdan keyin — boshlang'ich sozlash (karta, Telegram bot, vaqtlar). Faqat sahifa ochilganda
            # (GET, HTML): API, AJAX va formalar to'xtatilmaydi. Har qadamni o'tkazib yuborsa bo'ladi.
            if (not holat['sozlash_tugadi'] and majburiymi() and request.method == 'GET'
                    and not request.path.startswith(('/api/', '/dokon/boshlash/'))
                    and 'application/json' not in request.headers.get('Accept', '')
                    and request.headers.get('X-Requested-With') != 'XMLHttpRequest'):
                return redirect('dokon_boshlash')
        return self.get_response(request)

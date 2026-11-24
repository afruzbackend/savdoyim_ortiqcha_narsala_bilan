import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.utils import timezone
from datetime import timedelta

from users.models import DokonEgasiProfil
from users.services import ServiceError, _oshir
from . import payme, services
from .models import ObunaTolov, Tarif


def _egasi_dokoni(user):
    if getattr(user, 'rol', None) != 'dokon_egasi':
        return None
    try:
        return user.dokon_profil
    except DokonEgasiProfil.DoesNotExist:
        return None


def _payme_ctx():
    return {'payme_ulangan': payme.ulanganmi()}


def _tarif_ol(qiymat):
    qiymat = str(qiymat or '')
    return Tarif.objects.filter(id=int(qiymat), faol=True).first() if qiymat.isdigit() else None


def _tezcheck_yonaltir(request, dokon, tarif, oylar, provayder=''):
    try:
        url = services.tolov_yarat(dokon, tarif, oylar, request.user,
                                   qaytish_asos=request.build_absolute_uri(reverse('obuna')), provayder=provayder)
    except ServiceError as e:
        messages.error(request, str(e))
        return None
    return redirect(url)


# ─────────────────────────── Birinchi kirish: 3 qadam ───────────────────────────

@login_required
def obuna_boshlash(request):
    """1) tarif  2) karta + avto-yechishga rozilik  3) 30 kun bepul yoki hozir to'lash."""
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('home')
    obuna = services.obuna_ol(dokon)
    if obuna.boshlandi:
        return redirect('obuna')
    tarif = _tarif_ol(request.session.get('ob_tarif'))

    if request.method == 'POST':
        amal = request.POST.get('amal', '')
        if amal == 'tarif':
            tarif = _tarif_ol(request.POST.get('tarif'))
            if tarif:
                request.session['ob_tarif'] = tarif.id
            return redirect('obuna_boshlash')
        if amal == 'tarif_ozgartir':
            request.session.pop('ob_tarif', None)
            return redirect('obuna_boshlash')
        if not tarif:
            return redirect('obuna_boshlash')
        karta_kerak = payme.ulanganmi() and not obuna.karta_bor
        if amal == 'sinov':
            if karta_kerak:
                messages.error(request, "Avval kartani bog'lang.")
                return redirect('obuna_boshlash')
            if not payme.ulanganmi() and request.POST.get('rozilik') != '1':
                messages.error(request, "Shartlarga rozilikni belgilang.")
                return redirect('obuna_boshlash')
            services.sinovni_boshla(dokon, tarif)
            request.session.pop('ob_tarif', None)
            messages.success(request, f"🎉 {tarif.nomi} tarifi 30 kun bepul! Sinov tugagach "
                                      + ("bog'langan kartadan avtomatik yechiladi." if obuna.karta_bor else "to'lov so'raladi."))
            return redirect('home')
        if amal == 'karta_tola':
            try:
                services.kartadan_tola(dokon, tarif, 1, request.user)
            except ServiceError as e:
                messages.error(request, str(e))
                return redirect('obuna_boshlash')
            request.session.pop('ob_tarif', None)
            messages.success(request, f"✅ To'lov qabul qilindi: {tarif.nomi}, 1 oy.")
            return redirect('home')
        if amal in ('payme', 'boshqa'):
            if karta_kerak:
                messages.error(request, "Avval kartani bog'lang.")
                return redirect('obuna_boshlash')
            javob = _tezcheck_yonaltir(request, dokon, tarif, 1, provayder='payme' if amal == 'payme' else '')
            return javob or redirect('obuna_boshlash')
        return redirect('obuna_boshlash')

    if not tarif:
        qadam = 1
    elif payme.ulanganmi() and not obuna.karta_bor:
        qadam = 2
    else:
        qadam = 3
    return render(request, 'obuna/boshlash.html', {
        'qadam': qadam, 'tarif': tarif, 'obuna': obuna,
        'tariflar': Tarif.objects.filter(faol=True),
        'sinov_kun': services.SINOV_KUNLARI,
        'tolov_ulangan': services.tolov_ulanganmi(),
        **_payme_ctx(),
    })


KARTA_MAX_SMS = 5           # bir foydalanuvchiga soatiga SMS kod so'rovlari
KARTA_MAX_KOD = 5           # bitta kartaga noto'g'ri SMS kod urinishlari


def _json(request):
    try:
        data = json.loads(request.body or '{}')
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


@login_required
@require_POST
def karta_yubor(request):
    """1-qadam: karta raqami + muddat -> Payme token yaratadi va SMS kod yuboradi.
    Karta raqami faqat shu so'rovda xotirada — bazaga ham, log'ga ham yozilmaydi; token sessiyada."""
    from django.core.cache import cache
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return JsonResponse({'ok': False, 'xato': "Ruxsat yo'q"}, status=403)
    data = _json(request)
    raqam = ''.join(ch for ch in str(data.get('raqam') or '') if ch.isdigit())
    muddat = ''.join(ch for ch in str(data.get('muddat') or '') if ch.isdigit())
    if len(raqam) != 16:
        return JsonResponse({'ok': False, 'xato': "Karta raqami 16 ta raqamdan iborat bo'lsin."}, status=400)
    if len(muddat) != 4 or not 1 <= int(muddat[:2]) <= 12:
        return JsonResponse({'ok': False, 'xato': "Amal qilish muddatini OO/YY ko'rinishida yozing."}, status=400)
    if data.get('rozilik') is not True:
        return JsonResponse({'ok': False, 'xato': "Avtomatik yechishga rozilikni belgilang."}, status=400)
    kalit = f'ob_sms:{request.user.id}'
    if cache.get(kalit, 0) >= KARTA_MAX_SMS:
        return JsonResponse({'ok': False, 'xato': "Juda ko'p urinish. Bir soatdan keyin qayta urining."}, status=429)
    _oshir(kalit, 3600)           # atomik +1: parallel so'rovlar chegarani aylanib o'tolmaydi
    try:
        token, telefon, kutish = payme.karta_yarat(raqam, muddat)
    except ServiceError as e:
        return JsonResponse({'ok': False, 'xato': str(e)}, status=400)
    request.session['ob_karta_token'] = token
    request.session['ob_rozilik'] = True
    cache.delete(f'ob_kod:{request.user.id}')
    return JsonResponse({'ok': True, 'telefon': telefon, 'kutish': kutish})


@login_required
@require_POST
def karta_tasdiq(request):
    """2-qadam: SMS kod -> karta tasdiqlanadi va obunaga bog'lanadi."""
    from django.core.cache import cache
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return JsonResponse({'ok': False, 'xato': "Ruxsat yo'q"}, status=403)
    token = request.session.get('ob_karta_token')
    if not token:
        return JsonResponse({'ok': False, 'xato': "Avval karta ma'lumotlarini kiriting."}, status=400)
    kod = ''.join(ch for ch in str(_json(request).get('kod') or '') if ch.isdigit())
    if len(kod) != 6:
        return JsonResponse({'ok': False, 'xato': "SMS koddagi 6 ta raqamni kiriting."}, status=400)
    kalit = f'ob_kod:{request.user.id}'
    if cache.get(kalit, 0) >= KARTA_MAX_KOD:
        request.session.pop('ob_karta_token', None)
        return JsonResponse({'ok': False, 'xato': "Juda ko'p noto'g'ri kod. Kartani qaytadan kiriting."}, status=429)
    try:
        payme.karta_tasdiqla(token, kod)
        obuna = services.karta_saqla(dokon, token, request.session.get('ob_rozilik') is True)
    except ServiceError as e:
        cache.set(kalit, cache.get(kalit, 0) + 1, 3600)
        return JsonResponse({'ok': False, 'xato': str(e)}, status=400)
    for k in ('ob_karta_token', 'ob_rozilik'):
        request.session.pop(k, None)
    cache.delete(kalit)
    return JsonResponse({'ok': True, 'karta': obuna.karta_raqam})


# ─────────────────────────── Obuna sahifasi ───────────────────────────

@login_required
def obuna_sahifa(request):
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('home')
    obuna = services.obuna_ol(dokon)

    # To'lov sahifasidan qaytdi: webhook kelmagan bo'lsa ham holatni so'raymiz
    tolov_id = request.GET.get('tolov', '')
    if tolov_id.isdigit():
        tolov = ObunaTolov.objects.filter(id=int(tolov_id), dokon=dokon).select_related('tarif').first()
        if tolov:
            tolov = services.holat_yangila(tolov)
            if tolov.holat == 'tolandi':
                messages.success(request, f"✅ To'lov qabul qilindi: {tolov.tarif.nomi}, {tolov.oylar} oy.")
                request.session.pop('ob_tarif', None)
            elif tolov.holat == 'kutilmoqda':
                messages.info(request, "To'lov hali tasdiqlanmadi. Bir necha soniyadan keyin sahifani yangilang.")
        return redirect('obuna')
    if services.tanlash_kerakmi(dokon):
        return redirect('obuna_boshlash')
    # To'lab, sahifaga qaytmay brauzerni yopgan bo'lsa ham — har kirishda (daqiqada ko'pi bilan 1 marta) so'raymiz
    if cache.add(f'ob-kutish:{dokon.id}', 1, 60) and services.kutilayotganlarni_tekshir(dokon, cheklov=5):
        messages.success(request, "✅ Oldingi to'lovingiz tasdiqlandi, obuna uzaytirildi.")
    obuna.refresh_from_db()

    return render(request, 'obuna/obuna.html', {
        'obuna': obuna,
        'tariflar': Tarif.objects.filter(faol=True),
        'oylar': services.OYLAR,
        'tolov_ulangan': services.tolov_ulanganmi(),
        # Muddati o'tgan "Kutilmoqda" hisoblar ko'rsatilmaydi (soatlik cron ularni 'bekor' qiladi)
        'tolovlar': (ObunaTolov.objects.filter(dokon=dokon).exclude(holat='bekor')
                     .exclude(holat='kutilmoqda', yaratilgan__lt=timezone.now() - timedelta(
                         days=services.KUTISH_TEKSHIRUV_KUN))
                     .select_related('tarif')[:10]),
        **_payme_ctx(),
    })


@login_required
@require_POST
def obuna_tolash(request):
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('home')
    # tanlov = "<tarif_id>|<usul>" (usul: karta — bog'langan karta, payme — Payme sahifasi, boshqa — barcha usullar)
    tarif_id, _, usul = str(request.POST.get('tanlov') or '').partition('|')
    tarif = _tarif_ol(tarif_id or request.POST.get('tarif'))
    usul = usul or request.POST.get('usul', 'payme')
    oylar = int(request.POST.get('oylar')) if str(request.POST.get('oylar', '')).isdigit() else 0
    if not tarif or oylar not in services.OYLAR:
        messages.error(request, "Tarif va muddatni tanlang.")
        return redirect('obuna')
    if usul == 'karta':
        try:
            services.kartadan_tola(dokon, tarif, oylar, request.user)
        except ServiceError as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f"✅ Kartadan to'landi: {tarif.nomi}, {oylar} oy.")
        return redirect('obuna')
    return _tezcheck_yonaltir(request, dokon, tarif, oylar, provayder='payme' if usul == 'payme' else '') \
        or redirect('obuna')


@login_required
@require_POST
def avto_sozla(request):
    """Avto-yechishni yoqish/o'chirish va kartani uzish."""
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('home')
    obuna = services.obuna_ol(dokon)
    amal = request.POST.get('amal')
    if amal == 'uzish':
        services.karta_uzish(dokon)
        messages.success(request, "Karta uzildi. Keyingi oy uchun to'lovni o'zingiz qilasiz.")
    elif amal in ('yoq', 'ochir') and obuna.karta_bor:
        obuna.avto_yechish = amal == 'yoq'
        obuna.urinish = 0
        obuna.save(update_fields=['avto_yechish', 'urinish', 'yangilangan'])
        messages.success(request, "Avtomatik to'lov yoqildi." if obuna.avto_yechish else "Avtomatik to'lov o'chirildi.")
    return redirect('obuna')


@login_required
def karta_yangi(request):
    """Obuna sahifasidan karta bog'lash/almashtirish."""
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('home')
    return render(request, 'obuna/karta.html', {'obuna': services.obuna_ol(dokon), **_payme_ctx()})


@login_required
@require_POST
def promokod_kirit(request):
    """Do'kon egasi promokod kiritib bepul obuna oladi."""
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'ok': False, 'xato': "Ruxsat yo'q"}, status=403)
        messages.error(request, "Ruxsat yo'q")
        return redirect('home')

    kod = ''
    if request.content_type == 'application/json':
        kod = _json(request).get('kod', '')
    else:
        kod = request.POST.get('kod', '')

    try:
        from users.services import client_ip
        promo, obuna = services.promokod_faollashtir(dokon, kod, user=request.user, ip=client_ip(request))
        matn = f"Tabriklaymiz! {promo.oylar} oylik bepul obuna faollashtirildi ({obuna.tugash:%d.%m.%Y} gacha)."
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'ok': True, 'xabar': matn, 'oylar': promo.oylar, 'tugash': obuna.tugash.strftime('%d.%m.%Y')})
        messages.success(request, matn)
    except ServiceError as e:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'ok': False, 'xato': str(e)}, status=e.code or 400)
        messages.error(request, str(e))

    return redirect('obuna')


@csrf_exempt
@require_POST
def obuna_webhook(request):
    holat, javob = services.webhook(request.headers, request.body)
    return JsonResponse(javob, status=holat)

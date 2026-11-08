import logging
import json

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from users.models import Bildirishnoma, ZavodProfil
from users.services import ServiceError
from . import services
from .models import Kirim, ZavodBuyurtma

logger = logging.getLogger(__name__)


def _zavod(user):
    return getattr(user, 'zavod_profil', None) if getattr(user, 'rol', None) == 'zavod' else None


def _distribyutor(user):
    return getattr(user, 'distribyutor_profil', None) if getattr(user, 'rol', None) == 'distribyutor' else None


def _json(request):
    try:
        d = json.loads(request.body)
    except Exception:
        return None
    return d if isinstance(d, dict) else None


def _xato(e):
    return JsonResponse({'error': e.message}, status=e.code)


def _xabar(user, matn, havola=''):
    try:
        Bildirishnoma.yubor(user, matn[:255], havola=havola)
    except Exception:
        logger.warning("bildirishnoma yuborilmadi (asosiy amal davom etadi)", exc_info=True)


# ═══ ZAVOD ═══════════════════════════════════════════════════════════════════

@login_required
def zavod_dashboard(request):
    zavod = _zavod(request.user)
    if not zavod:
        return redirect('home')
    bq = ZavodBuyurtma.objects.filter(zavod=zavod)
    katalog = services.zavod_katalogi(zavod)
    from users.views import _onboarding_qur
    onboarding = _onboarding_qur(
        "Zavodingizni ishga tushiring",
        "Katalog qo'shing — distribyutorlar to'g'ridan-to'g'ri buyurtma beradi",
        [
            {'nomi': "Katalog", 'tavsif': "Mahsulotlarni narx va qoldig'i bilan qo'shing (Excel import ham bor)",
             'bajarildi': katalog.exists(), 'url': reverse('mahsulot_qoshish'), 'icon': 'fa-box', 'majburiy': True},
            {'nomi': "Birinchi buyurtma", 'tavsif': "Distribyutor buyurtmasini qabul qilib jo'nating",
             'bajarildi': bq.filter(holat__in=['jonatildi', 'yetkazildi']).exists(),
             'url': reverse('zavod_buyurtmalar'), 'icon': 'fa-truck', 'majburiy': True},
        ],
    )
    top = (bq.exclude(holat='bekor').values('distribyutor__kompaniya_nomi')
           .annotate(summa=Sum('jami'), soni=Count('id')).order_by('-summa')[:8])
    return render(request, 'zavod/dashboard.html', {
        'profil': zavod,
        'yangi_soni': bq.filter(holat='yangi').count(),
        'jonatish_kerak': bq.filter(holat='qabul_qilindi').count(),
        'katalog_soni': katalog.count(),
        'kam_qolgan': [m for m in katalog.order_by('soni')[:100] if m.soni <= m.minimum_son][:10],
        'oxirgi': bq.select_related('distribyutor')[:10],
        'top': top,
        'oy_summa': bq.filter(holat='yetkazildi').aggregate(s=Sum('jami'))['s'] or 0,
        'onboarding': onboarding,
    })


@login_required
def zavod_buyurtmalar(request):
    zavod = _zavod(request.user)
    if not zavod:
        return redirect('home')
    holat = request.GET.get('holat') or ''
    qs = (ZavodBuyurtma.objects.filter(zavod=zavod).select_related('distribyutor')
          .prefetch_related('qatorlar'))
    if holat in dict(ZavodBuyurtma.HOLAT):
        qs = qs.filter(holat=holat)
    from yetkazib_beruvchi.models import TOLOV_USULLARI
    return render(request, 'zavod/buyurtmalar.html', {
        'buyurtmalar': qs[:200], 'holat': holat, 'holatlar': ZavodBuyurtma.HOLAT, 'tolov_usullari': TOLOV_USULLARI,
    })


@login_required
@require_POST
def zavod_holat(request, buyurtma_id):
    zavod = _zavod(request.user)
    if not zavod:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    d = _json(request)
    if d is None:
        return JsonResponse({'error': 'JSON xato'}, status=400)
    try:
        b = services.zavod_holat_ozgartir(buyurtma_id, zavod, d.get('holat'), str(d.get('tolov_usuli') or ''))
    except ServiceError as e:
        return _xato(e)
    tolov = f" · to'lov: {b.get_tolov_usuli_display()}" if b.tolov_usuli else ''
    matn = (f"{zavod.kompaniya_nomi}: buyurtma #{b.id} to'lovi — {b.get_tolov_usuli_display()}" if d.get('holat') == 'tolov'
            else f"{zavod.kompaniya_nomi}: buyurtma #{b.id} — {b.get_holat_display()}{tolov}")
    _xabar(b.distribyutor.foydalanuvchi, matn, reverse('zavod_buyurtmalarim'))
    return JsonResponse({'status': 'ok', 'holat': b.holat, 'tolov': b.get_tolov_usuli_display()})


# ═══ DISTRIBYUTOR: zavoddan buyurtma ═════════════════════════════════════════

@login_required
def zavodlar(request):
    d = _distribyutor(request.user)
    if not d:
        return redirect('home')
    return render(request, 'taminot/zavodlar.html', {
        'zavodlar': ZavodProfil.objects.filter(tasdiqlangan=True).order_by('kompaniya_nomi'),
        'tanlangan': request.GET.get('z', ''),
    })


@login_required
def zavod_katalog_json(request, zavod_id):
    if not _distribyutor(request.user):
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    z = get_object_or_404(ZavodProfil, id=zavod_id, tasdiqlangan=True)
    q = (request.GET.get('q') or '').strip()[:60]
    qs = services.zavod_katalogi(z)
    if q:
        qs = qs.filter(Q(nomi__icontains=q) | Q(barkod=q))
    return JsonResponse({'status': 'ok', 'mahsulotlar': [
        {'id': m.id, 'nomi': m.nomi, 'narx': str(m.narx), 'birlik': m.birlik or 'dona',
         'bor': m.soni > 0}
        for m in qs.order_by('nomi')[:300]
    ]})


@login_required
@require_POST
def zavod_buyurtma_yubor(request):
    dist = _distribyutor(request.user)
    if not dist:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    d = _json(request)
    if d is None:
        return JsonResponse({'error': 'JSON xato'}, status=400)
    z = ZavodProfil.objects.filter(id=services._raqam(d.get('zavod_id')), tasdiqlangan=True).first()
    if not z:
        return JsonResponse({'error': 'Zavod topilmadi'}, status=404)
    try:
        b = services.zavod_buyurtma_yarat(dist, z, d.get('mahsulotlar'), d.get('izoh'))
    except ServiceError as e:
        return _xato(e)
    _xabar(z.foydalanuvchi, f"Yangi buyurtma #{b.id}: {dist.kompaniya_nomi}", reverse('zavod_buyurtmalar'))
    return JsonResponse({'status': 'ok', 'buyurtma_id': b.id})


@login_required
def zavod_buyurtmalarim(request):
    dist = _distribyutor(request.user)
    if not dist:
        return redirect('home')
    qs = (ZavodBuyurtma.objects.filter(distribyutor=dist).select_related('zavod')
          .prefetch_related('qatorlar'))[:200]
    return render(request, 'taminot/zavod_buyurtmalarim.html', {'buyurtmalar': qs})


@login_required
@require_POST
def zavod_buyurtma_qabul(request, buyurtma_id):
    dist = _distribyutor(request.user)
    if not dist:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    try:
        k = services.zavod_buyurtma_qabul(buyurtma_id, dist, request.user)
    except ServiceError as e:
        return _xato(e)
    b = k.zavod_buyurtma
    _xabar(k.zavod.foydalanuvchi, f"{dist.kompaniya_nomi} buyurtma #{b.id} ni qabul qildi"
           + (f" · to'lov: {b.get_tolov_usuli_display()}" if b.tolov_usuli
              else ". To'lov qanday bo'ldi? Belgilang: naqd, bank o'tkazmasi yoki nasiya"),
           reverse('zavod_buyurtmalar'))
    return JsonResponse({'status': 'ok', 'kirim_id': k.id})


@login_required
@require_POST
def zavod_buyurtma_bekor(request, buyurtma_id):
    dist = _distribyutor(request.user)
    if not dist:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    try:
        b = services.zavod_buyurtma_bekor_dist(buyurtma_id, dist)
    except ServiceError as e:
        return _xato(e)
    _xabar(b.zavod.foydalanuvchi, f"{dist.kompaniya_nomi} buyurtma #{b.id} ni bekor qildi", reverse('zavod_buyurtmalar'))
    return JsonResponse({'status': 'ok'})


# ═══ DISTRIBYUTOR: kirim (nakladnoy) ═════════════════════════════════════════

@login_required
def kirimlar(request):
    dist = _distribyutor(request.user)
    if not dist:
        return redirect('home')
    qs = Kirim.objects.filter(distribyutor=dist).select_related('zavod', 'kiritdi').prefetch_related('qatorlar')[:200]
    return render(request, 'taminot/kirimlar.html', {'kirimlar': qs})


@login_required
def kirim_yangi(request):
    dist = _distribyutor(request.user)
    if not dist:
        return redirect('home')
    if request.method == 'POST':
        d = _json(request)
        if d is None:
            return JsonResponse({'error': 'JSON xato'}, status=400)
        try:
            k = services.kirim_yarat(dist, d.get('qatorlar'), request.user, d.get('yetkazib_beruvchi'),
                                     d.get('hujjat_raqami'), d.get('izoh'))
        except ServiceError as e:
            return _xato(e)
        return JsonResponse({'status': 'ok', 'kirim_id': k.id})
    from django.conf import settings as _s
    katalog = list(services.distribyutor_katalogi(dist).order_by('nomi')
                   .values('id', 'nomi', 'barkod', 'birlik', 'sotib_olish_narxi', 'rasm'))
    for m in katalog:
        m['sotib_olish_narxi'] = str(m['sotib_olish_narxi'])
        m['rasm'] = (_s.MEDIA_URL + m['rasm']) if m['rasm'] else ''
    return render(request, 'taminot/kirim_yangi.html', {'katalog': katalog})

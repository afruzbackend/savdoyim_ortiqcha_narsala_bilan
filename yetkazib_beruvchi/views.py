import logging
import json
from decimal import Decimal, InvalidOperation
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from django.db import transaction
from django.db.models import F, Q
from datetime import timedelta
from django.utils import timezone
from django.contrib import messages
from django.urls import reverse

from .models import Jonatma, JonatmaMahsulot, YetkazuvchiSorov, DistribyutorTolov
from . import services as hisob
from . import kuzatuv


def _raqam(v):
    """URL/JSON'dan kelgan id -> int yoki None ('abc', [], None -> None; 500 emas, 404)."""
    s = str(v).strip() if v is not None else ''
    return int(s) if s.isdigit() and len(s) < 19 else None
from users.models import YetkazibBeruvchiProfil, DistribyutorProfil
from mahsulot.models import Mahsulot

logger = logging.getLogger(__name__)


def _gps_talab(request, data=None):
    """Haydovchi amali uchun GPS majburiy: ((lat, lng, aniqlik, tezlik), None) yoki (None, JsonResponse)."""
    if data is None:
        try:
            data = json.loads(request.body or b'{}')
        except (ValueError, TypeError):
            data = {}
    try:
        return kuzatuv.gps_ol(data), None
    except kuzatuv.GpsXato as e:
        return None, JsonResponse({'error': e.matn, 'gps_kerak': True}, status=400)


def _get_yetkazuvchi(user):
    try:
        return user.yetkazuvchi_profil
    except YetkazibBeruvchiProfil.DoesNotExist:
        return None


def _get_distribyutor(user):
    try:
        return user.distribyutor_profil
    except DistribyutorProfil.DoesNotExist:
        return None


# ─── YETKAZUVCHI ─────────────────────────────────────────────────────────────

@login_required
def yetkazuvchi_jonatmalar(request):
    """Jo'natmalar ro'yxati — rol bo'yicha:
    yetkazuvchi o'ziga biriktirilganlarni, distribyutor esa o'z jo'natmalarini ko'radi.
    (Bitta URL /jonatmalar/ ikkala rol uchun ishlaydi.)"""
    yetkazuvchi = _get_yetkazuvchi(request.user)
    distribyutor = _get_distribyutor(request.user)
    if yetkazuvchi:
        profil = yetkazuvchi
        jonatmalar = Jonatma.objects.filter(yetkazuvchi=yetkazuvchi)
    elif distribyutor:
        profil = distribyutor
        jonatmalar = Jonatma.objects.filter(distribyutor=distribyutor)
    else:
        return redirect('login')

    from django.core.paginator import Paginator
    from django.db.models import Count
    from .models import TOLOV_USULLARI
    dist_rejim = bool(distribyutor and not yetkazuvchi)
    faol = ('qabul_kutilmoqda', 'qabul_qilindi', 'yolda')
    tolovsiz = jonatmalar.filter(tolov_usuli='').exclude(holat='bekor')
    sanoq = dict(jonatmalar.values_list('holat').annotate(n=Count('id')).order_by())
    filtrlar = [('', 'Hammasi', sum(sanoq.values())),
                ('faol', 'Faol', sum(sanoq.get(h, 0) for h in faol)),
                ('yetkazildi', 'Yetkazildi', sanoq.get('yetkazildi', 0)),
                ('bekor', 'Bekor', sanoq.get('bekor', 0))]
    if dist_rejim:
        filtrlar.append(('tolovsiz', "To'lov belgilanmagan", tolovsiz.count()))

    tanlangan = request.GET.get('holat', '')
    if tanlangan == 'faol':
        jonatmalar = jonatmalar.filter(holat__in=faol)
    elif tanlangan in ('yetkazildi', 'bekor'):
        jonatmalar = jonatmalar.filter(holat=tanlangan)
    elif tanlangan == 'tolovsiz' and dist_rejim:
        jonatmalar = tolovsiz
    # Har qator uchun alohida so'rov bo'lmasin (N+1): do'kon, haydovchi, tarkib, to'lovlar oldindan
    jonatmalar = (jonatmalar.select_related('manzil_dokon', 'yetkazuvchi__foydalanuvchi')
                  .prefetch_related('mahsulotlar__mahsulot__dokon', 'tolovlar').order_by('-yaratilgan'))
    page_obj = Paginator(jonatmalar, 50).get_page(request.GET.get('page'))
    return render(request, 'yetkazib_beruvchi/jonatmalar_royxat.html', {
        'profil': profil,
        'jonatmalar': page_obj,
        'page_obj': page_obj,
        'filtrlar': filtrlar,
        'tanlangan_holat': tanlangan,
        'distribyutor': dist_rejim,
        'tolov_usullari': TOLOV_USULLARI,
    })


@login_required
@require_POST
def distribyutor_jonatma_tolov(request, jonatma_id):
    """Distribyutor jo'natma to'lovini belgilaydi: naqd / bank o'tkazmasi / nasiya."""
    profil = _get_distribyutor(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    j = Jonatma.objects.filter(id=jonatma_id, distribyutor=profil).select_related('manzil_dokon').first()
    if not j:
        return JsonResponse({'error': "Jo'natma topilmadi"}, status=404)
    try:
        data = json.loads(request.body or b'{}')
    except (ValueError, TypeError):
        data = request.POST
    from users.services import ServiceError
    try:
        hisob.jonatma_tolov_belgila(j, (data.get('usul') or '').strip(), kiritdi=request.user)
    except ServiceError as e:
        return JsonResponse({'error': str(e)}, status=400)
    return JsonResponse({'status': 'ok', 'usul': j.tolov_usuli, 'matn': j.get_tolov_usuli_display(),
                         'tolov_yozildi': j.tolovlar.exists()})


class _NasiyaOgohlantirish(Exception):
    def __init__(self, muammolar, bloklangan):
        self.muammolar, self.bloklangan = muammolar, bloklangan
        super().__init__('; '.join(muammolar))


_BUYURTMA_OQIM = ['yangi', 'qabul_qilindi', 'tayyorlanmoqda', 'yolda', 'yetkazildi']


def buyurtma_sinxron(j, holat):
    """Jo'natma bog'langan do'kon buyurtmasini oldinga siljitadi (orqaga hech qachon)."""
    b = j.buyurtma if j.buyurtma_id else None
    if not b or b.holat not in _BUYURTMA_OQIM or holat not in _BUYURTMA_OQIM:
        return
    if _BUYURTMA_OQIM.index(holat) > _BUYURTMA_OQIM.index(b.holat):
        b.holat = holat
        b.save(update_fields=['holat', 'yangilangan'])


def _jonatma_push(j):
    """Jo'natma holati o'zgarganda manzil do'koni egasiga Telegram xabar yuboradi."""
    try:
        from kassa.views import _telegramga_yubor
        from users.models import TelegramLink
        dokon = j._manba_dokon()
        if not dokon:
            return
        link = TelegramLink.objects.filter(foydalanuvchi=dokon.foydalanuvchi).first()
        if not link:
            return
        import html
        kompaniya_nomi = html.escape(j.distribyutor.kompaniya_nomi, quote=False) if j.distribyutor else ''
        if j.holat == 'yolda':
            matn = (f"🚚 <b>Jo'natmangiz yo'lda!</b>\n#{j.id} · {kompaniya_nomi}\n"
                    f"Yetkazuvchi yo'lga chiqdi — tez orada yetkaziladi.")
        elif j.holat == 'yetkazildi':
            matn = (f"✅ <b>Jo'natma yetkazildi!</b>\n#{j.id} · {kompaniya_nomi}\n"
                    f"Mahsulotlarni qabul qilib oling.")
        else:
            return
        _telegramga_yubor(link.chat_id, matn)
    except Exception:
        logger.warning("_jonatma_push: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
        pass


@login_required
@require_POST
def jonatma_qabul(request, jonatma_id):
    """Yetkazuvchi jo'natmani qabul qiladi"""
    profil = _get_yetkazuvchi(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)

    try:
        j = Jonatma.objects.get(id=jonatma_id, yetkazuvchi=profil, holat='qabul_kutilmoqda')
    except Jonatma.DoesNotExist:
        return JsonResponse({'error': "Jo'natma topilmadi"}, status=404)
    gps, xato = _gps_talab(request)
    if xato:
        return xato

    nuqta = kuzatuv.joylashuv_yoz(profil, *gps, majburan=True)
    j.holat = 'qabul_qilindi'
    j.olingan_vaqt = nuqta.vaqt          # yo'l chizig'i aynan olish nuqtasidan boshlanadi
    j.save(update_fields=['holat', 'olingan_vaqt'])
    return JsonResponse({'status': 'ok'})


@login_required
@require_POST
def jonatma_holat(request, jonatma_id):
    """Holat o'zgartirish: yolda / yetkazildi"""
    profil = _get_yetkazuvchi(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)

    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError("JSON obyekt emas")
        holat = data.get('holat')
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)

    ruxsat = ['yolda', 'yetkazildi']
    if holat not in ruxsat:
        return JsonResponse({'error': "Noto'g'ri holat"}, status=400)

    try:
        j = Jonatma.objects.get(id=jonatma_id, yetkazuvchi=profil)
    except Jonatma.DoesNotExist:
        return JsonResponse({'error': "Jo'natma topilmadi"}, status=404)

    # Holat faqat ketma-ket oldinga siljisin (orqaga yoki sakrash yo'q):
    #   qabul_qilindi -> yolda -> yetkazildi
    OQIM = ['qabul_kutilmoqda', 'qabul_qilindi', 'yolda', 'yetkazildi']
    if j.holat not in OQIM or OQIM.index(holat) != OQIM.index(j.holat) + 1:
        return JsonResponse(
            {'error': "Holatni faqat ketma-ket oldinga o'tkazish mumkin."}, status=400)
    gps, xato = _gps_talab(request, data)
    if xato:
        return xato

    nuqta = kuzatuv.joylashuv_yoz(profil, *gps, majburan=True)
    j.holat = holat
    maydonlar = ['holat']
    if not j.olingan_vaqt:
        j.olingan_vaqt = nuqta.vaqt
        maydonlar.append('olingan_vaqt')
    uzoq = False
    if holat == 'yetkazildi':
        j.yetkazilgan_vaqt = nuqta.vaqt   # yetkazish nuqtasi ham yo'l chizig'iga kiradi
        maydonlar.append('yetkazilgan_vaqt')
        # Geofence: "Yetkazildi" qayerda bosildi? Uzoq bo'lsa — bloklamaymiz (GPS xatosi bo'lishi mumkin,
        # haqiqiy qabul baribir do'kon QR'i bilan), lekin distribyutor biladi.
        if j.xaritada_bormi:
            j.yetkazish_masofa = round(kuzatuv.masofa_m(nuqta.lat, nuqta.lng, j.manzil_lat, j.manzil_lng))
            maydonlar.append('yetkazish_masofa')
            uzoq = j.yetkazish_masofa > kuzatuv.YETKAZISH_RADIUS
    j.save(update_fields=maydonlar)
    if uzoq:
        hisob._xabar(j.distribyutor.foydalanuvchi,
                     f"⚠️ #{j.id}: haydovchi manzildan {j.yetkazish_masofa / 1000:.1f} km uzoqda \"Yetkazildi\" bosdi"
                     f" ({j.manzil_nomi})", havola=f'/distribyutor/kuzatuv/?j={j.id}')
    if holat == 'yolda':
        buyurtma_sinxron(j, 'yolda')
    _jonatma_push(j)   # manzil do'koni egasiga Telegram xabar (yolda/yetkazildi)

    resp = {'status': 'ok'}
    if uzoq:
        resp['ogohlantirish'] = (f"Siz manzildan {j.yetkazish_masofa / 1000:.1f} km uzoqdasiz — "
                                 "distribyutorga xabar boradi. Do'kon QR orqali qabul qilgandagina yetkazilgan hisoblanadi.")
    if holat == 'yetkazildi':
        # Do'kon skaner qilishi uchun QR kod (jo'natma barkodini kodlaydi)
        from kassa.views import _qr_data_uri
        resp['qr'] = _qr_data_uri(j.barkod)
        resp['barkod'] = j.barkod
    return JsonResponse(resp)


@login_required
def jonatma_qr(request, jonatma_id):
    """Yetkazilgan jo'natma QR kodini qaytaradi (do'kon skaner qilishi uchun)."""
    profil = _get_yetkazuvchi(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    j = Jonatma.objects.filter(id=jonatma_id, yetkazuvchi=profil).first()
    if not j:
        return JsonResponse({'error': "Jo'natma topilmadi"}, status=404)
    from kassa.views import _qr_data_uri
    return JsonResponse({'status': 'ok', 'qr': _qr_data_uri(j.barkod), 'barkod': j.barkod})


@login_required
@require_POST
def barkod_qabul(request):
    """Barkod orqali jo'natmani topib qabul qilish"""
    profil = _get_yetkazuvchi(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)

    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError("JSON obyekt emas")
        barkod = data.get('barkod', '').strip().upper()
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)

    if not barkod:
        return JsonResponse({'error': 'Barkod kiritilmadi'}, status=400)

    try:
        j = Jonatma.objects.get(barkod=barkod)
    except Jonatma.DoesNotExist:
        return JsonResponse({'error': 'Barkod topilmadi'}, status=404)

    if j.holat not in ['qabul_kutilmoqda']:
        return JsonResponse({'error': f"Holat: {j.get_holat_display()}"}, status=400)

    if not YetkazuvchiSorov.objects.filter(
            yetkazuvchi=profil, distribyutor_id=j.distribyutor_id, holat='qabul_qilindi').exists():
        return JsonResponse(
            {'error': "Siz bu distribyutorda ishlamaysiz — avval so'rov yuboring."}, status=403)

    # Jo'natma allaqachon boshqa yetkazuvchiga tayinlangan bo'lsa — egallab bo'lmaydi.
    if j.yetkazuvchi_id and j.yetkazuvchi_id != profil.id:
        return JsonResponse(
            {'error': "Bu jo'natma boshqa yetkazuvchiga tayinlangan."}, status=403)

    gps, xato = _gps_talab(request, data)
    if xato:
        return xato

    nuqta = kuzatuv.joylashuv_yoz(profil, *gps, majburan=True)
    j.yetkazuvchi = profil
    j.holat = 'qabul_qilindi'
    j.olingan_vaqt = nuqta.vaqt
    j.save(update_fields=['yetkazuvchi', 'holat', 'olingan_vaqt'])

    return JsonResponse({
        'status': 'ok',
        'xabar': f"Jo'natma #{j.id} qabul qilindi!"
    })


@login_required
def distribyutor_sorov_yuborish(request):
    """Yetkazuvchi distribyutorga so'rov yuboradi"""
    profil = _get_yetkazuvchi(request.user)
    if not profil:
        return redirect('login')

    distribyutorlar = DistribyutorProfil.objects.filter(tasdiqlangan=True)
    mening_sorovlarim = YetkazuvchiSorov.objects.filter(
        yetkazuvchi=profil
    ).select_related('distribyutor')

    if request.method == 'POST':
        distribyutor_id = request.POST.get('distribyutor_id')
        try:
            distribyutor = DistribyutorProfil.objects.get(id=distribyutor_id, tasdiqlangan=True)
        except DistribyutorProfil.DoesNotExist:
            from django.contrib import messages
            messages.error(request, "Distribyutor topilmadi!")
            return redirect('distribyutor_sorov_yuborish')

        sorov, created = YetkazuvchiSorov.objects.get_or_create(
            yetkazuvchi=profil,
            distribyutor=distribyutor,
            defaults={'holat': 'kutilmoqda'}
        )
        from django.contrib import messages
        if created:
            messages.success(request, f"{distribyutor.kompaniya_nomi}ga so'rov yuborildi!")
        else:
            messages.warning(request, "Bu distribyutorga so'rov allaqachon yuborilgan!")
        return redirect('distribyutor_sorov_yuborish')

    return render(request, 'yetkazib_beruvchi/sorov.html', {
        'profil': profil,
        'distribyutorlar': distribyutorlar,
        'mening_sorovlarim': mening_sorovlarim,
    })


# ─── DISTRIBYUTOR (yetkazuvchilarni boshqarish) ─────────────────────────────────────

@login_required
def distribyutor_yetkazuvchilar(request):
    """Distribyutor o'ziga biriktirilgan yetkazuvchilarni ko'radi"""
    profil = _get_distribyutor(request.user)
    if not profil:
        return redirect('login')

    sorovlar = YetkazuvchiSorov.objects.filter(
        distribyutor=profil
    ).select_related('yetkazuvchi__foydalanuvchi')

    return render(request, 'distribyutor/yetkazuvchilar.html', {
        'profil': profil,
        'sorovlar': sorovlar,
    })


@login_required
@require_POST
def distribyutor_sorov_javob(request, sorov_id):
    """Distribyutor so'rovni qabul yoki rad etadi"""
    profil = _get_distribyutor(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)

    try:
        sorov = YetkazuvchiSorov.objects.get(id=sorov_id, distribyutor=profil)
    except YetkazuvchiSorov.DoesNotExist:
        return JsonResponse({'error': "So'rov topilmadi"}, status=404)

    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError("JSON obyekt emas")
        harakat = data.get('harakat')
    except (ValueError, TypeError):
        harakat = request.POST.get('harakat')

    if harakat == 'qabul':
        sorov.holat = 'qabul_qilindi'
        sorov.yetkazuvchi.distribyutor = profil
        sorov.yetkazuvchi.save(update_fields=['distribyutor'])
        sorov.save(update_fields=['holat'])
        return JsonResponse({'status': 'ok', 'xabar': 'Qabul qilindi'})
    elif harakat == 'rad':
        sorov.holat = 'rad_etildi'
        sorov.save(update_fields=['holat'])
        return JsonResponse({'status': 'ok', 'xabar': "Rad etildi"})
    else:
        return JsonResponse({'error': "Noto'g'ri harakat"}, status=400)


# ─── DISTRIBYUTOR — Jo'natma yaratish ────────────────────────────────────────────────

@login_required
def distribyutor_analitika(request):
    """Distribyutor analitikasi — qaysi do'kon ko'p oladi + oylik buyurtma hajmi (grafik)."""
    profil = _get_distribyutor(request.user)
    if not profil:
        return redirect('login')
    from buyurtma.models import Buyurtma
    from django.db.models import Sum, Count
    from django.utils import timezone
    from datetime import date
    import calendar

    hammasi = Buyurtma.objects.filter(distribyutor=profil)

    # Do'konlar reytingi (ko'p oluvchi birinchi)
    dokonlar = list(hammasi.exclude(holat='bekor')
                    .values('dokon__dokon_nomi')
                    .annotate(summa=Sum('jami'), soni=Count('id'))
                    .order_by('-summa')[:20])

    # Oylik buyurtma hajmi (grafik uchun)
    _OY = ['Yan', 'Fev', 'Mar', 'Apr', 'May', 'Iyn', 'Iyl', 'Avg', 'Sen', 'Okt', 'Noy', 'Dek']
    bugun = timezone.localdate()
    yillik_data = []
    for oy in range(1, 13):
        bosh = date(bugun.year, oy, 1)
        _, oxir = calendar.monthrange(bugun.year, oy)
        oxir_d = date(bugun.year, oy, oxir)
        if bosh > bugun:
            summa = None
        else:
            summa = float(hammasi.exclude(holat='bekor').filter(
                yaratilgan__date__gte=bosh, yaratilgan__date__lte=min(oxir_d, bugun)
            ).aggregate(s=Sum('jami'))['s'] or 0)
        yillik_data.append({'nom': _OY[oy - 1], 'summa': summa})

    jami_summa = hammasi.exclude(holat='bekor').aggregate(s=Sum('jami'))['s'] or 0
    return render(request, 'distribyutor/analitika.html', {
        'profil': profil,
        'kpi': hisob.pilot_kpi(profil),
        'dokonlar': dokonlar,
        'yillik_data': yillik_data,
        'jami_summa': jami_summa,
        'buyurtma_soni': hammasi.count(),
    })


@login_required
def distribyutor_jonatma_yaratish(request):
    profil = _get_distribyutor(request.user)
    if not profil:
        return redirect('login')

    from buyurtma.models import Buyurtma

    mahsulotlar = list(Mahsulot.objects.filter(distribyutor=profil, dokon__isnull=True,
                                               faol=True, soni__gt=0).order_by('nomi'))
    # Bu distribyutor so'rovini QABUL QILGAN yetkazuvchilar (bittasi bir nechta distribyutorga
    # xizmat qila oladi — so'rov jadvali orqali, bitta FK bilan cheklanmasdan).
    yetkazuvchilar = YetkazibBeruvchiProfil.objects.filter(
        sorovlar__distribyutor=profil, sorovlar__holat='qabul_qilindi')
    # Faqat savdo aloqasi bor do'konlar (buyurtma bergan / tovar olgan)
    dokonlar = hisob.mijoz_dokonlar(profil)

    # Do'kon so'rovidan (Buyurtma) kelgan bo'lsa — manzilni avtomatik tanlaymiz
    tanlangan_dokon_id = request.GET.get('dokon') or ''
    buyurtma_id = request.GET.get('buyurtma') or ''
    buyurtma = None
    if buyurtma_id:
        buyurtma = (Buyurtma.objects.filter(id=_raqam(buyurtma_id), distribyutor=profil)
                    .exclude(holat__in=['bekor', 'yetkazildi'])
                    .select_related('dokon').prefetch_related('mahsulotlar').first())
        if buyurtma and buyurtma.jonatmalar.exclude(holat='bekor').exists():
            from django.contrib import messages
            messages.warning(request, f"Buyurtma #{buyurtma.id} bo'yicha jo'natma allaqachon yaratilgan.")
            return redirect('yetkazuvchi_jonatmalar')
        if buyurtma and buyurtma.dokon_id:
            tanlangan_dokon_id = str(buyurtma.dokon_id)
    # Buyurtmadagi katalog mahsulotlari sonini oldindan to'ldiramiz
    oldindan = {}
    erkin_qatorlar = []
    if buyurtma:
        for bm in buyurtma.mahsulotlar.all():
            if bm.mahsulot_id:
                oldindan[bm.mahsulot_id] = oldindan.get(bm.mahsulot_id, 0) + bm.soni
            else:
                erkin_qatorlar.append(bm)
    for m in mahsulotlar:
        m.oldindan = oldindan.get(m.id) or 0

    return render(request, 'yetkazib_beruvchi/jonatma_yaratish.html', {
        'profil': profil,
        'mahsulotlar': mahsulotlar,
        'yetkazuvchilar': yetkazuvchilar,
        'dokonlar': dokonlar,
        'tanlangan_dokon_id': str(tanlangan_dokon_id),
        'buyurtma': buyurtma,
        'erkin_qatorlar': erkin_qatorlar,
        'birliklar': hisob.BIRLIKLAR,
    })


@login_required
@require_POST
def distribyutor_jonatma_yuborish(request):
    """Jo'natma yaratish API"""
    profil = _get_distribyutor(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)

    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError("JSON obyekt emas")
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)

    mahsulotlar_data = data.get('mahsulotlar', [])
    if not isinstance(mahsulotlar_data, list) or len(mahsulotlar_data) > 300:
        return JsonResponse({'error': "Mahsulotlar ro'yxati noto'g'ri"}, status=400)
    yetkazuvchi_id = data.get('yetkazuvchi_id')
    izoh = str(data.get('izoh', '') or '')[:1000]
    dokon_id = data.get('dokon_id')
    manzil_txt = str(data.get('manzil') or '').strip()[:300]

    def _f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    lat = _f(data.get('lat'))
    lng = _f(data.get('lng'))

    def _sana(s):
        """'14.07.2026' yoki '14072026' -> date; bo'lmasa None."""
        s = (s or '').strip().replace('.', '').replace('/', '').replace('-', '')
        if len(s) != 8 or not s.isdigit():
            return None
        from datetime import date
        try:
            return date(int(s[4:8]), int(s[2:4]), int(s[0:2]))
        except ValueError:
            return None

    chiqish_sana = _sana(data.get('chiqish_sana'))
    from .models import TOLOV_USULLARI
    tolov_usuli = str(data.get('tolov_usuli') or '')
    if tolov_usuli not in dict(TOLOV_USULLARI):
        tolov_usuli = ''          # "keyin belgilayman" — yetkazilgach eslatma boradi

    if not mahsulotlar_data:
        return JsonResponse({'error': 'Mahsulot tanlang'}, status=400)

    # Yetkazuvchi MAJBURIY: tovar omborni egasiz tark etmasin (kim olib ketgani doim ma'lum).
    if not yetkazuvchi_id:
        return JsonResponse({'error': "Yetkazuvchini (haydovchini) tanlang — usiz jo'natma yaratilmaydi"}, status=400)
    # Faqat shu distribyutor so'rovini qabul qilgan yetkazuvchi tanlanishi mumkin.
    yetkazuvchi = YetkazibBeruvchiProfil.objects.filter(
        id=_raqam(yetkazuvchi_id), sorovlar__distribyutor=profil,
        sorovlar__holat='qabul_qilindi').first()
    if not yetkazuvchi:
        return JsonResponse({'error': 'Yetkazuvchi topilmadi'}, status=404)

    # Do'kon buyurtmasi asosida bo'lsa — manzil shu buyurtma do'koni
    buyurtma = None
    if data.get('buyurtma_id'):
        from buyurtma.models import Buyurtma
        buyurtma = (Buyurtma.objects.filter(id=_raqam(data.get('buyurtma_id')), distribyutor=profil)
                    .exclude(holat__in=['bekor', 'yetkazildi']).first())
        if not buyurtma:
            return JsonResponse({'error': "Buyurtma topilmadi yoki yopilgan"}, status=404)
        if buyurtma.jonatmalar.exclude(holat='bekor').exists():
            return JsonResponse({'error': f"Buyurtma #{buyurtma.id} bo'yicha jo'natma allaqachon yaratilgan"},
                                status=409)

    # Manzil do'koni — faqat savdo aloqasi bor do'kon. Do'konsiz (platformada yo'q
    # do'kon) jo'natma faqat yetkazish uchun: uni hech bir do'kon omboriga qabul qila olmaydi.
    manzil_dokon = None
    if dokon_id:
        manzil_dokon = hisob.mijoz_dokonlar(profil).filter(id=_raqam(dokon_id)).first()
        if not manzil_dokon:
            return JsonResponse({'error': "Do'kon topilmadi"}, status=404)
    elif buyurtma:
        manzil_dokon = buyurtma.dokon
    if buyurtma and manzil_dokon and manzil_dokon.id != buyurtma.dokon_id:
        return JsonResponse({'error': "Buyurtma boshqa do'konniki"}, status=400)
    if not manzil_dokon and not manzil_txt and (lat is None or lng is None):
        return JsonResponse({'error': "Yetkazish manzilini tanlang (do'kon yoki xarita)"}, status=400)

    try:
        with transaction.atomic():
            jonatma = Jonatma.objects.create(
                distribyutor=profil,
                yetkazuvchi=yetkazuvchi,
                izoh=izoh,
                holat='qabul_kutilmoqda',
                manzil_dokon=manzil_dokon,
                buyurtma=buyurtma,
                lat=lat,
                lng=lng,
                manzil_txt=manzil_txt,
                chiqish_sana=chiqish_sana,
                tolov_usuli=tolov_usuli,
            )
            jami = Decimal('0')
            for item in mahsulotlar_data:
                if not isinstance(item, dict):
                    raise ValueError("Mahsulot ma'lumoti noto'g'ri")
                m = Mahsulot.objects.get(id=_raqam(item.get('id')), distribyutor=profil, dokon__isnull=True)
                try:
                    soni = Decimal(str(item['soni']))
                except (InvalidOperation, TypeError, KeyError):
                    raise ValueError("Mahsulot soni noto'g'ri kiritilgan")
                if not soni.is_finite():
                    raise ValueError("Mahsulot soni noto'g'ri kiritilgan")
                if soni <= 0:
                    continue
                if soni > 1000000:
                    raise ValueError("Mahsulot soni juda katta")
                # Har bir tovar omborda barkodini skanerlab (yoki yozib) tasdiqlanadi —
                # adashib boshqa tovar yoki sanab chiqilmagan tovar ketib qolmasin.
                if not (m.barkod or '').strip():
                    raise ValueError(f"{m.nomi}: katalogda barkod yo'q — avval mahsulotga barkod qo'shing")
                if str(item.get('barkod') or '').strip().upper() != m.barkod.strip().upper():
                    raise ValueError(f"{m.nomi}: barkod skanerlab tasdiqlanmagan")
                # Ombordan faqat qoldiq yetsagina (atomik F()) kamaytiramiz —
                # bir vaqtda bir necha jo'natma bo'lsa ham minusga tushmaydi.
                kamaydi = Mahsulot.objects.filter(
                    id=m.id, soni__gte=soni
                ).update(soni=F('soni') - soni)
                if not kamaydi:
                    m.refresh_from_db(fields=['soni'])
                    raise ValueError(f"{m.nomi} yetarli emas (qoldi: {m.soni})")
                JonatmaMahsulot.objects.create(
                    jonatma=jonatma,
                    mahsulot=m,
                    mahsulot_nomi=m.nomi,
                    barkod=m.barkod or '',
                    soni=soni,
                    birlik=hisob.birlik_tozala(m.birlik),          # katalogdagi birlik: blok -> blok, kg -> kg
                    narx=m.narx,
                    tugash_sana=_sana(item.get('tugash')),
                    qadoq=m.qadoqdagi_soni or 1,
                )
                jami += m.narx * soni

            if not jonatma.mahsulotlar.exists():
                raise ValueError("Kamida bitta mahsulot soni 0 dan katta bo'lsin")
            if jami >= Decimal('10000000000000'):
                raise ValueError("Jo'natma summasi juda katta")
            # Nasiya sharti: limit oshsa yoki muddati o'tgan qarz bo'lsa — ogohlantiramiz
            if manzil_dokon:
                muammolar, _h = hisob.nasiya_tekshir(profil, manzil_dokon, jami)
                if muammolar and (_h['bloklash'] or not data.get('majburan')):
                    raise _NasiyaOgohlantirish(muammolar, _h['bloklash'])
            jonatma.jami_summa = jami
            jonatma.save(update_fields=['jami_summa'])
            buyurtma_sinxron(jonatma, 'tayyorlanmoqda')

    except _NasiyaOgohlantirish as e:
        return JsonResponse({
            'error': ("Jo'natish to'xtatildi: " if e.bloklangan else "Diqqat: ") + "; ".join(e.muammolar),
            'ogohlantirish': e.muammolar, 'bloklangan': e.bloklangan,
        }, status=409)
    except (Mahsulot.DoesNotExist, ValueError, TypeError) as e:
        if isinstance(e, Mahsulot.DoesNotExist):
            return JsonResponse({'error': 'Mahsulot topilmadi'}, status=404)
        return JsonResponse({'error': str(e)}, status=400)

    if jonatma.manzil_dokon_id:
        hisob._xabar(jonatma.manzil_dokon.foydalanuvchi,
                     f"{profil.kompaniya_nomi} jo'natma #{jonatma.id} yubordi: {hisob._pul(jonatma.jami_summa)} so'm"
                     + (f" · to'lov: {jonatma.get_tolov_usuli_display()}" if jonatma.tolov_usuli else ''),
                     havola='/product/mahsulot/jonatma-qabul/')
    return JsonResponse({
        'status': 'ok',
        'jonatma_id': jonatma.id,
        'barkod': jonatma.barkod,
    })


# ─── DISTRIBYUTOR ↔ DO'KON HISOB-KITOBI (nasiya, akt-sverka) ─────────────────

@login_required
def distribyutor_hisob(request):
    """Distribyutor: har bir mijoz do'kon bo'yicha olgan / to'lagan / qarz."""
    profil = _get_distribyutor(request.user)
    if not profil:
        return redirect('login')
    qatorlar = hisob.dokonlar_balanslari(profil)
    from decimal import Decimal
    jami_qarz = sum((q['qarz'] for q in qatorlar if q['qarz'] > 0), Decimal('0'))
    return render(request, 'distribyutor/hisob.html', {
        'profil': profil,
        'qatorlar': qatorlar,
        'jami_qarz': jami_qarz,
        'jami_muddati_otgan': sum((q['muddati_otgan'] for q in qatorlar), Decimal('0')),
        'qarzdorlar_soni': sum(1 for q in qatorlar if q['qarz'] > 0),
    })


@login_required
def distribyutor_hisob_dokon(request, dokon_id):
    """Distribyutor: bitta do'kon bilan akt-sverka + to'lov kiritish."""
    profil = _get_distribyutor(request.user)
    if not profil:
        return redirect('login')
    dokon = get_object_or_404(hisob.mijoz_dokonlar(profil), id=dokon_id)
    return render(request, 'distribyutor/hisob_dokon.html', {
        'profil': profil,
        'dokon': dokon,
        'holat': hisob.qarz_holati(profil, dokon),
        'balans': hisob.dokon_balansi(profil, dokon),
        'qatorlar': list(reversed(hisob.akt_sverka(profil, dokon))),
        'tolov_turlari': DistribyutorTolov.TOLOV_TURI,
        'ochiq_jonatmalar': Jonatma.objects.filter(
            distribyutor=profil, manzil_dokon=dokon, dokon_qabul=True).order_by('-yaratilgan')[:30],
    })


@login_required
@require_POST
def distribyutor_tolov_qosh(request, dokon_id):
    """Do'kondan olingan to'lovni yozish (distribyutor)."""
    profil = _get_distribyutor(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    from users.services import ServiceError
    from users.models import DokonEgasiProfil, Bildirishnoma
    dokon = DokonEgasiProfil.objects.filter(id=dokon_id).first()
    if not dokon:
        return JsonResponse({'error': "Do'kon topilmadi"}, status=404)
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError("JSON obyekt emas")
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)
    jonatma = None
    if data.get('jonatma_id'):
        jonatma = Jonatma.objects.filter(id=_raqam(data.get('jonatma_id')), distribyutor=profil).first()
        if not jonatma:
            return JsonResponse({'error': "Jo'natma topilmadi"}, status=404)
    try:
        t = hisob.tolov_qayd(profil, dokon, data.get('summa'), data.get('tolov_turi') or 'naqd',
                             data.get('izoh') or '', kiritdi=request.user, jonatma=jonatma)
    except ServiceError as e:
        return JsonResponse({'error': e.message}, status=e.code)
    try:
        Bildirishnoma.yubor(dokon.foydalanuvchi,
                            f"{profil.kompaniya_nomi}: {t.summa:,.0f} so'm to'lov qabul qilindi".replace(',', ' '),
                            havola='/order/distribyutor-hisob/')
    except Exception:
        logger.warning("distribyutor_tolov_qosh: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
        pass
    return JsonResponse({'status': 'ok', 'balans': {k: str(v) for k, v in hisob.dokon_balansi(profil, dokon).items()}})


@login_required
def dokon_distribyutor_hisob(request):
    """Do'kon egasi: distribyutorlarga qarzim (faqat ko'rish, to'lovni distribyutor kiritadi)."""
    if request.user.rol != 'dokon_egasi':
        return redirect('home')
    from users.services import foydalanuvchi_dokoni
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return redirect('home')
    from . import onlayn_tolov
    from .models import OnlaynTolov
    if onlayn_tolov.yoqilgan():
        # To'lov sahifasidan qaytdi: webhook kelmagan bo'lsa ham to'lov holati TezCheck'dan so'raladi
        for ot in (OnlaynTolov.objects.filter(dokon=dokon, provayder='tezcheck', holat='kutilmoqda',
                                              yaratilgan__gte=timezone.now() - timedelta(days=2))
                   .select_related('distribyutor', 'dokon').order_by('-id')[:2]):
            onlayn_tolov.tezcheck_holat_yangila(ot)
    qatorlar = hisob.distribyutorlar_balanslari(dokon)
    # Onlayn to'lay oladigan distribyutorlar (ro'yxatda "Onlayn to'lash" belgisi)
    onlayn_hammasi = onlayn_tolov.dokon_tolay_oladi(q['distribyutor'].id for q in qatorlar)
    tanlangan = None
    sverka = []
    tanlangan_qarz = Decimal('0')
    d_id = request.GET.get('d')
    if d_id and str(d_id).isdigit():
        # Faqat savdo aloqasi bor distribyutor (begona distribyutor id'si bilan sahifa ochilmaydi)
        tanlangan = next((q['distribyutor'] for q in qatorlar if q['distribyutor'].id == int(d_id)), None)
        if tanlangan:
            sverka = list(reversed(hisob.akt_sverka(tanlangan, dokon)))
            tanlangan_qarz = hisob.dokon_balansi(tanlangan, dokon)['qarz']
    onlayn = onlayn_hammasi.get(tanlangan.id) if tanlangan else None
    return render(request, 'buyurtma/distribyutor_hisobim.html', {
        'qatorlar': qatorlar,
        'jami_qarz': sum((q['qarz'] for q in qatorlar if q['qarz'] > 0), Decimal('0')),
        'tanlangan': tanlangan,
        'sverka': sverka,
        'onlayn': onlayn,
        'onlayn_idlar': set(onlayn_hammasi),
        'plitkalar': onlayn_tolov.tezcheck_plitkalar(onlayn) if onlayn and onlayn.tezcheck_yoqilgan else [],
        'tanlangan_qarz': tanlangan_qarz,
    })



# ─── HAYDOVCHI: do'kondan pul olish va kechqurun kassaga topshirish ───────────

@login_required
@require_POST
def haydovchi_tolov(request, jonatma_id):
    """Yetkazuvchi do'kondan olgan pulni yozadi (o'z jo'natmasi uchun).
    Pul distribyutor kassasiga topshirilguncha 'topshirildi=False' turadi."""
    profil = _get_yetkazuvchi(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    j = (Jonatma.objects.filter(id=_raqam(jonatma_id), yetkazuvchi=profil)
         .select_related('distribyutor', 'manzil_dokon').first())
    if not j or not j.manzil_dokon_id:
        return JsonResponse({'error': "Jo'natma topilmadi"}, status=404)
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)
    from users.services import ServiceError
    tur = data.get('tolov_turi') or 'naqd'
    # Qabulda avtomatik yozilgan to'lov ustiga ikkinchi marta yozilmasin
    if j.tolov_usuli in ('naqd', 'otkazma') and j.tolovlar.exists():
        return JsonResponse({'error': "Bu jo'natma to'lovi allaqachon yozilgan"}, status=409)
    try:
        t = hisob.tolov_qayd(j.distribyutor, j.manzil_dokon, data.get('summa'), tur, data.get('izoh') or '',
                             kiritdi=request.user, jonatma=j, topshirildi=(tur != 'naqd'))
    except ServiceError as e:
        return JsonResponse({'error': e.message}, status=e.code)
    if not j.tolov_usuli:                     # haydovchi pulni oldi — jo'natma to'lovi ham belgilanadi
        Jonatma.objects.filter(id=j.id).update(tolov_usuli='naqd' if tur == 'naqd' else 'otkazma')
    hisob._xabar(j.distribyutor.foydalanuvchi,
                 f"Haydovchi {j.manzil_dokon.dokon_nomi} dan {hisob._pul(t.summa)} so'm oldi ({t.get_tolov_turi_display()}) · #{j.id}",
                 havola='/distribyutor/haydovchi-kassa/')
    return JsonResponse({'status': 'ok', 'tolov_id': t.id})


@login_required
def haydovchi_kassa(request):
    """Distribyutor: har bir haydovchida qancha naqd pul turibdi (hali topshirilmagan)."""
    profil = _get_distribyutor(request.user)
    if not profil:
        return redirect('login')
    from django.db.models import Sum, Count
    qatorlar = (DistribyutorTolov.objects.filter(distribyutor=profil, topshirildi=False)
                .values('kiritdi', 'kiritdi__first_name', 'kiritdi__username')
                .annotate(summa=Sum('summa'), soni=Count('id')).order_by('-summa'))
    oxirgi = (DistribyutorTolov.objects.filter(distribyutor=profil, topshirildi=False)
              .select_related('dokon', 'kiritdi', 'jonatma')[:100])
    return render(request, 'distribyutor/haydovchi_kassa.html', {
        'qatorlar': qatorlar, 'oxirgi': oxirgi,
    })


@login_required
@require_POST
def haydovchi_topshirdi(request, foydalanuvchi_id):
    """Distribyutor haydovchidan naqd pulni qabul qildi — uning barcha ochiq to'lovlari yopiladi."""
    profil = _get_distribyutor(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    from django.utils import timezone
    n = (DistribyutorTolov.objects.filter(distribyutor=profil, topshirildi=False,
                                          kiritdi_id=_raqam(foydalanuvchi_id))
         .update(topshirildi=True, topshirilgan=timezone.now()))
    return JsonResponse({'status': 'ok', 'soni': n})



@login_required
@require_POST
def distribyutor_nasiya_shart(request, dokon_id):
    """Distribyutor do'kon uchun nasiya limiti va to'lov muddatini belgilaydi."""
    profil = _get_distribyutor(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    dokon = hisob.mijoz_dokonlar(profil).filter(id=_raqam(dokon_id)).first()
    if not dokon:
        return JsonResponse({'error': "Do'kon topilmadi"}, status=404)
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)
    from users.services import ServiceError
    try:
        hisob.nasiya_shart_saqla(profil, dokon, data.get('limit'), data.get('kun'), data.get('bloklash'))
    except ServiceError as e:
        return JsonResponse({'error': e.message}, status=e.code)
    return JsonResponse({'status': 'ok'})


# ═══ GPS — JONLI KUZATUV ═══════════════════════════════════════════════════════

@login_required
@require_POST
def joylashuv_yubor(request):
    """Haydovchi telefoni yuk yo'lda bo'lganda har ~10 soniyada joylashuv yuboradi."""
    profil = _get_yetkazuvchi(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    gps, xato = _gps_talab(request)
    if xato:
        return xato
    faol = Jonatma.objects.filter(yetkazuvchi=profil, holat__in=kuzatuv.FAOL_HOLATLAR).count()
    if faol:
        kuzatuv.joylashuv_yoz(profil, *gps)
    return JsonResponse({'status': 'ok', 'faol': faol})


@login_required
@require_POST
def joylashuv_navbat(request):
    """Internet uzilgan paytda telefonda to'plangan GPS nuqtalari — asl vaqti bilan (eskisi birinchi).
    Kelajakdagi yoki 12 soatdan eski nuqta qabul qilinmaydi; yaroqsiz nuqta jim tashlab yuboriladi."""
    from datetime import timedelta
    from django.utils.dateparse import parse_datetime
    profil = _get_yetkazuvchi(request.user)
    if not profil:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    try:
        data = json.loads(request.body)
        nuqtalar = data.get('nuqtalar') if isinstance(data, dict) else None
        if not isinstance(nuqtalar, list):
            raise ValueError
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)
    if not Jonatma.objects.filter(yetkazuvchi=profil, holat__in=kuzatuv.FAOL_HOLATLAR).exists():
        return JsonResponse({'status': 'ok', 'yozildi': 0})
    hozir, yozildi = timezone.now(), 0
    for n in sorted((x for x in nuqtalar[:500] if isinstance(x, dict)), key=lambda x: str(x.get('vaqt', ''))):
        vaqt = parse_datetime(str(n.get('vaqt') or ''))
        if not vaqt or timezone.is_naive(vaqt) or vaqt > hozir + timedelta(minutes=1) or vaqt < hozir - timedelta(hours=12):
            continue
        try:
            gps = kuzatuv.gps_ol(n)
        except kuzatuv.GpsXato:
            continue
        kuzatuv.joylashuv_yoz(profil, *gps, majburan=True, vaqt=vaqt)
        yozildi += 1
    return JsonResponse({'status': 'ok', 'yozildi': yozildi})


@login_required
def kuzatuv_sahifa(request):
    """Jonli xarita: rolga qarab ko'rinadigan, yo'ldagi jo'natmalar."""
    return render(request, 'yetkazib_beruvchi/kuzatuv.html', {
        'tanlangan': _raqam(request.GET.get('j')),
    })


@login_required
def kuzatuv_json(request):
    """Yo'ldagi (va oxirgi 24 soatda yetkazilgan) jo'natmalar — xarita har 5 soniyada so'raydi."""
    from datetime import timedelta
    qs = kuzatuv.korinadigan_jonatmalar(request.user)
    tanlangan = _raqam(request.GET.get('j'))
    kecha = timezone.now() - timedelta(hours=24)
    qs = qs.filter(Q(holat__in=kuzatuv.FAOL_HOLATLAR) | Q(holat='yetkazildi', yetkazilgan_vaqt__gte=kecha)
                   | Q(id=tanlangan or 0)).order_by('-yangilangan')[:50]
    return JsonResponse({'status': 'ok', 'jonatmalar': [
        kuzatuv.kuzatuv_malumot(j, yol=(tanlangan == j.id or j.holat in kuzatuv.FAOL_HOLATLAR)) for j in qs]})


# ─── ONLAYN TO'LOV: Payme / Click ─────────────────────────────────────────────

_ONLAYN_MAYDONLAR = {
    'payme': ('payme_merchant_id', 'payme_kalit'),
    'click': ('click_service_id', 'click_merchant_id', 'click_secret'),
    'tezcheck': ('tezcheck_api_kalit', 'tezcheck_kassa_kodi', 'tezcheck_webhook_sir'),
}
_ONLAYN_NOMI = {'payme': 'Payme', 'click': 'Click', 'tezcheck': 'TezCheck'}


def _tezcheck_tekshir(request, s):
    """TezCheck kalitini tekshiradi va kassadagi to'lov usullarini saqlaydi (natija — xabar)."""
    from users.services import ServiceError
    from . import onlayn_tolov
    try:
        usullar = onlayn_tolov.tezcheck_usullar_yangila(s)
    except ServiceError as e:
        messages.error(request, e.message)
        return
    nomlar = ', '.join(u['name'] for u in usullar if u.get('name'))
    if nomlar:
        messages.success(request, f"TezCheck ulandi. Yoqilgan to'lov usullari: {nomlar}")
    else:
        messages.warning(request, "TezCheck ulandi, lekin kassada hali to'lov usuli yoqilmagan "
                                  "(TezCheck kabinetida Click, Payme, Uzum va kartalarni yoqing)")


@login_required
def distribyutor_onlayn_sozlama(request):
    """Distribyutor o'z Payme / Click kassasi kalitlarini kiritadi (pul to'g'ridan-to'g'ri unga tushadi)."""
    from .models import OnlaynTolovSozlama
    from . import onlayn_tolov
    profil = _get_distribyutor(request.user)
    if not profil:
        return redirect('home')
    s, _ = OnlaynTolovSozlama.objects.get_or_create(distribyutor=profil)
    onlayn_yoqilgan = getattr(settings, 'ONLAYN_TOLOV', False)
    if request.method == 'POST' and request.POST.get('amal') == 'tezcheck_tekshir' and onlayn_yoqilgan:
        _tezcheck_tekshir(request, s)
        return redirect('distribyutor_onlayn_sozlama')
    # Ulanishni uzish: kalitlar bazadan butunlay o'chadi (sahifada hech qachon ko'rsatilmaydi)
    uzish = request.POST.get('amal', '')[6:] if request.method == 'POST' and request.POST.get('amal', '').startswith('uzish_') else ''
    if uzish in _ONLAYN_MAYDONLAR and onlayn_yoqilgan:
        for maydon in _ONLAYN_MAYDONLAR[uzish]:
            setattr(s, maydon, '')
        if uzish == 'tezcheck':
            s.tezcheck_usullar = []
        s.save()
        messages.success(request, f"{_ONLAYN_NOMI[uzish]} ulanishi uzildi, kalitlar o'chirildi")
        return redirect('distribyutor_onlayn_sozlama')
    if request.method == 'POST' and request.POST.get('amal') == 'stir_eslat':
        from users.services import ServiceError
        try:
            n = hisob.stir_eslatmasi(profil)
            messages.success(request, f"{n} ta do'konga STIR kiritish haqida eslatma yuborildi")
        except ServiceError as e:
            messages.error(request, e.message)
        return redirect('distribyutor_onlayn_sozlama')
    if request.method == 'POST':
        # Onlayn to'lov o'chiq bo'lsa — kalit maydonlari formada yo'q: saqlangan kalitlarga TEGILMAYDI
        tc_yangi = False
        if onlayn_yoqilgan:
            # Saqlangan qiymatlar sahifaga HECH QACHON chiqarilmaydi (faqat oxirgi 4 belgisi) — maydon bo'sh
            # qoldirilsa eskisi saqlanadi; o'chirish — "Uzish" tugmasi bilan.
            for maydonlar in _ONLAYN_MAYDONLAR.values():
                for maydon in maydonlar:
                    qiymat = ''.join((request.POST.get(maydon) or '').split())[:s._meta.get_field(maydon).max_length]
                    if qiymat and qiymat != getattr(s, maydon):
                        setattr(s, maydon, qiymat)
                        tc_yangi = tc_yangi or maydon in ('tezcheck_api_kalit', 'tezcheck_kassa_kodi')
            s.payme_test = request.POST.get('payme_test') == 'on'
            s.tezcheck_sinov = request.POST.get('tezcheck_sinov') == 'on'
            s.save()
        # Hisob-faktura rekvizitlari
        profil.mchj_nomi = (request.POST.get('mchj_nomi') or '').strip()[:200]
        profil.soliq_raqami = ''.join(ch for ch in (request.POST.get('soliq_raqami') or '') if ch.isdigit())[:20]
        profil.manzil = (request.POST.get('manzil') or '').strip()[:500]
        try:
            qqs = Decimal(str(request.POST.get('qqs_stavka') or '0').replace(',', '.'))
        except InvalidOperation:
            qqs = Decimal('0')
        profil.qqs_stavka = qqs if qqs.is_finite() and Decimal('0') <= qqs <= Decimal('50') else Decimal('0')
        profil.save(update_fields=['mchj_nomi', 'soliq_raqami', 'manzil', 'qqs_stavka'])
        messages.success(request, "To'lov va rekvizitlar saqlandi" if onlayn_yoqilgan else "Rekvizitlar saqlandi")
        if tc_yangi and s.tezcheck_api_kalit and s.tezcheck_kassa_kodi:
            _tezcheck_tekshir(request, s)       # yangi kalit — darhol tekshiriladi, kassadagi usullar olinadi
        return redirect('distribyutor_onlayn_sozlama')
    asos = request.build_absolute_uri('/')[:-1]
    return render(request, 'distribyutor/onlayn_tolov.html', {
        's': s, 'profil': profil, 'hisob_maydoni': onlayn_tolov.PAYME_HISOB_MAYDONI,
        'payme_url': f"{asos}/distribyutor/onlayn/payme/{profil.id}/",
        'click_prepare_url': f"{asos}/distribyutor/onlayn/click/{profil.id}/prepare/",
        'click_complete_url': f"{asos}/distribyutor/onlayn/click/{profil.id}/complete/",
        'tezcheck_url': f"{asos}/distribyutor/onlayn/tezcheck/{profil.id}/",
        'uzish_formalar': [('payme', 'Payme'), ('click', 'Click'), ('tezcheck', 'TezCheck')],
        'tolovlar': profil.onlayn_tolovlar.select_related('dokon')[:50],
        'efaktura': hisob.efaktura_tayyorligi(profil),
    })


@csrf_exempt
def payme_endpoint(request, distribyutor_id):
    """Payme Merchant API (JSON-RPC 2.0). Javob har doim HTTP 200 — xato JSON ichida."""
    from . import onlayn_tolov
    if request.method != 'POST':
        return JsonResponse({'jsonrpc': '2.0', 'id': None,
                             'error': {'code': -32300, 'message': onlayn_tolov._xabar3("Faqat POST")}})
    try:
        data = json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({'jsonrpc': '2.0', 'id': None,
                             'error': {'code': -32700, 'message': onlayn_tolov._xabar3("JSON xato")}})
    profil = DistribyutorProfil.objects.filter(id=distribyutor_id).first()
    if not profil:
        return JsonResponse({'jsonrpc': '2.0', 'id': data.get('id') if isinstance(data, dict) else None,
                             'error': {'code': -32504, 'message': onlayn_tolov._xabar3("Ruxsat yo'q")}})
    return JsonResponse(onlayn_tolov.payme_rpc(profil, request.META.get('HTTP_AUTHORIZATION', ''), data))


@csrf_exempt
@require_POST
def click_endpoint(request, distribyutor_id, bosqich):
    """Click Shop API: prepare (action=0) va complete (action=1). Parametrlar form-data bilan keladi."""
    from . import onlayn_tolov
    profil = DistribyutorProfil.objects.filter(id=distribyutor_id).first()
    p = request.POST.dict()
    if not profil:
        return JsonResponse(onlayn_tolov._click_javob(p, -1, 'SIGN CHECK FAILED'))
    natija = (onlayn_tolov.click_prepare if bosqich == 'prepare' else onlayn_tolov.click_complete)(profil, p)
    return JsonResponse(natija)


@csrf_exempt
@require_POST
def tezcheck_webhook(request, distribyutor_id):
    """TezCheck webhook (kabinetda endpoint sifatida qo'shiladi). Imzo xom tanadan tekshiriladi (request.body)."""
    from . import onlayn_tolov
    profil = DistribyutorProfil.objects.filter(id=distribyutor_id).first()
    if not profil:
        return JsonResponse({'ok': False}, status=404)
    status, javob = onlayn_tolov.tezcheck_webhook(profil, request.headers, request.body)
    return JsonResponse(javob, status=status)


@login_required
@require_POST
def dokon_onlayn_tolash(request, distribyutor_id):
    """Do'kon egasi distribyutor qarzini Payme, Click yoki TezCheck orqali to'laydi: to'lov yaratiladi va
    provayder sahifasiga o'tiladi."""
    from users.services import ServiceError, foydalanuvchi_dokoni
    from . import onlayn_tolov
    if request.user.rol != 'dokon_egasi':
        return redirect('home')
    if not getattr(settings, 'ONLAYN_TOLOV', False):
        messages.error(request, "Onlayn to'lov hozircha yoqilmagan — distribyutorga naqd yoki o'tkazma bilan to'lang")
        return redirect('dokon_distribyutor_hisob')
    dokon = foydalanuvchi_dokoni(request.user)
    profil = DistribyutorProfil.objects.filter(id=distribyutor_id).first()
    if not dokon or not profil:
        return redirect('dokon_distribyutor_hisob')
    # TezCheck plitkasi (click/payme/karta/uzum) bosilgan bo'lsa — provayder TezCheck, kanal — tanlangan tizim
    kanal = (request.POST.get('tc_kanal') or '').strip().lower()[:20]
    provayder = 'tezcheck' if kanal else request.POST.get('provayder')
    try:
        ot = onlayn_tolov.tolov_yarat(dokon, profil, request.POST.get('summa'), provayder, request.user)
    except ServiceError as e:
        messages.error(request, e.message)
        return redirect(f"{reverse('dokon_distribyutor_hisob')}?d={profil.id}")
    qaytish = request.build_absolute_uri(f"{reverse('dokon_distribyutor_hisob')}?d={profil.id}")
    try:
        return redirect(onlayn_tolov.tolov_havolasi(ot, qaytish, kanal))
    except ServiceError as e:
        ot.holat = 'bekor'
        ot.save(update_fields=['holat'])
        messages.error(request, e.message)
        return redirect(f"{reverse('dokon_distribyutor_hisob')}?d={profil.id}")


@login_required
def jonatma_hisob_faktura(request, jonatma_id):
    """Jo'natma hisob-fakturasi (PDF): distribyutor ham, qabul qiluvchi do'kon egasi ham yuklab oladi."""
    from django.http import Http404, HttpResponse
    from users.services import foydalanuvchi_dokoni
    from .hujjat import hisob_faktura_pdf
    j = Jonatma.objects.select_related('distribyutor', 'manzil_dokon').filter(id=jonatma_id).first()
    profil = _get_distribyutor(request.user)
    dokon = foydalanuvchi_dokoni(request.user) if request.user.rol == 'dokon_egasi' else None
    if not j or not ((profil and j.distribyutor_id == profil.id) or (dokon and j.manzil_dokon_id == dokon.id)):
        raise Http404("Jo'natma topilmadi")
    javob = HttpResponse(hisob_faktura_pdf(j), content_type='application/pdf')
    javob['Content-Disposition'] = f'inline; filename="hisob-faktura-{j.id}.pdf"'
    return javob

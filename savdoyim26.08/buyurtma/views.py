import logging
import json
from decimal import Decimal, InvalidOperation
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.db import transaction
from django.core.paginator import Paginator
from .models import (
    Buyurtma, BuyurtmaMahsulot,
    MijozBuyurtma, Savat, SavatItem,
)
from .services import OrderService, sotuvchi_dokoni
from users.models import DistribyutorProfil, DokonEgasiProfil
from users.services import ServiceError, json_ok, json_err
from mahsulot.models import Mahsulot, miqdor_json
from users.sorov import butun_id

logger = logging.getLogger(__name__)


def _req_data(request):
    """JSON yoki form POST — bir xil dict qaytaradi."""
    if request.content_type and 'json' in request.content_type:
        try:
            d = json.loads(request.body)
        except Exception:
            return {}
        return d if isinstance(d, dict) else {}       # ro'yxat/satr/null -> bo'sh (500 emas)
    return request.POST


def _raqam(v):
    """URL/JSON'dan kelgan id -> int yoki None ('abc', [], None -> None; 500 emas, 404)."""
    s = str(v).strip() if v is not None else ''
    return int(s) if s.isdigit() and len(s) < 19 else None


def _decimal(value, default='0'):
    try:
        d = Decimal(str(value if value not in (None, '') else default))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Narx noto'g'ri kiritilgan")
    if not d.is_finite():
        raise ValueError("Raqam noto'g'ri kiritilgan")
    return d


def _get_dokon(user):
    if user.rol == 'dokon_egasi':
        try:
            return user.dokon_profil
        except DokonEgasiProfil.DoesNotExist:
            return None
    return None


# ═══════════════════════════════════════════════
#  B2B BUYURTMA (do'kon -> distribyutor) — mavjud oqim
# ═══════════════════════════════════════════════
@login_required
def buyurtmalar_royxat(request):
    user = request.user
    if user.rol == 'dokon_egasi':
        dokon = _get_dokon(user)
        buyurtmalar = Buyurtma.objects.filter(dokon=dokon).select_related('dokon', 'distribyutor').prefetch_related('mahsulotlar').order_by('-yaratilgan') if dokon else []
    elif user.rol == 'distribyutor':
        try:
            buyurtmalar = Buyurtma.objects.filter(distribyutor=user.distribyutor_profil).select_related('dokon', 'distribyutor').prefetch_related('mahsulotlar').order_by('-yaratilgan')
        except Exception:
            buyurtmalar = []
    elif user.rol == 'yetkazib_beruvchi':
        try:
            buyurtmalar = Buyurtma.objects.filter(
                yetkazish__yetkazuvchi=user.yetkazuvchi_profil
            ).select_related('dokon', 'distribyutor').prefetch_related('mahsulotlar').order_by('-yaratilgan')
        except Exception:
            buyurtmalar = []
    else:
        buyurtmalar = []
    return render(request, 'buyurtma/royxat.html', {'buyurtmalar': buyurtmalar})


@login_required
def buyurtma_berish(request):
    if request.user.rol != 'dokon_egasi':
        return redirect('login')
    from obuna.cheklov import tugaganmi, cheklov_sahifa
    if tugaganmi(request.user):
        return cheklov_sahifa(request, 'Distribyutorga buyurtma')
    distribyutorlar = DistribyutorProfil.objects.filter(tasdiqlangan=True).order_by('kompaniya_nomi')
    return render(request, 'buyurtma/berish.html', {
        'distribyutorlar': distribyutorlar,
        'tanlangan': request.GET.get('d', ''),
    })


@login_required
def distribyutor_katalog(request, distribyutor_id):
    """Do'kon egasi uchun distribyutor katalogi (ulgurji narx + mavjud qoldiq)."""
    if request.user.rol != 'dokon_egasi':
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    from obuna.cheklov import tugaganmi, cheklov_json
    if tugaganmi(request.user):
        return cheklov_json()
    d = get_object_or_404(DistribyutorProfil, id=distribyutor_id, tasdiqlangan=True)
    q = (request.GET.get('q') or '').strip()[:60]
    qs = Mahsulot.objects.filter(distribyutor=d, dokon__isnull=True, faol=True)
    if q:
        qs = qs.filter(nomi__icontains=q)
    return JsonResponse({'status': 'ok', 'mahsulotlar': [
        {'id': m.id, 'nomi': m.nomi, 'narx': str(m.narx), 'soni': miqdor_json(m.soni),
         'birlik': m.birlik or 'dona', 'barkod': m.barkod or ''}
        for m in qs.order_by('nomi')[:300]
    ]})


@login_required
@require_POST
def buyurtma_yuborish(request):
    if request.user.rol != 'dokon_egasi':
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    from obuna.cheklov import tugaganmi, cheklov_json
    if tugaganmi(request.user):
        return cheklov_json()
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError("JSON obyekt emas")
    except Exception:
        return JsonResponse({'error': 'JSON xato'}, status=400)
    mahsulotlar = data.get('mahsulotlar', [])
    izoh = str(data.get('izoh', '') or '')[:1000]
    if not mahsulotlar or not isinstance(mahsulotlar, list):
        return JsonResponse({'error': 'Mahsulot tanlang'}, status=400)
    # OrderService bilan BIR XIL cheklovlar (ilgari bu view 200 qatorni qabul qilardi:
    # bitta so'rov bilan yuzlab qator yaratib, distribyutor panelini va bazani bo'g'ardi).
    from .services import MAX_QATOR, MAX_BIR_MAHSULOT
    if len(mahsulotlar) > MAX_QATOR:
        return JsonResponse({'error': f"Bitta buyurtmada ko'pi bilan {MAX_QATOR} xil mahsulot bo'ladi"}, status=400)
    distribyutor = DistribyutorProfil.objects.filter(
        id=_raqam(data.get('distribyutor_id')), tasdiqlangan=True).first()
    if not distribyutor:
        return JsonResponse({'error': 'Distribyutor topilmadi'}, status=404)
    dokon = _get_dokon(request.user)
    if not dokon:
        return JsonResponse({'error': 'Dokon topilmadi'}, status=404)

    qatorlar = []
    for item in mahsulotlar:
        if not isinstance(item, dict):
            return JsonResponse({'error': "Mahsulot ma'lumoti noto'g'ri"}, status=400)
        try:
            soni = _decimal(item.get('soni', 1), default='1')
        except ValueError:
            return JsonResponse({'error': "Mahsulot soni noto'g'ri"}, status=400)
        if soni <= 0 or soni > 1000000:
            return JsonResponse({'error': "Mahsulot soni noto'g'ri"}, status=400)
        if item.get('id'):
            # Faqat SHU distribyutor katalogidan — narx doim serverdan olinadi
            m = Mahsulot.objects.filter(id=_raqam(item.get('id')), distribyutor=distribyutor,
                                        dokon__isnull=True, faol=True).first()
            if not m:
                return JsonResponse({'error': 'Katalogda mahsulot topilmadi'}, status=404)
            qatorlar.append((m, m.nomi, soni, m.narx))
        else:
            # Katalogda yo'q tovar — erkin nom, narxni distribyutor keyin belgilaydi (0)
            nomi = str(item.get('nomi', '') or '').strip()[:200]
            if not nomi:
                return JsonResponse({'error': 'Mahsulot nomi kerak'}, status=400)
            qatorlar.append((None, nomi, soni, Decimal('0')))

    # Bitta mahsulot bir necha qatorda kelsa — jamlab tekshiramiz (cheklovni aylanib o'tmaslik)
    jamlangan = {}
    for m, nomi, soni, _narx in qatorlar:
        kalit = m.id if m else nomi.lower()
        jamlangan[kalit] = jamlangan.get(kalit, Decimal('0')) + soni
    for m, nomi, _soni, _narx in qatorlar:
        if jamlangan[m.id if m else nomi.lower()] > MAX_BIR_MAHSULOT:
            return JsonResponse(
                {'error': f"{nomi}: bitta buyurtmada ko'pi bilan {MAX_BIR_MAHSULOT} ta"}, status=400)

    with transaction.atomic():
        buyurtma = Buyurtma.objects.create(dokon=dokon, distribyutor=distribyutor, izoh=izoh)
        jami = Decimal('0')
        for m, nomi, soni, narx in qatorlar:
            BuyurtmaMahsulot.objects.create(
                buyurtma=buyurtma, mahsulot=m, mahsulot_nomi=nomi, soni=soni, narx=narx)
            jami += narx * soni
        if jami >= Decimal('10000000000000'):
            transaction.set_rollback(True)
            return JsonResponse({'error': "Buyurtma summasi juda katta"}, status=400)
        buyurtma.jami = jami
        buyurtma.save(update_fields=['jami'])

    try:
        from users.models import Bildirishnoma
        Bildirishnoma.yubor(distribyutor.foydalanuvchi,
                            f"Yangi buyurtma #{buyurtma.id}: {dokon.dokon_nomi}", havola='/order/buyurtma/')
    except Exception:
        logger.warning("bildirishnoma yuborilmadi (asosiy amal davom etadi)", exc_info=True)
    return JsonResponse({'status': 'ok', 'buyurtma_id': buyurtma.id})


@login_required
@require_POST
def buyurtma_holat(request, buyurtma_id):
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError("JSON obyekt emas")
    except Exception:
        return JsonResponse({'error': 'JSON xato'}, status=400)
    holat = data.get('holat')
    user = request.user
    if not isinstance(holat, str) or holat not in dict(Buyurtma.HOLAT):
        return JsonResponse({'error': "Noto'g'ri holat"}, status=400)
    try:
        if user.rol == 'distribyutor':
            b = Buyurtma.objects.get(id=buyurtma_id, distribyutor=user.distribyutor_profil)
            # "Yo'lda" va "Yetkazildi" faqat jo'natma orqali (haydovchi GPS, do'kon QR qabuli) — qo'lda
            # qo'yilsa do'kon omboriga tovar tushmaydi va qarz yozilmaydi.
            if holat in ('yolda', 'yetkazildi'):
                return JsonResponse({'error': "Bu holat jo'natma orqali o'zgaradi: avval jo'natma yarating — "
                                              "haydovchi yo'lga chiqqanda va do'kon qabul qilganda o'zi yangilanadi."},
                                    status=400)
        elif user.rol == 'dokon_egasi':
            b = Buyurtma.objects.get(id=buyurtma_id, dokon=_get_dokon(user))
            # Do'kon faqat o'z buyurtmasini yo'lga chiqmaguncha bekor qila oladi;
            # qabul/tayyorlash/yetkazish — distribyutor ishi.
            if holat != 'bekor' or b.holat in ('yolda', 'yetkazildi', 'bekor'):
                return JsonResponse({'error': "Bu amal faqat distribyutorga ruxsat etilgan."}, status=403)
        else:
            return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    except (Buyurtma.DoesNotExist, DistribyutorProfil.DoesNotExist):
        return JsonResponse({'error': 'Topilmadi'}, status=404)

    # Holat faqat ketma-ket oldinga siljisin; 'bekor' esa yakunlanmagan
    # buyurtma uchun istalgan paytda mumkin. Orqaga/sakrash taqiqlanadi.
    OQIM = ['yangi', 'qabul_qilindi', 'tayyorlanmoqda', 'yolda', 'yetkazildi']
    if holat == 'bekor':
        if b.holat in ('yetkazildi', 'bekor'):
            return JsonResponse({'error': "Buyurtma yakuniy holatda."}, status=400)
    elif (b.holat not in OQIM or holat not in OQIM
          or OQIM.index(holat) != OQIM.index(b.holat) + 1):
        return JsonResponse(
            {'error': "Holatni faqat ketma-ket oldinga o'tkazish mumkin."}, status=400)

    b.holat = holat
    b.save(update_fields=['holat'])
    try:
        from users.models import Bildirishnoma
        kimga = b.dokon.foydalanuvchi if user.rol == 'distribyutor' else b.distribyutor.foydalanuvchi
        Bildirishnoma.yubor(kimga, f"Buyurtma #{b.id}: {b.get_holat_display()}", havola='/order/buyurtma/')
    except Exception:
        logger.warning("bildirishnoma yuborilmadi (asosiy amal davom etadi)", exc_info=True)
    return JsonResponse({'status': 'ok'})


# ═══════════════════════════════════════════════
#  MIJOZ SAVATI + BUYURTMA (thin views -> OrderService)
# ═══════════════════════════════════════════════
def _savat(user):
    savat, _ = Savat.objects.get_or_create(mijoz=user)
    return savat


@login_required
@require_POST
def savatga_qoshish(request):
    data = _req_data(request)
    mahsulot = get_object_or_404(Mahsulot, id=butun_id(data.get('mahsulot_id')), faol=True)
    from obuna.services import faolmi
    if mahsulot.soni <= 0 or (mahsulot.dokon_id and not faolmi(mahsulot.dokon)):
        return json_err("Bu mahsulot hozir mavjud emas.", status=400)
    # Kasrli (kg/litr) mahsulot uchun kasrli miqdor, dona uchun butun son
    qoldiq = mahsulot.soni if mahsulot.kasrli else int(mahsulot.soni)
    try:
        soni = _decimal(data.get('soni', 1), default='1')
        if not mahsulot.kasrli:
            soni = Decimal(int(soni))
        if soni <= 0:
            soni = Decimal('1')
    except (ValueError, InvalidOperation):
        soni = Decimal('1')
    savat = _savat(request.user)
    item, created = SavatItem.objects.get_or_create(
        savat=savat, mahsulot=mahsulot, defaults={'soni': min(soni, qoldiq)})
    if not created:
        item.soni += soni
        item.save(update_fields=['soni'])
    # Savatdagi soni ombordagidan oshmasin (ortiqcha buyurtmani oldini oladi)
    if item.soni > qoldiq:
        item.soni = qoldiq
        item.save(update_fields=['soni'])
        birlik_txt = mahsulot.birlik if mahsulot.kasrli else 'dona'
        return json_ok(
            f"Omborda faqat {qoldiq} {birlik_txt} bor — shuncha qo'shildi.",
            {'savat_soni': str(savat.soni)})
    return json_ok("Savatga qo'shildi.", {'savat_soni': str(savat.soni)})


@login_required
@require_POST
def savat_yangilash(request):
    savat = _savat(request.user)
    item = get_object_or_404(SavatItem, id=butun_id(request.POST.get('item_id')), savat=savat)
    try:
        soni = _decimal(request.POST.get('soni', 1), default='1')
        if item.mahsulot and not item.mahsulot.kasrli:
            soni = Decimal(int(soni))
    except (ValueError, InvalidOperation):
        soni = Decimal('1')
    # Savatdagi soni ombordan oshmasin (ortiqcha buyurtmani oldini oladi)
    if item.mahsulot and soni > item.mahsulot.soni:
        soni = item.mahsulot.soni
    if soni <= 0:
        nomi = item.mahsulot.nomi if item.mahsulot else 'Mahsulot'
        item.delete()
        messages.success(request, f"{nomi} savatdan o'chirildi")
    else:
        item.soni = soni
        item.save(update_fields=['soni'])
        messages.success(request, "Savat yangilandi")
    return redirect('savat')


@login_required
def savat_korish(request):
    savat = _savat(request.user)
    itemlar = savat.itemlar.select_related('mahsulot', 'mahsulot__dokon')
    return render(request, 'buyurtma/savat.html', {'savat': savat, 'itemlar': itemlar})


@login_required
@require_POST
def buyurtma_checkout(request):
    try:
        buyurtmalar = OrderService.create_from_cart(request.user, request)
    except ServiceError as e:
        return json_err(e.message, e.errors, e.code)
    return json_ok("Buyurtma qabul qilindi.", {'buyurtma_ids': [b.id for b in buyurtmalar]}, status=201)


@login_required
@require_POST
def tez_buyurtma(request):
    data = _req_data(request)
    mahsulot = get_object_or_404(Mahsulot, id=butun_id(data.get('mahsulot_id')), faol=True)
    if not mahsulot.dokon:
        return json_err("Mahsulot do'koni topilmadi.", status=400)
    try:
        soni = _decimal(data.get('soni', 1), default='1')
        if not mahsulot.kasrli:
            soni = Decimal(int(soni))
        if soni <= 0:
            soni = Decimal('1')
    except (ValueError, InvalidOperation):
        soni = Decimal('1')
    try:
        b = OrderService.create(request.user, mahsulot.dokon, [(mahsulot, soni)], request)
    except ServiceError as e:
        return json_err(e.message, e.errors, e.code)
    return json_ok("Buyurtma qabul qilindi.", {'buyurtma_id': b.id}, status=201)


@login_required
def mijoz_buyurtmalarim(request):
    from mahsulot.models import MahsulotSharh
    qs = (MijozBuyurtma.objects
          .filter(mijoz=request.user)
          .select_related('dokon')
          .prefetch_related('itemlar', 'itemlar__mahsulot__kategoriya', 'tarix'))
    page = Paginator(qs, 10).get_page(request.GET.get('page'))
    sharh_yozilgan = set(
        MahsulotSharh.objects.filter(foydalanuvchi=request.user)
        .values_list('mahsulot_id', flat=True))
    return render(request, 'buyurtma/mening_buyurtmalarim.html', {
        'page_obj': page, 'buyurtmalar': page.object_list, 'sharh_yozilgan': sharh_yozilgan,
    })


@login_required
def mijoz_buyurtmalar_holati(request):
    """Mijozning yakunlanmagan buyurtmalari holati — sahifa har 15 soniyada so'raydi."""
    qs = MijozBuyurtma.objects.filter(mijoz=request.user).order_by('-yaratilgan')[:20]
    return JsonResponse({'holatlar': {str(b.id): b.holat for b in qs}})


@login_required
def sotuvchi_mijoz_buyurtmalar(request):
    dokon = sotuvchi_dokoni(request.user)
    if not dokon:
        return redirect('login')
    qs = (MijozBuyurtma.objects.filter(dokon=dokon)
          .select_related('mijoz').prefetch_related('itemlar__mahsulot'))
    holat = request.GET.get('holat')
    if holat in dict(MijozBuyurtma.HOLAT):
        qs = qs.filter(holat=holat)
    page = Paginator(qs, 12).get_page(request.GET.get('page'))
    return render(request, 'buyurtma/dokon_buyurtmalari.html', {
        'page_obj': page, 'buyurtmalar': page.object_list,
        'tanlangan_holat': holat or '', 'filtr_holatlar': MijozBuyurtma.HOLAT,
    })


@login_required
def sodiqlik_sahifa(request):
    """Mijozning sodiqlik ballari — balans, daraja, tarix, qoidalar."""
    from users.models import MijozProfil
    from .models import SodiqlikTarix
    from .services import BALL_QIYMATI, BALL_TOPISH_NARXI
    profil = MijozProfil.objects.filter(foydalanuvchi=request.user).first()
    ball = profil.sodiqlik_ball if profil else 0
    return render(request, 'buyurtma/sodiqlik.html', {
        'ball': ball,
        'ball_qiymati': ball * BALL_QIYMATI,
        'daraja': profil.daraja if profil else None,
        'tarix': SodiqlikTarix.objects.filter(mijoz=request.user)[:50],
        'ball_qiymati_birlik': BALL_QIYMATI,
        'ball_topish_narxi': BALL_TOPISH_NARXI,
    })


@login_required
@require_POST
def qayta_buyurtma(request, buyurtma_id):
    """Oldingi buyurtmadagi mahsulotlarni qayta savatga qo'shadi (reorder)."""
    buyurtma = get_object_or_404(MijozBuyurtma, id=buyurtma_id, mijoz=request.user)
    savat = _savat(request.user)
    qoshildi, mavjud_emas = 0, 0
    for it in buyurtma.itemlar.all():
        m = it.mahsulot
        if not m or not m.faol or m.soni <= 0:
            mavjud_emas += 1
            continue
        item, created = SavatItem.objects.get_or_create(
            savat=savat, mahsulot=m, defaults={'soni': min(it.soni, m.soni)})
        if not created:
            item.soni += it.soni
            item.save(update_fields=['soni'])
        # Savatdagi soni ombordan oshmasin
        if item.soni > m.soni:
            item.soni = m.soni
            item.save(update_fields=['soni'])
        qoshildi += 1
    if qoshildi == 0:
        return json_err("Bu buyurtmadagi mahsulotlar hozir mavjud emas.", status=400)
    msg = f"{qoshildi} ta mahsulot savatga qo'shildi."
    if mavjud_emas:
        msg += f" ({mavjud_emas} tasi hozir yo'q)"
    return json_ok(msg, {'savat_soni': savat.soni})


@login_required
@require_POST
def mijoz_buyurtma_holat(request, buyurtma_id):
    buyurtma = get_object_or_404(MijozBuyurtma, id=buyurtma_id)
    target = _req_data(request).get('holat')
    try:
        if target == 'bekor':
            OrderService.cancel(buyurtma, request.user, request)
        else:
            OrderService.advance_status(buyurtma, request.user, target, request)
    except ServiceError as e:
        return json_err(e.message, e.errors, e.code)
    return json_ok("Status yangilandi.", {
        'holat': buyurtma.holat,
        'holat_nomi': buyurtma.get_holat_display(),
        'keyingi': buyurtma.keyingi_holat(),
    })

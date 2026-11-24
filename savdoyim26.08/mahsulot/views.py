import logging
import json
import math
from itertools import islice as _islice
from decimal import Decimal, InvalidOperation
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.db import transaction
from django.db.models import F, Q
from django.core.paginator import Paginator
from django.core.exceptions import ValidationError
from .models import (BIRLIK_TANLOVLARI, birlik_tozala, miqdor_json, Mahsulot, Kategoriya, SkannerLog, MahsulotSharh,
                     Inventarizatsiya, InventarizatsiyaItem, NarxTarix)
from .services import ReviewService, ReviewStats
from users.models import DokonEgasiProfil
from users.services import ServiceError, json_ok, json_err

logger = logging.getLogger(__name__)


def _decimal(value, default='0'):
    try:
        d = Decimal(str(value if value not in (None, '') else default))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Narx noto'g'ri kiritilgan")
    if not d.is_finite() or abs(d) >= Decimal('1000000000'):
        raise ValueError("Narx noto'g'ri kiritilgan")
    return d


# Kasrli (tarozi) birliklar — kg/litr kabi
KASRLI_BIRLIKLAR = ('kg', 'litr', 'gramm', 'metr')


def _miqdor(value, birlik='dona', default='0'):
    """Miqdorni Decimal qilib qaytaradi. dona → butun, kg/litr → 3 xona. Manfiy=0."""
    from decimal import ROUND_HALF_UP
    try:
        d = Decimal(str(value if value not in (None, '') else default))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Miqdor noto'g'ri kiritilgan")
    if not d.is_finite() or abs(d) >= Decimal('1000000000'):
        raise ValueError("Miqdor noto'g'ri kiritilgan")
    if d < 0:
        d = Decimal('0')
    if (birlik or '').lower() in KASRLI_BIRLIKLAR:
        return d.quantize(Decimal('0.001'))
    return d.quantize(Decimal('1'), rounding=ROUND_HALF_UP)


def _son(d):
    """Miqdorni chiroyli matn: butun→'3', kasrli→'0.75'."""
    try:
        d = Decimal(str(d))
    except (InvalidOperation, ValueError, TypeError):
        return str(d)
    if d == d.to_integral_value():
        return format(d.quantize(Decimal('1')), 'f')
    return format(d.normalize(), 'f')


def _ikpu_tozala(raw):
    """IKPU (MXIK) kodini tozalaydi: faqat raqamlar. Qaytaradi (qiymat, xato).
    Bo'sh — ruxsat (keyin to'ldirish mumkin); aks holda aynan 17 raqam bo'lishi shart."""
    s = ''.join(ch for ch in str(raw or '') if ch.isdigit())
    if s.endswith('0') and str(raw or '').strip().endswith('.0'):
        s = s[:-1]   # Excel raqamni float qilgan bo'lsa ("...123.0")
    if not s:
        return '', None
    if len(s) != 17:
        return '', "IKPU (MXIK) kodi 17 ta raqamdan iborat bo'lishi kerak (tasnif.soliq.uz)"
    return s, None


def _get_dokon(user):
    """Do'kon egasi yoki TASDIQLANGAN sotuvchining do'koni (yagona manba)."""
    from users.services import foydalanuvchi_dokoni
    return foydalanuvchi_dokoni(user)


def _egasi_dokon(user):
    """Faqat DO'KON EGASI uchun dokon qaytaradi. Sotuvchi/boshqa -> None.
    Narx, inventarizatsiya kabi sezgir amallar uchun — sotuvchi omborni
    o'zgartirib o'g'irlikni yashira olmasligi kerak."""
    if user.rol == 'dokon_egasi':
        try:
            return user.dokon_profil
        except DokonEgasiProfil.DoesNotExist:
            return None
    return None


@login_required
def mahsulot_royxat(request):
    dokon = None
    if request.user.rol == 'dokon_egasi':
        dokon = _get_dokon(request.user)
        mahsulotlar = Mahsulot.objects.filter(dokon=dokon) if dokon else []
    elif request.user.rol == 'sotuvchi':
        dokon = _get_dokon(request.user)
        mahsulotlar = Mahsulot.objects.filter(dokon=dokon) if dokon else []
    elif request.user.rol in ('distribyutor', 'zavod'):
        mahsulotlar = _katalog_qs(request.user)
        mahsulotlar = mahsulotlar.order_by('nomi') if mahsulotlar is not None else []
    else:
        # Mijoz (va boshqa har qanday rol) faqat DO'KON mahsulotlarini ko'radi.
        # Distribyutor katalogi (dokon=None) — hali do'kon qabul qilmagan mahsulot —
        # mijoz/guestga hech qachon ko'rinmasligi kerak (marketplace faqat do'kon uchun).
        from obuna.services import faol_dokon_q
        mahsulotlar = Mahsulot.objects.filter(faol_dokon_q(), faol=True, dokon__isnull=False)

    # Qidiruv va filtr serverda (minglab mahsulot bitta sahifaga yuklanmasin)
    q = (request.GET.get('q') or '').strip()[:100]
    holat = request.GET.get('holat', '')
    if isinstance(mahsulotlar, list):
        mahsulotlar = Mahsulot.objects.none()
    if q:
        shart = Q(nomi__icontains=q) | Q(barkod=q)
        if q.isdigit() and len(q) <= 9:
            shart |= Q(plu=int(q))
        mahsulotlar = mahsulotlar.filter(shart)
    if holat == 'kam':
        mahsulotlar = mahsulotlar.filter(soni__lte=F('minimum_son'))
    elif holat == 'yetarli':
        mahsulotlar = mahsulotlar.filter(soni__gt=F('minimum_son'))
    else:
        holat = ''
    if not mahsulotlar.query.order_by:
        mahsulotlar = mahsulotlar.order_by('nomi', 'id')
    page_obj = Paginator(mahsulotlar, 50).get_page(request.GET.get('page'))
    sahifa = list(page_obj.object_list)

    # Aqlli bashorat ("taxminan qachon tugaydi") — faqat shu sahifadagi mahsulotlar uchun
    if dokon and sahifa:
        from kassa.hisobot_service import mahsulotlar_bashorati
        bashorat_map = mahsulotlar_bashorati(dokon, sahifa)
        for m in sahifa:
            m.bashorat = bashorat_map.get(m.id)

    return render(request, 'mahsulot/royxat.html', {
        'mahsulotlar': sahifa, 'page_obj': page_obj, 'q': q, 'holat': holat,
    })


def _qadoq_tozala(qiymat):
    v = str(qiymat or '').strip()
    return int(v) if v.isdigit() and 1 <= int(v) <= 10000 else 1


def _katalog_qs(user):
    """Distribyutor yoki zavodning o'z katalogi (dokon=None). Boshqa rol -> None."""
    if user.rol == 'distribyutor' and getattr(user, 'distribyutor_profil', None):
        return Mahsulot.objects.filter(distribyutor=user.distribyutor_profil, dokon__isnull=True)
    if user.rol == 'zavod' and getattr(user, 'zavod_profil', None):
        return Mahsulot.objects.filter(zavod=user.zavod_profil, dokon__isnull=True, distribyutor__isnull=True)
    return None


def _plu_tozala(qiymat, dokon, birlik, mahsulot_id=None):
    """Formadan kelgan PLU: bo'sh -> None (kg bo'lsa saqlashda avtomatik beriladi).
    Qaytaradi (plu, xato_matni)."""
    v = str(qiymat or '').strip()
    if not v:
        return None, None
    if not v.isdigit() or not 1 <= int(v) <= 99999:
        return None, "PLU raqami 1 dan 99999 gacha butun son bo'lishi kerak"
    if (birlik or '').lower() not in Mahsulot.KASRLI_BIRLIKLAR:
        return None, None   # dona mahsulotga PLU kerak emas — jim e'tiborsiz
    band = Mahsulot.objects.filter(dokon=dokon, plu=int(v))
    if mahsulot_id:
        band = band.exclude(id=mahsulot_id)
    egasi = band.first()
    if egasi:
        return None, f"PLU {v} allaqachon band: {egasi.nomi}"
    return int(v), None


def _katalog_barkod_xato(m, barkod, istisno_id=None):
    """Distribyutor/zavod katalogida barkod majburiy (jo'natmada har tovar barkod bilan skanerlanadi)
    va o'z katalogi ichida takrorlanmasin. Xato bo'lsa — matn, aks holda None."""
    if not (m.distribyutor_id or m.zavod_id):
        return None
    if not barkod:
        return "Barkod majburiy: jo'natmada har bir tovar barkodi skanerlab tekshiriladi."
    qs = Mahsulot.objects.filter(barkod=barkod, dokon__isnull=True)
    qs = qs.filter(distribyutor_id=m.distribyutor_id) if m.distribyutor_id else qs.filter(zavod_id=m.zavod_id)
    if istisno_id:
        qs = qs.exclude(id=istisno_id)
    return "Bu barkodli mahsulot katalogingizda allaqachon bor." if qs.exists() else None


def _mahsulot_asos_xatosi(nomi, narx, sotib_olish_narxi=0):
    """Nom bo'sh / juda uzun yoki narx manfiy bo'lsa — xato matni, aks holda None."""
    if not nomi:
        return "Mahsulot nomini kiriting."
    if len(nomi) > Mahsulot._meta.get_field('nomi').max_length:
        return "Mahsulot nomi juda uzun."
    if narx < 0 or (sotib_olish_narxi or 0) < 0:
        return "Narx manfiy bo'lishi mumkin emas."
    return None


@login_required
def mahsulot_qoshish(request):
    if request.user.rol not in ['dokon_egasi', 'distribyutor', 'zavod']:
        return redirect('login')

    if request.method == 'POST':
        try:
            nomi = request.POST.get('nomi', '').strip()
            narx = _decimal(request.POST.get('narx', '0'))
            sotib_olish_narxi = _decimal(request.POST.get('sotib_olish_narxi', '0'))
            birlik = birlik_tozala(request.POST.get('birlik'))
            soni = _miqdor(request.POST.get('soni', '0'), birlik)
            minimum_son = _miqdor(request.POST.get('minimum_son', '5'), birlik, default='5')
            tavsif = request.POST.get('tavsif', '')
            barkod = request.POST.get('barkod', '').strip() or None
            ikpu, ikpu_xato = _ikpu_tozala(request.POST.get('ikpu', ''))
            if ikpu_xato:
                return JsonResponse({'status': 'error', 'error': ikpu_xato}, status=400)
            asos_xato = _mahsulot_asos_xatosi(nomi, narx, sotib_olish_narxi)
            if asos_xato:
                return JsonResponse({'status': 'error', 'error': asos_xato}, status=400)
            kategoriya_slug = request.POST.get('kategoriya', '').strip()

            # Yaroqlilik muddati (ixtiyoriy, sana+soat: YYYY-MM-DDTHH:MM; eski YYYY-MM-DD ham qabul qilinadi)
            yaroqlilik = request.POST.get('yaroqlilik_muddati', '').strip() or None
            yaroqlilik_muddati = None
            if yaroqlilik:
                from datetime import datetime as _dt
                from django.utils import timezone as _tz
                for _fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
                    try:
                        _naive = _dt.strptime(yaroqlilik, _fmt)
                        yaroqlilik_muddati = _tz.make_aware(_naive, _tz.get_current_timezone())
                        break
                    except ValueError:
                        continue

            # Rasm ixtiyoriy: do'konchi 1000 ta tovarni rasmsiz tez kirita olsin (keyin qo'shsa bo'ladi)

            m = Mahsulot(
                nomi=nomi,
                narx=narx,
                sotib_olish_narxi=sotib_olish_narxi,
                soni=max(0, soni),
                minimum_son=max(0, minimum_son),
                birlik=birlik,
                tavsif=tavsif,
                barkod=barkod,
                ikpu=ikpu,
                yaroqlilik_muddati=yaroqlilik_muddati,
            )

            if kategoriya_slug:
                try:
                    m.kategoriya = Kategoriya.objects.get(nomi=kategoriya_slug)
                except Kategoriya.DoesNotExist:
                    pass

            if request.user.rol == 'dokon_egasi':
                m.dokon = _get_dokon(request.user)
                if m.dokon:
                    from obuna.services import mahsulot_joy_qoldi, tarif_matni
                    mumkin, chegara = mahsulot_joy_qoldi(m.dokon)
                    if not mumkin:
                        return JsonResponse({'status': 'error', 'error': tarif_matni(chegara, 'mahsulot')}, status=403)
                plu, plu_xato = _plu_tozala(request.POST.get('plu'), m.dokon, birlik)
                if plu_xato:
                    return JsonResponse({'status': 'error', 'error': plu_xato}, status=400)
                m.plu = plu
            elif request.user.rol == 'distribyutor':
                m.distribyutor = getattr(request.user, 'distribyutor_profil', None)
            elif request.user.rol == 'zavod':
                m.zavod = getattr(request.user, 'zavod_profil', None)
            if birlik in ('blok', 'quti', 'qop'):
                m.qadoqdagi_soni = _qadoq_tozala(request.POST.get('qadoqdagi_soni'))
            if not (m.dokon_id or m.distribyutor_id or m.zavod_id):
                return JsonResponse({'status': 'error', 'error': 'Profil topilmadi'}, status=403)

            from .barkod_baza import katalog_rasmi, katalogga_organ
            if 'rasm' in request.FILES:
                m.rasm = request.FILES['rasm']
            elif barkod:
                m.rasm = katalog_rasmi(barkod) or None   # rasm yuklanmasa — barkod bazasidagi rasm

            katalog_xato = _katalog_barkod_xato(m, barkod)
            if katalog_xato:
                return JsonResponse({'status': 'error', 'error': katalog_xato}, status=400)

            # Shu do'konda bu barkod allaqachon bormi? (do'kon ichida unikal)
            if barkod and m.dokon_id and \
                    Mahsulot.objects.filter(dokon=m.dokon, barkod=barkod).exists():
                return JsonResponse({
                    'status': 'error',
                    'error': "Bu barkodli mahsulot do'koningizda allaqachon bor.",
                }, status=400)

            m.save()
            # Umumiy barkod bazasini boyitamiz (nom, birlik va rasm — boshqa do'konlarga ham foyda)
            if barkod:
                katalogga_organ(barkod, nomi, kategoriya_slug, m.rasm.name if m.rasm else '', birlik, request.user)
            messages.success(request, f"{m.nomi} qo'shildi" + (f" · tarozi raqami {m.plu}" if m.plu else ''))
            return JsonResponse({'status': 'ok', 'id': m.id, 'plu': m.plu})

        except ValueError as e:
            # Foydalanuvchiga tushunarli validatsiya xabari
            return JsonResponse({'status': 'error', 'error': str(e)}, status=400)
        except Exception:
            logger.exception("mahsulot_qoshish: kutilmagan xato")
            # Texnik xatolik — foydalanuvchiga stack trace ko'rsatmaymiz (#12)
            return JsonResponse({'status': 'error', 'error': "Nimadir xato yuz berdi. Iltimos, ma'lumotlarni tekshirib qayta urinib ko'ring."}, status=400)

    kategoriyalar = Kategoriya.objects.all()
    return render(request, 'mahsulot/qoshish.html', {'kategoriyalar': kategoriyalar})


IMPORT_MAX_QATOR = 10000     # bitta fayldagi mahsulot qatorlari (xotira/vaqt chegarasi)


@login_required
def mahsulot_import(request):
    """Excel (.xlsx) yoki CSV fayldan mahsulotlarni bir yo'la qo'shish.
    Ustunlar: nomi, narx, soni, barkod, kategoriya, birlik, ikpu (birinchi qator — sarlavha)."""
    if request.user.rol not in ['dokon_egasi', 'distribyutor', 'zavod']:
        return redirect('login')

    if request.user.rol == 'dokon_egasi':
        from obuna.services import imkoniyat
        if not imkoniyat(_get_dokon(request.user), 'eksport'):
            from obuna.cheklov import imkoniyat_yoq_sahifa
            return imkoniyat_yoq_sahifa(request, 'eksport', "Excel'dan import")

    if request.method == 'POST' and request.FILES.get('fayl'):
        fayl = request.FILES['fayl']
        rows = []
        try:
            if fayl.name.lower().endswith('.csv'):
                import csv as _csv
                import io as _io
                text = _io.TextIOWrapper(fayl.file, encoding='utf-8-sig')
                rows = [list(r) for r in _islice(_csv.reader(text), IMPORT_MAX_QATOR + 2)]
            else:
                from openpyxl import load_workbook
                wb = load_workbook(fayl, read_only=True, data_only=True)
                rows = [list(r) for r in _islice(wb.active.iter_rows(values_only=True), IMPORT_MAX_QATOR + 2)]
        except Exception:
            logger.exception("mahsulot_import: kutilmagan xato")
            messages.error(request, "Faylni o'qib bo'lmadi. Excel (.xlsx) yoki CSV yuklang.")
            return redirect('mahsulot_import')

        if len(rows) < 2:
            messages.error(request, "Faylda sarlavha va kamida 1 qator mahsulot bo'lishi kerak.")
            return redirect('mahsulot_import')
        if len(rows) > IMPORT_MAX_QATOR + 1:
            messages.error(request, f"Bir faylda ko'pi bilan {IMPORT_MAX_QATOR} ta qator. Faylni bo'lib yuklang.")
            return redirect('mahsulot_import')

        header =[str(c or '').strip().lower() for c in rows[0]]

        def idx(*names):
            for nm in names:
                if nm in header:
                    return header.index(nm)
            return -1

        i_nom = idx('nomi', 'nom', 'name', 'mahsulot', 'название')
        i_narx = idx('narx', 'narxi', 'price', 'sotish narxi', 'цена')
        i_soni = idx('soni', 'son', 'qty', 'miqdor', 'количество')
        i_bar = idx('barkod', 'barcode', 'shtrix', 'штрих')
        i_kat = idx('kategoriya', 'category', 'turi', 'категория')
        i_birlik = idx('birlik', 'unit', 'olchov')
        i_ikpu = idx('ikpu', 'mxik', 'икпу', 'мхик')
        i_tan = idx('tannarx', 'sotib olish narxi', 'sotib_olish_narxi', 'kirim narxi', 'себестоимость')
        i_plu = idx('plu', 'tarozi raqami', 'kod')

        if i_nom < 0 or i_narx < 0:
            messages.error(request, "Faylda kamida 'nomi' va 'narx' ustunlari bo'lishi shart.")
            return redirect('mahsulot_import')

        dokon = _get_dokon(request.user) if request.user.rol == 'dokon_egasi' else None
        distribyutor = getattr(request.user, 'distribyutor_profil', None) if request.user.rol == 'distribyutor' else None
        zavod = getattr(request.user, 'zavod_profil', None) if request.user.rol == 'zavod' else None
        if not dokon and not distribyutor and not zavod:
            messages.error(request, "Profil topilmadi.")
            return redirect('mahsulot_import')
        # Egasi bo'yicha qamrov: do'kon ombori yoki distribyutor/zavod katalogi (dokon=None)
        egasi_qs = Mahsulot.objects.filter(dokon=dokon) if dokon else _katalog_qs(request.user)
        qoshildi = yangilandi = otkazildi = 0
        # Tarif chegarasi: yangi mahsulotlar soni (None — cheksiz)
        joy = None
        if dokon:
            from obuna.services import limit as _tarif_limit
            _chegara = _tarif_limit(dokon, 'max_mahsulot')
            if _chegara:
                joy = max(0, _chegara - Mahsulot.objects.filter(dokon=dokon).count())
        xatolar = []

        def _hujayra(r, i):
            return r[i] if 0 <= i < len(r) else None

        for qator_no, r in enumerate(rows[1:], start=2):
            try:
                nomi = str(_hujayra(r, i_nom) or '').strip()[:200]
                if not nomi:
                    otkazildi += 1
                    continue
                narx_raw = _hujayra(r, i_narx)
                narx = _decimal(narx_raw) if narx_raw not in (None, '') else Decimal('0')
                tan_raw = _hujayra(r, i_tan)
                tannarx = _decimal(tan_raw) if tan_raw not in (None, '') else None
                if narx < 0 or (tannarx is not None and tannarx < 0):
                    otkazildi += 1
                    if len(xatolar) < 10:
                        xatolar.append(f"{qator_no}-qator ({nomi}): narx manfiy — o'tkazib yuborildi")
                    continue
                birlik = birlik_tozala(_hujayra(r, i_birlik))
                soni_raw = _hujayra(r, i_soni)
                soni = _miqdor(soni_raw, birlik) if soni_raw not in (None, '') else None
                barkod = None
                bar_raw = _hujayra(r, i_bar)
                if bar_raw not in (None, ''):
                    barkod = str(bar_raw).strip()
                    if barkod.endswith('.0'):
                        barkod = barkod[:-2]   # Excel raqamni float qiladi
                    barkod = barkod[:50] or None
                kat_matn = str(_hujayra(r, i_kat) or '').strip()
                ikpu_raw = _hujayra(r, i_ikpu)
                if isinstance(ikpu_raw, float):
                    ikpu_raw = format(ikpu_raw, '.0f')   # 1.09e+16 -> 17 raqam
                ikpu, ikpu_xato = _ikpu_tozala(ikpu_raw)
                if ikpu_xato and len(xatolar) < 10:
                    xatolar.append(f"{qator_no}-qator: IKPU noto'g'ri — bo'sh qoldirildi")
                plu = None
                plu_raw = _hujayra(r, i_plu)
                if dokon and plu_raw not in (None, ''):
                    plu, plu_xato = _plu_tozala(str(plu_raw).replace('.0', ''), dokon, birlik)
                    if plu_xato and len(xatolar) < 10:
                        xatolar.append(f"{qator_no}-qator: {plu_xato}")

                # Bor tovar — YANGILANADI (narx ro'yxatini qayta yuklasa dublikat bo'lmasin)
                mavjud = (egasi_qs.filter(barkod=barkod).first() if barkod else None)                     or egasi_qs.filter(nomi__iexact=nomi).first()
                if mavjud:
                    with transaction.atomic():
                        eski_narx, eski_tan = mavjud.narx, mavjud.sotib_olish_narxi
                        mavjud.narx = narx
                        if tannarx is not None:
                            mavjud.sotib_olish_narxi = tannarx
                        if soni is not None:
                            mavjud.soni = max(Decimal('0'), soni)
                        if ikpu:
                            mavjud.ikpu = ikpu
                        if plu:
                            mavjud.plu = plu
                        if barkod and not mavjud.barkod:
                            mavjud.barkod = barkod
                        mavjud.faol = True
                        mavjud.save()
                        if mavjud.narx != eski_narx or mavjud.sotib_olish_narxi != eski_tan:
                            NarxTarix.objects.create(
                                mahsulot=mavjud, kim=request.user, eski_narx=eski_narx,
                                yangi_narx=mavjud.narx, eski_sotib=eski_tan,
                                yangi_sotib=mavjud.sotib_olish_narxi)
                    yangilandi += 1
                    continue

                if (distribyutor or zavod) and not barkod:
                    # Katalog tovari barkodsiz jo'natilmaydi — qatorni o'tkazamiz va aytamiz
                    otkazildi += 1
                    if len(xatolar) < 10:
                        xatolar.append(f"{qator_no}-qator ({nomi}): barkod yo'q — katalogga qo'shilmadi")
                    continue

                if joy is not None:
                    if joy <= 0:
                        otkazildi += 1
                        if len(xatolar) < 10:
                            xatolar.append(f"{qator_no}-qator ({nomi}): tarifdagi mahsulotlar chegarasiga yetildi "
                                           "— tarifni oshiring (Obuna)")
                        continue
                    joy -= 1
                m = Mahsulot(nomi=nomi, narx=narx, soni=max(Decimal('0'), soni or Decimal('0')), ikpu=ikpu,
                             sotib_olish_narxi=tannarx or Decimal('0'), plu=plu,
                             birlik=birlik, barkod=barkod, dokon=dokon, distribyutor=distribyutor, zavod=zavod)
                # Kategoriya: to'g'ridan-to'g'ri slug yoki nom/matndan aniqlash
                kat_slug = ''
                if kat_matn and Kategoriya.objects.filter(nomi=kat_matn).exists():
                    kat_slug = kat_matn
                else:
                    kat_slug = _kategoriya_matndan(f"{kat_matn} {nomi}")
                if kat_slug:
                    m.kategoriya = Kategoriya.objects.filter(nomi=kat_slug).first()
                if barkod and not m.rasm:
                    from .barkod_baza import katalog_rasmi
                    m.rasm = katalog_rasmi(barkod) or None
                m.save()
                if barkod:
                    from .barkod_baza import katalogga_organ
                    katalogga_organ(barkod, nomi, m.kategoriya.nomi if m.kategoriya_id else '',
                                    m.rasm.name if m.rasm else '', birlik, request.user)
                qoshildi += 1
            except Exception:
                logger.warning("_hujayra: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
                otkazildi += 1
                if len(xatolar) < 10:
                    xatolar.append(f"{qator_no}-qator: o'qib bo'lmadi")

        messages.success(request, f"✅ {qoshildi} ta qo'shildi, {yangilandi} ta yangilandi." +
                         (f" {otkazildi} ta o'tkazib yuborildi." if otkazildi else ""))
        for x in xatolar:
            messages.warning(request, x)
        return redirect('mahsulot_royxat')

    return render(request, 'mahsulot/import.html')


@login_required
def skanner_view(request):
    return render(request, 'mahsulot/skanner.html')


@login_required
def jonatma_qabul_dokon(request):
    """Do'kon jo'natma QR kodini skaner qilib omborga qabul qiladigan sahifa."""
    dokon = _get_dokon(request.user)
    if not dokon:
        return redirect('login')
    return render(request, 'mahsulot/jonatma_qabul.html')


def _jonatma_dokon_uchun(request, barkod):
    """Do'konga tegishli, qabul qilinmagan jo'natma yoki (None, JsonResponse xato)."""
    from yetkazib_beruvchi.models import Jonatma
    dokon = _get_dokon(request.user)
    if not dokon:
        return None, None, JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    if not barkod:
        return None, None, JsonResponse({'error': 'Barkod kiritilmadi'}, status=400)
    j = (Jonatma.objects.filter(barkod=barkod).select_related('distribyutor')
         .prefetch_related('mahsulotlar').first())
    if not j:
        return None, None, JsonResponse({'error': "Jo'natma topilmadi"}, status=404)
    if j.dokon_qabul:
        return None, None, JsonResponse({'error': "Bu jo'natma allaqachon qabul qilingan"}, status=400)
    # Jo'natma boshqa do'konga mo'ljallangan bo'lsa — qabul qilib bo'lmaydi
    # (begona do'kon distribyutor tovarini o'z omboriga o'tkazib olmasin).
    manzil = j._manba_dokon()
    if not manzil or manzil.id != dokon.id:
        return None, None, JsonResponse(
            {'error': "Bu jo'natma sizning do'koningizga mo'ljallanmagan."}, status=403)
    if j.holat == 'bekor':
        return None, None, JsonResponse({'error': "Bu jo'natma bekor qilingan"}, status=400)
    return j, dokon, None


def _barkod_jsondan(request):
    try:
        d = json.loads(request.body)
    except (ValueError, TypeError):
        return None, None
    if not isinstance(d, dict):
        return None, None
    return str(d.get('barkod') or '').strip().upper()[:50], d


@login_required
@require_POST
def jonatma_korish_dokon(request):
    """Qabuldan OLDIN: jo'natma tarkibini ko'rsatadi — do'kon sanab, kam/brakni belgilaydi."""
    barkod, _ = _barkod_jsondan(request)
    if barkod is None:
        return JsonResponse({'error': 'JSON xato'}, status=400)
    j, dokon, xato = _jonatma_dokon_uchun(request, barkod)
    if xato:
        return xato
    return JsonResponse({'status': 'ok', 'jonatma': {
        'id': j.id, 'barkod': j.barkod, 'distribyutor': j.distribyutor.kompaniya_nomi,
        'jami': str(j.jami_summa), 'tolov_usuli': j.tolov_usuli, 'tolov_matn': j.get_tolov_usuli_display(),
        'qatorlar': [{'id': jm.id, 'nomi': jm.mahsulot_nomi, 'soni': miqdor_json(jm.soni), 'birlik': jm.birlik,
                      'qadoq': jm.qadoq, 'narx': str(jm.narx)} for jm in j.mahsulotlar.all()],
    }})


@login_required
@require_POST
def jonatma_qabul_dokon_action(request):
    """Jo'natmani do'kon omboriga qabul qiladi.

    • `qatorlar` ({qator_id: haqiqatan kelgan son}) berilsa — qisman qabul: kam kelgan /
      brak qism distribyutor omboriga qaytadi, qarz faqat qabul qilingan summa bo'yicha.
    • Blok/quti (qadoq > 1) do'konda DONAGA aylantiriladi: soni × qadoq, tannarx ÷ qadoq.
      Do'kondagi mavjud tovarning birligi hech qachon o'zgartirilmaydi.
    • Yangi tovar: sotuv narxi tannarxga teng yaratiladi va egasiga "narx qo'ying" deb aytiladi."""
    from django.utils import timezone
    from datetime import datetime, time as _time
    from django.db.models import F
    from yetkazib_beruvchi.models import Jonatma, JonatmaMahsulot

    barkod, data = _barkod_jsondan(request)
    if barkod is None:
        return JsonResponse({'error': 'JSON xato'}, status=400)
    j, dokon, xato = _jonatma_dokon_uchun(request, barkod)
    if xato:
        return xato

    # Kiritilgan sonlarni claim'dan OLDIN tekshiramiz (xato bo'lsa jo'natma qabul qilinmay qoladi)
    xom = data.get('qatorlar') if isinstance(data.get('qatorlar'), dict) else {}
    kelgan = {}
    for jm in j.mahsulotlar.all():
        if str(jm.id) in xom:
            try:
                kelgan[jm.id] = min(max(Decimal('0'), _miqdor(xom[str(jm.id)], jm.birlik)), jm.soni)
            except ValueError:
                return JsonResponse({'error': f"{jm.mahsulot_nomi}: son noto'g'ri"}, status=400)
    qoshildi, narx_kerak = [], []
    with transaction.atomic():
        # ── ATOMIK "claim" (poyga himoyasi) ──
        # Bir jo'natmani bir vaqtda ikki marta skanerlash (double-tap / ikki qurilma)
        # holatida ombor IKKI barobar oshib ketmasligi uchun: faqat hali qabul
        # qilinmagan bo'lsagina (dokon_qabul=False) bitta so'rov "egallaydi".
        claimed = (Jonatma.objects.filter(id=j.id, dokon_qabul=False)
                   .exclude(holat='bekor')
                   .update(dokon_qabul=True, holat='yetkazildi', manzil_dokon=dokon,
                           qabul_sana=timezone.now(), yangilangan=timezone.now()))
        if not claimed:
            return JsonResponse({'error': "Bu jo'natma allaqachon qabul qilingan"}, status=400)

        qabul_summa = Decimal('0')
        kam = []
        for jm in j.mahsulotlar.all():
            q = kelgan.get(jm.id, jm.soni)
            JonatmaMahsulot.objects.filter(id=jm.id).update(qabul_soni=q)
            qabul_summa += q * jm.narx
            qaytdi = jm.soni - q
            if qaytdi > 0:
                kam.append(f"{jm.mahsulot_nomi}: {_son(qaytdi)}")
                if jm.mahsulot_id:   # qabul qilinmagan qism distribyutor omboriga qaytadi
                    Mahsulot.objects.filter(id=jm.mahsulot_id).update(soni=F('soni') + qaytdi)
            if q <= 0:
                continue

            qadoq = jm.qadoq if (jm.qadoq or 1) > 1 else 1
            dona_soni = q * qadoq
            dona_tannarx = (jm.narx / qadoq).quantize(Decimal('0.01'))
            muddat = None
            if jm.tugash_sana:
                muddat = timezone.make_aware(datetime.combine(jm.tugash_sana, _time(23, 59)))
            # Do'konda shu barkod/nom bo'yicha mavjud mahsulotni topamiz
            mah = None
            if jm.barkod:
                mah = Mahsulot.objects.filter(dokon=dokon, barkod=jm.barkod).first()
            if not mah:
                mah = Mahsulot.objects.filter(dokon=dokon, nomi=jm.mahsulot_nomi).first()
            if mah:
                # Ombor F() bilan oshadi (read-modify-write emas). Birlik O'ZGARMAYDI.
                Mahsulot.objects.filter(id=mah.id).update(
                    soni=F('soni') + dona_soni,
                    sotib_olish_narxi=dona_tannarx,
                    yaroqlilik_muddati=(muddat or mah.yaroqlilik_muddati),
                    faol=True,
                )
                nomi, birlik, yangi = mah.nomi, mah.birlik, False
                if mah.narx <= dona_tannarx:
                    narx_kerak.append({'id': mah.id, 'nomi': mah.nomi, 'tannarx': str(dona_tannarx)})
            else:
                birlik_yangi = 'dona' if qadoq > 1 else birlik_tozala(jm.birlik)
                yangi_mah = Mahsulot.objects.create(
                    dokon=dokon, nomi=jm.mahsulot_nomi, barkod=(jm.barkod or None), soni=dona_soni,
                    narx=dona_tannarx, sotib_olish_narxi=dona_tannarx,
                    birlik=birlik_yangi, yaroqlilik_muddati=muddat, faol=True,
                )
                nomi, birlik, yangi = yangi_mah.nomi, yangi_mah.birlik, True
                narx_kerak.append({'id': yangi_mah.id, 'nomi': yangi_mah.nomi, 'tannarx': str(dona_tannarx)})
            qoshildi.append({'nomi': nomi, 'soni': _son(dona_soni), 'birlik': birlik, 'yangi': yangi})

        Jonatma.objects.filter(id=j.id).update(qabul_summa=qabul_summa)
        j.refresh_from_db()
        from yetkazib_beruvchi.views import buyurtma_sinxron
        buyurtma_sinxron(j, 'yetkazildi')

    # To'lov: "to'landi"/"o'tkazma" bo'lsa — yoziladi; belgilanmagan bo'lsa — distribyutorga eslatma
    from yetkazib_beruvchi.services import jonatma_qabul_qilindi
    jonatma_qabul_qilindi(j)

    if kam:
        try:
            from users.models import Bildirishnoma
            Bildirishnoma.yubor(j.distribyutor.foydalanuvchi,
                                f"#{j.id} {dokon.dokon_nomi} qisman qabul qildi. Qaytdi: " + "; ".join(kam)[:180],
                                havola='/distribyutor/hisob/')
        except Exception:
            logger.warning("jonatma_qabul_dokon_action: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
            pass

    # Qarzga yozilgan bo'lsa va distribyutor onlayn to'lovni ulagan bo'lsa — darhol to'lash tugmasi
    tolov_url = ''
    if j.tolov_usuli not in ('naqd', 'otkazma') and qabul_summa > 0:
        from django.urls import reverse
        from yetkazib_beruvchi.onlayn_tolov import dokon_tolay_oladi
        if dokon_tolay_oladi([j.distribyutor_id]):
            tolov_url = f"{reverse('dokon_distribyutor_hisob')}?d={j.distribyutor_id}"
    return JsonResponse({
        'status': 'ok',
        'jonatma_id': j.id,
        'soni': len(qoshildi),
        'mahsulotlar': qoshildi,
        'qabul_summa': str(qabul_summa),
        'kam': kam,
        'narx_kerak': narx_kerak,
        'tolov_url': tolov_url,
        'distribyutor': j.distribyutor.kompaniya_nomi,
    })


@login_required
@require_POST
def skanner_action(request):
    try:
        data = json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error': 'JSON obyekt kerak'}, status=400)

    dokon = _get_dokon(request.user)
    if not dokon:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)

    from users.sorov import matn
    barkod = matn(data, 'barkod', 100)
    harakat = matn(data, 'harakat', 10, 'kirim')

    if harakat not in ['kirim', 'chiqim']:
        return JsonResponse({'error': "Harakat noto'g'ri"}, status=400)
    # Sotuvsiz ombordan chiqarish — faqat do'kon egasi (kassir tovarni "yo'qotib" yashira olmasin)
    if harakat == 'chiqim' and not _egasi_dokon(request.user):
        return JsonResponse({'error': "Ombordan chiqarish faqat do'kon egasiga ruxsat etilgan"}, status=403)

    # MUHIM: faqat O'Z do'koni mahsuloti. Barkod do'konlar aro takrorlanadi
    # (uniq_dokon_barkod) — dokon filtrsiz begona ombor o'zgarardi yoki bir xil
    # barkod bir nechta bo'lsa MultipleObjectsReturned (500) berardi.
    try:
        mahsulot = Mahsulot.objects.get(barkod=barkod, dokon=dokon)
    except Mahsulot.DoesNotExist:
        return JsonResponse({'error': f'Barkod topilmadi: {barkod}'}, status=404)
    except Mahsulot.MultipleObjectsReturned:
        mahsulot = Mahsulot.objects.filter(barkod=barkod, dokon=dokon).first()

    try:
        soni = _miqdor(data.get('soni', 1), mahsulot.birlik, default='1')
    except ValueError:
        return JsonResponse({'error': "Soni noto'g'ri"}, status=400)
    if soni <= 0:
        return JsonResponse({'error': "Soni 0 dan katta bo'lishi kerak"}, status=400)

    # Ombor o'zgarishi DB tomonda F() bilan — poyga (race) sharoitida ham
    # to'g'ri bo'ladi. Chiqimda faqat qoldiq yetsagina kamayadi.
    from django.db.models import F
    if harakat == 'kirim':
        Mahsulot.objects.filter(id=mahsulot.id).update(soni=F('soni') + soni)
    elif harakat == 'chiqim':
        kamaydi = Mahsulot.objects.filter(
            id=mahsulot.id, soni__gte=soni
        ).update(soni=F('soni') - soni)
        if not kamaydi:
            return JsonResponse({'error': f"Yetarli mahsulot yo'q (qoldi: {mahsulot.soni})"}, status=400)

    SkannerLog.objects.create(
        mahsulot=mahsulot,
        harakat=harakat,
        soni=soni,
        foydalanuvchi=request.user,
    )

    mahsulot.refresh_from_db(fields=['soni'])
    return JsonResponse({
        'status': 'ok',
        'mahsulot': mahsulot.nomi,
        'yangi_son': float(mahsulot.soni),
        'kam_qoldi': mahsulot.kam_qoldi,
    })


# Kategoriya kalitlari — OFF teglari va mahsulot nomidan (uz/ru/en/brend).
# Tartib muhim: birinchi moslik g'olib. Aniqroqlari yuqorida.
_KAT_KALITLAR = [
    ('choy_qahva', ['tea', 'coffee', 'chaj', 'chay', 'choy', 'kofe', 'kahva', 'nescafe',
                    'jacobs', 'lipton', 'greenfield', 'curtis', 'ahmad', ' 3 in 1', '3v1', 'kapuchino']),
    ('makaron', ['pasta', 'noodle', 'macaroni', 'spaghetti', 'makaron', 'vermishel',
                 'lapsha', 'rojki', 'makfa', 'spagetti']),
    ('sut', ['milk', 'dairy', 'yogurt', 'yoghurt', 'cheese', 'kefir', 'smetana', 'tvorog',
             'sut ', 'sir', 'pishloq', 'syr', 'ryazhenka', 'slivki', 'prostokvasha', 'snejok',
             'danone', 'epica', 'chudo', 'actimel', 'yogurt', 'moloko', 'qatiq', 'tvorojok']),
    ('ichimliklar', ['beverage', 'drink', 'soda', 'cola', 'kola', 'water', 'juice', 'lemonade',
                     'energy', 'soft-drink', 'napit', 'voda', 'suv', 'sok', 'nektar', 'nectar',
                     'pepsi', 'fanta', 'sprite', 'cola', 'limonad', 'kvas', 'gazli', 'gazirov',
                     'adrenalin', 'red bull', 'gorilla', 'hell', 'damla', 'hydrolife', 'bonaqua',
                     'santal', 'piko', 'fuse', 'rich', 'dobriy', 'water', 'napitok']),
    ('shirinlik', ['chocolate', 'candy', 'sweet', 'biscuit', 'cookie', 'confection',
                   'wafer', 'shokolad', 'shokolad', 'choco', 'konfet', 'pechenye', 'печенье',
                   'vafli', 'marshmallow', 'marmelad', 'zefir', 'halva', 'holva', 'kozinak',
                   'jvachka', 'gum', 'trident', 'orbit', 'dirol', 'oreo', 'kitkat', 'kit kat',
                   'snickers', ' mars', 'twix', 'bounty', 'nutella', 'raffaello', 'rafaello',
                   'milka', 'roshen', 'konti', 'yaskino', 'jaskino', 'rokki', 'shariklar', 'batonchik']),
    ('gazaklar', ['snack', 'chips', 'chipsy', 'chipsi', 'crisps', 'cracker', 'kraker',
                  'popcorn', 'nuts', 'orehi', 'oreshki', 'suxarik', 'сухарик', 'semechki',
                  'fistashka', 'lays', 'cheetos', 'pringles', 'hrusteam', 'korochki', 'snek',
                  'grizzly', 'flint', 'cheers']),
    ('non', ['bread', 'bakery', 'baguette', 'hleb', 'lepeshka', 'baton', 'buhanka', 'hlebsi', ' non ']),
    ('gosht', ['meat', 'sausage', 'beef', 'chicken', 'kolbasa', 'myaso', 'gosht', 'sosiska',
               'sosisk', 'vetchina', 'govyadina', 'kuritsa', 'buzoq', 'hot dog', 'pelmen']),
    ('baliq', ['fish', 'seafood', 'ryba', 'baliq', 'tuna', 'sardina', 'seld', 'kilka',
               'shprot', 'fortuna', 'gorbusha']),
    ('tuxum', ['egg', 'yaic', 'tuxum']),
    ('konserva', ['canned', 'tinned', 'konserv', 'tushenka', 'pashtet']),
    ('yog', ['oil', 'butter', 'margarine', 'maslo', 'oliva', 'olive', 'podsolnech',
             'rastitel', 'margarin', 'yog\'']),
    ('un_yorma', ['flour', 'cereal', 'rice', 'grain', 'muka', 'krupa', 'ris', 'guruch',
                  'grechka', 'grechnev', 'ovsyanka', 'gerkules', 'bulgur', 'manka', 'perlovka', 'un ']),
    ('ziravorlar', ['spice', 'sauce', 'condiment', 'ketchup', 'kechup', 'mayonnaise', 'mayonez',
                    'specii', 'sous', 'gorchitsa', 'mustard', 'sol ', 'perets', 'priprava',
                    'uksus', 'adjika', 'tomat', 'shashlik', 'шашлик']),
    ('meva_sabzavot', ['fruit', 'vegetable', 'frukt', 'ovoshch', 'meva', 'sabzavot', 'fruit-tella']),
]


def _kategoriya_matndan(matn):
    """Ixtiyoriy matndan (nomi/kategoriya teglari) bizning kategoriya slugini topadi."""
    matn = (matn or '').lower()
    for kalit, sozlar in _KAT_KALITLAR:
        if any(s in matn for s in sozlar):
            return kalit
    return ''


def _off_kategoriya(product):
    """Open Food Facts mahsulotidan bizning kategoriya kalitini topadi."""
    matn = ' '.join([
        ' '.join(product.get('categories_tags') or []),
        product.get('categories') or '',
        product.get('product_name') or '',
        product.get('brands') or '',
    ])
    return _kategoriya_matndan(matn)


def _off_rasmni_yukla(url):
    """Open Food Facts rasmini (faqat o'sha domendan, 2 MB gacha) yuklab oladi -> ContentFile yoki None."""
    from urllib.parse import urlparse
    try:
        u = urlparse(url or '')
        xost = (u.hostname or '').lower()
        # Aniq domen yoki uning subdomeni ("evilopenfoodfacts.org" o'tmaydi)
        if u.scheme != 'https' or not (xost == 'openfoodfacts.org' or xost.endswith('.openfoodfacts.org')):
            return None
        import requests
        from django.core.files.base import ContentFile
        # Yo'naltirishga ergashilmaydi: aks holda ruxsat etilgan xost so'rovni ichki manzilga burib yuborishi mumkin
        r = requests.get(url, timeout=6, headers={'User-Agent': 'Savdoyim/1.0 (savdo tizimi)'}, stream=True,
                         allow_redirects=False)
        if r.status_code != 200 or not r.headers.get('Content-Type', '').startswith('image/'):
            return None
        data = r.raw.read(2 * 1024 * 1024 + 1, decode_content=True)
        return ContentFile(data, name='off.jpg') if 0 < len(data) <= 2 * 1024 * 1024 else None
    except Exception:
        logger.warning("_off_rasmni_yukla: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
        return None


@login_required
def mahsulot_barkod_info(request):
    """Skaner: barkod bo'yicha nom, hajm, birlik, kategoriya va RASM.
    1) Barkod bazasi (admin boshqaradi), 2) Open Food Facts — faqat taklif, bazaga yozilmaydi."""
    from .barkod_baza import barkod_malumot, toza_barkod
    barkod = toza_barkod(request.GET.get('barkod'))
    if not barkod:
        return JsonResponse({'topildi': False, 'xato': "Barkod bo'sh"})
    d = barkod_malumot(barkod)
    if d.get('topildi'):
        return JsonResponse(d)

    # Tashqi so'rov URL'iga tushadi — faqat raqamli EAN/UPC (yo'l/parametr in'ektsiyasi yo'q)
    if not barkod.isdigit() or not 6 <= len(barkod) <= 14:
        return JsonResponse({'topildi': False})

    # 3) Open Food Facts — dunyo bo'yicha ochiq barkod bazasi
    try:
        import requests
        r = requests.get(
            f'https://world.openfoodfacts.org/api/v2/product/{barkod}.json',
            params={'fields': 'product_name,product_name_en,brands,categories_tags,categories,quantity,image_front_small_url'},
            timeout=6,
            headers={'User-Agent': 'Savdoyim/1.0 (savdo tizimi)'},
        )
        j = r.json()
        if j.get('status') == 1 or j.get('product'):
            p = j.get('product', {}) or {}
            nomi = (p.get('product_name') or p.get('product_name_en')
                    or p.get('brands') or '').strip()
            if nomi:
                # Faqat TAKLIF: bazaga yozilmaydi (bazani admin boshqaradi). Admin saqlasa — rasmi bilan yoziladi.
                from .barkod_baza import nomdan_hajmni_ol
                hajm = (p.get('quantity') or '')[:30]
                return JsonResponse({
                    'topildi': True, 'barkod': barkod, 'nomi': nomdan_hajmni_ol(nomi[:200], hajm), 'hajm': hajm,
                    'birlik': 'dona', 'kategoriya': _off_kategoriya(p),
                    'rasm': p.get('image_front_small_url') or '', 'manba': 'openfoodfacts'})
    except Exception:
        logger.warning("mahsulot_barkod_info: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
        pass

    return JsonResponse({'topildi': False})


def api_mahsulot_qidirish(request):
    # Ochiq qidiruv — mehmon (guest) ham foydalanadi. Faqat faol/mavjud mahsulotlarni o'qiydi.
    q = request.GET.get('q', '').strip()
    lat = request.GET.get('lat')
    lng = request.GET.get('lng')

    # Faqat do'kon mahsulotlari — distribyutor katalogi (dokon=None) qidiruvga chiqmaydi.
    from obuna.services import faol_dokon_q, vitrina_ustun_ann
    mahsulotlar = Mahsulot.objects.filter(
        faol_dokon_q(), nomi__icontains=q, soni__gt=0, faol=True, dokon__isnull=False
    ).select_related('dokon').annotate(ustun=vitrina_ustun_ann()).order_by('-ustun', 'nomi')[:200] if q else []

    natijalar = []
    for m in mahsulotlar:
        masofa = None
        if lat and lng and m.dokon and m.dokon.latitude:
            try:
                dlat = math.radians(float(lat) - m.dokon.latitude)
                dlng = math.radians(float(lng) - m.dokon.longitude)
                a = (math.sin(dlat / 2) ** 2 +
                     math.cos(math.radians(float(lat))) *
                     math.cos(math.radians(m.dokon.latitude)) *
                     math.sin(dlng / 2) ** 2)
                masofa = round(6371 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)
            except Exception:
                logger.warning("api_mahsulot_qidirish: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
                pass

        natijalar.append({
            'id': m.id,
            'nomi': m.nomi,
            'narx': float(m.narx),
            'soni': float(m.soni) if m.kasrli else int(m.soni),
            'birlik': m.birlik,
            'rasm': m.rasm.url if m.rasm else None,
            'dokon_nomi': m.dokon.dokon_nomi if m.dokon else '',
            'dokon_user_id': m.dokon.foydalanuvchi_id if m.dokon else None,
            'lat': m.dokon.latitude if m.dokon else None,
            'lng': m.dokon.longitude if m.dokon else None,
            'manzil': m.dokon.manzil if m.dokon else '',
            'masofa': masofa,
            'ustun': bool(m.ustun),
        })

    if lat and lng:
        # Pro tarif do'konlari birinchi, ichida eng yaqini
        natijalar.sort(key=lambda x: (not x['ustun'], x['masofa'] if x['masofa'] is not None else 99999))

    return JsonResponse({'natijalar': natijalar})


# ═══════════════════════════════════════════════
#  MAHSULOT SHARHLARI — thin views -> ReviewService / ReviewStats
# ═══════════════════════════════════════════════

def mahsulot_detail(request, mahsulot_id):
    """Ochiq mahsulot sahifasi — reyting, statistika, sharhlar (hamma ko'radi).
    Sharh formasi faqat huquqli foydalanuvchiga ko'rsatiladi."""
    mahsulot = (Mahsulot.objects
                .select_related('dokon', 'kategoriya')
                .filter(id=mahsulot_id).first())
    # Distribyutor katalogidagi mahsulot (dokon=None) ochiq sahifada ko'rinmaydi —
    # marketplace faqat do'kon mahsulotlari uchun.
    if not mahsulot or not mahsulot.dokon_id:
        from django.http import Http404
        raise Http404("Mahsulot topilmadi")
    # Obunasi tugagan do'kon mahsuloti mijozga ko'rinmaydi (do'konning o'zi ko'radi)
    from obuna.services import faolmi
    if not faolmi(mahsulot.dokon) and _get_dokon(request.user) != mahsulot.dokon:
        from django.http import Http404
        raise Http404("Mahsulot topilmadi")

    sharh_qs = (mahsulot.sharhlar.filter(holat='faol')
                .select_related('foydalanuvchi')
                .prefetch_related('rasmlar'))
    page = Paginator(sharh_qs, 10).get_page(request.GET.get('page'))
    stats = ReviewStats.get(mahsulot)
    taqsimot_list = [(s, stats['taqsimot'][s], stats['foizlar'][s]) for s in (5, 4, 3, 2, 1)]

    can_review = False
    mening_sharhim = None
    if request.user.is_authenticated:
        from buyurtma.models import MijozBuyurtma
        mening_sharhim = mahsulot.sharhlar.filter(foydalanuvchi=request.user).first()
        has_order = MijozBuyurtma.objects.filter(
            mijoz=request.user, holat='olib_ketildi', itemlar__mahsulot=mahsulot
        ).exists()
        can_review = has_order and mening_sharhim is None

    return render(request, 'mahsulot/detail.html', {
        'mahsulot': mahsulot,
        'page_obj': page,
        'sharhlar': page.object_list,
        'stats': stats,
        'taqsimot_list': taqsimot_list,
        'can_review': can_review,
        'mening_sharhim': mening_sharhim,
        'is_admin': request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser),
        'yulduzlar': [5, 4, 3, 2, 1],
        'mehmon': not request.user.is_authenticated,   # guest chrome + login CTA
    })


@login_required
@require_POST
def sharh_qoldirish(request):
    """Yangi sharh. Biznes logika ReviewService'da. 400/403/404/409 kodlari."""
    from users.sorov import butun_id
    mahsulot = get_object_or_404(Mahsulot, id=butun_id(request.POST.get('mahsulot_id')))
    try:
        sharh = ReviewService.create(
            request.user, mahsulot,
            request.POST.get('yulduz'), request.POST.get('izoh', ''),
            request.FILES.getlist('rasmlar'), request,
        )
    except ServiceError as e:
        return json_err(e.message, e.errors, e.code)
    return json_ok("Sharhingiz qo'shildi. Rahmat!", {'sharh_id': sharh.id}, status=201)


@login_required
@require_POST
def sharh_tahrirlash(request, sharh_id):
    """Foydalanuvchi FAQAT o'z sharhini tahrirlaydi (egalik ReviewService'da)."""
    sharh = get_object_or_404(MahsulotSharh, id=sharh_id)
    try:
        ReviewService.update(
            request.user, sharh,
            request.POST.get('yulduz', sharh.yulduz), request.POST.get('izoh'),
            request.FILES.getlist('rasmlar'), request,
        )
    except ServiceError as e:
        return json_err(e.message, e.errors, e.code)
    return json_ok("Sharh yangilandi.", {'sharh_id': sharh.id})


@login_required
@require_POST
def sharh_moderatsiya(request, sharh_id):
    """Faqat administrator yashiradi/tiklaydi (ReviewService tekshiradi)."""
    sharh = get_object_or_404(MahsulotSharh, id=sharh_id)
    amal = request.POST.get('amal')  # 'yashir' | 'tikla'
    try:
        if amal == 'yashir':
            ReviewService.hide(request.user, sharh, request)
        elif amal == 'tikla':
            ReviewService.restore(request.user, sharh, request)
        else:
            return json_err("Noto'g'ri amal. 'yashir' yoki 'tikla' bo'lishi kerak.", status=400)
    except ServiceError as e:
        return json_err(e.message, e.errors, e.code)
    return json_ok("Bajarildi.", {'holat': sharh.holat})


# ══════════════════════════════════════════════════════════════
#  MAHSULOT TAHRIRLASH + NARX TARIXI
# ══════════════════════════════════════════════════════════════
@login_required
def mahsulot_tahrir(request, mahsulot_id):
    """FAQAT DO'KON EGASI mahsulotni tahrirlaydi (narx/tannarx/min/faol).
    Narx yoki tannarx o'zgarsa — NarxTarix ga yoziladi. Sotuvchi kira olmaydi
    (narxni o'zgartirib suiiste'mol qilmasligi uchun)."""
    dokon = _egasi_dokon(request.user)
    katalog = _katalog_qs(request.user)
    if dokon:
        mahsulot = get_object_or_404(Mahsulot, id=mahsulot_id, dokon=dokon)
    elif katalog is not None:
        mahsulot = get_object_or_404(katalog, id=mahsulot_id)
    else:
        messages.error(request, "Bu amal faqat do'kon egasi, distribyutor yoki zavodga ruxsat etilgan.")
        return redirect('mahsulot_royxat')

    if request.method == 'POST':
        from django.db import transaction
        eski_narx = mahsulot.narx or Decimal('0')
        eski_sotib = mahsulot.sotib_olish_narxi or Decimal('0')
        try:
            yangi_narx = _decimal(request.POST.get('narx', eski_narx))
            yangi_sotib = _decimal(request.POST.get('sotib_olish_narxi', eski_sotib))
        except ValueError as e:
            messages.error(request, str(e))
            return redirect('mahsulot_tahrir', mahsulot_id=mahsulot.id)
        if yangi_narx < 0 or yangi_sotib < 0:
            messages.error(request, "Narx manfiy bo'lishi mumkin emas.")
            return redirect('mahsulot_tahrir', mahsulot_id=mahsulot.id)

        nomi = (request.POST.get('nomi') or mahsulot.nomi).strip() or mahsulot.nomi
        birlik = birlik_tozala(request.POST.get('birlik'), default=birlik_tozala(mahsulot.birlik))
        try:
            minimum_son = _miqdor(request.POST.get('minimum_son', mahsulot.minimum_son), birlik)
        except ValueError:
            minimum_son = mahsulot.minimum_son
        faol = request.POST.get('faol') == 'on'
        ikpu, ikpu_xato = _ikpu_tozala(request.POST.get('ikpu', mahsulot.ikpu))
        if ikpu_xato:
            messages.error(request, ikpu_xato)
            return redirect('mahsulot_tahrir', mahsulot_id=mahsulot.id)
        barkod = (request.POST.get('barkod', mahsulot.barkod or '') or '').strip()[:50] or None
        barkod_xato = _katalog_barkod_xato(mahsulot, barkod, mahsulot.id)
        if not barkod_xato and barkod and mahsulot.dokon_id and Mahsulot.objects.filter(
                dokon=mahsulot.dokon, barkod=barkod).exclude(id=mahsulot.id).exists():
            barkod_xato = "Bu barkodli mahsulot do'koningizda allaqachon bor."
        if barkod_xato:
            messages.error(request, barkod_xato)
            return redirect('mahsulot_tahrir', mahsulot_id=mahsulot.id)
        plu, plu_xato = _plu_tozala(request.POST.get('plu'), mahsulot.dokon, birlik, mahsulot.id)
        if plu_xato:
            messages.error(request, plu_xato)
            return redirect('mahsulot_tahrir', mahsulot_id=mahsulot.id)
        if birlik not in Mahsulot.KASRLI_BIRLIKLAR or not mahsulot.dokon_id:
            plu = None
        elif plu is None:
            from .models import keyingi_plu
            plu = mahsulot.plu if mahsulot.plu and not Mahsulot.objects.filter(
                dokon=mahsulot.dokon, plu=mahsulot.plu).exclude(id=mahsulot.id).exists() else keyingi_plu(mahsulot.dokon_id)

        # Distribyutor/zavod katalogida qoldiqni shu yerda to'g'rilash mumkin
        # (do'konda esa faqat inventarizatsiya / kirim orqali — kassir yashira olmasin)
        yangi_soni = None
        if not mahsulot.dokon_id and request.POST.get('soni') not in (None, ''):
            try:
                yangi_soni = max(Decimal('0'), _miqdor(request.POST.get('soni'), birlik))
            except ValueError as e:
                messages.error(request, str(e))
                return redirect('mahsulot_tahrir', mahsulot_id=mahsulot.id)

        kat_slug = request.POST.get('kategoriya')
        if kat_slug is not None:
            mahsulot.kategoriya = Kategoriya.objects.filter(nomi=kat_slug).first() if kat_slug else None
        if 'yaroqlilik_muddati' in request.POST:
            muddat = (request.POST.get('yaroqlilik_muddati') or '').strip()
            mahsulot.yaroqlilik_muddati = None
            if muddat:
                from datetime import datetime as _dt
                from django.utils import timezone as _tz
                for _fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%d'):
                    try:
                        mahsulot.yaroqlilik_muddati = _tz.make_aware(_dt.strptime(muddat, _fmt))
                        break
                    except ValueError:
                        continue
        yangi_rasm = request.FILES.get('rasm')
        if yangi_rasm:
            mahsulot.rasm = yangi_rasm
            try:
                Mahsulot._meta.get_field('rasm').run_validators(yangi_rasm)   # faqat rasm, 5 MB gacha
            except ValidationError as e:
                messages.error(request, ' '.join(e.messages))
                return redirect('mahsulot_tahrir', mahsulot_id=mahsulot.id)
        elif request.POST.get('rasm_ochir') == '1':
            mahsulot.rasm = None

        with transaction.atomic():
            if yangi_soni is not None:
                mahsulot.soni = yangi_soni
            mahsulot.qadoqdagi_soni = (_qadoq_tozala(request.POST.get('qadoqdagi_soni'))
                                       if birlik in ('blok', 'quti', 'qop') else 1)
            mahsulot.plu = plu
            mahsulot.nomi = nomi
            mahsulot.narx = yangi_narx
            mahsulot.sotib_olish_narxi = yangi_sotib
            mahsulot.birlik = birlik
            mahsulot.minimum_son = minimum_son
            mahsulot.faol = faol
            mahsulot.ikpu = ikpu
            mahsulot.barkod = barkod
            mahsulot.save(update_fields=['nomi', 'narx', 'sotib_olish_narxi', 'barkod',
                                         'birlik', 'minimum_son', 'faol', 'ikpu', 'plu', 'soni', 'qadoqdagi_soni',
                                         'kategoriya', 'yaroqlilik_muddati', 'rasm', 'yangilangan'])
            # Narx yoki tannarx o'zgargan bo'lsa — tarixga yozamiz
            if yangi_narx != eski_narx or yangi_sotib != eski_sotib:
                NarxTarix.objects.create(
                    mahsulot=mahsulot, kim=request.user,
                    eski_narx=eski_narx, yangi_narx=yangi_narx,
                    eski_sotib=eski_sotib, yangi_sotib=yangi_sotib,
                )
        messages.success(request, "✅ Mahsulot saqlandi.")
        return redirect('mahsulot_tahrir', mahsulot_id=mahsulot.id)

    tarix = mahsulot.narx_tarixi.select_related('kim')[:20]
    return render(request, 'mahsulot/tahrir.html', {
        'mahsulot': mahsulot,
        'tarix': tarix,
        'birlik_tanlovlari': BIRLIK_TANLOVLARI,
        'kategoriyalar': Kategoriya.objects.all(),
    })


# ══════════════════════════════════════════════════════════════
#  INVENTARIZATSIYA (ombor reviziyasi / sanoq)
# ══════════════════════════════════════════════════════════════
@login_required
def inventarizatsiya_royxat(request):
    """Sanoq sessiyalari ro'yxati + yangi sanoq boshlash. FAQAT egasi."""
    dokon = _egasi_dokon(request.user)
    if not dokon:
        messages.error(request, "Inventarizatsiya faqat do'kon egasiga ruxsat etilgan.")
        return redirect('mahsulot_royxat')
    ochiq = Inventarizatsiya.objects.filter(dokon=dokon, holat='ochiq').first()
    sessiyalar = (Inventarizatsiya.objects
                  .filter(dokon=dokon)
                  .exclude(holat='ochiq')
                  .prefetch_related('itemlar')[:30])
    return render(request, 'mahsulot/inventarizatsiya_royxat.html', {
        'ochiq': ochiq,
        'sessiyalar': sessiyalar,
    })


@login_required
@require_POST
def inventarizatsiya_boshlash(request):
    """Yangi sanoq ochadi: barcha faol mahsulotlardan snapshot (worksheet). FAQAT egasi."""
    from django.db import transaction
    dokon = _egasi_dokon(request.user)
    if not dokon:
        messages.error(request, "Inventarizatsiya faqat do'kon egasiga ruxsat etilgan.")
        return redirect('mahsulot_royxat')

    mavjud = Inventarizatsiya.objects.filter(dokon=dokon, holat='ochiq').first()
    if mavjud:
        messages.info(request, "Sizda ochiq sanoq bor — davom eting.")
        return redirect('inventarizatsiya_detail', inv_id=mavjud.id)

    mahsulotlar = list(Mahsulot.objects.filter(dokon=dokon, faol=True).order_by('nomi'))
    if not mahsulotlar:
        messages.error(request, "Omborda mahsulot yo'q. Avval mahsulot qo'shing.")
        return redirect('mahsulot_royxat')

    with transaction.atomic():
        inv = Inventarizatsiya.objects.create(
            dokon=dokon, boshlagan=request.user,
            izoh=(request.POST.get('izoh') or '').strip(),
        )
        InventarizatsiyaItem.objects.bulk_create([
            InventarizatsiyaItem(
                inventarizatsiya=inv, mahsulot=m, mahsulot_nomi=m.nomi,
                birlik=m.birlik, tizim_soni=m.soni,
                sotib_olish_narxi=m.sotib_olish_narxi or 0,
            ) for m in mahsulotlar
        ])
    messages.success(request, f"✅ Sanoq boshlandi — {len(mahsulotlar)} ta mahsulot.")
    return redirect('inventarizatsiya_detail', inv_id=inv.id)


@login_required
def inventarizatsiya_detail(request, inv_id):
    """Sanoq varaqasi: real sonlarni kiritish + natija. FAQAT egasi."""
    dokon = _egasi_dokon(request.user)
    if not dokon:
        messages.error(request, "Inventarizatsiya faqat do'kon egasiga ruxsat etilgan.")
        return redirect('mahsulot_royxat')
    inv = get_object_or_404(Inventarizatsiya, id=inv_id, dokon=dokon)
    itemlar = inv.itemlar.select_related('mahsulot').all()
    return render(request, 'mahsulot/inventarizatsiya_detail.html', {
        'inv': inv,
        'itemlar': itemlar,
        'ochiq': inv.holat == 'ochiq',
    })


@login_required
@require_POST
def inventarizatsiya_saqlash(request, inv_id):
    """Kiritilgan real sonlarni saqlaydi. action=saqla|yakunla|bekor.
    - saqla: faqat qiymatlarni yozadi (davom etish mumkin)
    - yakunla: ombor real songa TUZATILADI + log, sessiya yopiladi
    - bekor: ombor o'zgarmaydi, sessiya bekor qilinadi"""
    from django.db import transaction
    from django.utils import timezone
    dokon = _egasi_dokon(request.user)
    if not dokon:
        messages.error(request, "Inventarizatsiya faqat do'kon egasiga ruxsat etilgan.")
        return redirect('mahsulot_royxat')
    inv = get_object_or_404(Inventarizatsiya, id=inv_id, dokon=dokon)
    if inv.holat != 'ochiq':
        messages.error(request, "Bu sanoq allaqachon yakunlangan.")
        return redirect('inventarizatsiya_detail', inv_id=inv.id)

    action = request.POST.get('action', 'saqla')

    if action == 'bekor':
        inv.holat = 'bekor'
        inv.yakunlangan_vaqt = timezone.now()
        inv.save(update_fields=['holat', 'yakunlangan_vaqt'])
        messages.info(request, "Sanoq bekor qilindi — ombor o'zgarmadi.")
        return redirect('inventarizatsiya_royxat')

    # Kiritilgan real sonlarni o'qib, itemlarga yozamiz
    itemlar = list(inv.itemlar.all())
    with transaction.atomic():
        for it in itemlar:
            raw = request.POST.get(f'real_{it.id}', '')
            raw = (raw or '').strip()
            birlik = it.birlik or (it.mahsulot.birlik if it.mahsulot_id else 'dona')
            if raw == '':
                real = None
            else:
                try:
                    real = _miqdor(raw, birlik)
                except ValueError:
                    real = it.real_soni  # noto'g'ri kiritilsa eskisini saqlaymiz
            izoh = (request.POST.get(f'izoh_{it.id}', '') or '').strip()[:200]
            it.real_soni = real
            it.izoh = izoh
        InventarizatsiyaItem.objects.bulk_update(itemlar, ['real_soni', 'izoh'])

        if action == 'yakunla':
            # Shartli UPDATE: ikki marta "yakunlash" bosilsa ham ombor faqat BIR marta tuzatiladi
            if not Inventarizatsiya.objects.filter(pk=inv.pk, holat='ochiq').update(holat='yakunlangan'):
                messages.error(request, "Bu sanoq allaqachon yakunlangan.")
                return redirect('inventarizatsiya_detail', inv_id=inv.id)
            from django.db.models import F, Value
            from django.db.models.functions import Greatest
            tuzatildi = 0
            for it in itemlar:
                if it.real_soni is None:
                    continue  # sanalmagan — tegmaymiz
                if not it.mahsulot_id:
                    continue
                farq = it.real_soni - it.tizim_soni
                # Omborga FARQNI qo'shamiz (mutlaq songa o'rnatmaymiz): sanoq davomida
                # bo'lgan sotuvlar/kirimlar yo'qolmaydi.
                if farq != 0:
                    Mahsulot.objects.filter(id=it.mahsulot_id).update(
                        soni=Greatest(F('soni') + farq, Value(0), output_field=Mahsulot._meta.get_field('soni')))
                if farq != 0:
                    tuzatildi += 1
                    # Ombor harakati logi (kirim = ortiqcha, chiqim = kamomad)
                    SkannerLog.objects.create(
                        mahsulot_id=it.mahsulot_id,
                        harakat='kirim' if farq > 0 else 'chiqim',
                        soni=abs(farq), foydalanuvchi=request.user,
                    )
            inv.holat = 'yakunlangan'
            inv.yakunlangan_vaqt = timezone.now()
            inv.save(update_fields=['holat', 'yakunlangan_vaqt'])
            messages.success(
                request,
                f"✅ Sanoq yakunlandi. {tuzatildi} ta mahsulot ombori tuzatildi.")
            return redirect('inventarizatsiya_detail', inv_id=inv.id)

    messages.success(request, "💾 Saqlandi. Sanoqni keyinroq davom ettirishingiz mumkin.")
    return redirect('inventarizatsiya_detail', inv_id=inv.id)


# ══════════════════════════════════════════════════════════════
#  BARKOD BAZASI — skaner qilinganda nom/hajm/rasm shu yerdan chiqadi.
#  Fayl ko'rinishida: barkodlar/barkodlar.csv (python manage.py barkodlar --yukla/--saqla)
# ══════════════════════════════════════════════════════════════

def _barkod_ruxsat(user):
    """Markaziy barkod bazasini FAQAT admin (is_staff) boshqaradi. Do'kon, distribyutor va boshqalar
    faqat foydalanadi: kassada/skanerda barkod shu bazadan chiqadi, admin yangilasa — hammaga yangilanadi."""
    return user.is_authenticated and user.is_staff


@login_required
def barkod_bazasi(request):
    from .barkod_baza import (aqlli_qidiruv, bazaga_yukla, dokonlardagi_yangi, ean_togri, nomdan_hajmni_ol,
                              qatorlarni_oqi, toza_barkod)
    from .models import BarkodKatalog
    if not _barkod_ruxsat(request.user):
        messages.error(request, "Barkod bazasini faqat admin boshqaradi.")
        return redirect('home')

    if request.method == 'POST':
        amal = request.POST.get('amal')
        if amal == 'saqla':
            barkod = toza_barkod(request.POST.get('barkod'))
            nomi = (request.POST.get('nomi') or '').strip()[:200]
            if not barkod or not nomi:
                return JsonResponse({'error': "Barkod va nomi majburiy"}, status=400)
            k = BarkodKatalog.objects.filter(barkod=barkod).first()
            yangi = k is None
            if yangi:
                k = BarkodKatalog(barkod=barkod)
            k.qoshgan = request.user          # admin tahrirlagan yozuvni `barkodlar --tozala` buzmaydi
            kats = set(Kategoriya.objects.values_list('nomi', flat=True))
            hajm = (request.POST.get('hajm') or '').strip()[:30]
            kat = request.POST.get('kategoriya') or ''
            # Admin tahrirlayapti — bo'sh qoldirilgan maydon ham saqlanadi (hajmni o'chirish mumkin)
            k.nomi = nomdan_hajmni_ol(nomi, hajm)[:200]
            k.hajm = hajm
            k.birlik = birlik_tozala(request.POST.get('birlik'))
            k.kategoriya = kat if kat in kats else ''
            if 'rasm' in request.FILES:
                k.rasm = request.FILES['rasm']
            elif not (k.rasm and k.rasm.name) and request.POST.get('rasm_url'):
                rasm = _off_rasmni_yukla(request.POST.get('rasm_url'))   # Open Food Facts taklifidagi rasm
                if rasm:
                    rasm.name = f'{barkod}.jpg'
                    k.rasm = rasm        # k.save() da siqiladi (WebP) va diskka yoziladi
            try:
                k.full_clean(exclude=['qoshgan', 'marta'])
            except ValidationError as e:
                return JsonResponse({'error': ' '.join(sum(e.message_dict.values(), []))}, status=400)
            k.save()
            from .barkod_baza import barkod_malumot
            return JsonResponse({'status': 'ok', 'yangi': yangi, 'barkod': barkod_malumot(barkod),
                                 'ogohlantirish': '' if ean_togri(barkod) else
                                 "Barkod nazorat raqami xato yoki do'kon ichki kodi (2...) — tekshirib ko'ring."})
        if amal == 'ochir':
            k = BarkodKatalog.objects.filter(barkod=toza_barkod(request.POST.get('barkod'))).first()
            if not k:
                return JsonResponse({'error': "Barkod topilmadi"}, status=404)
            k.delete()
            return JsonResponse({'status': 'ok'})
        if amal == 'import':
            f = request.FILES.get('fayl')
            if not f or f.size > 5 * 1024 * 1024:
                messages.error(request, "CSV yoki Excel fayl tanlang (5 MB gacha)")
                return redirect('barkod_bazasi')
            try:
                qatorlar = qatorlarni_oqi(f.name, f.read())
            except Exception:
                logger.warning("barkod_bazasi: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
                messages.error(request, "Faylni o'qib bo'lmadi — ustunlar: barkod; nomi; hajm; birlik; kategoriya")
                return redirect('barkod_bazasi')
            n = bazaga_yukla(qatorlar[:20000], ustidan=request.POST.get('ustidan') == 'on', user=request.user)
            messages.success(request, f"Fayldan {len(qatorlar)} qator: {n['qoshildi']} ta yangi qo'shildi, "
                                      f"{n['yangilandi']} ta mavjud yangilandi.")
            return redirect('barkod_bazasi')
        return JsonResponse({'error': "Noma'lum amal"}, status=400)

    from django.db.models import Q
    q = (request.GET.get('q') or '').strip()[:60]
    kat = request.GET.get('kategoriya') or ''
    qs = BarkodKatalog.objects.all()
    rasmsiz_q = Q(rasm='') | Q(rasm__isnull=True)
    if request.GET.get('rasmsiz'):
        qs = qs.filter(rasmsiz_q)
    if kat == '-':
        qs = qs.filter(kategoriya='')
    elif kat:
        qs = qs.filter(kategoriya=kat)
    royxat = aqlli_qidiruv(qs, q) if q else qs.order_by('-yangilangan')
    sahifa = Paginator(royxat, 60).get_page(request.GET.get('page'))
    return render(request, 'mahsulot/barkodlar.html', {
        'sahifa': sahifa, 'q': q, 'tanlangan_kat': kat, 'jami': BarkodKatalog.objects.count(),
        'topildi': len(royxat) if q else None,
        'rasmsiz': BarkodKatalog.objects.filter(rasmsiz_q).count(),
        'kategoriyasiz': BarkodKatalog.objects.filter(kategoriya='').count(),
        'kategoriyalar': Kategoriya.objects.all(), 'birliklar': BIRLIK_TANLOVLARI,
        'dokonlardan': dokonlardagi_yangi() if not q and not kat and not request.GET.get('page') else [],
    })


@login_required
def barkod_eksport(request):
    from django.http import HttpResponse
    from .barkod_baza import csv_baytlari
    if not _barkod_ruxsat(request.user):
        return redirect('home')
    r = HttpResponse(csv_baytlari(), content_type='text/csv; charset=utf-8')
    r['Content-Disposition'] = 'attachment; filename="barkodlar.csv"'
    return r

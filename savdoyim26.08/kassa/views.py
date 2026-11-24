import logging
import json
from decimal import Decimal, InvalidOperation
from datetime import timedelta, date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction, IntegrityError
from django.db.models import Sum
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from django.conf import settings
from .models import (Kassa, SavdoChek, SavdoChekMahsulot, QarzDaftar,
                     AvtoHisobotSozlama, Smena, Qaytarish)
from mahsulot.models import Mahsulot
from users.models import TelegramLink
from users.sana import kun_boshi, kun_oxiri

logger = logging.getLogger(__name__)

OY_NOMLARI = ['Yan', 'Fev', 'Mar', 'Apr', 'May', 'Iyn', 'Iyl', 'Avg', 'Sen', 'Okt', 'Noy', 'Dek']
KUN_NOMLARI = ['Du', 'Se', 'Ch', 'Pa', 'Ju', 'Sh', 'Ya']


def _is_json_request(request):
    return request.content_type == 'application/json'


def _json_lugat(request):
    """So'rov tanasidagi JSON obyekt (dict). Buzuq JSON yoki obyekt bo'lmasa (ro'yxat, son, null) — None:
    view 500 emas, 400 qaytaradi."""
    try:
        data = json.loads(request.body or b'{}')
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _error_response(request, message, status=400):
    if _is_json_request(request):
        return JsonResponse({'error': message}, status=status)
    messages.error(request, message)
    return redirect('kassa')


def _decimal(value, default='0'):
    try:
        d = Decimal(str(value if value not in (None, '') else default))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Summa noto'g'ri kiritilgan")
    if not d.is_finite() or abs(d) >= Decimal('1000000000'):
        raise ValueError("Summa noto'g'ri kiritilgan")
    return d


# Kasrli (tarozi) birliklar — kg/litr kabi. Bular 3 xonagacha kasr bo'la oladi.
KASRLI_BIRLIKLAR = ('kg', 'litr', 'gramm', 'metr')


def _miqdor(value, birlik='dona', default='0'):
    """Miqdorni Decimal qilib qaytaradi. dona/quti → butun songa yaxlitlanadi,
    kg/litr → 3 xonagacha (gramm aniqligi). Manfiy bo'lsa 0."""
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
    """Miqdorni chiroyli matn qiladi: butun→'3', kasrli→'0.75' (ortiqcha 0 kesiladi)."""
    try:
        d = Decimal(str(d))
    except (InvalidOperation, ValueError, TypeError):
        return str(d)
    if d == d.to_integral_value():
        return format(d.quantize(Decimal('1')), 'f')
    return format(d.normalize(), 'f')


def _get_dokon(user):
    """Do'kon egasi yoki TASDIQLANGAN sotuvchining do'koni (yagona manba)."""
    from users.services import foydalanuvchi_dokoni
    return foydalanuvchi_dokoni(user)


def _ai_obuna_tekshir(dokon):
    """AI: obuna tugagan bo'lsa yoki tarifda AI bo'lmasa — JSON javob, aks holda None."""
    from obuna.services import faolmi, ai_mumkin
    if not faolmi(dokon):
        from obuna.cheklov import cheklov_json
        return cheklov_json()
    if not ai_mumkin(dokon):
        return JsonResponse({'ok': False, 'xato': "AI hisobot yordamchisi Pro tarifida mavjud (Obuna bo'limi)."},
                            status=403)
    return None


def _imk(dokon, nom):
    from obuna.services import imkoniyat
    return imkoniyat(dokon, nom)


def _imk_tarif(nom):
    from obuna.services import imkoniyat_tarifi
    return imkoniyat_tarifi(nom)


def _egasi_dokoni(user):
    """Faqat DO'KON EGASI uchun do'kon (hisobot, eksport, AI, sozlamalar). Kassir -> None."""
    if getattr(user, 'rol', None) != 'dokon_egasi':
        return None
    return _get_dokon(user)


def _ochiq_smena(dokon):
    """Do'konning ochiq smenasini qaytaradi (yoki None)."""
    return Smena.objects.filter(dokon=dokon, holat='ochiq').order_by('-ochilgan').first()


def _telegramga_yubor(chat_id, matn):
    """Do'kon egasiga to'g'ridan-to'g'ri Telegram API orqali xabar yuboradi (bot jarayonisiz)."""
    token = getattr(settings, 'TELEGRAM_BOT_TOKEN', '')
    if not token or not chat_id:
        return
    try:
        import requests
        requests.post(
            f'https://api.telegram.org/bot{token}/sendMessage',
            data={'chat_id': chat_id, 'text': matn, 'parse_mode': 'HTML'},
            timeout=6,
        )
    except Exception:
        logger.warning("_telegramga_yubor: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
        pass


def _cart_key(dokon):
    return f'kassa_savat_{dokon.id}'


def _get_cart(request, dokon):
    return request.session.get(_cart_key(dokon), {})


def _save_cart(request, dokon, cart):
    # Miqdorlar kasrli bo'lishi mumkin (kg/litr) — matn (string) sifatida saqlaymiz.
    cleaned = {}
    for product_id, qty in cart.items():
        try:
            d = Decimal(str(qty))
        except (TypeError, ValueError, InvalidOperation):
            continue
        if not d.is_finite():
            continue
        if d > 0:
            # Ortiqcha nol/kasrsiz ko'rinishda saqlaymiz (masalan '3' yoki '0.75')
            cleaned[str(product_id)] = format(d.normalize(), 'f')
    request.session[_cart_key(dokon)] = cleaned
    request.session.modified = True


def _cart_items(dokon, cart):
    items = []
    total = Decimal('0')
    if not cart:
        return items, total
    from .savdo_service import butun_id
    p_ids = [butun_id(pid) for pid in cart.keys() if butun_id(pid) > 0]
    if not p_ids:
        return items, total
    # N+1 query oldini olish: barcha mahsulotlar bitta SQL so'rov bilan olinadi
    products = {p.id: p for p in Mahsulot.objects.filter(id__in=p_ids, dokon=dokon, faol=True)}
    from decimal import ROUND_HALF_UP
    for product_id, raw_qty in cart.items():
        pid = butun_id(product_id)
        product = products.get(pid)
        if not product:
            continue
        try:
            qty = _miqdor(raw_qty, product.birlik)
        except Exception:
            continue
        qty = min(qty, product.soni)
        if qty <= 0:
            continue
        subtotal = (product.narx * qty).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)   # savdo_yarat bilan bir xil
        total += subtotal
        items.append({'product': product, 'qty': qty, 'subtotal': subtotal})
    return items, total


HAFTA_KUNLARI = ['Dushanba', 'Seshanba', 'Chorshanba', 'Payshanba',
                 'Juma', 'Shanba', 'Yakshanba']


def _hisobot_grafik(dokon, davr, bugun):
    """Hisobot sahifasidagi rangli grafik ma'lumotlarini tayyorlaydi.
    Qaytadi: (soat_data, kun_data, oy_data).

    Har bir davr uchun BITTA guruhlangan (GROUP BY) so'rov ishlatiladi —
    ilgari har soat/kun/oy uchun alohida so'rov ketardi (N+1)."""
    import calendar
    from django.db.models.functions import ExtractHour, TruncDate, ExtractMonth

    soat_data = []
    kun_data = []
    oy_data = []

    # Grafik SOF savdoni ko'rsatadi: har bo'lakdan o'sha bo'lakdagi
    # qaytarishlar (refund) ayriladi (0 dan pastga tushmaydi).
    def _sof(sotuv, qaytgan):
        return max(0.0, float(sotuv or 0) - float(qaytgan or 0))

    if davr == 'kunlik':
        # Bugungi savdo — soatlar bo'yicha bitta so'rovda guruhlab olamiz.
        xom = (
            SavdoChek.objects
            .filter(dokon=dokon, yaratilgan__gte=kun_boshi(bugun), yaratilgan__lt=kun_oxiri(bugun))
            .annotate(soat=ExtractHour('yaratilgan'))
            .values('soat')
            .annotate(s=Sum('jami'))
        )
        summa_by_soat = {r['soat']: float(r['s'] or 0) for r in xom}
        q_xom = (
            Qaytarish.objects
            .filter(dokon=dokon, yaratilgan__gte=kun_boshi(bugun), yaratilgan__lt=kun_oxiri(bugun))
            .annotate(soat=ExtractHour('yaratilgan'))
            .values('soat').annotate(s=Sum('summa'))
        )
        qaytgan_by_soat = {r['soat']: float(r['s'] or 0) for r in q_xom}
        for soat in range(24):
            soat_data.append({'soat': soat,
                              'summa': _sof(summa_by_soat.get(soat), qaytgan_by_soat.get(soat))})

    elif davr == 'haftalik':
        boshi = bugun - timedelta(days=6)
        xom = (
            SavdoChek.objects
            .filter(dokon=dokon, yaratilgan__gte=kun_boshi(boshi),
                    yaratilgan__lt=kun_oxiri(bugun))
            .annotate(kun=TruncDate('yaratilgan'))
            .values('kun')
            .annotate(s=Sum('jami'))
        )
        summa_by_kun = {r['kun']: float(r['s'] or 0) for r in xom}
        q_xom = (
            Qaytarish.objects
            .filter(dokon=dokon, yaratilgan__gte=kun_boshi(boshi), yaratilgan__lt=kun_oxiri(bugun))
            .annotate(kun=TruncDate('yaratilgan'))
            .values('kun').annotate(s=Sum('summa'))
        )
        qaytgan_by_kun = {r['kun']: float(r['s'] or 0) for r in q_xom}
        for i in range(6, -1, -1):
            kun = bugun - timedelta(days=i)
            kun_data.append({
                'nom': HAFTA_KUNLARI[kun.weekday()],
                'sana': kun.strftime('%d.%m'),
                'summa': _sof(summa_by_kun.get(kun), qaytgan_by_kun.get(kun)),
            })

    elif davr == 'oylik':
        _, kunlar_soni = calendar.monthrange(bugun.year, bugun.month)
        oy_boshi = date(bugun.year, bugun.month, 1)
        xom = (
            SavdoChek.objects
            .filter(dokon=dokon, yaratilgan__gte=kun_boshi(oy_boshi),
                    yaratilgan__lt=kun_oxiri(bugun))
            .annotate(kun=TruncDate('yaratilgan'))
            .values('kun')
            .annotate(s=Sum('jami'))
        )
        summa_by_kun = {r['kun']: float(r['s'] or 0) for r in xom}
        q_xom = (
            Qaytarish.objects
            .filter(dokon=dokon, yaratilgan__gte=kun_boshi(oy_boshi), yaratilgan__lt=kun_oxiri(bugun))
            .annotate(kun=TruncDate('yaratilgan'))
            .values('kun').annotate(s=Sum('summa'))
        )
        qaytgan_by_kun = {r['kun']: float(r['s'] or 0) for r in q_xom}
        for kun_raqam in range(1, kunlar_soni + 1):
            kun = date(bugun.year, bugun.month, kun_raqam)
            summa = _sof(summa_by_kun.get(kun), qaytgan_by_kun.get(kun)) if kun <= bugun else 0
            kun_data.append({
                'kun': kun_raqam,
                'sana': kun.strftime('%d.%m'),
                'summa': summa,
            })

    elif davr == 'yillik':
        yil_boshi = date(bugun.year, 1, 1)
        xom = (
            SavdoChek.objects
            .filter(dokon=dokon, yaratilgan__gte=kun_boshi(yil_boshi),
                    yaratilgan__lt=kun_oxiri(bugun))
            .annotate(oy=ExtractMonth('yaratilgan'))
            .values('oy')
            .annotate(s=Sum('jami'))
        )
        summa_by_oy = {r['oy']: float(r['s'] or 0) for r in xom}
        q_xom = (
            Qaytarish.objects
            .filter(dokon=dokon, yaratilgan__gte=kun_boshi(yil_boshi), yaratilgan__lt=kun_oxiri(bugun))
            .annotate(oy=ExtractMonth('yaratilgan'))
            .values('oy').annotate(s=Sum('summa'))
        )
        qaytgan_by_oy = {r['oy']: float(r['s'] or 0) for r in q_xom}
        summa_by_oy = {oy: _sof(summa_by_oy.get(oy), qaytgan_by_oy.get(oy))
                       for oy in set(summa_by_oy) | set(qaytgan_by_oy)}
        for oy in range(1, 13):
            bosh = date(bugun.year, oy, 1)
            summa = summa_by_oy.get(oy, 0.0) if bosh <= bugun else 0
            # Ustun balandligi: 30 mln = to'la (100%), 15 mln = yarim (50%)
            foiz = min(round(summa / 30_000_000 * 100, 1), 100)
            mln = round(summa / 1_000_000, 1)  # yorliq uchun (masalan 15.0 mln)
            oy_data.append({'nom': OY_NOMLARI[oy - 1], 'summa': summa,
                            'foiz': foiz, 'mln': mln})

    return soat_data, kun_data, oy_data


def tarozi_barkodi(barkod):
    """Tarozi chop etgan EAN-13 barkod: 2X PPPPP WWWWW C  (X — tarozi prefiksi 0-9,
    P — PLU, W — og'irlik grammda, C — nazorat raqami). Masalan 2200111007503 ->
    PLU 111, 0.750 kg. Mos kelmasa None. CAS / Rongta / Mettler tarozilarining
    standart "PLU + vazn" formati."""
    b = (barkod or '').strip()
    if len(b) != 13 or not b.isdigit() or b[0] != '2':
        return None
    # EAN-13 nazorat raqami
    yig = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(b[:12]))
    if (10 - yig % 10) % 10 != int(b[12]):
        return None
    plu, gramm = int(b[2:7]), int(b[7:12])
    if not plu or not gramm:
        return None
    return plu, (Decimal(gramm) / Decimal(1000)).quantize(Decimal('0.001'))


@login_required
def kassa_view(request):
    dokon = _get_dokon(request.user)
    if not dokon:
        return redirect('login')
    kassa, _ = Kassa.objects.get_or_create(dokon=dokon)
    mahsulotlar = list(Mahsulot.objects.filter(dokon=dokon, faol=True, soni__gt=0).order_by('nomi'))
    # Kassa yonida FAQAT tarozi (kg/litr) mahsulotlari turadi — dona tovar barkod bilan skanerlanadi
    # yoki qidiruvda chiqadi. PLU raqamlilari birinchi (raqam tartibida), keyin qolganlari nom bo'yicha.
    tarozi = sorted([m for m in mahsulotlar if m.kasrli], key=lambda m: (m.plu is None, m.plu or 0, m.nomi.lower()))
    tarozi_idlar = {m.id for m in tarozi}
    cart = _get_cart(request, dokon)
    cart_items, cart_total = _cart_items(dokon, cart)
    # Oflayn kassa uchun katalog (sahifa bilan birga keshlanadi): qoldig'i 0 bo'lsa ham —
    # internet yo'qda tovar javonda bo'lsa sotilaveradi, sinxronda farq qayd etiladi.
    katalog = [{
        'id': m.id, 'nomi': m.nomi, 'barkod': m.barkod or '', 'plu': m.plu, 'narx': float(m.narx),
        'birlik': m.birlik or 'dona', 'kasrli': m.kasrli, 'soni': float(m.soni),
    } for m in Mahsulot.objects.filter(dokon=dokon, faol=True).only(
        'id', 'nomi', 'barkod', 'plu', 'narx', 'birlik', 'soni')]
    return render(request, 'kassa/kassa.html', {
        'kassa': kassa,
        'oflayn_katalog': katalog,
        'qarzdorlar': list(dokon.qarzdorlar.order_by('ism').values('ism', 'telefon')[:500]),
        'oflayn_dokon': dokon.id,
        'cart_json': _cart_json(dokon, cart),
        'mahsulotlar': [m for m in mahsulotlar if m.id not in tarozi_idlar],
        'tarozi': tarozi,
        'cart_items': cart_items,
        'cart_total': cart_total,
        'smena': _ochiq_smena(dokon),
        'qr_plitkalar': _qr_plitkalar(dokon),
        'terminal': _terminal_sozlama(dokon),
    })


def _qr_plitkalar(dokon):
    """Kassada QR bilan to'lanadigan tizimlar; bo'sh — QR tugmasi ko'rinmaydi."""
    from .onlayn_tolov import qr_mumkin, plitkalar
    return plitkalar(dokon) if qr_mumkin(dokon) else []


@login_required
@require_POST
def smena_ochish(request):
    dokon = _get_dokon(request.user)
    if not dokon:
        return redirect('login')
    if not _ochiq_smena(dokon):
        try:
            boshlangich = _decimal(request.POST.get('boshlangich_naqd', 0))
            if boshlangich < 0:
                boshlangich = Decimal('0')
        except ValueError:
            boshlangich = Decimal('0')
        try:
            with transaction.atomic():
                Smena.objects.create(dokon=dokon, sotuvchi=request.user,
                                     boshlangich_naqd=boshlangich)
        except IntegrityError:
            # Ikki so'rov bir vaqtda kelgan (tez ketma-ket bosish) —
            # DB constraint ikkinchisini rad etdi, allaqachon ochiq smena bor.
            messages.info(request, "Smena allaqachon ochiq.")
            return redirect('kassa')
        if boshlangich:
            messages.success(request, f"✅ Smena ochildi. Boshlang'ich naqd: {boshlangich:,.0f} UZS.")
        else:
            messages.success(request, "✅ Smena ochildi. Endi sotishingiz mumkin.")
    return redirect('kassa')


@login_required
@require_POST
def smena_yopish(request):
    dokon = _get_dokon(request.user)
    if not dokon:
        return redirect('login')
    smena = _ochiq_smena(dokon)
    if not smena:
        messages.error(request, "Ochiq smena yo'q.")
        return redirect('kassa')

    # Kassir real sanagan naqd (ixtiyoriy) — verka uchun
    real_naqd = None
    real_naqd_raw = str(request.POST.get('real_naqd', '') or '').strip()
    if real_naqd_raw != '':
        try:
            real_naqd = _decimal(real_naqd_raw)
        except ValueError:
            real_naqd = None

    # Yopish + verka — YAGONA manba (savdo_service.smena_yop): API bilan bir xil hisob,
    # smena davomida naqd to'langan qarzlar ham kutilgan naqdga qo'shiladi.
    from .savdo_service import smena_yop, SavdoXato
    try:
        smena, data = smena_yop(dokon, real_naqd=real_naqd)
    except SavdoXato as e:
        messages.error(request, e.message)
        return redirect('kassa')

    from .hisobot_service import pul
    from django.utils.html import escape as _esc
    sotuvchi = smena.sotuvchi.first_name if smena.sotuvchi and smena.sotuvchi.first_name         else (smena.sotuvchi.username if smena.sotuvchi else '—')
    davomiylik = smena.yopilgan - smena.ochilgan
    soat = int(davomiylik.total_seconds() // 3600)
    daqiqa = int((davomiylik.total_seconds() % 3600) // 60)

    # Sotuvchining o'rtacha reytingi (mijozlar bahosi)
    reyting_qatori = None
    if smena.sotuvchi:
        from users.models import Reyting
        from django.db.models import Avg, Count
        agg = Reyting.objects.filter(baholanuvchi=smena.sotuvchi).aggregate(
            o=Avg('yulduz'), n=Count('id'))
        if agg['n']:
            ort = round(agg['o'], 1)
            reyting_qatori = f"⭐ Reyting: <b>{ort}/5</b> ({agg['n']} ta baho)"

    matn = [
        "🔒 <b>Smena yopildi</b>",
        f"🏪 {_esc(dokon.dokon_nomi)}",
        f"👤 Sotuvchi: <b>{_esc(sotuvchi)}</b>",
    ]
    if reyting_qatori:
        matn.append(reyting_qatori)
    matn += [
        f"🕐 {timezone.localtime(smena.ochilgan):%d.%m %H:%M} — "
        f"{timezone.localtime(smena.yopilgan):%H:%M} ({soat}s {daqiqa}d)",
        "",
        f"💰 Sof savdo: <b>{pul(data['jami_savdo'])}</b>",
        f"🏦 Kassaga tushgan: <b>{pul(data['kassaga_tushgan'])}</b>",
        f"🧾 Cheklar: <b>{data['chek_soni']} ta</b>",
        f"💵 Naqd: {pul(data['naqd'])} · 💳 Karta: {pul(data['karta'])} · 📋 Qarz: {pul(data['qarz'])}",
    ]
    if data.get('karta_telefon'):
        matn.append(f"📱 Shundan telefon terminal (NFC): {pul(data['karta_telefon'])}")
    if data.get('qaytarilgan'):
        matn.append(f"↩️ Qaytarilgan: <b>{pul(data['qaytarilgan'])}</b>")

    # ── Pul verkasi (Z-hisobot) ──
    if smena.real_naqd is not None and smena.naqd_farq is not None:
        matn += [
            "",
            "🧮 <b>Naqd verka:</b>",
            f"  Kutilgan: {pul(smena.kutilgan_naqd)} · Sanaldi: {pul(smena.real_naqd)}",
        ]
        if smena.naqd_farq == 0:
            matn.append("  ✅ Farq yo'q — kassa to'g'ri")
        elif smena.naqd_farq < 0:
            matn.append(f"  ⛔ Kamomad: <b>{pul(abs(smena.naqd_farq))}</b>")
        else:
            matn.append(f"  ⚠️ Ortiqcha: <b>{pul(smena.naqd_farq)}</b>")

    if data['top']:
        matn.append("\n🏆 <b>Eng ko'p sotilgan:</b>")
        for i, mm in enumerate(data['top'][:5], 1):
            matn.append(f"  {i}. {_esc(mm['mahsulot_nomi'])} — {mm['jami_soni']} dona · {pul(mm['summa'])}")

    # Do'kon egasiga Telegramга yuboramiz
    link = TelegramLink.objects.filter(foydalanuvchi=dokon.foydalanuvchi).first()
    if link:
        _telegramga_yubor(link.chat_id, "\n".join(matn))

    # Sotuvchining o'ziga ham natijani ko'rsatamiz (shaxsiy smena hisoboti)
    natija = {
        'sotuvchi': sotuvchi,
        'dokon_nomi': dokon.dokon_nomi,
        'ochilgan': smena.ochilgan,
        'yopilgan': smena.yopilgan,
        'davomiylik': f"{soat}s {daqiqa}d",
        'jami_savdo': data['jami_savdo'],
        'kassaga_tushgan': data['kassaga_tushgan'],
        'qaytarilgan': data.get('qaytarilgan') or 0,
        'chek_soni': data['chek_soni'],
        'naqd': data['naqd'],
        'karta': data['karta'],
        'qarz': data['qarz'],
        'top': data['top'][:5],
        'reyting': (round(agg['o'], 1) if smena.sotuvchi and agg['n'] else None),
        'reyting_n': (agg['n'] if smena.sotuvchi else 0),
        # Pul verkasi
        'boshlangich_naqd': smena.boshlangich_naqd,
        'real_naqd': smena.real_naqd,
        'kutilgan_naqd': smena.kutilgan_naqd,
        'naqd_farq': smena.naqd_farq,
        'verka_holati': smena.verka_holati,
    }
    return render(request, 'kassa/smena_natija.html', {'natija': natija})


def _cart_json(dokon, cart, xabarlar=None):
    """Savat holati JSON ko'rinishida (AJAX kassa va skaner uchun)."""
    items, total = _cart_items(dokon, cart)
    return {
        'ok': True,
        'items': [{
            'id': it['product'].id,
            'nomi': it['product'].nomi,
            'qty': _son(it['qty']),
            'birlik': it['product'].birlik,
            'kasrli': it['product'].kasrli,
            'narx': float(it['product'].narx),
            'subtotal': float(it['subtotal']),
            'qoldi': _son(it['product'].soni),
        } for it in items],
        'total': float(total),
        'count': len(items),
        'xabarlar': xabarlar or [],
    }


def _ajaxmi(request):
    return (request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or 'application/json' in (request.headers.get('Accept') or ''))


@login_required
@require_POST
def savat_action(request):
    """Savat amallari: add | inc | dec | del | set | clear.
    AJAX (X-Requested-With) bo'lsa — savat holatini JSON qaytaradi (sahifa qayta
    yuklanmaydi); oddiy forma bo'lsa — kassa sahifasiga qaytaradi (JS'siz zaxira)."""
    dokon = _get_dokon(request.user)
    ajax = _ajaxmi(request)
    if not dokon:
        return JsonResponse({'ok': False, 'error': "Ruxsat yo'q"}, status=403) if ajax else redirect('login')
    xabarlar = []

    def xabar(tur, matn):
        if ajax:
            xabarlar.append({'tur': tur, 'matn': matn})
        else:
            getattr(messages, tur)(request, matn)

    def tamom(cart, status=200):
        if ajax:
            return JsonResponse(_cart_json(dokon, cart, xabarlar), status=status)
        return redirect('kassa')

    cart = _get_cart(request, dokon)
    action = request.POST.get('action')
    product_id = request.POST.get('product_id')
    if action == 'clear':
        _save_cart(request, dokon, {})
        return tamom({})
    if not product_id:
        return tamom(cart)
    try:
        product = Mahsulot.objects.get(id=product_id, dokon=dokon, faol=True)
    except (Mahsulot.DoesNotExist, ValueError):
        xabar('error', "Mahsulot topilmadi")
        return tamom(cart, 404)
    # Smena ochiq bo'lmasa — sotib bo'lmaydi
    if action in ['add', 'inc', 'set'] and not _ochiq_smena(dokon):
        xabar('error', "Smena yopiq. Sotishni boshlash uchun avval smenani oching.")
        return tamom(cart, 400)

    # Yaroqlilik muddati o'tgan mahsulotni savatga qo'shib bo'lmaydi
    if action in ['add', 'inc', 'set'] and product.muddati_otgan:
        xabar('error', f"{product.nomi}: yaroqlilik muddati tugagan — sotib bo'lmaydi!")
        return tamom(cart, 400)

    current = _miqdor(cart.get(str(product.id), '0'), product.birlik)
    # Bosishda qo'shiladigan qadam: 1 (aniq og'irlik "son yozish" (set) orqali, masalan 0.75)
    qadam = Decimal('1')
    if action in ['add', 'inc']:
        if current < product.soni:
            cart[str(product.id)] = min(current + qadam, product.soni)
        elif product.soni <= 0:
            xabar('warning', f"⚠️ {product.nomi}: omborda qolmagan!")
        else:
            xabar('warning',
                  f"⚠️ {product.nomi}: omborda faqat {_son(product.soni)} {product.birlik} bor — "
                  f"hammasi savatda, ko'proq qo'shib bo'lmaydi.")
    elif action == 'dec':
        yangi = current - qadam
        if yangi <= 0:
            cart.pop(str(product.id), None)
        else:
            cart[str(product.id)] = yangi
    elif action == 'del':
        cart.pop(str(product.id), None)
    elif action == 'set':
        # Karobka/tarozi: bir yo'la N dona yoki N.NN kg qo'yish
        try:
            yangi = _miqdor(request.POST.get('soni', '1'), product.birlik, default='1')
        except ValueError:
            yangi = Decimal('1')
        if yangi <= 0:
            cart.pop(str(product.id), None)
        elif yangi > product.soni:
            cart[str(product.id)] = product.soni
            xabar('warning',
                  f"⚠️ {product.nomi}: omborda faqat {_son(product.soni)} {product.birlik} bor — "
                  f"shuncha qo'shildi.")
        else:
            cart[str(product.id)] = yangi
    _save_cart(request, dokon, cart)
    return tamom(_get_cart(request, dokon))


@login_required
@require_POST
def kassa_skan(request):
    """Kameradan kelgan barkod bo'yicha mahsulotni topib, savatga qo'shadi.
    JSON qaytaradi (kassa sahifasi kamera-skaneri uchun)."""
    dokon = _get_dokon(request.user)
    if not dokon:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    data = _json_lugat(request)
    if data is None:
        return JsonResponse({'error': 'JSON xato'}, status=400)

    if not _ochiq_smena(dokon):
        return JsonResponse({'error': "Smena yopiq. Avval smenani oching.", 'smena_yopiq': True}, status=400)

    barkod = str(data.get('barkod') or '').strip()[:50] if isinstance(data.get('barkod'), (str, int)) else ''
    if not barkod:
        return JsonResponse({'error': "Barkod bo'sh"}, status=400)

    vazn = None   # tarozi barkodidan kelgan og'irlik (kg)
    m = Mahsulot.objects.filter(barkod=barkod, dokon=dokon, faol=True).first()
    if not m:
        tarozi = tarozi_barkodi(barkod)
        if tarozi:
            plu, vazn = tarozi
            m = Mahsulot.objects.filter(plu=plu, dokon=dokon, faol=True).first()
            if m and not m.kasrli:
                m = None
            if m and (m.birlik or '').lower() == 'gramm':
                vazn = vazn * 1000
    if not m:
        # Markaziy barkod bazasida (admin boshqaradi) bo'lsa — nima ekanini aytamiz va qo'shishni taklif qilamiz
        from urllib.parse import quote
        from mahsulot.barkod_baza import barkod_malumot, toliq_nom
        k = barkod_malumot(barkod)
        if k.get('topildi'):
            return JsonResponse({
                'error': f"{toliq_nom(k)} — do'koningizda yo'q. Mahsulotlarga qo'shing.",
                'topilmadi': True, 'katalog': k,
                'qoshish_url': reverse('mahsulot_qoshish') + '?barkod=' + quote(barkod)}, status=404)
        return JsonResponse({'error': f"Barkod topilmadi: {barkod}", 'topilmadi': True}, status=404)

    # Yaroqlilik muddati o'tgan bo'lsa — sotib bo'lmaydi, savatga qo'shilmaydi
    if m.muddati_otgan:
        return JsonResponse({
            'error': f"{m.nomi}: yaroqlilik muddati tugagan ({m.yaroqlilik_muddati:%d.%m.%Y}) — sotib bo'lmaydi!",
            'muddati_otgan': True,
        }, status=400)

    cart = _get_cart(request, dokon)
    current = _miqdor(cart.get(str(m.id), '0'), m.birlik)
    qoshildi = False
    qadam = vazn if vazn else Decimal('1')
    if current < m.soni:
        cart[str(m.id)] = min(current + qadam, m.soni)
        qoshildi = True
    _save_cart(request, dokon, cart)
    _, total = _cart_items(dokon, cart)
    cart = _get_cart(request, dokon)  # normallashtirilgan holatni qayta o'qiymiz

    return JsonResponse({
        'ok': True,
        'id': m.id,
        'nomi': m.nomi,
        'narx': float(m.narx),
        'birlik': m.birlik,
        'soni_qoldi': float(m.soni),
        'savatda': cart.get(str(m.id), '0'),
        'qoshildi': qoshildi,           # False -> ombordagi soni tugagan
        'vazn': (format(vazn.normalize(), 'f') if vazn else None),
        'cart_total': float(total),
        'cart_count': len(cart),
        'cart': _cart_json(dokon, cart),
    })


def _terminal_sozlama(dokon):
    """Kassa uchun karta qabul qilish sozlamasi (POS / telefon-NFC). Yozuv yo'q bo'lsa — standart (POS)."""
    from dokon.models import DokonSozlama
    return DokonSozlama.objects.filter(dokon=dokon).first() or DokonSozlama(dokon=dokon)


def terminal_saqla(request, soz):
    """Karta qabul qilish usuli (POS / telefon-NFC / ikkalasi) va SoftPOS ilova sozlamasini formadan saqlaydi.
    Onboarding faqat usulni yuboradi — ilova maydonlari formada bo'lmasa o'zgarmaydi. -> True | False."""
    tur = request.POST.get('karta_qabul')
    soz.karta_qabul = tur if tur in dict(soz.KARTA_QABUL) else 'pos'
    if 'softpos_ilova' in request.POST or 'softpos_havola' in request.POST:
        havola = (request.POST.get('softpos_havola') or '').strip()[:300]
        xato = soz.havola_xatosi(havola)
        if xato:
            messages.error(request, xato)
            return False
        soz.softpos_ilova = ' '.join((request.POST.get('softpos_ilova') or '').split())[:60]
        soz.softpos_havola = havola
    soz.save()
    return True


@login_required
def terminal_sozlama(request):
    """Kartadan to'lov qabul qilish: oddiy POS terminal yoki telefonning o'zi (bank SoftPOS ilovasi, NFC).
    Pul har doim bank orqali to'g'ridan-to'g'ri do'kon hisobiga — Savdoyim faqat sotuvni yozadi."""
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('home')
    soz = _terminal_sozlama(dokon)
    if request.method == 'POST':
        if terminal_saqla(request, soz):
            messages.success(request, "✅ Karta qabul qilish sozlamasi saqlandi.")
        return redirect('kassa_terminal')
    return render(request, 'kassa/terminal.html', {'soz': soz})


@login_required
@require_POST
def savdo_qilish(request):
    dokon = _get_dokon(request.user)
    if not dokon:
        return _error_response(request, "Ruxsat yo'q", 403)

    if not _ochiq_smena(dokon):
        return _error_response(request, "Smena yopiq. Sotishni yakunlash uchun smena ochiq bo'lishi kerak.", 400)

    if _is_json_request(request):
        data = _json_lugat(request)
        if data is None:
            return JsonResponse({'error': 'JSON xato'}, status=400)
        mahsulotlar_data = data.get('mahsulotlar', [])
    else:
        data = request.POST
        cart = _get_cart(request, dokon)
        mahsulotlar_data = [{'id': pid, 'soni': qty} for pid, qty in cart.items()]

    tolash_turi = data.get('tolash_turi', 'naqd')
    karta_usul = str(data.get('karta_usul') or '')
    # QR (onlayn) — faqat to'lov tizimi (Payme) tasdiqlagan, hali chekka bog'lanmagan to'lov bilan; chek naqdsiz ("karta")
    qr_id = None
    if tolash_turi == 'onlayn':
        qr_id = str(data.get('onlayn_id') or '')
        if not qr_id.isdigit():
            return _error_response(request, "Onlayn to'lov topilmadi", 400)
        tolash_turi, karta_usul = 'karta', 'qr'

    try:
        chegirma = _decimal(data.get('chegirma', 0))
        berilgan = _decimal(data.get('berilgan', 0))
    except ValueError as e:
        return _error_response(request, str(e), 400)

    # Naqd va karta uchun mijoz ma'lumotlari saqlanmaydi
    if tolash_turi == 'qarz':
        mijoz_ism = data.get('mijoz_ism', '')
        mijoz_telefon = data.get('mijoz_telefon', '')
        qaytarish_sana = str(data.get('qaytarish_sana') or '').strip() or None
    else:
        mijoz_ism = ''
        mijoz_telefon = ''
        qaytarish_sana = None

    # Naqd va karta uchun chegirma yo'q
    if tolash_turi != 'qarz':
        chegirma = Decimal('0')

    if not mahsulotlar_data:
        return _error_response(request, 'Mahsulot tanlang', 400)

    # ── Sotuv yadrosi savdo_service'da (web + API bitta manbadan) ──
    from .savdo_service import savdo_yarat, SavdoXato
    from .models import KassaOnlaynTolov
    qr = None
    nomuvofiq = None          # (qr_id, izoh) — tranzaksiya qaytarilgach alohida yoziladi
    try:
        with transaction.atomic():
            if qr_id:
                qr = KassaOnlaynTolov.objects.select_for_update().filter(id=int(qr_id), dokon=dokon).first()
                if not qr or qr.holat != 'tolandi':
                    raise SavdoXato("Onlayn to'lov hali tasdiqlanmagan", 400)
                if qr.chek_id:
                    raise SavdoXato("Bu onlayn to'lov allaqachon chekka yozilgan", 409)
            client_uuid = (str(data.get('client_uuid') or '')[:40] or None)
            chek = savdo_yarat(
                dokon, request.user, mahsulotlar_data, tolash_turi=tolash_turi,
                chegirma=chegirma, berilgan=berilgan, mijoz_ism=mijoz_ism,
                mijoz_telefon=mijoz_telefon, qaytarish_sana=qaytarish_sana,
                karta_usul=karta_usul, terminal_ref=data.get('terminal_ref', ''),
                client_uuid=client_uuid,
            )
            if qr:
                # Savat to'lovdan keyin o'zgargan bo'lsa (mahsulot qo'shilgan/olingan) — sotuv yozilmaydi
                if chek.jami != qr.summa:
                    # MUHIM: bu yerda `qr.save()` qilmaymiz — `raise` tranzaksiyani qaytaradi va
                    # belgi yo'qolardi. Holat tranzaksiyadan keyin alohida yoziladi.
                    nomuvofiq = (qr.pk, f"Savat o'zgardi: {chek.jami} != {qr.summa}")
                    raise SavdoXato(f"Savat summasi ({chek.jami:,.0f}) to'langan summaga ({qr.summa:,.0f}) mos emas — to'lov bekor qilish navbatiga qo'yildi", 409)
                qr.chek = chek
                qr.save(update_fields=['chek'])
    except SavdoXato as e:
        if nomuvofiq:
            # Qaytarilgan tranzaksiyadan keyin: to'lov egasi ko'rishi uchun belgi qoldiramiz.
            KassaOnlaynTolov.objects.filter(pk=nomuvofiq[0]).update(
                holat='qaytarish_kutilmoqda', izoh=nomuvofiq[1][:255])
        return _error_response(request, e.message, e.code)

    qaytim = chek.qaytim

    if _is_json_request(request):
        return JsonResponse({
            'status': 'ok', 'chek_id': chek.id,
            'jami': float(chek.jami), 'qaytim': float(qaytim),
            'chek_url': request.build_absolute_uri(
                reverse('chek_korish', args=[chek.token])),
        })

    _save_cart(request, dokon, {})
    messages.success(request, f"Savdo yakunlandi. Qaytim: {qaytim:,.0f} UZS")
    return redirect('chek_korish', token=chek.token)


def _qr_data_uri(matn):
    """Matnni QR kod PNG (data URI) qilib qaytaradi.
    qrcode/PIL o'rnatilmagan bo'lsa — chek sahifasi 500 bermasin, QR'siz ochilsin."""
    try:
        import io, base64
        import qrcode
        img = qrcode.make(matn)
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        logger.warning("_qr_data_uri: xato e'tiborsiz qoldirildi (asosiy oqim davom etadi)", exc_info=True)
        return None


def chek_korish(request, token):
    """Ochiq (login talab qilmaydigan) raqamli chek sahifasi. QR shu sahifaga ishora qiladi."""
    chek = get_object_or_404(SavdoChek.objects.select_related('dokon', 'sotuvchi'), token=token)
    items = chek.mahsulotlar.select_related('mahsulot').all()
    chek_url = request.build_absolute_uri(reverse('chek_korish', args=[chek.token]))
    qr = _qr_data_uri(chek_url)
    resp = render(request, 'kassa/chek.html', {
        'chek': chek,
        'items': items,
        'qr': qr,
        'chek_url': chek_url,
    })
    resp['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    resp['Cache-Control'] = 'private, no-store'
    return resp


# ══════════════════════════════════════════════════════════════
#  MAHSULOT QAYTARISH (REFUND)
# ══════════════════════════════════════════════════════════════
@login_required
def qaytarish_view(request):
    """Qaytarish sahifasi: chekni raqami bo'yicha topib, tovarlarni qaytarish.
    ?q= bilan chek qidiriladi; qidiruvsiz — so'nggi qaytarishlar ro'yxati."""
    dokon = _get_dokon(request.user)
    if not dokon:
        return redirect('login')

    q = (request.GET.get('q') or '').strip()
    chek = None
    qatorlar = []
    xato = None
    if q:
        # Chek raqami (#123) yoki token bo'yicha qidiramiz
        chek = _chek_topish(dokon, q)
        if not chek:
            xato = f"“{q}” bo'yicha chek topilmadi. Chek raqamini tekshiring."
        else:
            for cm in chek.mahsulotlar.all():
                qatorlar.append({'cm': cm, 'qolgan': cm.qolgan_qaytarish})

    oxirgi = (Qaytarish.objects
              .filter(dokon=dokon)
              .select_related('chek', 'sotuvchi')
              .prefetch_related('mahsulotlar')[:20])

    return render(request, 'kassa/qaytarish.html', {
        'q': q,
        'chek': chek,
        'qatorlar': qatorlar,
        'xato': xato,
        'oxirgi': oxirgi,
        'sabablar': Qaytarish.SABAB,
    })


def _chek_topish(dokon, q):
    """Chekni raqami (#123 yoki 123) yoki UUID token bo'yicha topadi."""
    q = q.lstrip('#').strip()
    # Avval ID sifatida
    if q.isdigit():
        chek = SavdoChek.objects.filter(dokon=dokon, id=int(q)).first()
        if chek:
            return chek
    # So'ng token (UUID) sifatida
    try:
        import uuid as _uuid
        return SavdoChek.objects.filter(dokon=dokon, token=_uuid.UUID(q)).first()
    except (ValueError, AttributeError, TypeError):
        return None


@login_required
@require_POST
def qaytarish_qil(request):
    """Tanlangan tovarlarni qaytaradi: ombor +, kassa −, audit yozuvi."""
    dokon = _get_dokon(request.user)
    if not dokon:
        return _error_response(request, "Ruxsat yo'q", 403)

    from .savdo_service import butun_id
    chek = SavdoChek.objects.filter(dokon=dokon, id=butun_id(request.POST.get('chek_id'))).first()
    if not chek:
        messages.error(request, "Chek topilmadi.")
        return redirect('qaytarish')

    sabab = request.POST.get('sabab', 'boshqa')
    izoh = (request.POST.get('izoh') or '').strip()

    # Har qator uchun POST'dagi qty_<cm.id> ni yig'ib, servisga beramiz
    qatorlar = [{'cm_id': cm.id, 'soni': request.POST.get(f'qty_{cm.id}', '0')}
                for cm in chek.mahsulotlar.all()]

    from .savdo_service import qaytarish_yarat, SavdoXato
    try:
        _, jami_summa, kassadan = qaytarish_yarat(
            dokon, request.user, chek, qatorlar, sabab=sabab, izoh=izoh)
    except SavdoXato as e:
        messages.error(request, e.message)
        return redirect(f"{reverse('qaytarish')}?q={chek.id}")

    manba = "kassadan" if kassadan else "qarzdan"
    from users.services import AuditService
    AuditService.log(request.user, 'qaytarish', chek, f"{jami_summa} UZS {manba}", request)
    messages.success(
        request,
        f"✅ {jami_summa:,.0f} UZS qaytarildi ({manba}). Tovar omborga qaytdi.")
    return redirect(f"{reverse('qaytarish')}?q={chek.id}")


@login_required
def qarz_royxat(request):
    """Qarz daftar — MIJOZ bo'yicha: har qarzdorning jami qolgan qarzi, muddati, oxirgi to'lovi."""
    from django.db.models import Sum, Max, Min, Q, Count, OuterRef, Subquery
    from .models import Qarzdor, QarzTolov
    dokon = _get_dokon(request.user)
    if not dokon:
        return redirect('login')
    ochiq = Q(qarzlar__to_langan=False)
    q = (request.GET.get('q') or '').strip()[:60]
    # Oxirgi to'lov — alohida subquery: tolovlar'ni JOIN qilsak, har qarz qatori to'lovlar soniga
    # ko'payib, Sum(summa) ham shuncha marta oshib ketardi (600 000 qarz 3 to'lovdan keyin 1 791 000).
    oxirgi_tolov = (QarzTolov.objects.filter(qarz__qarzdor=OuterRef('pk'), dokon=dokon)
                    .order_by('-sana').values('sana')[:1])
    qarzdorlar = (Qarzdor.objects.filter(dokon=dokon)
                  .annotate(qolgan=Sum('qarzlar__summa', filter=ochiq),
                            ochiq_soni=Count('qarzlar', filter=ochiq),
                            jami_tolangan=Sum('qarzlar__tolangan_summa'),
                            muddat=Min('qarzlar__qaytarish_sana', filter=ochiq),
                            oxirgi_tolov=Subquery(oxirgi_tolov),
                            oxirgi_qarz=Max('qarzlar__yaratilgan')))
    if q:
        qarzdorlar = qarzdorlar.filter(Q(ism__icontains=q) | Q(telefon__icontains=q))
    holat = request.GET.get('holat', 'ochiq')
    if holat != 'hammasi':
        qarzdorlar = qarzdorlar.filter(qolgan__gt=0)
    from django.core.paginator import Paginator
    jami_soni = qarzdorlar.count()
    paginator = Paginator(qarzdorlar.order_by('-qolgan', 'ism'), 100)
    sahifa = request.GET.get('page') or 1
    qarzdorlar_page = paginator.get_page(sahifa)
    from .hisobot_service import qarz_eslatma
    return render(request, 'kassa/qarzlar.html', {
        'qarzdorlar': qarzdorlar_page,
        'jami_soni': jami_soni,
        'jami_qarz': QarzDaftar.objects.filter(dokon=dokon, to_langan=False).aggregate(s=Sum('summa'))['s'] or 0,
        'bugun': timezone.localdate(),
        'dokon_nomi': dokon.dokon_nomi,
        'eslatma': qarz_eslatma(dokon),
        'q': q, 'holat': holat,
    })


@login_required
def qarzdor_detail(request, qarzdor_id):
    """Bitta qarzdor: barcha qarz cheklari, to'lovlar tarixi, umumiy to'lov formasi."""
    from .models import Qarzdor
    dokon = _get_dokon(request.user)
    if not dokon:
        return redirect('login')
    qd = get_object_or_404(Qarzdor, id=qarzdor_id, dokon=dokon)
    qarzlar = (qd.qarzlar.select_related('chek').prefetch_related('tolovlar', 'chek__mahsulotlar')
               .order_by('to_langan', '-yaratilgan'))
    qolgan = sum((x.summa for x in qarzlar if not x.to_langan), Decimal('0'))
    return render(request, 'kassa/qarzdor.html', {
        'qd': qd, 'qarzlar': qarzlar, 'qolgan': qolgan, 'bugun': timezone.localdate(),
        'dokon_nomi': dokon.dokon_nomi,
    })


@login_required
@require_POST
def qarzdor_tolash_view(request, qarzdor_id):
    """Qarzdorning umumiy qarziga to'lov (eng eski chekdan boshlab yopiladi)."""
    from .savdo_service import qarzdor_tolash, SavdoXato
    dokon = _get_dokon(request.user)
    if not dokon:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    try:
        data = json.loads(request.body or '{}')
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)
    tur = data.get('tolov_turi') or 'naqd'          # eski mijozi/forma yubormasa — naqd
    if tur not in ('naqd', 'karta'):
        return JsonResponse({'error': "To'lov turi noto'g'ri (faqat naqd yoki karta)"}, status=400)
    try:
        tolandi, yopildi, qolgan = qarzdor_tolash(dokon, qarzdor_id, data.get('summa') or None, tur, request.user)
    except SavdoXato as e:
        return JsonResponse({'error': e.message}, status=e.code)
    return JsonResponse({'status': 'ok', 'tolandi': float(tolandi), 'yopildi': yopildi, 'qolgan': float(qolgan)})


@login_required
def sotuvchilar_kpi(request):
    """Do'kon sotuvchilarining KPI reytingi — bugungi va oylik savdo, cheklar, baho."""
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('login')
    from django.db.models import Sum, Count, Avg
    from users.models import Reyting, CustomUser
    bugun = timezone.localdate()
    oy_boshi = bugun.replace(day=1)

    def _agg(dan):
        return {r['sotuvchi']: r for r in (
            SavdoChek.objects
            .filter(dokon=dokon, sotuvchi__isnull=False, yaratilgan__gte=kun_boshi(dan))
            .values('sotuvchi').annotate(savdo=Sum('jami'), cheklar=Count('id')))}

    kun = _agg(bugun)
    oy = _agg(oy_boshi)
    ids = set(kun) | set(oy)
    userlar = {u.id: u for u in CustomUser.objects.filter(id__in=ids)}
    reyting = {r['baholanuvchi']: r for r in (
        Reyting.objects.filter(baholanuvchi_id__in=ids)
        .values('baholanuvchi').annotate(o=Avg('yulduz'), n=Count('id')))}

    qatorlar = []
    for uid in ids:
        u = userlar.get(uid)
        if not u:
            continue
        k, o = kun.get(uid, {}), oy.get(uid, {})
        rt = reyting.get(uid)
        qatorlar.append({
            'ism': u.first_name or u.username,
            'kun_savdo': k.get('savdo') or 0, 'kun_cheklar': k.get('cheklar') or 0,
            'oy_savdo': o.get('savdo') or 0, 'oy_cheklar': o.get('cheklar') or 0,
            'reyting': (round(rt['o'], 1) if rt and rt['n'] else None),
            'reyting_n': (rt['n'] if rt else 0),
        })
    qatorlar.sort(key=lambda x: x['oy_savdo'], reverse=True)
    return render(request, 'kassa/sotuvchilar_kpi.html', {
        'qatorlar': qatorlar, 'bugun': bugun,
    })


@login_required
@require_POST
def qarz_tolash(request, qarz_id):
    dokon = _get_dokon(request.user)
    if not dokon:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    """Qarzga to'lov: summa bo'lmasa — qolgan qarzning hammasi, bo'lsa — qisman.
    POST (form yoki JSON): summa, tolov_turi (naqd|karta)."""
    from .savdo_service import qarz_tolash_yadro, SavdoXato
    data = request.POST
    if _is_json_request(request):
        data = _json_lugat(request) or {}
    summa = (str(data.get('summa') or '')).replace(' ', '').replace(',', '.') or None
    try:
        tolov = qarz_tolash_yadro(dokon, qarz_id, summa=summa,
                                  tolov_turi=data.get('tolov_turi', 'naqd'), qabul_qildi=request.user)
    except SavdoXato as e:
        return JsonResponse({'error': e.message}, status=e.code)
    if not tolov:
        return JsonResponse({'error': "Topilmadi yoki allaqachon to'langan"}, status=404)
    from users.services import AuditService
    AuditService.log(request.user, 'qarz_tolandi', tolov.qarz, f"{tolov.summa} {tolov.tolov_turi}", request)
    q = tolov.qarz
    return JsonResponse({'status': 'ok', 'tolandi': float(tolov.summa), 'qolgan': float(q.summa),
                         'tolangan_jami': float(q.tolangan_summa), 'yopildi': q.to_langan})


@login_required
def hisobot_view(request):
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('login')

    from obuna.services import faolmi
    if not faolmi(dokon):
        from obuna.cheklov import cheklov_sahifa
        return cheklov_sahifa(request, 'Hisobotlar')

    davr = request.GET.get('davr', 'kunlik')
    bugun = timezone.localdate()

    # Boshlanish sanasi
    if davr == 'kunlik':
        boshlanish = bugun
    elif davr == 'haftalik':
        boshlanish = bugun - timedelta(days=6)
    elif davr == 'oylik':
        boshlanish = bugun.replace(day=1)
    elif davr == 'yillik':
        boshlanish = bugun.replace(month=1, day=1)
    else:
        boshlanish = bugun

    cheklar = SavdoChek.objects.filter(
        dokon=dokon, yaratilgan__gte=kun_boshi(boshlanish)
    ).select_related('sotuvchi').order_by('-yaratilgan')

    # Jami savdo — SOF: shu davrdagi qaytarishlar ayriladi (grafik, PDF/Excel va Telegram hisoboti bilan bir xil;
    # ilgari bu yerda yalpi summa chiqib, qolgan joylardagi raqamdan farq qilardi).
    yalpi_savdo = cheklar.aggregate(s=Sum('jami'))['s'] or 0
    qaytarilgan = Qaytarish.objects.filter(
        dokon=dokon, yaratilgan__gte=kun_boshi(boshlanish)).aggregate(s=Sum('summa'))['s'] or 0
    jami_savdo = yalpi_savdo - qaytarilgan
    jami_son = cheklar.count()

    eng_sotilgan = (
        SavdoChekMahsulot.objects
        .filter(chek__dokon=dokon, chek__yaratilgan__gte=kun_boshi(boshlanish))
        .values('mahsulot_nomi')
        .annotate(jami_soni=Sum('soni'), jami_summa=Sum('jami'))
        .order_by('-jami_soni')[:10]
    )

    kassa, _ = Kassa.objects.get_or_create(dokon=dokon)

    # ── Rangli statistika ma'lumotlari (soat/kun/oy grafiklari) ──
    soat_data, kun_data, oy_data = _hisobot_grafik(dokon, davr, bugun)

    # ── O'lik tovar tahlili (30 kunda sotilmagan, pul bog'lab turgan) ──
    from .hisobot_service import olik_tovarlar
    olik = olik_tovarlar(dokon, kunlar=30)
    olik_jami_qiymat = sum(x['qiymat'] for x in olik)

    avto, _ = AvtoHisobotSozlama.objects.get_or_create(dokon=dokon)

    from ai.services import mavjud as _ai_mavjud

    return render(request, 'kassa/hisobot.html', {
        'davr': davr,
        'ai_yoqmi': _ai_mavjud() and _ai_obuna_tekshir(dokon) is None,
        'jami_savdo': jami_savdo,
        'yalpi_savdo': yalpi_savdo,
        'qaytarilgan': qaytarilgan,
        'jami_son': jami_son,
        'eng_sotilgan': eng_sotilgan,
        'kassa': kassa,
        'cheklar': cheklar[:20],
        'soat_data': soat_data,
        'kun_data': kun_data,
        'oy_data': oy_data,
        'avto': avto,
        'eksport_mumkin': _imk(dokon, 'eksport'),
        'avto_mumkin': _imk(dokon, 'avto_hisobot'),
        'eksport_tarif': _imk_tarif('eksport'),
        'olik': olik,
        'olik_jami_qiymat': olik_jami_qiymat,
    })


@login_required
@require_POST
def avto_hisobot_saqlash(request):
    """Hisobot sahifasidagi 'avtomatik yuborish vaqti' sozlamasini saqlaydi."""
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('login')
    if not _imk(dokon, 'avto_hisobot'):
        from obuna.services import imkoniyat_matni
        messages.error(request, imkoniyat_matni('avto_hisobot'))
        return redirect('hisobot')
    from datetime import datetime as _dt

    def _vaqt(qiymat, default):
        try:
            return _dt.strptime((qiymat or '').strip(), '%H:%M').time()
        except (ValueError, TypeError):
            return default

    s, _ = AvtoHisobotSozlama.objects.get_or_create(dokon=dokon)

    eski_kunlik_vaqt = s.kunlik_vaqt
    eski_ombor_vaqt = s.ombor_vaqt

    s.kunlik_yoq = request.POST.get('kunlik_yoq') == 'on'
    s.ombor_yoq = request.POST.get('ombor_yoq') == 'on'
    s.kunlik_vaqt = _vaqt(request.POST.get('kunlik_vaqt'), s.kunlik_vaqt)
    s.ombor_vaqt = _vaqt(request.POST.get('ombor_vaqt'), s.ombor_vaqt)

    # Vaqt o'zgargan bo'lsa — "bugun yuborilgan" belgisini tozalaymiz,
    # aks holda yangi vaqtga qo'yilsa ham bugun qayta kelmaydi.
    if s.kunlik_vaqt != eski_kunlik_vaqt:
        s.oxirgi_kunlik = None
    if s.ombor_vaqt != eski_ombor_vaqt:
        s.oxirgi_ombor = None

    s.save()
    messages.success(request, "✅ Avtomatik hisobot sozlamalari saqlandi.")
    return redirect('hisobot')


# ═══════════════════════════════════════════════════════════
#  HISOBOT EKSPORT — PDF / Excel
# ═══════════════════════════════════════════════════════════
def _davr_oraligi(davr, bugun):
    """Tanlangan davr uchun (boshlanish, tugash, sarlavha)."""
    if davr == 'haftalik':
        return bugun - timedelta(days=6), bugun, 'Haftalik'
    if davr == 'oylik':
        return bugun.replace(day=1), bugun, 'Oylik'
    if davr == 'yillik':
        return bugun.replace(month=1, day=1), bugun, 'Yillik'
    return bugun, bugun, 'Kunlik'


@login_required
def hisobot_export(request, fmt):
    """Hisobotni PDF yoki Excel qilib yuklab beradi.
    ?davr=kunlik|haftalik|oylik|yillik  yoki  ?sana=YYYY-MM-DD"""
    from django.http import HttpResponse, Http404
    from .hisobot_service import davr_hisobot, kunlik_hisobot, hisobot_pdf, hisobot_excel

    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return redirect('login')
    from obuna.services import faolmi, imkoniyat
    if not faolmi(dokon):
        from obuna.cheklov import cheklov_sahifa
        return cheklov_sahifa(request, 'Hisobotlar')
    if not imkoniyat(dokon, 'eksport'):
        from obuna.cheklov import imkoniyat_yoq_sahifa
        return imkoniyat_yoq_sahifa(request, 'eksport', 'Hisobot eksporti')

    bugun = timezone.localdate()
    sana_param = request.GET.get('sana')
    if sana_param:
        try:
            kun = date.fromisoformat(sana_param)
        except ValueError:
            kun = bugun
        data = kunlik_hisobot(dokon, kun)
        nom_sana = kun.isoformat()
    else:
        davr = request.GET.get('davr', 'kunlik')
        boshi, tugash, sarlavha = _davr_oraligi(davr, bugun)
        data = davr_hisobot(dokon, boshi, tugash, sarlavha)
        nom_sana = f"{davr}_{tugash.isoformat()}"

    if fmt == 'pdf':
        buf = hisobot_pdf(data)
        resp = HttpResponse(buf.getvalue(), content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="hisobot_{nom_sana}.pdf"'
        return resp
    elif fmt in ('excel', 'xlsx'):
        buf = hisobot_excel(data)
        resp = HttpResponse(
            buf.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        resp['Content-Disposition'] = f'attachment; filename="hisobot_{nom_sana}.xlsx"'
        return resp
    raise Http404("Noma'lum format")


# ═══════════════════════════════════════════════════════════
#  AI HISOBOT YORDAMCHISI
#  - ai_tahlil: hisobotni avtomatik tahlil (nega shunday + nima qilish)
#  - ai_chat:   cheklangan chat (faqat hisobot bo'yicha savol)
# ═══════════════════════════════════════════════════════════
_DAVRLAR = ('kunlik', 'haftalik', 'oylik', 'yillik')


AI_KUNLIK_LIMIT = 30   # bir do'kon uchun kuniga AI so'rovlari (pullik API xarajatini cheklaydi)


def _ai_limit_ok(dokon):
    from django.core.cache import cache
    kalit = f"ai_limit:{dokon.pk}:{timezone.localdate().isoformat()}"
    if cache.get(kalit, 0) >= AI_KUNLIK_LIMIT:
        return False
    from users.services import _oshir
    return _oshir(kalit, 24 * 3600) <= AI_KUNLIK_LIMIT      # atomik +1


def _davr_tozala(qiymat):
    return qiymat if qiymat in _DAVRLAR else 'oylik'


@login_required
@require_POST
def ai_tahlil(request):
    """Joriy davr hisobotini AI orqali tahlil qiladi (JSON)."""
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return JsonResponse({'ok': False, 'xato': 'Do\'kon topilmadi.'}, status=403)
    oldin = _ai_obuna_tekshir(dokon)
    if oldin:
        return oldin

    if not _ai_limit_ok(dokon):
        return JsonResponse({'ok': False, 'xato': "Bugungi AI so'rovlar limiti tugadi. Ertaga qayta urinib ko'ring."}, status=429)
    from ai.services import hisobot_tahlil
    davr = _davr_tozala(request.GET.get('davr') or request.POST.get('davr'))
    natija = hisobot_tahlil(dokon, davr)
    return JsonResponse(natija, status=200 if natija['ok'] else 400)


@login_required
@require_POST
def ai_chat(request):
    """Cheklangan chat: do'kon egasi faqat hisoboti bo'yicha savol beradi (JSON)."""
    dokon = _egasi_dokoni(request.user)
    if not dokon:
        return JsonResponse({'ok': False, 'xato': 'Do\'kon topilmadi.'}, status=403)
    oldin = _ai_obuna_tekshir(dokon)
    if oldin:
        return oldin

    if not _ai_limit_ok(dokon):
        return JsonResponse({'ok': False, 'xato': "Bugungi AI so'rovlar limiti tugadi. Ertaga qayta urinib ko'ring."}, status=429)

    if _is_json_request(request):
        data = _json_lugat(request) or {}
        savol = str(data.get('savol') or '').strip() if isinstance(data.get('savol'), str) else ''
        davr = _davr_tozala(data.get('davr'))
    else:
        savol = (request.POST.get('savol') or '').strip()
        davr = _davr_tozala(request.POST.get('davr'))

    if not savol:
        return JsonResponse({'ok': False, 'xato': 'Savol bo\'sh.'}, status=400)
    if len(savol) > 500:
        savol = savol[:500]

    from ai.services import savol_javob
    natija = savol_javob(dokon, savol, davr)
    return JsonResponse(natija, status=200 if natija['ok'] else 400)


@login_required
@require_POST
def kassa_oflayn_sinx(request):
    """Internet yo'q paytda kassada qilingan sotuvlarni serverga yozadi.

    Har sotuv `uuid` bilan keladi — takror yuborilsa ikki marta yozilmaydi (idempotent).
    Javob: {natijalar: {uuid: 'ok' | 'takror' | xato_matni}}. 'ok'/'takror' bo'lganlarini
    qurilma navbatdan o'chiradi; xatolilar egasiga ko'rsatiladi.

    Smena ochiq bo'lishi shart (yopiq bo'lsa 409 — qurilma navbatni saqlab turadi) va sotuv vaqti shu smena
    ichida bo'ladi: aks holda sotuvni eski sanaga yozib, smena naqd verkasidan chetda qoldirish mumkin edi."""
    from datetime import timedelta
    from django.db import IntegrityError
    from django.utils.dateparse import parse_datetime
    from .savdo_service import savdo_yarat, SavdoXato

    dokon = _get_dokon(request.user)
    if not dokon:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    try:
        data = json.loads(request.body)
        sotuvlar = data.get('sotuvlar') if isinstance(data, dict) else None
        if not isinstance(sotuvlar, list):
            raise ValueError
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON xato'}, status=400)

    smena = _ochiq_smena(dokon)
    if not smena:
        return JsonResponse({'error': "Smena yopiq. Oflayn sotuvlar yozilishi uchun avval smenani oching.",
                             'smena_yopiq': True}, status=409)

    hozir = timezone.now()
    natijalar = {}
    for s in sotuvlar[:200]:
        if not isinstance(s, dict):
            continue
        uid = str(s.get('uuid') or '')[:40]
        if len(uid) < 8:
            continue
        # Qurilma vaqti faqat joriy smena ichida bo'lsa olinadi; kelajakda yoki smena ochilishidan oldin
        # bo'lsa — server vaqti (sotuv baribir shu smenaga tushadi va naqd verkasida hisoblanadi)
        vaqt = parse_datetime(str(s.get('vaqt') or ''))
        if (vaqt is None or timezone.is_naive(vaqt) or vaqt > hozir + timedelta(minutes=5)
                or vaqt < smena.ochilgan):
            vaqt = hozir
        tur = s.get('tolash_turi') if s.get('tolash_turi') in ('naqd', 'karta', 'qarz') else 'naqd'
        try:
            mahsulotlar = [{'id': int(x['id']), 'soni': x['soni']} for x in (s.get('mahsulotlar') or [])
                           if isinstance(x, dict) and str(x.get('id', '')).isdigit()][:300]
            chek = savdo_yarat(
                dokon, request.user, mahsulotlar, tolash_turi=tur,
                berilgan=_decimal(s.get('berilgan') or 0),
                mijoz_ism=str(s.get('mijoz_ism') or '')[:100] if tur == 'qarz' else '',
                mijoz_telefon=str(s.get('mijoz_telefon') or '')[:20] if tur == 'qarz' else '',
                qaytarish_sana=(str(s.get('qaytarish_sana') or '').strip()[:10] or None) if tur == 'qarz' else None,
                oflayn=True, client_uuid=uid, vaqt=vaqt,
                karta_usul=str(s.get('karta_usul') or ''), terminal_ref=s.get('terminal_ref', ''),
            )
            natijalar[uid] = 'ok' if chek.client_uuid == uid and chek.oflayn else 'takror'
        except IntegrityError:
            natijalar[uid] = 'takror'      # parallel yuborilgan — allaqachon yozilgan
        except (SavdoXato, ValueError) as e:
            natijalar[uid] = getattr(e, 'message', None) or str(e) or 'Xato'
    # Oflayn sotuv omborni minusga tushirgan bo'lsa — egasi darhol bilsin (yashirin zarar qolmasin)
    if any(v == 'ok' for v in natijalar.values()):
        from .anomaliya_service import minus_ombor_xabari
        minus_ombor_xabari(dokon)
    return JsonResponse({'status': 'ok', 'natijalar': natijalar})


# ─── ONLAYN TO'LOV (QR): mijoz telefoni bilan skanerlab to'laydi, pul do'konning O'Z Payme hisobiga ─────────
# TezCheck bu yerda ishlatilmaydi — u faqat platforma obunasi uchun.


def _dokon_payme_saqla(request, s):
    """Payme Business kassa ID va kaliti. Bo'sh qoldirilgan kalit — eskisi saqlanadi (sahifaga chiqmaydi)."""
    import re
    mid = ''.join((request.POST.get('payme_merchant_id') or '').split())[:64]
    kalit = ''.join((request.POST.get('payme_kalit') or '').split())[:200]
    if mid and not re.fullmatch(r'[0-9a-fA-F]{24}', mid):
        messages.error(request, "Payme kassa ID 24 belgidan iborat bo'ladi (kabinetda: Kassa → Sozlamalar). "
                                "Qayta tekshiring.")
        return
    if mid:
        s.payme_merchant_id = mid.lower()
    if kalit:
        s.payme_kalit = kalit
    s.payme_sinov = request.POST.get('payme_sinov') == 'on'
    s.save()
    if s.payme_yoqilgan:
        messages.success(request, "Payme ulandi. Kassada «Payme» tanlansa — QR to'g'ridan-to'g'ri Payme'ga olib boradi.")
    else:
        messages.warning(request, "Saqlandi. Payme ishlashi uchun kassa ID va kalitning ikkalasi kerak.")


def _dokon_karta_saqla(request, s):
    """Karta (P2P): raqam + egasining F.I.Sh. Bo'sh qoldirilgan raqam — eskisi saqlanadi (sahifaga to'liq chiqmaydi).
    -> True saqlandi, False xato (xabar messages'da). Boshlang'ich sozlash (dokon/boshlash.py) ham ishlatadi."""
    from users.services import ServiceError
    from .onlayn_tolov import karta_tozala, egasi_tozala, karta_maska, karta_turi
    raqam_matn = (request.POST.get('karta_raqam') or '').strip()
    try:
        raqam = karta_tozala(raqam_matn) if raqam_matn or not s.karta_raqam else s.karta_raqam
        egasi = egasi_tozala(request.POST.get('karta_egasi'))
    except ServiceError as e:
        messages.error(request, e.message)
        return False
    s.karta_raqam, s.karta_egasi = raqam, egasi
    # Belgi faqat shu sozlama sahifasining formasida bor — boshqa forma (onboarding) uni o'chirib yubormasin
    if request.POST.get('amal') == 'karta_saqla':
        s.karta_sotuvchi_tasdiqlaydi = request.POST.get('karta_sotuvchi_tasdiqlaydi') == 'on'
    s.save()
    messages.success(request, f"Karta ulandi: {karta_turi(raqam)} {karta_maska(raqam)} — {egasi}. "
                              "Kassada «Karta» tanlansa — QR shu kartaga to'lov sahifasini ochadi.")
    return True


def _karta_tasdiq_post(request, dokon):
    """Sozlama sahifasidagi ro'yxatdan "Pul tushdi" / "Tushmadi" (egasi kassada bo'lmasa ham tasdiqlaydi)."""
    from users.services import ServiceError
    from .models import KassaOnlaynTolov
    from .onlayn_tolov import pul_tushdi, pul_tushmadi
    tid = request.POST.get('tolov_id') or ''
    t = KassaOnlaynTolov.objects.filter(id=int(tid), dokon=dokon).first() if tid.isdigit() else None
    if not t:
        messages.error(request, "To'lov topilmadi")
        return
    try:
        if request.POST.get('natija') == 'tushdi':
            pul_tushdi(t, request.user)
            messages.success(request, f"Tasdiqlandi: {t.summa:,.0f} so'm. Kassa ochiq bo'lsa — sotuv o'zi yakunlanadi."
                             .replace(',', ' '))
        else:
            pul_tushmadi(t, request.user)
            messages.info(request, "To'lov «tushmadi» deb belgilandi va bekor qilindi")
    except ServiceError as e:
        messages.error(request, e.message)


@login_required
def onlayn_sozlama(request):
    """Do'kon egasi o'z Payme Business kassasini yoki kartasini (P2P) ulaydi — kassada "QR" to'lov paydo bo'ladi."""
    from .models import DokonOnlaynSozlama
    from .onlayn_tolov import karta_maska, karta_turi
    if request.user.rol != 'dokon_egasi' or not getattr(settings, 'ONLAYN_TOLOV', False):
        return redirect('home')
    dokon = _get_dokon(request.user)
    if not dokon:
        return redirect('home')
    if not _imk(dokon, 'onlayn_qr'):
        from obuna.cheklov import imkoniyat_yoq_sahifa
        return imkoniyat_yoq_sahifa(request, 'onlayn_qr', "Onlayn to'lov (QR)")
    # GET bazaga yozmaydi: yozuv faqat birinchi saqlashda yaratiladi
    s = DokonOnlaynSozlama.objects.filter(dokon=dokon).first() or DokonOnlaynSozlama(dokon=dokon)
    if request.method == 'POST':
        amal = request.POST.get('amal', '')
        if amal == 'payme_saqla':
            _dokon_payme_saqla(request, s)
        elif amal == 'payme_uzish':
            s.payme_merchant_id, s.payme_kalit = '', ''
            s.save()
            messages.success(request, "Payme ulanishi uzildi, kalit o'chirildi")
        elif amal == 'karta_saqla':
            _dokon_karta_saqla(request, s)
        elif amal == 'karta_uzish':
            s.karta_raqam, s.karta_egasi, s.karta_sotuvchi_tasdiqlaydi = '', '', False
            s.save()
            messages.success(request, "Karta uzildi, raqam bazadan o'chirildi")
        elif amal == 'karta_tasdiq':
            _karta_tasdiq_post(request, dokon)
        return redirect('kassa_onlayn_sozlama')
    tolovlar = list(dokon.kassa_onlayn_tolovlar.select_related('chek')[:30])
    from users.middleware import karta_skaner_csp
    return karta_skaner_csp(render(request, 'kassa/onlayn_sozlama.html', {
        's': s,
        'payme_url': request.build_absolute_uri(reverse('kassa_payme_endpoint', args=[dokon.id])),
        'tolovlar': tolovlar,
        'karta_maska': karta_maska(s.karta_raqam),
        'karta_turi': karta_turi(s.karta_raqam) if s.karta_raqam else '',
        'kutayotgan_karta': [t for t in tolovlar if t.provayder == 'karta' and t.holat in ('kutilmoqda', 'tekshirilmoqda')],
    }))


def _qr_svg(matn):
    """To'lov QR kodi SVG ko'rinishida (PNG'dan tez va har o'lchamda tiniq). Xato bo'lsa — PNG."""
    try:
        import base64
        import io
        import qrcode
        import qrcode.image.svg
        buf = io.BytesIO()
        qrcode.make(matn, image_factory=qrcode.image.svg.SvgPathFillImage, box_size=10, border=2).save(buf)
        return 'data:image/svg+xml;base64,' + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        logger.warning("_qr_svg: SVG yasalmadi, PNG ishlatiladi", exc_info=True)
        return _qr_data_uri(matn)


def _qr_json(t, qr_rasm=False, user=None):
    d = {'ok': True, 'id': t.id, 'holat': t.holat, 'summa': float(t.summa), 'usul': t.usul_nomi, 'kanal': t.kanal}
    if t.provayder == 'karta':
        from .onlayn_tolov import tasdiqlay_oladimi, karta_maska
        d['karta'] = karta_maska(t.karta_raqam)
        d['tasdiqlay_oladi'] = tasdiqlay_oladimi(user, t.dokon)
    if qr_rasm:
        d['url'] = t.tolov_url
        d['qr'] = _qr_svg(t.tolov_url)
    return d


@login_required
@require_POST
def qr_isit(request):
    """QR oynasi ochilganda chaqiriladi (eski kassa sahifalari uchun). Payme QR darhol tayyorlanadi — ish yo'q."""
    return JsonResponse({'ok': True})


@login_required
@require_POST
def qr_yarat(request):
    """Kassa: savat summasiga to'lov + QR (do'konning Payme kassasi). Summa serverdagi savatdan (brauzerdan emas)."""
    from users.services import ServiceError
    from .onlayn_tolov import qr_yarat as _yarat
    dokon = _get_dokon(request.user)
    if not dokon:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    if not _ochiq_smena(dokon):
        return JsonResponse({'error': "Smena yopiq. Avval smenani oching."}, status=400)
    _, jami = _cart_items(dokon, _get_cart(request, dokon))
    if jami <= 0:
        return JsonResponse({'error': "Savat bo'sh"}, status=400)
    try:
        kanal = str((json.loads(request.body or b'{}') or {}).get('kanal') or '')[:10]
    except (ValueError, TypeError, AttributeError):
        kanal = ''
    try:
        t = _yarat(dokon, jami, request.user, kanal=kanal,
                   sahifa_url=lambda token: request.build_absolute_uri(reverse('kassa_karta_sahifa', args=[token])))
    except ServiceError as e:
        return JsonResponse({'error': e.message}, status=e.code if 400 <= e.code < 600 else 400)
    return JsonResponse(_qr_json(t, qr_rasm=True, user=request.user))


def _qr_topish(request, qr_id):
    from .models import KassaOnlaynTolov
    dokon = _get_dokon(request.user)
    if not dokon:
        return None
    return KassaOnlaynTolov.objects.filter(id=qr_id, dokon=dokon).first()


@login_required
def qr_holat(request, qr_id):
    """Kassa sahifasi har 2-3 soniyada so'raydi: to'landimi."""
    from .onlayn_tolov import holat_yangila
    t = _qr_topish(request, qr_id)
    if not t:
        return JsonResponse({'error': 'Topilmadi'}, status=404)
    return JsonResponse(_qr_json(holat_yangila(t), user=request.user))


@login_required
@require_POST
def qr_bekor(request, qr_id):
    from .onlayn_tolov import bekor_qil
    t = _qr_topish(request, qr_id)
    if not t:
        return JsonResponse({'error': 'Topilmadi'}, status=404)
    return JsonResponse(_qr_json(bekor_qil(t), user=request.user))


@login_required
@require_POST
def qr_karta_tasdiq(request, qr_id):
    """Kassa oynasida "Pul tushdi" / "Tushmadi": egasi SMS'ni ko'rib bosadi. Tushdi -> kassa sotuvni o'zi yakunlaydi."""
    from users.services import ServiceError
    from .onlayn_tolov import pul_tushdi, pul_tushmadi
    t = _qr_topish(request, qr_id)
    if not t:
        return JsonResponse({'error': 'Topilmadi'}, status=404)
    try:
        natija = str((json.loads(request.body or b'{}') or {}).get('natija') or '')
    except (ValueError, TypeError, AttributeError):
        natija = ''
    try:
        t = pul_tushdi(t, request.user) if natija == 'tushdi' else pul_tushmadi(t, request.user)
    except ServiceError as e:
        return JsonResponse({'error': e.message}, status=e.code if 400 <= e.code < 600 else 400)
    return JsonResponse(_qr_json(t, user=request.user))


def karta_sahifa(request, token):
    """OCHIQ (login'siz) to'lov sahifasi — mijoz kassadagi QR'ni skanerlaganda ochiladi: do'kon kartasi, F.I.Sh.,
    aniq summa, nusxa tugmalari, "To'ladim". ?json=1 — holat (sahifa o'zi so'rab turadi)."""
    from users.services import ServiceError
    from .models import KassaOnlaynTolov
    from .onlayn_tolov import (mijoz_toladim, egasiga_xabar, muddati_otdimi, karta_formatla, karta_turi,
                               KARTA_MUDDAT)
    t = get_object_or_404(KassaOnlaynTolov.objects.select_related('dokon'), token=token, provayder='karta')
    xato = ''
    if request.method == 'POST':
        try:
            if mijoz_toladim(t):
                egasiga_xabar(t)
        except ServiceError as e:
            xato = e.message
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': not xato, 'holat': t.holat, 'error': xato}, status=200 if not xato else 400)
        if not xato:
            return redirect('kassa_karta_sahifa', token=token)      # F5 qayta yubormasin
    if request.GET.get('json'):
        return JsonResponse({'ok': True, 'holat': t.holat})
    javob = render(request, 'kassa/karta_tolov.html', {
        't': t,
        'dokon_nomi': t.dokon.dokon_nomi,
        'karta': karta_formatla(t.karta_raqam),
        'karta_toza': t.karta_raqam,
        'karta_turi': karta_turi(t.karta_raqam),
        'summa_toza': format(t.summa.quantize(Decimal('1')), 'f'),
        'muddati_otgan': t.holat == 'kutilmoqda' and muddati_otdimi(t),
        'muddat_daqiqa': int(KARTA_MUDDAT.total_seconds() // 60),
        'xato': xato,
    })
    # Karta raqami bor sahifa: qidiruv tizimlari indekslamasin, brauzer/proksi keshlamasin, manzili boshqa saytga
    # (payme.uz va h.k.) ketmasin. 'no-referrer' EMAS: unda brauzer formani "Origin: null" bilan yuboradi -> CSRF 403.
    javob['X-Robots-Tag'] = 'noindex, nofollow'
    javob['Cache-Control'] = 'no-store'
    javob['Referrer-Policy'] = 'same-origin'
    return javob


@csrf_exempt
def payme_endpoint(request, dokon_id):
    """Payme Merchant API (do'kon kassasi). Payme Business kabinetida "Endpoint URL" — shu manzil.
    Javob har doim HTTP 200 — xato JSON ichida (Payme protokoli)."""
    from users.models import DokonEgasiProfil
    from yetkazib_beruvchi.onlayn_tolov import _xabar3
    from .models import DokonOnlaynSozlama
    from .payme_kassa import rpc
    if request.method != 'POST':
        return JsonResponse({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32300, 'message': _xabar3("Faqat POST")}})
    try:
        data = json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': _xabar3("JSON xato")}})
    dokon = DokonEgasiProfil.objects.filter(id=dokon_id).first()
    s = DokonOnlaynSozlama.objects.filter(dokon=dokon).first() if dokon else None
    return JsonResponse(rpc(dokon, s, request.META.get('HTTP_AUTHORIZATION', ''), data))


def _tezkor_summa(qiymat, majburiy):
    """Kassadagi tezkor qo'shish uchun narx: musbat (majburiy bo'lsa), chekli, bazaga sig'adigan."""
    matn = str(qiymat if qiymat is not None else '').replace(' ', '').replace(',', '.')
    if not matn:
        return (None, "To'g'ri sotish narxini kiriting") if majburiy else (Decimal('0'), None)
    try:
        d = Decimal(matn)
    except (InvalidOperation, ValueError):
        return None, "Narx noto'g'ri yozilgan"
    if not d.is_finite() or d < 0 or (majburiy and d == 0):
        return None, "Narx musbat son bo'lishi kerak"
    if d >= TEZKOR_NARX_CHEGARA:
        return None, "Narx juda katta"
    return d.quantize(Decimal('0.01')), None


TEZKOR_NARX_CHEGARA = Decimal('10000000000')   # max_digits=12, decimal_places=2


@login_required
@require_POST
def kassa_tezkor_mahsulot(request):
    """Kassada noma'lum barkod skanerlanganda tovarni 1 bosishda do'konga qo'shadi va savatga soladi.
    Mavjud tovarning narxi bu yo'l bilan O'ZGARTIRILMAYDI (sotuvchi narxni o'zgartira olmasin) —
    u shunchaki savatga qo'shiladi. Yangi tovar qoldig'i — kassir aytgan son (standart 1: qo'ldagi tovar)."""
    dokon = _get_dokon(request.user)
    if not dokon:
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    data = _json_lugat(request)
    if not data:
        return JsonResponse({'error': "Ma'lumot xato"}, status=400)
    barkod = str(data.get('barkod') or '').strip()[:50]
    if len(barkod) < 4 or not barkod.replace('-', '').isalnum():
        return JsonResponse({'error': "Barkod noto'g'ri"}, status=400)

    from mahsulot.models import Mahsulot
    from mahsulot.barkod_baza import barkod_malumot, toliq_nom

    cart = _get_cart(request, dokon)
    m = Mahsulot.objects.filter(barkod=barkod, dokon=dokon, faol=True).first()
    if m is None:
        narx, xato = _tezkor_summa(data.get('narx'), majburiy=True)
        if xato:
            return JsonResponse({'error': xato}, status=400)
        tan_narx, xato = _tezkor_summa(data.get('tan_narx'), majburiy=False)
        if xato:
            return JsonResponse({'error': "Tan narx: " + xato.lower()}, status=400)
        from obuna.services import mahsulot_joy_qoldi, tarif_matni
        mumkin, chegara = mahsulot_joy_qoldi(dokon)
        if not mumkin:
            return JsonResponse({'error': tarif_matni(chegara, 'mahsulot')}, status=403)
        kat_info = barkod_malumot(barkod)
        birlik = kat_info.get('birlik') or 'dona'
        try:
            soni = _miqdor(data.get('soni') or '1', birlik, default='1')
        except Exception:
            soni = Decimal('1')
        if not soni.is_finite() or soni <= 0 or soni >= Decimal('1000000'):
            soni = Decimal('1')
        nomi = str(data.get('nomi') or '').strip()
        if not nomi:
            nomi = toliq_nom(kat_info) if kat_info.get('topildi') else f"Mahsulot {barkod}"
        m = Mahsulot.objects.create(
            dokon=dokon, nomi=nomi[:200], barkod=barkod, narx=narx, sotib_olish_narxi=tan_narx,
            soni=soni, birlik=birlik, faol=True,
        )
        from users.services import AuditService
        AuditService.log(request.user, 'tezkor_mahsulot', m, f"{barkod} · {narx} UZS · {soni} {birlik}", request)
    cart[str(m.id)] = str(_miqdor(cart.get(str(m.id), '0'), m.birlik) + Decimal('1'))
    _save_cart(request, dokon, cart)
    return JsonResponse({'success': True, 'nomi': m.nomi, 'cart': _cart_json(dokon, cart)})



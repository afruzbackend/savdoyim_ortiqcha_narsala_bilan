"""Do'kon egasining BOSHLANG'ICH SOZLASHI — tarif tanlangandan keyin, birinchi kirishda:
  1) karta   — mijoz to'lovi tushadigan karta (pul to'g'ridan-to'g'ri egasiga, biz orqali o'tmaydi)
  2) telegram — botni bir bosishda ulash (hisobot, ombor prognozi, ogohlantirishlar)
  3) vaqt    — ochilish/yopilish vaqti (yopilishda kunlik hisobot) va ombor prognozi vaqti
Har qadamni o'tkazib yuborsa bo'ladi. Oxirida sozlash_tugadi=True — sahifa boshqa chiqmaydi
(keyin hammasi Sozlamalar / Hisobot / Onlayn to'lov sahifalarida o'zgartiriladi).
Yo'naltirish: obuna.middleware.ObunaTanlash."""
from datetime import datetime, time

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ObjectDoesNotExist
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from users.models import DokonEgasiProfil

QADAMLAR = ('karta', 'telegram', 'vaqt')
NOMLAR = {'karta': 'Karta', 'telegram': 'Telegram bot', 'vaqt': 'Ish vaqti'}


def _dokon(request):
    if getattr(request.user, 'rol', None) != 'dokon_egasi':
        return None
    try:
        return request.user.dokon_profil
    except ObjectDoesNotExist:
        return None


def _vaqt(qiymat, default):
    try:
        return datetime.strptime((qiymat or '').strip(), '%H:%M').time()
    except (ValueError, TypeError):
        return default


def _vaqt_ol(qiymat, default):
    """DokonSozlama standarti '08:00' satri — yangi yozuvda vaqt emas, satr bo'lib qoladi."""
    return qiymat if isinstance(qiymat, time) else _vaqt(qiymat, default)


def _tugat(dokon):
    DokonEgasiProfil.objects.filter(pk=dokon.pk).update(sozlash_tugadi=True)
    # Middleware keshi (obuna.middleware) darhol yangilansin — keyingi sahifa qayta yo'naltirmasin
    from obuna.services import holatni_tozala
    holatni_tozala(dokon.pk)


def _karta_saqla(request, dokon):
    """Kassada karta qanday olinadi (POS / telefon-NFC) + QR to'lov tushadigan karta (ixtiyoriy:
    faqat terminal ishlatadigan do'kon raqam yozmasa ham o'tadi)."""
    from kassa.models import DokonOnlaynSozlama
    from kassa.views import _dokon_karta_saqla, _terminal_sozlama, terminal_saqla
    if request.POST.get('karta_qabul'):
        terminal_saqla(request, _terminal_sozlama(dokon))
    s = DokonOnlaynSozlama.objects.filter(dokon=dokon).first() or DokonOnlaynSozlama(dokon=dokon)
    if not (request.POST.get('karta_raqam') or '').strip() and not s.karta_raqam:
        return True
    return _dokon_karta_saqla(request, s)


def _vaqt_saqla(request, dokon):
    from kassa.models import AvtoHisobotSozlama
    from .models import DokonSozlama
    soz, _ = DokonSozlama.objects.get_or_create(dokon=dokon)
    soz.ish_vaqti_boshlanish = _vaqt(request.POST.get('ochilish'), _vaqt_ol(soz.ish_vaqti_boshlanish, time(8)))
    soz.ish_vaqti_tugash = _vaqt(request.POST.get('yopilish'), _vaqt_ol(soz.ish_vaqti_tugash, time(21)))
    soz.save()
    a, _ = AvtoHisobotSozlama.objects.get_or_create(dokon=dokon)
    eski = (a.kunlik_vaqt, a.ombor_vaqt)
    a.kunlik_vaqt = soz.ish_vaqti_tugash                  # kunlik hisobot — do'kon yopilganda
    a.ombor_vaqt = _vaqt(request.POST.get('ombor_vaqt'), a.ombor_vaqt)
    a.kunlik_yoq = request.POST.get('kunlik_yoq') == 'on'
    a.ombor_yoq = request.POST.get('ombor_yoq') == 'on'
    # Vaqt o'zgarsa "bugun yuborildi" belgisi tozalanadi — aks holda yangi vaqtda bugun kelmaydi
    if a.kunlik_vaqt != eski[0]:
        a.oxirgi_kunlik = None
    if a.ombor_vaqt != eski[1]:
        a.oxirgi_ombor = None
    a.save()


def _tg_ulangan(user):
    from users.models import TelegramLink
    return TelegramLink.objects.filter(foydalanuvchi=user).exists()


@login_required
def boshlash(request):
    dokon = _dokon(request)
    if not dokon:
        return redirect('home')
    url = reverse('dokon_boshlash')

    if request.method == 'POST':
        qadam = request.POST.get('qadam')
        qadam = qadam if qadam in QADAMLAR else 'karta'
        amal = request.POST.get('amal', '')
        if amal == 'hammasi_keyin':
            _tugat(dokon)
            messages.info(request, "Sozlashni keyinroq qilasiz: Sozlamalar, Hisobot va Onlayn to'lov sahifalarida.")
            return redirect('home')
        if amal == 'saqla':
            if qadam == 'karta' and not _karta_saqla(request, dokon):
                return redirect(f'{url}?qadam=karta')
            if qadam == 'vaqt':
                _vaqt_saqla(request, dokon)
        if qadam == QADAMLAR[-1]:
            _tugat(dokon)
            messages.success(request, "🎉 Hammasi tayyor! Do'koningiz ishga tushdi.")
            return redirect('home')
        return redirect(f'{url}?qadam={QADAMLAR[QADAMLAR.index(qadam) + 1]}')

    qadam = request.GET.get('qadam')
    qadam = qadam if qadam in QADAMLAR else 'karta'
    kontekst = {'qadam': qadam, 'qadam_n': QADAMLAR.index(qadam) + 1,
                'qadamlar': [(i + 1, q, NOMLAR[q]) for i, q in enumerate(QADAMLAR)],
                'dokon': dokon}
    if qadam == 'karta':
        from kassa.models import DokonOnlaynSozlama
        from kassa.onlayn_tolov import karta_maska, karta_turi
        from kassa.views import _terminal_sozlama
        s = DokonOnlaynSozlama.objects.filter(dokon=dokon).first()
        kontekst.update(s=s, karta_qabul=_terminal_sozlama(dokon).karta_qabul, karta_maska=karta_maska(s.karta_raqam) if s and s.karta_raqam else '',
                        karta_turi=karta_turi(s.karta_raqam) if s and s.karta_raqam else '',
                        egasi_taklif=s.karta_egasi if s and s.karta_egasi else
                        ' '.join(filter(None, [request.user.last_name, request.user.first_name])).upper())
    elif qadam == 'telegram':
        from users.telegram_ulash import ulash_havolasi
        kontekst.update(tg_ulangan=_tg_ulangan(request.user), tg_havola=ulash_havolasi(request.user))
    else:
        from kassa.models import AvtoHisobotSozlama
        from .models import DokonSozlama
        soz = DokonSozlama.objects.filter(dokon=dokon).first()
        a = AvtoHisobotSozlama.objects.filter(dokon=dokon).first()
        kontekst.update(
            ochilish=_vaqt_ol(soz.ish_vaqti_boshlanish, time(8)) if soz else time(8),
            yopilish=_vaqt_ol(soz.ish_vaqti_tugash, time(21)) if soz else time(21),
            ombor_vaqt=a.ombor_vaqt if a else time(8),
            kunlik_yoq=a.kunlik_yoq if a else True, ombor_yoq=a.ombor_yoq if a else True,
            tg_ulangan=_tg_ulangan(request.user))
    javob = render(request, 'dokon/boshlash.html', kontekst)
    if qadam == 'karta':
        from users.middleware import karta_skaner_csp
        karta_skaner_csp(javob)
    return javob


@login_required
def boshlash_tg_holat(request):
    """Telegram qadami sahifasi har necha soniyada so'raydi: bot ulandimi (foydalanuvchi Telegram'da /start bosdi)."""
    if not _dokon(request):
        return JsonResponse({'ulangan': False}, status=403)
    return JsonResponse({'ulangan': _tg_ulangan(request.user)})

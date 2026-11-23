from datetime import timedelta
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Sum
from .models import SoliqSozlama
from kassa.models import SavdoChek
from users.models import DokonEgasiProfil
from users.sana import kun_boshi


def _get_dokon(user):
    if user.rol == 'dokon_egasi':
        try:
            return user.dokon_profil
        except DokonEgasiProfil.DoesNotExist:
            return None
    return None


def _hisob(dokon, stavka, boshlanish):
    """Soliq bazasi — SOF savdo: shu davrda mijozga qaytarilgan pul (Qaytarish) ayriladi.
    Qaytarilgan tovar uchun soliq hisoblanmaydi (aks holda soliq ortiqcha chiqardi)."""
    from decimal import Decimal, ROUND_HALF_UP
    from kassa.models import Qaytarish
    savdo = SavdoChek.objects.filter(
        dokon=dokon,
        yaratilgan__gte=kun_boshi(boshlanish),
    ).aggregate(s=Sum('jami'))['s'] or Decimal('0')
    qaytarilgan = Qaytarish.objects.filter(
        dokon=dokon, yaratilgan__gte=kun_boshi(boshlanish),
    ).aggregate(s=Sum('summa'))['s'] or Decimal('0')
    sof = max(Decimal(str(savdo)) - Decimal(str(qaytarilgan)), Decimal('0'))
    st = Decimal(str(stavka or '12.0'))
    soliq = (sof * st / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return float(sof), float(soliq)


@login_required
def soliq_dashboard(request):
    if request.user.rol != 'dokon_egasi':
        return redirect('login')
    dokon = _get_dokon(request.user)
    if not dokon:
        return redirect('login')
    from obuna.services import faolmi
    if not faolmi(dokon):
        from obuna.cheklov import cheklov_sahifa
        return cheklov_sahifa(request, 'Soliq hisoboti')

    sozlama, _ = SoliqSozlama.objects.get_or_create(dokon=dokon, defaults={'stavka': 12.0})
    bugun = timezone.localdate()

    k_s, k_sol = _hisob(dokon, sozlama.stavka, bugun)
    h_s, h_sol = _hisob(dokon, sozlama.stavka, bugun - timedelta(days=6))   # bugun + oldingi 6 kun (hisobot bilan bir xil)
    o_s, o_sol = _hisob(dokon, sozlama.stavka, bugun.replace(day=1))
    y_s, y_sol = _hisob(dokon, sozlama.stavka, bugun.replace(month=1, day=1))

    return render(request, 'soliq/dashboard.html', {
        'sozlama': sozlama,
        'kunlik': {'savdo': k_s, 'soliq': k_sol},
        'haftalik': {'savdo': h_s, 'soliq': h_sol},
        'oylik': {'savdo': o_s, 'soliq': o_sol},
        'yillik': {'savdo': y_s, 'soliq': y_sol},
    })


@login_required
def soliq_api(request):
    if request.user.rol != 'dokon_egasi':
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    dokon = _get_dokon(request.user)
    if not dokon:
        return JsonResponse({'error': 'Profil topilmadi'}, status=404)
    from obuna.services import faolmi
    if not faolmi(dokon):                      # sahifa bilan bir xil cheklov (API orqali aylanib o'tilmasin)
        from obuna.cheklov import cheklov_json
        return cheklov_json()

    sozlama, _ = SoliqSozlama.objects.get_or_create(dokon=dokon, defaults={'stavka': 12.0})
    bugun = timezone.localdate()

    k_s, k_sol = _hisob(dokon, sozlama.stavka, bugun)
    h_s, h_sol = _hisob(dokon, sozlama.stavka, bugun - timedelta(days=6))
    o_s, o_sol = _hisob(dokon, sozlama.stavka, bugun.replace(day=1))
    y_s, y_sol = _hisob(dokon, sozlama.stavka, bugun.replace(month=1, day=1))

    return JsonResponse({
        'stavka': sozlama.stavka,
        'kunlik': {'savdo': k_s, 'soliq': k_sol},
        'haftalik': {'savdo': h_s, 'soliq': h_sol},
        'oylik': {'savdo': o_s, 'soliq': o_sol},
        'yillik': {'savdo': y_s, 'soliq': y_sol},
    })

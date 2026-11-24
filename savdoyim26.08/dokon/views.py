"""Do'kon (dokon) ilovasi view'lari.

Bu yerda faqat HTTP qatlami: biznes logika users/kassa ilovalarida.
(dokon_egasi_dashboard shu faylda takrorlanardi va hech qayerdan chaqirilmasdi —
o'chirildi: har ochilishda 12 ta SUM() so'rovi yuborilardi.)"""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import timezone

from users.models import DokonEgasiProfil


@login_required
def dokonlar_api(request):
    """Faol do'konlar ro'yxati (xarita/qidiruv uchun).

    Ilgari bu manzil LOGIN'SIZ ochiq edi va platformadagi BARCHA do'konlarning nomi,
    manzili va aniq GPS koordinatasini bir so'rovda berardi — raqobatchi bir marta
    chaqirib butun mijoz bazasini (va xarita nuqtalarini) yuklab olishi mumkin edi.
    Endi: faqat tizimga kirgan foydalanuvchi, ko'pi bilan 200 ta yozuv va faqat
    xarita uchun zarur maydonlar."""
    dokonlar = list(
        DokonEgasiProfil.objects.filter(
            foydalanuvchi__tasdiqlangan=True, obuna__tugash__gt=timezone.now()
        ).only('id', 'dokon_nomi', 'manzil', 'latitude', 'longitude')[:200]
    )
    return JsonResponse({'dokonlar': [{
        'id': d.id,
        'dokon_nomi': d.dokon_nomi,
        'manzil': d.manzil,
        'latitude': round(float(d.latitude), 4) if d.latitude is not None else None,
        'longitude': round(float(d.longitude), 4) if d.longitude is not None else None,
    } for d in dokonlar]})

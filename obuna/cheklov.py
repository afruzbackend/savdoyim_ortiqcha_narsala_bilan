"""Obuna muddati tugagan do'kon uchun cheklovlar (kassada savdo davom etadi):
  • hisobotlar hisoblanmaydi (hisobot, eksport, AI, soliq, Telegram hisobotlari);
  • distribyutorga buyurtma berib bo'lmaydi;
  • mijozlarga mahsulotlari ko'rinmaydi va ular buyurtma bera olmaydi.
"""
from django.http import JsonResponse
from django.shortcuts import render

from .services import faolmi

TUGAGAN_MATN = "Obuna muddati tugagan — bu bo'lim vaqtincha ishlamaydi. Obunani yangilang."


def foydalanuvchi_dokoni(user):
    from users.services import foydalanuvchi_dokoni as _dokon
    return _dokon(user)


def tugaganmi(user):
    """Foydalanuvchining (egasi yoki sotuvchi) do'koni obunasi tugaganmi."""
    dokon = foydalanuvchi_dokoni(user)
    return dokon is not None and not faolmi(dokon)


def cheklov_sahifa(request, nima):
    return render(request, 'obuna/cheklov.html', {
        'nima': nima, 'egasimi': getattr(request.user, 'rol', '') == 'dokon_egasi',
    })


def imkoniyat_yoq_sahifa(request, nom, nomi):
    """Tarifda yo'q imkoniyat (eksport, QR, ...): qaysi tarifdan ochilishini aytadi."""
    from .services import imkoniyat_matni
    return render(request, 'obuna/imkoniyat_yoq.html', {'nomi': nomi, 'matn': imkoniyat_matni(nom)})


def cheklov_json(**qosh):
    return JsonResponse({'ok': False, 'success': False, 'error': TUGAGAN_MATN, 'xato': TUGAGAN_MATN,
                         'obuna_tugagan': True, **qosh}, status=402)

import json
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.utils import timezone
from .models import ChatXona, ChatXabar
from users.models import CustomUser


@login_required
def chat_royxat(request):
    xonalar = (request.user.chat_xonalar
               .prefetch_related('ishtirokchilar')
               .order_by('-yaratilgan'))
    return render(request, 'chat/royxat.html', {'xonalar': xonalar})


@login_required
def chat_qidiruv(request):
    """Username bo'yicha foydalanuvchi/kompaniyalarni qidirish (#11)."""
    q = request.GET.get('q', '').strip()[:50]
    natijalar = []
    if len(q) >= 2:
        from django.db.models import Q
        # Admin/xodim hisoblari qidiruvga chiqmaydi (admin login'ini taxmin qilish uchun
        # ro'yxat bo'lmasin). Mijoz faqat biznes hisoblarini topadi — boshqa mijozlarni emas.
        users = (CustomUser.objects.filter(Q(username__icontains=q) | Q(first_name__icontains=q),
                                           is_active=True, is_staff=False, is_superuser=False)
                 .exclude(id=request.user.id)
                 .select_related('dokon_profil', 'distribyutor_profil'))
        if request.user.rol == 'mijoz':
            users = users.exclude(rol='mijoz')
        users = users[:20]
        for u in users:
            # Kompaniya nomini roliga qarab olishga urinamiz
            kompaniya = ''
            dp = getattr(u, 'dokon_profil', None)
            zp = getattr(u, 'distribyutor_profil', None)
            if dp:
                kompaniya = dp.dokon_nomi
            elif zp:
                kompaniya = zp.mchj_nomi or zp.kompaniya_nomi
            natijalar.append({
                'id': u.id,
                'username': u.username,
                'ism': u.first_name or u.username,
                'rol': u.get_rol_display() if u.rol else '',
                'kompaniya': kompaniya,
            })
    return JsonResponse({'natijalar': natijalar})


@login_required
def chat_xona(request, xona_id):
    xona = get_object_or_404(ChatXona, id=xona_id)
    if request.user not in xona.ishtirokchilar.all():
        return redirect('chat_royxat')
    xabarlar = xona.xabarlar.all()
    xona.xabarlar.filter(o_qildi=False).exclude(
        yuboruvchi=request.user
    ).update(o_qildi=True)
    boshqa = xona.ishtirokchilar.exclude(id=request.user.id).first()
    return render(request, 'chat/xona.html', {
        'xona': xona,
        'xabarlar': xabarlar,
        'boshqa': boshqa,
    })


@login_required
@require_POST
def xabar_yuborish(request, xona_id):
    xona = get_object_or_404(ChatXona, id=xona_id)
    if request.user not in xona.ishtirokchilar.all():
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    try:
        data = json.loads(request.body)
    except Exception:
        return JsonResponse({'error': 'JSON xato'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error': 'JSON obyekt kerak'}, status=400)
    matn = str(data.get('matn', '') or '').strip()
    if not matn:
        return JsonResponse({'error': "Bo'sh xabar"}, status=400)
    if len(matn) > 2000:
        return JsonResponse({'error': "Xabar juda uzun (ko'pi bilan 2000 belgi)"}, status=400)
    x = ChatXabar.objects.create(
        xona=xona, yuboruvchi=request.user, matn=matn
    )
    return JsonResponse({
        'id': x.id,
        'matn': x.matn,
        'yuboruvchi': request.user.first_name or request.user.username,
        'vaqt': timezone.localtime(x.yaratilgan).strftime('%H:%M'),
    })


@login_required
def xabarlar_olish(request, xona_id):
    # Har necha soniyada chaqiriladi — iloji boricha yengil (xabar egasi bitta JOIN bilan)
    xona = get_object_or_404(ChatXona, id=xona_id)
    if not xona.ishtirokchilar.filter(id=request.user.id).exists():
        return JsonResponse({'error': "Ruxsat yo'q"}, status=403)
    try:
        oxirgi_id = int(request.GET.get('oxirgi_id', 0))
    except (TypeError, ValueError):
        oxirgi_id = 0
    xabarlar = (xona.xabarlar.filter(id__gt=oxirgi_id).select_related('yuboruvchi')
                .order_by('id')[:100])
    return JsonResponse({
        'xabarlar': [{
            'id': x.id,
            'matn': x.matn,
            'yuboruvchi': x.yuboruvchi.first_name or x.yuboruvchi.username,
            'men': x.yuboruvchi_id == request.user.id,
            'vaqt': timezone.localtime(x.yaratilgan).strftime('%H:%M'),
        } for x in xabarlar]
    })


@login_required
def chat_boshla(request, foydalanuvchi_id):
    """Foydalanuvchi bilan chatni ochish/yaratish va unga o'tish (#21)."""
    boshqa = get_object_or_404(CustomUser, id=foydalanuvchi_id, is_active=True,
                               is_staff=False, is_superuser=False)
    if boshqa == request.user:
        return redirect('chat_royxat')
    # Ikki alohida filter(): bog'liq menejer ustidagi bitta filter() o'sha JOIN'ni qayta ishlatadi
    # ("bir ishtirokchi ham men, ham u") va hech narsa topmaydi — har bosishda yangi xona ochilardi.
    umumiy = ChatXona.objects.filter(ishtirokchilar=request.user).filter(ishtirokchilar=boshqa).order_by('id')
    if umumiy.exists():
        xona = umumiy.first()
    else:
        xona = ChatXona.objects.create()
        xona.ishtirokchilar.add(request.user, boshqa)
    return redirect('chat_xona', xona_id=xona.id)


@login_required
@require_POST
def yangi_chat(request):
    try:
        data = json.loads(request.body)
    except Exception:
        return JsonResponse({'error': 'JSON xato'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error': 'JSON obyekt kerak'}, status=400)
    foydalanuvchi_id = data.get('foydalanuvchi_id')
    boshqa = (CustomUser.objects.filter(id=foydalanuvchi_id, is_active=True, is_staff=False,
                                        is_superuser=False).first()
              if str(foydalanuvchi_id or '').isdigit() else None)
    if not boshqa or boshqa == request.user:
        return JsonResponse({'error': 'Foydalanuvchi topilmadi'}, status=404)

    # Ikki alohida filter(): bog'liq menejer ustidagi bitta filter() o'sha JOIN'ni qayta ishlatadi
    # ("bir ishtirokchi ham men, ham u") va hech narsa topmaydi — har bosishda yangi xona ochilardi.
    umumiy = ChatXona.objects.filter(ishtirokchilar=request.user).filter(ishtirokchilar=boshqa).order_by('id')
    if umumiy.exists():
        xona = umumiy.first()
    else:
        xona = ChatXona.objects.create()
        xona.ishtirokchilar.add(request.user, boshqa)

    return JsonResponse({'xona_id': xona.id})

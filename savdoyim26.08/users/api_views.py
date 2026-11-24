import logging
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
import json

logger = logging.getLogger(__name__)


@login_required
def me_view(request):
    user = request.user
    return JsonResponse({
        'id': user.id,
        'username': user.username,
        'ism': user.first_name,
        'rol': user.rol,
        'telefon': user.telefon,
        'tasdiqlangan': user.tasdiqlangan,
    })


@login_required
def update_location(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST kerak'}, status=405)
    try:
        data = json.loads(request.body)
    except Exception:
        return JsonResponse({'error': 'JSON xato'}, status=400)

    if not isinstance(data, dict):
        return JsonResponse({'error': 'JSON obyekt kerak'}, status=400)
    from .validators import koordinata
    try:
        lat = koordinata(data.get('latitude'), 90)
        lng = koordinata(data.get('longitude'), 180)
    except ValueError:
        return JsonResponse({'error': "latitude (-90..90) va longitude (-180..180) son bo'lishi kerak"}, status=400)
    if lat is not None and lng is not None:
        request.user.latitude = lat
        request.user.longitude = lng
        request.user.save(update_fields=['latitude', 'longitude'])
        if request.user.rol == 'mijoz':
            try:
                p = request.user.mijoz_profil
                p.latitude = lat
                p.longitude = lng
                p.save(update_fields=['latitude', 'longitude'])
            except Exception:
                logger.warning("mijoz profilidagi joylashuv saqlanmadi", exc_info=True)
        return JsonResponse({'status': 'ok'})
    return JsonResponse({'error': 'latitude va longitude kerak'}, status=400)

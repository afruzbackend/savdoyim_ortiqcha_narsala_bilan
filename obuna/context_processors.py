def obuna_holat(request):
    """Do'kon egasiga obuna holati (menyu va ogohlantirish banneri uchun). Boshqa rollarga — hech narsa."""
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated and getattr(user, 'rol', None) == 'dokon_egasi'):
        return {}
    from users.models import DokonEgasiProfil
    from .services import OGOHLANTIRISH_KUN, obuna_ol
    try:
        dokon = user.dokon_profil
    except DokonEgasiProfil.DoesNotExist:
        return {}
    obuna = obuna_ol(dokon)
    kun = obuna.qolgan_kun
    if obuna.boshlandi is None:
        return {}
    avto = obuna.avto_yechish and obuna.karta_bor          # kartadan o'zi uzayadi — ogohlantirish shart emas
    korsat = (not obuna.faol) or (kun <= OGOHLANTIRISH_KUN and not avto)
    return {'obuna_banner': {'korsat': korsat, 'tugagan': not obuna.faol, 'kun': kun, 'sinov': obuna.sinov}}

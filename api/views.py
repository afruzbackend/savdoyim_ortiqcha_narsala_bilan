"""REST API view'lari — token login + do'konga bog'langan o'qish endpointlari.

Barcha ma'lumot FAQAT so'rov yuborgan foydalanuvchining o'z do'koniga tegishli
bo'ladi (boshqa do'kon ma'lumoti ko'rinmaydi).
"""
from django.contrib.auth import authenticate
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.throttling import ScopedRateThrottle

from mahsulot.models import Mahsulot
from kassa.models import Kassa, SavdoChek, QarzDaftar
from .serializers import (
    UserSerializer, MahsulotSerializer, SotuvchiMahsulotSerializer, KassaSerializer,
    QarzDaftarSerializer, SavdoChekSerializer, OmmaviyMahsulotSerializer,
)
from .utils import foydalanuvchi_dokoni
from users.sorov import butun_id, lugat, matn


def _rd(request):
    """request.data — faqat obyekt bo'lsa (ro'yxat/satr/null -> {}), 500 bo'lmasligi uchun."""
    return lugat(request.data)


def _royxat(v):
    return v if isinstance(v, list) else []


class LoginView(APIView):
    """POST {username, password} -> {token, user}. Token'ni keyingi
    so'rovlarda `Authorization: Token <token>` sarlavhasida yuboriladi."""
    authentication_classes = []
    permission_classes = [AllowAny]
    # Parolni tanlab topishdan himoya (settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['login'])
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        username = matn(request.data, 'username', 150)
        password = lugat(request.data).get('password')
        password = password if isinstance(password, str) else ''
        if not username or not password:
            return Response(
                {'error': 'username va password kerak'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from users.services import (client_ip, login_bloklangan, login_xato_qayd, login_tozala,
                                    LOGIN_BLOK_DAQIQA)
        ip = client_ip(request)
        if login_bloklangan(ip, username):
            return Response(
                {'error': f"Juda ko'p urinish. {LOGIN_BLOK_DAQIQA} daqiqadan keyin qayta urining."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        from users.views import login_nomini_aniqla
        username = login_nomini_aniqla(username)
        user = authenticate(username=username, password=password)
        if not user:
            login_xato_qayd(ip, username)
            return Response(
                {'error': "Login yoki parol noto'g'ri"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        if user.rol in ('sotuvchi', 'zavod', 'distribyutor'):
            from users.services import tasdiqlanganmi
            if not tasdiqlanganmi(user):
                return Response({'error': "Hisobingiz hali tasdiqlanmagan!"}, status=status.HTTP_403_FORBIDDEN)
        login_tozala(ip, username)
        from .auth import token_muddati
        Token.objects.filter(user=user, created__lt=timezone.now() - token_muddati()).delete()   # eskirgani
        token, _ = Token.objects.get_or_create(user=user)
        return Response({'token': token.key, 'user': UserSerializer(user).data})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def logout_view(request):
    """Joriy token'ni bekor qiladi (chiqish)."""
    Token.objects.filter(user=request.user).delete()
    return Response({'status': 'ok'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def me_view(request):
    """Joriy foydalanuvchi ma'lumoti."""
    return Response(UserSerializer(request.user).data)


class RoyxatSahifa(LimitOffsetPagination):
    """`?limit=&offset=` (standart 100, ko'pi bilan 500). Javob — oldingidek oddiy ro'yxat;
    jami soni `X-Total-Count`, keyingi sahifa `Link: <...>; rel="next"` sarlavhasida."""
    default_limit = 100
    max_limit = 500

    def get_paginated_response(self, data):
        javob = Response(data)
        javob['X-Total-Count'] = str(self.count)
        keyingi = self.get_next_link()
        if keyingi:
            javob['Link'] = f'<{keyingi}>; rel="next"'
        return javob

    def get_paginated_response_schema(self, schema):
        return schema


class _DokonQuerysetMixin:
    """Queryset'ni so'rov yuborgan foydalanuvchining do'koni bilan cheklaydi; ro'yxat sahifalanadi."""
    pagination_class = RoyxatSahifa

    def _dokon(self):
        return foydalanuvchi_dokoni(self.request.user)


def _mahsulot_serializer(user):
    return MahsulotSerializer if getattr(user, 'rol', None) == 'dokon_egasi' else SotuvchiMahsulotSerializer


class MahsulotViewSet(_DokonQuerysetMixin, viewsets.ReadOnlyModelViewSet):
    """Do'kon mahsulotlari. `?q=` bilan nom yoki barkod bo'yicha qidirish."""
    serializer_class = MahsulotSerializer

    def get_serializer_class(self):
        return _mahsulot_serializer(self.request.user)

    def get_queryset(self):
        dokon = self._dokon()
        if not dokon:
            return Mahsulot.objects.none()
        qs = Mahsulot.objects.filter(dokon=dokon).order_by('nomi')
        q = (self.request.query_params.get('q') or '').strip()
        if q:
            from django.db.models import Q
            qs = qs.filter(Q(nomi__icontains=q) | Q(barkod__icontains=q))
        return qs


class QarzViewSet(_DokonQuerysetMixin, viewsets.ReadOnlyModelViewSet):
    """Do'kon qarzlari. Default — to'lanmaganlar; `?hammasi=1` bilan barchasi."""
    serializer_class = QarzDaftarSerializer

    def get_queryset(self):
        dokon = self._dokon()
        if not dokon:
            return QarzDaftar.objects.none()
        qs = QarzDaftar.objects.filter(dokon=dokon).order_by('-yaratilgan')
        if self.request.query_params.get('hammasi') != '1':
            qs = qs.filter(to_langan=False)
        return qs


class SavdoChekViewSet(_DokonQuerysetMixin, viewsets.ReadOnlyModelViewSet):
    """Do'kon savdo cheklari (so'nggilari birinchi)."""
    serializer_class = SavdoChekSerializer

    def get_queryset(self):
        dokon = self._dokon()
        if not dokon:
            return SavdoChek.objects.none()
        return (SavdoChek.objects.filter(dokon=dokon)
                .prefetch_related('mahsulotlar').order_by('-yaratilgan'))


@api_view(['GET'])
@permission_classes([AllowAny])
def ommaviy_mahsulotlar(request):
    """Mijoz uchun: barcha do'konlardagi faol va sotuvda bor mahsulotlar.
    `?q=` bilan nom yoki barkod qidiruvi. Login talab qilmaydi."""
    # Distribyutor katalogi (dokon=None) ommaga chiqmaydi — faqat do'kon vitrinasi
    from obuna.services import faol_dokon_q, vitrina_ustun_ann
    qs = (Mahsulot.objects.filter(faol_dokon_q(), faol=True, soni__gt=0, dokon__isnull=False)
          .select_related('dokon').annotate(ustun=vitrina_ustun_ann()).order_by('-ustun', 'nomi'))
    q = (request.query_params.get('q') or '').strip()[:60]
    if q:
        from django.db.models import Q
        qs = qs.filter(Q(nomi__icontains=q) | Q(barkod__icontains=q))
    return Response(OmmaviyMahsulotSerializer(qs[:100], many=True).data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def kassa_view(request):
    """Do'kon kassa balansi."""
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return Response({'error': "Do'kon topilmadi"}, status=status.HTTP_403_FORBIDDEN)
    kassa, _ = Kassa.objects.get_or_create(dokon=dokon)
    return Response(KassaSerializer(kassa).data)


# ══════════════════════════════════════════════════════════════
#  SOTUVCHI — SMENA + SAVDO (yozish). Yadro: kassa.savdo_service
# ══════════════════════════════════════════════════════════════
def _dec(v, default='0'):
    from decimal import Decimal, InvalidOperation
    try:
        d = Decimal(str(v if v not in (None, '') else default))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(default)
    if not d.is_finite() or abs(d) >= Decimal('1000000000'):
        return Decimal(default)
    return d


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def smena_holati(request):
    """Do'konning ochiq smenasi bor-yo'qligi."""
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return Response({'error': "Do'kon topilmadi"}, status=status.HTTP_403_FORBIDDEN)
    from kassa.savdo_service import ochiq_smena
    s = ochiq_smena(dokon)
    if not s:
        return Response({'ochiq': False})
    return Response({
        'ochiq': True,
        'id': s.id,
        'ochilgan': s.ochilgan,
        'boshlangich_naqd': str(s.boshlangich_naqd),
        'sotuvchi': s.sotuvchi.username if s.sotuvchi else None,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def smena_ochish_api(request):
    """Smena ochadi. body: {boshlangich_naqd}."""
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return Response({'error': "Do'kon topilmadi"}, status=status.HTTP_403_FORBIDDEN)
    from kassa.savdo_service import smena_och
    smena, yangi = smena_och(dokon, request.user, _dec(_rd(request).get('boshlangich_naqd', 0)))
    return Response({'ochiq': True, 'id': smena.id if smena else None, 'yangi': yangi})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def smena_yopish_api(request):
    """Smenani yopadi. body: {real_naqd} (ixtiyoriy — naqd verka uchun)."""
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return Response({'error': "Do'kon topilmadi"}, status=status.HTTP_403_FORBIDDEN)
    from kassa.savdo_service import smena_yop, SavdoXato
    real_raw = _rd(request).get('real_naqd', None)
    real_naqd = _dec(real_raw) if real_raw not in (None, '') else None
    try:
        smena, data = smena_yop(dokon, real_naqd)
    except SavdoXato as e:
        return Response({'error': e.message}, status=e.code)

    def _f(x):
        return float(x) if x is not None else None

    return Response({
        'status': 'ok',
        'jami_savdo': _f(data['jami_savdo'] or 0),
        'kassaga_tushgan': _f(data['kassaga_tushgan'] or 0),
        'chek_soni': data['chek_soni'],
        'naqd': _f(data['naqd'] or 0),
        'karta': _f(data['karta'] or 0),
        'qarz': _f(data['qarz'] or 0),
        'kutilgan_naqd': _f(smena.kutilgan_naqd),
        'real_naqd': _f(smena.real_naqd),
        'naqd_farq': _f(smena.naqd_farq),
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def savdo_api(request):
    """Sotuv yakunlaydi. body: {mahsulotlar:[{id,soni}], tolash_turi,
    chegirma, berilgan, mijoz_ism, mijoz_telefon, qaytarish_sana}."""
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return Response({'error': "Do'kon topilmadi"}, status=status.HTTP_403_FORBIDDEN)
    from kassa.savdo_service import ochiq_smena, savdo_yarat, SavdoXato
    if not ochiq_smena(dokon):
        return Response({'error': "Smena yopiq. Avval smenani oching."},
                        status=status.HTTP_400_BAD_REQUEST)
    qaytarish_sana = matn(_rd(request), 'qaytarish_sana', 40) or None
    try:
        chek = savdo_yarat(
            dokon, request.user,
            _royxat(_rd(request).get('mahsulotlar')),
            tolash_turi=matn(_rd(request), 'tolash_turi', 20, 'naqd'),
            chegirma=_dec(_rd(request).get('chegirma', 0)),
            berilgan=_dec(_rd(request).get('berilgan', 0)),
            mijoz_ism=matn(_rd(request), 'mijoz_ism', 200),
            mijoz_telefon=matn(_rd(request), 'mijoz_telefon', 30),
            qaytarish_sana=qaytarish_sana,
        )
    except SavdoXato as e:
        return Response({'error': e.message}, status=e.code)
    return Response({
        'status': 'ok', 'chek_id': chek.id,
        'jami': float(chek.jami), 'qaytim': float(chek.qaytim),
        'tolash_turi': chek.tolash_turi,
    })


# ══════════════════════════════════════════════════════════════
#  MIJOZ — BUYURTMA (Click & Collect). Yadro: buyurtma.OrderService
# ══════════════════════════════════════════════════════════════
def _buyurtma_json(b):
    return {
        'id': b.id,
        'raqam': b.raqam,
        'dokon': b.dokon.dokon_nomi if b.dokon_id else None,
        'holat': b.holat,
        'holat_nomi': b.get_holat_display(),
        'jami': float(b.jami),
        'yaratilgan': b.yaratilgan,
        'keyingi': b.keyingi_holat(),
        'itemlar': [
            {'mahsulot_id': it.mahsulot_id, 'nomi': it.mahsulot_nomi,
             'soni': float(it.soni), 'narx': float(it.narx)}
            for it in b.itemlar.all()
        ],
    }


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def mijoz_buyurtmalar(request):
    """Joriy mijozning buyurtmalari (so'nggilari birinchi)."""
    from buyurtma.models import MijozBuyurtma
    qs = (MijozBuyurtma.objects.filter(mijoz=request.user)
          .select_related('dokon').prefetch_related('itemlar__mahsulot')[:50])
    return Response([_buyurtma_json(b) for b in qs])


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def mijoz_buyurtma_yarat(request):
    """Buyurtma yaratadi. body: {mahsulotlar:[{id,soni}]}.
    Turli do'kon mahsulotlari bo'lsa — har do'konga alohida buyurtma.
    Ombor rezervlanadi (OrderService.create)."""
    from django.db import transaction
    from mahsulot.models import Mahsulot
    from buyurtma.services import OrderService
    from users.services import ServiceError

    groups = {}
    for it in _royxat(_rd(request).get('mahsulotlar')):
        if not isinstance(it, dict):
            continue
        m = (Mahsulot.objects.filter(id=butun_id(it.get('id')), faol=True)
             .select_related('dokon').first())
        if not m or not m.dokon_id:
            continue
        soni = _dec(it.get('soni', 1), '1')
        if not m.kasrli:
            soni = _dec(int(soni), '1')
        if soni <= 0:
            continue
        groups.setdefault(m.dokon_id, (m.dokon, []))[1].append((m, soni))

    if not groups:
        return Response({'error': "Mahsulot tanlang"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        with transaction.atomic():
            buyurtmalar = [OrderService.create(request.user, dokon, items, request)
                           for dokon, items in groups.values()]
    except ServiceError as e:
        return Response({'error': e.message}, status=e.code)
    return Response(
        {'status': 'ok', 'buyurtma_ids': [b.id for b in buyurtmalar]},
        status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def mijoz_buyurtma_bekor(request, buyurtma_id):
    """Mijoz o'z buyurtmasini bekor qiladi (ombor qaytadi)."""
    from django.shortcuts import get_object_or_404
    from buyurtma.models import MijozBuyurtma
    from buyurtma.services import OrderService
    from users.services import ServiceError
    b = get_object_or_404(MijozBuyurtma, id=buyurtma_id, mijoz=request.user)
    try:
        OrderService.cancel(b, request.user, request)
    except ServiceError as e:
        return Response({'error': e.message}, status=e.code)
    return Response({'status': 'ok', 'holat': b.holat})


# ══════════════════════════════════════════════════════════════
#  SOTUVCHI — QARZ TO'LASH · BARKOD · QAYTARISH (refund)
# ══════════════════════════════════════════════════════════════
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def qarz_tolash_api(request, qarz_id):
    """Qarzni to'langan deb belgilaydi (kassaga qo'shiladi)."""
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return Response({'error': "Do'kon topilmadi"}, status=status.HTTP_403_FORBIDDEN)
    from kassa.savdo_service import qarz_tolash_yadro, SavdoXato
    try:
        tolov = qarz_tolash_yadro(dokon, qarz_id, summa=_rd(request).get('summa') or None,
                                  tolov_turi=matn(_rd(request), 'tolov_turi', 20, 'naqd'),
                                  qabul_qildi=request.user)
    except SavdoXato as e:
        return Response({'error': e.message}, status=e.code)
    if tolov:
        return Response({'status': 'ok', 'tolandi': float(tolov.summa),
                         'qolgan': float(tolov.qarz.summa), 'yopildi': tolov.qarz.to_langan})
    return Response({'error': "Topilmadi yoki allaqachon to'langan"},
                    status=status.HTTP_404_NOT_FOUND)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def mahsulot_barkod(request, barkod):
    """Barkod bo'yicha mahsulot (skaner uchun). Faqat o'z do'koni."""
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return Response({'error': "Do'kon topilmadi"}, status=status.HTTP_403_FORBIDDEN)
    m = Mahsulot.objects.filter(barkod=barkod, dokon=dokon, faol=True).first()
    if not m:
        return Response({'error': f"Barkod topilmadi: {barkod}"},
                        status=status.HTTP_404_NOT_FOUND)
    return Response(_mahsulot_serializer(request.user)(m).data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def chek_topish_api(request):
    """Chekni raqami/token bo'yicha topadi. `?q=`. Qatorlar + qolgan qaytarish."""
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return Response({'error': "Do'kon topilmadi"}, status=status.HTTP_403_FORBIDDEN)
    from kassa.savdo_service import chek_topish
    chek = chek_topish(dokon, request.query_params.get('q'))
    if not chek:
        return Response({'error': "Chek topilmadi"}, status=status.HTTP_404_NOT_FOUND)
    return Response({
        'id': chek.id,
        'jami': float(chek.jami),
        'tolash_turi': chek.tolash_turi,
        'yaratilgan': chek.yaratilgan,
        'qaytarish_holati': chek.qaytarish_holati,
        'qatorlar': [
            {
                'cm_id': cm.id,
                'nomi': cm.mahsulot_nomi,
                'narx': float(cm.narx),
                'soni': float(cm.soni),
                'qolgan': float(cm.qolgan_qaytarish),
            }
            for cm in chek.mahsulotlar.all()
        ],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def qaytarish_api(request):
    """Qaytarish (refund). body: {chek_id, sabab, izoh, qatorlar:[{cm_id,soni}]}."""
    dokon = foydalanuvchi_dokoni(request.user)
    if not dokon:
        return Response({'error': "Do'kon topilmadi"}, status=status.HTTP_403_FORBIDDEN)
    from kassa.models import SavdoChek
    from kassa.savdo_service import qaytarish_yarat, SavdoXato
    chek = SavdoChek.objects.filter(dokon=dokon, id=butun_id(_rd(request).get('chek_id'))).first()
    if not chek:
        return Response({'error': "Chek topilmadi"}, status=status.HTTP_404_NOT_FOUND)
    try:
        _, jami, kassadan = qaytarish_yarat(
            dokon, request.user, chek,
            _royxat(_rd(request).get('qatorlar')),
            sabab=matn(_rd(request), 'sabab', 30, 'boshqa'),
            izoh=matn(_rd(request), 'izoh', 500),
        )
    except SavdoXato as e:
        return Response({'error': e.message}, status=e.code)
    return Response({'status': 'ok', 'summa': float(jami),
                     'manba': 'kassadan' if kassadan else 'qarzdan'})


# ══════════════════════════════════════════════════════════════
#  MIJOZ — SODIQLIK BALLARI · MAHSULOT SHARHI
# ══════════════════════════════════════════════════════════════
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def mijoz_sodiqlik(request):
    """Mijozning sodiqlik ballari, darajasi va tarixi."""
    from users.models import MijozProfil
    from buyurtma.models import SodiqlikTarix
    from buyurtma.services import BALL_QIYMATI
    profil = MijozProfil.objects.filter(foydalanuvchi=request.user).first()
    ball = profil.sodiqlik_ball if profil else 0
    return Response({
        'ball': ball,
        'qiymat': ball * BALL_QIYMATI,
        'daraja': profil.daraja if profil else None,
        'tarix': [
            {'ball': t.ball, 'sabab': t.sabab, 'sana': t.sana}
            for t in SodiqlikTarix.objects.filter(mijoz=request.user)[:50]
        ],
    })


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def mahsulot_sharh(request, mahsulot_id):
    """GET: mahsulot sharhlari + o'rtacha reyting.
    POST {yulduz, izoh}: sharh yozadi (faqat olib ketilgan mahsulotga)."""
    from django.shortcuts import get_object_or_404
    from mahsulot.services import ReviewService, ReviewStats
    m = get_object_or_404(Mahsulot, id=mahsulot_id)

    if request.method == 'POST':
        from users.services import ServiceError
        try:
            ReviewService.create(
                request.user, m,
                _rd(request).get('yulduz', 5),
                matn(_rd(request), 'izoh', 1000),
                [], request)
        except ServiceError as e:
            return Response({'error': e.message}, status=e.code)
        return Response({'status': 'ok'}, status=status.HTTP_201_CREATED)

    stats = ReviewStats.get(m)
    sharhlar = m.sharhlar.filter(holat='faol').select_related('foydalanuvchi')[:50]
    return Response({
        'ortacha': stats['ortacha'],
        'jami': stats['jami'],
        'sharhlar': [
            {
                'kim': s.foydalanuvchi.first_name or s.foydalanuvchi.username,
                'yulduz': s.yulduz,
                'izoh': s.izoh,
                'sana': s.yaratilgan,
            }
            for s in sharhlar
        ],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def obuna_promokod_api(request):
    """Do'kon egasi promokod kiritib bepul obunani faollashtiradi (mobil ilova uchun)."""
    dokon = foydalanuvchi_dokoni(request.user) if getattr(request.user, 'rol', None) == 'dokon_egasi' else None
    if not dokon:
        return Response({'error': "Faqat do'kon egasi promokod faollashtira oladi."}, status=status.HTTP_403_FORBIDDEN)
    kod = matn(_rd(request), 'kod', 32)
    if not kod:
        return Response({'error': "Promokodni kiriting."}, status=status.HTTP_400_BAD_REQUEST)
    from obuna import services as obuna_services
    from users.services import ServiceError
    try:
        from users.services import client_ip
        promo, obuna = obuna_services.promokod_faollashtir(dokon, kod, user=request.user, ip=client_ip(request))
        return Response({
            'status': 'ok',
            'xabar': f"Tabriklaymiz! {promo.oylar} oylik bepul obuna faollashtirildi.",
            'oylar': promo.oylar,
            'tugash': obuna.tugash.strftime('%d.%m.%Y'),
        })
    except ServiceError as e:
        return Response({'error': str(e)}, status=e.code or status.HTTP_400_BAD_REQUEST)


"""Obuna holati, tarif imkoniyatlari va to'lov (platforma kassasi).

  • Birinchi kirishda: tarif -> karta (Payme Subscribe, avto-yechishga rozilik) -> 30 kun sinov yoki hozir to'lash.
  • To'lov: bog'langan kartadan (Payme) yoki to'lov sahifasi orqali (TezCheck; Payme'ga to'g'ridan-to'g'ri ham).
  • Sinov tugagach / har oy — `obuna_avto_yechish` buyrug'i kartadan tarif narxini yechadi.
"""
import calendar
import json
import logging
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from users.services import ServiceError
from .models import Obuna, ObunaTolov, Tarif

logger = logging.getLogger(__name__)

SINOV_KUNLARI = 30
OYLAR = (1, 3, 6, 12)
OGOHLANTIRISH_KUN = 5          # muddat tugashiga shuncha kun qolganda banner chiqadi


# ─────────────────────────── Holat ───────────────────────────

def majburiymi():
    """Do'kon egasi tarif tanlamaguncha boshqa sahifaga o'tolmaydi (testlarda o'chiriladi)."""
    return getattr(settings, 'OBUNA_MAJBURIY', True)


def obuna_ol(dokon):
    """Do'konning obunasi; yo'q bo'lsa yaratiladi. Kassa (sotuvchi) ishlashi uchun tugash darhol
    30 kun; tarif esa egasi birinchi kirganda tanlanadi. Majburiy rejim o'chiq bo'lsa (testlar) —
    eng yuqori tarifda sinov boshlangan holda."""
    try:
        return dokon.obuna
    except Obuna.DoesNotExist:
        hozir = timezone.now()
        defaults = {'tugash': hozir + timedelta(days=SINOV_KUNLARI), 'sinov': True}
        if not majburiymi():
            defaults.update(tarif=Tarif.objects.filter(faol=True).order_by('-narx').first(), boshlandi=hozir)
        obuna, _ = Obuna.objects.get_or_create(dokon=dokon, defaults=defaults)
        dokon.obuna = obuna
        return obuna


def tanlash_kerakmi(dokon):
    """Do'kon egasiga tarif tanlash oynasi kerakmi."""
    return majburiymi() and obuna_ol(dokon).boshlandi is None


# ── Middleware uchun holat keshi ──────────────────────────────────────────────
# ObunaTanlash HAR so'rovda ishlaydi. Keshlanmasa har sahifa ochilishida 2 ta
# qo'shimcha so'rov (dokon + obuna) ketardi. Holat o'zgarganda `holatni_tozala`
# chaqiriladi (sinov boshlanishi, sozlash tugashi, to'lov).
HOLAT_KESH_SEC = 180


def holat_kaliti(dokon_id):
    return f'obuna:holat:{dokon_id}'


def holat_keshla(dokon_id, tanlash, sozlash_tugadi):
    from django.core.cache import cache
    holat = {'tanlash': bool(tanlash), 'sozlash_tugadi': bool(sozlash_tugadi)}
    cache.set(holat_kaliti(dokon_id), holat, HOLAT_KESH_SEC)
    return holat


def holatni_tozala(dokon_id):
    """Obuna holati o'zgardi (tarif tanlandi / sozlash tugadi / to'lov) — keshni tashlaymiz."""
    from django.core.cache import cache
    cache.delete(holat_kaliti(dokon_id))


def faolmi(dokon):
    """Do'kon obunasi amal qilyaptimi (sinov ham hisoblanadi). Do'kon yo'q — tekshiruv kerak emas."""
    return True if dokon is None else obuna_ol(dokon).faol


def faol_dokon_q(yol='dokon'):
    """Queryset filtri: faqat obunasi amal qilayotgan do'konlar. yol — modeldan do'kongacha yo'l."""
    return Q(**{f'{yol}__obuna__tugash__gt': timezone.now()})


def vitrina_ustun_ann(yol='dokon'):
    """Annotatsiya: 1 — do'kon tarifida "vitrinada birinchi o'rin" bor (Pro), aks holda 0."""
    from django.db.models import Case, IntegerField, Value, When
    return Case(When(**{f'{yol}__obuna__tarif__vitrina_ustun': True, f'{yol}__obuna__tugash__gt': timezone.now()},
                     then=Value(1)), default=Value(0), output_field=IntegerField())


def limit(dokon, maydon):
    """Tarif cheklovi (0 — cheksiz). Sinovda ham tanlangan tarif amal qiladi."""
    obuna = obuna_ol(dokon)
    return getattr(obuna.tarif, maydon) if obuna.tarif_id else 0


IMKONIYAT_NOMI = {
    'eksport': "Excel/PDF eksport va import", 'avto_hisobot': "Telegramga avtomatik hisobot",
    'onlayn_qr': "Kassada onlayn QR to'lov", 'ai': "AI hisobot yordamchisi",
    'vitrina_ustun': "Vitrinada birinchi o'rin",
}


def imkoniyat(dokon, nom):
    """Tarifga qarab ochiladigan imkoniyat (eksport, avto_hisobot, onlayn_qr, ai, vitrina_ustun)."""
    if dokon is None:
        return False
    obuna = obuna_ol(dokon)
    return bool(obuna.faol and obuna.tarif_id and getattr(obuna.tarif, nom, False))


def imkoniyat_tarifi(nom):
    """Imkoniyat ochiladigan eng arzon tarif nomi (yopiq tugma yonida ko'rsatish uchun)."""
    t = Tarif.objects.filter(faol=True, **{nom: True}).order_by('narx').first()
    return t.nomi if t else ''


def imkoniyat_matni(nom):
    tarif = imkoniyat_tarifi(nom)
    return (f"«{IMKONIYAT_NOMI.get(nom, nom)}» {tarif} tarifidan boshlab mavjud. Tarifni Obuna bo'limida oshiring."
            if tarif else f"«{IMKONIYAT_NOMI.get(nom, nom)}» tarifingizda mavjud emas.")


def ai_mumkin(dokon):
    return imkoniyat(dokon, 'ai')


def sotuvchi_qoshsa_boladimi(dokon):
    from users.models import SotuvchiProfil
    chegara = limit(dokon, 'max_sotuvchi')
    return not chegara or SotuvchiProfil.objects.filter(dokon=dokon, sorov_holati='tasdiqlangan').count() < chegara


def mahsulot_joy_qoldi(dokon, qoshiladi=1):
    """Tarif bo'yicha yana `qoshiladi` ta mahsulot qo'shish mumkinmi -> (mumkin, chegara)."""
    from mahsulot.models import Mahsulot
    chegara = limit(dokon, 'max_mahsulot')
    if not chegara:
        return True, 0
    return Mahsulot.objects.filter(dokon=dokon).count() + qoshiladi <= chegara, chegara


def tarif_matni(chegara, nima):
    return (f"Tarifingizda ko'pi bilan {chegara} ta {nima}. Ko'proq kerak bo'lsa — tarifni oshiring "
            f"(Sozlamalar → Obuna).")


# ─────────────────────────── Muddat hisoblash ───────────────────────────

def _oy_qosh(vaqt, oylar):
    """Kalendar oy qo'shadi: 31-yanvar + 1 oy = 28/29-fevral."""
    oy = vaqt.month - 1 + oylar
    yil, oy = vaqt.year + oy // 12, oy % 12 + 1
    return vaqt.replace(year=yil, month=oy, day=min(vaqt.day, calendar.monthrange(yil, oy)[1]))


def yangi_tugash(obuna, tarif, oylar, hozir=None):
    """To'lovdan keyingi amal qilish muddati.
    Qolgan muddat saqlanadi; boshqa PULLIK tarifga o'tilsa qolgan kunlar narx nisbatida qayta
    hisoblanadi (arzon tarifni yig'ib, keyin qimmatiga o'tib foyda qilib bo'lmasin)."""
    hozir = hozir or timezone.now()
    # Hali tarif tanlamagan (birinchi to'lov) — muddat hozirdan; sinovda to'lasa — sinov oxiridan
    qolgan = max(timedelta(0), obuna.tugash - hozir) if obuna.boshlandi else timedelta(0)
    if qolgan and not obuna.sinov and obuna.tarif_id and obuna.tarif_id != tarif.id and tarif.narx:
        qolgan = qolgan * float(obuna.tarif.narx / tarif.narx)
    return _oy_qosh(hozir + qolgan, oylar)


# ─────────────────────────── TezCheck (platforma kassasi) ───────────────────────────

def _platforma():
    kalit = (getattr(settings, 'SAAS_TEZCHECK_API_KALIT', '') or '').strip()
    kassa = (getattr(settings, 'SAAS_TEZCHECK_KASSA_KODI', '') or '').strip()
    if not (kalit and kassa):
        return None
    return SimpleNamespace(tezcheck_api_kalit=kalit, tezcheck_kassa_kodi=kassa)


def tolov_ulanganmi():
    return _platforma() is not None


def _tiyin(summa):
    return int((Decimal(summa) * 100).to_integral_value())


def tolov_yarat(dokon, tarif, oylar, user=None, qaytish_asos='', provayder=''):
    """Obuna to'lovi uchun TezCheck hisobini ochadi -> to'lov sahifasi manzili.
    qaytish_asos — obuna sahifasi; unga ?tolov=<id> qo'shiladi (qaytganda holat darhol tekshiriladi)."""
    from .tezcheck import _tezcheck
    s = _platforma()
    if not s:
        raise ServiceError("Onlayn to'lov hali ulanmagan. Administrator bilan bog'laning.", 503)
    if not tarif.faol or oylar not in OYLAR:
        raise ServiceError("Tarif yoki muddat noto'g'ri.", 400)
    # Ochiq qolgan eski hisoblar yopiladi (bir vaqtda bitta kutilayotgan to'lov). Yopishdan oldin holatini
    # so'raymiz: mijoz to'lab brauzerni yopgan bo'lsa, pul yo'qolmasin.
    kutilayotganlarni_tekshir(dokon, cheklov=5)
    ObunaTolov.objects.filter(dokon=dokon, holat='kutilmoqda',
                              yaratilgan__lt=timezone.now() - timedelta(hours=2)).update(holat='bekor')
    tolov = ObunaTolov.objects.create(dokon=dokon, tarif=tarif, oylar=oylar, summa=tarif.narx * oylar, yaratdi=user)
    body = {
        'amount_minor': _tiyin(tolov.summa),
        'title': f"Savdoyim obunasi: {tarif.nomi}, {oylar} oy"[:191],
        'description': f"{dokon.dokon_nomi} — Savdoyim {tarif.nomi} tarifi, {oylar} oy (OB-{tolov.id})"[:2000],
        'external_reference': f'OB-{tolov.id}',
    }
    if qaytish_asos:
        body['return_url'] = f'{qaytish_asos}?tolov={tolov.id}'[:255]
    if provayder in ('payme', 'click'):
        body['allowed_provider_codes'] = [provayder]      # bitta tizim — sahifa to'g'ridan-to'g'ri o'shanga o'tadi
    try:
        data = _tezcheck(s, 'POST', '/bills', body, idempotency=f'savdoyim-ob-{tolov.id}')
    except ServiceError:
        tolov.holat = 'bekor'
        tolov.save(update_fields=['holat'])
        raise
    hisob = data.get('bill') or {}
    url = str(data.get('payment_url') or '')
    if not url.startswith('https://'):
        logger.error("Obuna: payment_url kelmadi yoki https emas (OB-%s)", tolov.id)
        tolov.holat = 'bekor'
        tolov.save(update_fields=['holat'])
        raise ServiceError("To'lov sahifasini ochib bo'lmadi. Birozdan so'ng qayta urining.", 502)
    tolov.tashqi_id, tolov.tolov_url = str(hisob.get('id') or '')[:64], url[:500]
    tolov.save(update_fields=['tashqi_id', 'tolov_url'])
    return url


def _faollashtir(tolov_id, summa_tiyin=None, kanal=''):
    """To'lovni 'to'landi' qiladi va obuna muddatini uzaytiradi. Takroriy chaqiruv xavfsiz."""
    with transaction.atomic():
        # of=('self',) — faqat shu jadval qatori qulflanadi (tarif/do'kon qatorlari keraksiz bloklanmaydi)
        tolov = ObunaTolov.objects.select_for_update(of=('self',)).select_related('tarif', 'dokon').filter(id=tolov_id).first()
        if not tolov or tolov.holat == 'tolandi':
            return tolov
        if summa_tiyin is not None and int(summa_tiyin) != _tiyin(tolov.summa):
            # Ilgari bu yerda `return` bor edi: mijoz to'lagan, lekin obuna FAOLlashtirilmasdan
            # qolardi (pul yechilgan, xizmat yo'q) va faqat log yozilardi. Endi: nomuvofiqlik
            # to'lov yozuviga belgilanadi (admin ko'radi) va to'lov baribir faollashtiriladi.
            logger.error("Obuna: summa mos emas OB-%s: %s != %s", tolov.id, summa_tiyin, tolov.summa)
            tolov.xato = (f"DIQQAT: to'langan summa {summa_tiyin} tiyin, kutilgan "
                          f"{_tiyin(tolov.summa)} tiyin — tekshiring")[:255]
        # Obuna.tarif NULL bo'lishi mumkin -> LEFT JOIN; PostgreSQL uni FOR UPDATE qila olmaydi, shuning uchun of=('self',)
        obuna = Obuna.objects.select_for_update(of=('self',)).select_related('tarif').get(id=obuna_ol(tolov.dokon).id)
        obuna.tugash = yangi_tugash(obuna, tolov.tarif, tolov.oylar)
        obuna.tarif, obuna.sinov, obuna.urinish = tolov.tarif, False, 0
        obuna.boshlandi = obuna.boshlandi or timezone.now()
        obuna.save(update_fields=['tugash', 'tarif', 'sinov', 'urinish', 'boshlandi', 'yangilangan'])
        tolov.holat, tolov.tolangan = 'tolandi', timezone.now()     # bekor bo'lgan hisob ham to'langan bo'lsa — pul yo'qolmasin
        if kanal:
            tolov.kanal = kanal[:20]
        tolov.save(update_fields=['holat', 'tolangan', 'kanal', 'xato'])
    holatni_tozala(tolov.dokon_id)
    from users.models import Bildirishnoma
    Bildirishnoma.yubor(tolov.dokon.foydalanuvchi,
                        f"✅ Obuna to'landi: {tolov.tarif.nomi}, {tolov.oylar} oy. "
                        f"Amal qiladi: {timezone.localtime(obuna.tugash):%d.%m.%Y} gacha.",
                        havola='/obuna/')
    logger.info("Obuna to'landi OB-%s (dokon=%s)", tolov.id, tolov.dokon_id)
    return tolov


def _qaytarildi(tolov_id):
    """To'langan obuna to'lovi mijozga qaytarildi (refund / chargeback): shu to'lov bergan muddat obunadan
    olib tashlanadi (bugundan orqaga o'tmaydi). Takroriy chaqiruv xavfsiz."""
    with transaction.atomic():
        tolov = (ObunaTolov.objects.select_for_update(of=('self',)).select_related('tarif', 'dokon')
                 .filter(id=tolov_id).first())
        if not tolov or tolov.holat != 'tolandi':
            return tolov
        obuna = Obuna.objects.select_for_update(of=('self',)).get(id=obuna_ol(tolov.dokon).id)
        hozir = timezone.now()
        obuna.tugash = max(hozir, _oy_qosh(obuna.tugash, -tolov.oylar))
        obuna.save(update_fields=['tugash', 'yangilangan'])
        tolov.holat, tolov.xato = 'bekor', "To'lov qaytarildi (refund)"
        tolov.save(update_fields=['holat', 'xato'])
    from users.models import Bildirishnoma
    Bildirishnoma.yubor(tolov.dokon.foydalanuvchi,
                        f"↩️ Obuna to'lovi qaytarildi: {tolov.tarif.nomi}, {tolov.oylar} oy. Obuna muddati: "
                        f"{timezone.localtime(obuna.tugash):%d.%m.%Y} gacha.", havola='/obuna/')
    logger.error("Obuna to'lovi qaytarildi OB-%s (dokon=%s) — muddat %s oyga qisqartirildi",
                 tolov.id, tolov.dokon_id, tolov.oylar)
    return tolov


def holat_yangila(tolov):
    """Webhook kelmasa ham: to'lov sahifasidan qaytganda hisob holatini TezCheck'dan so'raydi."""
    from django.core.cache import cache
    from .tezcheck import _tezcheck, tezcheck_kanal
    s = _platforma()
    if not s or tolov.holat != 'kutilmoqda' or not tolov.tashqi_id:
        return tolov
    if not cache.add(f'ob-tc-savol:{tolov.id}', 1, 3):
        return tolov
    try:
        data = _tezcheck(s, 'POST', f'/bills/{tolov.tashqi_id}', {}, timeout=6)
    except ServiceError:
        return tolov
    hisob, pay = data.get('bill') or {}, data.get('payment') or {}
    if not hisob.get('paid'):
        if hisob.get('state') in ('expired', 'revoked', 'exhausted'):
            ObunaTolov.objects.filter(id=tolov.id, holat='kutilmoqda').update(holat='bekor')
            tolov.refresh_from_db()
        return tolov
    muhit = pay.get('environment') or hisob.get('environment')
    if muhit and muhit != 'live' and not getattr(settings, 'SAAS_TEZCHECK_SINOV', False):
        return tolov
    kanal = tezcheck_kanal({'code': pay['provider_code']}) if pay.get('provider_code') else ''
    return _faollashtir(tolov.id, pay.get('amount_minor', hisob.get('amount_minor')), kanal)


KUTISH_TEKSHIRUV_KUN = 7


def kutilayotganlarni_tekshir(dokon=None, cheklov=50):
    """Webhook kelmagan va mijoz to'lov sahifasidan qaytmagan (brauzerni yopgan) TezCheck to'lovlarini
    TezCheck'dan so'rab yakunlaydi. Obuna sahifasi, yangi to'lov va soatlik cron chaqiradi.
    -> shu chaqiruvda 'to'landi' bo'lganlar soni.
    Cron chaqiruvida (dokon=None) KUTISH_TEKSHIRUV_KUN dan eski kutilayotgan hisoblar 'bekor' qilinadi (tarixda
    abadiy "Kutilmoqda" turmasin; GET sahifada bazaga yozilmaydi). Keyin baribir to'lansa, webhook
    `_faollashtir` orqali obunani uzaytiradi."""
    if dokon is None:
        (ObunaTolov.objects.filter(usul='tezcheck', holat='kutilmoqda',
                                   yaratilgan__lt=timezone.now() - timedelta(days=KUTISH_TEKSHIRUV_KUN))
         .update(holat='bekor', xato=f"{KUTISH_TEKSHIRUV_KUN} kun ichida to'lanmadi"))
    if not tolov_ulanganmi():
        return 0
    qs = (ObunaTolov.objects.filter(usul='tezcheck', holat='kutilmoqda',
                                    yaratilgan__gte=timezone.now() - timedelta(days=KUTISH_TEKSHIRUV_KUN))
          .exclude(tashqi_id='').select_related('tarif', 'dokon').order_by('yaratilgan'))
    if dokon is not None:
        qs = qs.filter(dokon=dokon)
    tolandi = 0
    for tolov in qs[:cheklov]:
        try:
            if holat_yangila(tolov).holat == 'tolandi':
                tolandi += 1
        except Exception:       # bitta hisob xatosi qolganlarini to'xtatmasin
            logger.exception("Obuna: kutilayotgan to'lov OB-%s tekshirilmadi", tolov.id)
    return tolandi


def webhook(sarlavhalar, xom_body):
    """TezCheck hodisasi (platforma kassasi) -> (http_status, javob)."""
    from .tezcheck import tezcheck_imzo_togri, tezcheck_kanal
    sir = (getattr(settings, 'SAAS_TEZCHECK_WEBHOOK_SIR', '') or '').strip()
    if not tezcheck_imzo_togri(sir, sarlavhalar, xom_body):
        logger.warning("Obuna webhook: imzo xato yoki sir berilmagan")
        return 401, {'ok': False}
    try:
        hodisa = json.loads(xom_body.decode('utf-8'))
        data = hodisa['data'] if isinstance(hodisa['data'], dict) else {}
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return 400, {'ok': False}
    ref = str(data.get('external_reference') or '')
    if not ref.startswith('OB-') or not ref[3:].isdigit():
        return 200, {'ok': True, 'izoh': "boshqa hisob"}
    if data.get('environment') != 'live' and not getattr(settings, 'SAAS_TEZCHECK_SINOV', False):
        return 200, {'ok': True, 'izoh': "sinov to'lovi"}
    tolov = ObunaTolov.objects.filter(id=int(ref[3:])).first()
    if not tolov or (tolov.tashqi_id and data.get('bill_id') and data['bill_id'] != tolov.tashqi_id):
        logger.warning("Obuna webhook: %s topilmadi yoki hisob mos emas", ref)
        return 200, {'ok': True}
    turi = str(hodisa.get('type') or '')
    if turi == 'payment.succeeded':
        kanal = tezcheck_kanal({'code': data['provider_code']}) if data.get('provider_code') else ''
        _faollashtir(tolov.id, data.get('amount_minor'), kanal)
    elif turi in ('payment.failed', 'payment.canceled', 'payment.expired'):
        ObunaTolov.objects.filter(id=tolov.id, holat='kutilmoqda').update(holat='bekor')
    elif turi in ('payment.refunded', 'payment.charged_back'):
        _qaytarildi(tolov.id)
    return 200, {'ok': True}


# ─────────────────────────── Birinchi kirish: sinov, karta ───────────────────────────

def sinovni_boshla(dokon, tarif):
    """30 kun bepul (tanlangan tarif imkoniyatlari bilan). Karta bog'langan bo'lsa — keyin avtomatik yechiladi."""
    obuna = obuna_ol(dokon)
    if obuna.boshlandi:
        raise ServiceError("Obuna allaqachon boshlangan.", 400)
    hozir = timezone.now()
    obuna.tarif, obuna.sinov, obuna.boshlandi = tarif, True, hozir
    obuna.tugash = hozir + timedelta(days=SINOV_KUNLARI)
    obuna.avto_yechish = obuna.karta_bor
    obuna.save()
    holatni_tozala(dokon.pk)      # tanlash oynasi yopildi
    return obuna


def karta_saqla(dokon, token, rozilik):
    """Brauzerda Payme orqali tasdiqlangan karta tokenini tekshirib saqlaydi."""
    from . import payme
    if not rozilik:
        raise ServiceError("Avtomatik yechishga rozilik belgilanmagan.", 400)
    token = str(token or '').strip()
    if not token or len(token) > 2000:
        raise ServiceError("Karta tokeni noto'g'ri.", 400)
    karta = payme.karta_tekshir(token)
    obuna = obuna_ol(dokon)
    if obuna.karta_token and obuna.karta_token != token:
        payme.karta_ochir(obuna.karta_token)
    obuna.karta_token = token
    obuna.karta_raqam = str(karta.get('number') or '')[:24]
    obuna.karta_muddat = str(karta.get('expire') or '')[:5]
    obuna.rozilik, obuna.avto_yechish, obuna.urinish = timezone.now(), True, 0
    obuna.save()
    return obuna


def karta_uzish(dokon):
    from . import payme
    obuna = obuna_ol(dokon)
    if obuna.karta_token:
        payme.karta_ochir(obuna.karta_token)
    obuna.karta_token, obuna.karta_raqam, obuna.karta_muddat = '', '', ''
    obuna.avto_yechish = False
    obuna.save()
    return obuna


class TolovNoaniq(ServiceError):
    """Kartadan yechish natijasi noma'lum (Payme javob bermadi). To'lov 'kutilmoqda' qoladi va
    karta_kutilayotganlarni_tekshir() uni yakunlaydi. Shu paytgacha kartadan qayta yechilmaydi."""


KARTA_TEKSHIRUV_KUTISH = timedelta(minutes=5)      # yechilayotgan to'lovga shu vaqt ichida tegilmaydi


def karta_kutilayotganlarni_tekshir(dokon=None, cheklov=50):
    """Natijasi noma'lum qolgan karta to'lovlarini Payme'dan (receipts.check) so'rab yakunlaydi:
    to'langan — obuna uzayadi, to'lanmagan — chek bekor qilinadi. Soatlik cron va har yangi karta
    to'lovidan oldin chaqiriladi. -> shu chaqiruvda 'to'landi' bo'lganlar soni."""
    from . import payme
    chegara = timezone.now() - KARTA_TEKSHIRUV_KUTISH
    qs = ObunaTolov.objects.filter(usul='karta', holat='kutilmoqda', yaratilgan__lt=chegara)
    if dokon is not None:
        qs = qs.filter(dokon=dokon)
    # Chek ochilmasdan uzilgan yozuvlar: Payme'da chek yo'q — pul yechilmagan
    qs.filter(tashqi_id='', yaratilgan__lt=timezone.now() - timedelta(hours=1)).update(
        holat='bekor', xato="Yakunlanmagan (chek ochilmagan)")
    if not payme.ulanganmi():
        return 0
    tolandi = 0
    for tolov in qs.exclude(tashqi_id='').order_by('yaratilgan')[:cheklov]:
        try:
            holat = payme.chek_holati(tolov.tashqi_id)
        except ServiceError:
            continue                    # Payme hozir javob bermayapti — keyingi safar
        if holat == payme.TOLANGAN:
            _faollashtir(tolov.id)
            tolandi += 1
            logger.warning("Obuna: javobi yo'qolgan karta to'lovi tasdiqlandi OB-%s", tolov.id)
        elif holat == payme.BEKOR or (holat == payme.YARATILGAN and payme.chek_bekor(tolov.tashqi_id)):
            ObunaTolov.objects.filter(id=tolov.id, holat='kutilmoqda').update(
                holat='bekor', xato="Payme'da to'lanmagan")
        else:
            logger.error("Obuna: karta to'lovi OB-%s holati hali noaniq (Payme state=%s)", tolov.id, holat)
    return tolandi


def kartadan_tola(dokon, tarif, oylar=1, user=None, avto=False):
    """Bog'langan kartadan darhol yechadi va obunani uzaytiradi -> ObunaTolov.
    Muvaffaqiyatsiz bo'lsa ServiceError (to'lov 'bekor', sababi `xato` da).
    Payme javob bermasa — TolovNoaniq: to'lov 'kutilmoqda' qoladi, natija keyin aniqlanadi."""
    from . import payme
    obuna = obuna_ol(dokon)
    if not obuna.karta_bor:
        raise ServiceError("Karta bog'lanmagan.", 400)
    if not tarif.faol or oylar not in OYLAR:
        raise ServiceError("Tarif yoki muddat noto'g'ri.", 400)
    # Oldingi urinish natijasi noma'lum qolgan bo'lsa — avval uni aniqlaymiz (ikki marta yechilmasin)
    karta_kutilayotganlarni_tekshir(dokon, cheklov=5)
    # Ikki marta bosish / parallel so'rov -> ikki marta yechilmasin. Obuna qatori qulflanadi, shu do'konda
    # yechilayotgan yoki hozirgina yechilgan karta to'lovi bo'lsa — rad etiladi. Payme so'rovi tranzaksiyadan
    # TASHQARIDA (pul yechilgach yozuv orqaga qaytib ketmasligi uchun).
    hozir = timezone.now()
    with transaction.atomic():
        Obuna.objects.select_for_update().filter(id=obuna.id).first()
        band = ObunaTolov.objects.filter(dokon=dokon, usul='karta').filter(
            Q(holat='kutilmoqda', yaratilgan__gte=hozir - timedelta(minutes=10))
            | Q(holat='tolandi', tolangan__gte=hozir - timedelta(minutes=2))).exists()
        if band:
            raise ServiceError("Kartadan to'lov hozirgina bajarildi yoki bajarilmoqda. "
                               "Natijani Obuna sahifasida ko'ring.", 409)
        # Cheki ochilgan, lekin natijasi hali aniqlanmagan to'lov bor — pul yechilgan bo'lishi mumkin
        if ObunaTolov.objects.filter(dokon=dokon, usul='karta', holat='kutilmoqda').exclude(tashqi_id='').exists():
            raise TolovNoaniq("Oldingi karta to'lovining natijasi hali aniqlanmoqda. Pul yechilgan bo'lsa — "
                              "obuna o'zi uzayadi. Birozdan so'ng Obuna sahifasini tekshiring.", 409)
        tolov = ObunaTolov.objects.create(dokon=dokon, tarif=tarif, oylar=oylar, summa=tarif.narx * oylar,
                                          usul='karta', kanal='payme', avto=avto, yaratdi=user)

    def _chek_saqla(chek_id):
        ObunaTolov.objects.filter(id=tolov.id).update(tashqi_id=str(chek_id)[:64])

    try:
        chek_id = payme.yech(obuna.karta_token, tolov.summa, tolov.id,
                             f"Savdoyim {tarif.nomi} tarifi, {oylar} oy — {dokon.dokon_nomi}",
                             chek_saqla=_chek_saqla)
    except payme.NatijaNomalum:
        logger.error("Obuna: karta to'lovi OB-%s natijasi noma'lum (Payme javob bermadi)", tolov.id)
        raise TolovNoaniq("Payme javob bermadi — to'lov natijasi aniqlanmoqda. Pul yechilgan bo'lsa — obuna "
                          "o'zi uzayadi. Qayta to'lamang, birozdan so'ng Obuna sahifasini tekshiring.", 502)
    except ServiceError as e:
        tolov.holat, tolov.xato = 'bekor', str(e)[:255]
        tolov.save(update_fields=['holat', 'xato'])
        raise
    tolov.tashqi_id = str(chek_id)[:64]
    tolov.save(update_fields=['tashqi_id'])
    return _faollashtir(tolov.id)


AVTO_MAX_URINISH = 3


def avto_yechish_bajar(hozir=None):
    """Muddati tugayotgan (12 soat ichida) yoki tugagan obunalarni kartadan uzaytiradi.
    Har obunaga kuniga 1 urinish, ketma-ket 3 ta muvaffaqiyatsizdan keyin to'xtaydi. -> (yechildi, xato)."""
    from users.models import Bildirishnoma
    hozir = hozir or timezone.now()
    navbat = (Obuna.objects.select_related('tarif', 'dokon', 'dokon__foydalanuvchi')
              .filter(avto_yechish=True, boshlandi__isnull=False, tarif__isnull=False,
                      tugash__lte=hozir + timedelta(hours=12), urinish__lt=AVTO_MAX_URINISH)
              .exclude(karta_token='')
              .filter(Q(oxirgi_urinish__isnull=True) | Q(oxirgi_urinish__lt=hozir - timedelta(hours=20))))
    yechildi = xato = 0
    for obuna in navbat:
        Obuna.objects.filter(id=obuna.id).update(oxirgi_urinish=hozir)
        try:
            kartadan_tola(obuna.dokon, obuna.tarif, 1, avto=True)
            yechildi += 1
        except TolovNoaniq as e:
            # Rad etilgani yo'q — natija keyingi ishga tushishda aniqlanadi; urinish sanalmaydi
            logger.warning("Obuna avto-yechish: natija noaniq (dokon=%s): %s", obuna.dokon_id, e)
        except ServiceError as e:
            xato += 1
            Obuna.objects.filter(id=obuna.id).update(urinish=obuna.urinish + 1)
            Bildirishnoma.yubor(obuna.dokon.foydalanuvchi,
                                f"⚠️ Obuna uchun kartadan pul yechilmadi: {e}. Kartani tekshiring yoki "
                                f"Obuna bo'limida boshqa usulda to'lang.", havola='/obuna/')
            logger.warning("Obuna avto-yechish xato (dokon=%s): %s", obuna.dokon_id, e)
    return yechildi, xato


PROMOKOD_URINISH = 5            # do'kon bo'yicha xato urinishlar (PROMOKOD_BLOK_DAQIQA ichida)
PROMOKOD_IP_URINISH = 20        # bitta IP'dan (bir nechta hisob ochib tanlashga qarshi)
PROMOKOD_BLOK_DAQIQA = 30
PROMOKOD_YAROQSIZ = "Promokod yaroqsiz, muddati o'tgan yoki allaqachon ishlatilgan."


def _promokod_kalitlar(dokon, ip):
    return f'promo_xato:d{dokon.pk}', f'promo_xato:ip:{ip or "-"}'


def promokod_bloklanganmi(dokon, ip=None):
    from django.core.cache import cache
    k_dokon, k_ip = _promokod_kalitlar(dokon, ip)
    return cache.get(k_dokon, 0) >= PROMOKOD_URINISH or cache.get(k_ip, 0) >= PROMOKOD_IP_URINISH


def _promokod_xato_qayd(dokon, ip):
    from users.services import _oshir
    for k in _promokod_kalitlar(dokon, ip):
        _oshir(k, PROMOKOD_BLOK_DAQIQA * 60)
    logging.getLogger('savdoyim.xavfsizlik').warning("Promokod xato: dokon=%s ip=%s", dokon.pk, ip)


def promokod_faollashtir(dokon, kod_matn, user=None, ip=None):
    """Do'kon uchun promokodni tekshirib faollashtiradi (bepul 1 yoki 3 oylik obuna).

    Himoya: xato urinishlar do'kon va IP bo'yicha sanaladi (tanlab topishga qarshi); "mavjud emas",
    "ishlatilgan", "muddati o'tgan" — bitta xabar (qaysi kod haqiqiyligi bilinmasin); bitta do'kon
    faqat bitta promokod ishlatadi."""
    from .models import Promokod, ObunaTolov, Tarif, Obuna
    if promokod_bloklanganmi(dokon, ip):
        raise ServiceError(f"Juda ko'p noto'g'ri urinish. {PROMOKOD_BLOK_DAQIQA} daqiqadan keyin qayta urining.", 429)
    kod_toza = (kod_matn if isinstance(kod_matn, str) else '').strip().upper()[:32]
    if not kod_toza:
        raise ServiceError("Promokodni kiriting.", 400)
    if Promokod.objects.filter(ishlatgan_dokon=dokon).exists():
        raise ServiceError("Bu do'kon promokoddan allaqachon foydalangan.", 400)

    with transaction.atomic():
        promo = Promokod.objects.select_for_update().filter(kod=kod_toza).first()
        if (not promo or not promo.faol or promo.ishlatildi
                or (promo.amal_muddati and promo.amal_muddati < timezone.localdate())):
            promo = None
        if promo is not None:
            # Do'konning joriy tarifi yoki standart (eng arzon) faol tarif
            obuna = obuna_ol(dokon)
            tarif = obuna.tarif or Tarif.objects.filter(faol=True).order_by('tartib', 'narx').first()
            if not tarif:
                raise ServiceError("Tariflar topilmadi. Administratorga murojaat qiling.", 500)

            obuna = Obuna.objects.select_for_update(of=('self',)).get(id=obuna.id)
            obuna.tugash = yangi_tugash(obuna, tarif, promo.oylar)
            obuna.tarif = tarif
            obuna.sinov = False
            obuna.urinish = 0
            obuna.boshlandi = obuna.boshlandi or timezone.now()
            obuna.save(update_fields=['tugash', 'tarif', 'sinov', 'urinish', 'boshlandi', 'yangilangan'])

            promo.ishlatildi = True
            promo.ishlatgan_dokon = dokon
            promo.ishlatilgan_vaqt = timezone.now()
            promo.save(update_fields=['ishlatildi', 'ishlatgan_dokon', 'ishlatilgan_vaqt'])

            ObunaTolov.objects.create(
                dokon=dokon, tarif=tarif, oylar=promo.oylar, summa=Decimal('0'), usul='promokod',
                holat='tolandi', tashqi_id=f'PROMO-{promo.kod}', yaratdi=user, tolangan=timezone.now(),
            )
    if promo is None:
        _promokod_xato_qayd(dokon, ip)
        raise ServiceError(PROMOKOD_YAROQSIZ, 400)

    holatni_tozala(dokon.pk)          # obuna holati keshi (middleware) darhol yangilansin
    from users.models import Bildirishnoma
    Bildirishnoma.yubor(dokon.foydalanuvchi,
                        f"🎁 Promokod faollashtirildi: {promo.oylar} oy bepul obuna! Muddat: {obuna.tugash:%d.%m.%Y} gacha.")
    return promo, obuna


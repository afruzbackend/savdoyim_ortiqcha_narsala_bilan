# -*- coding: utf-8 -*-
"""Sotuv (savdo) va smena yadrosi — web view ham, REST API ham shu yerdan
foydalanadi (bitta manba). Barcha pul/ombor amallari atomik va poyga-himoyali."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction, IntegrityError
from django.db.models import F, Sum
from django.utils import timezone

from mahsulot.models import Mahsulot
from .models import SavdoChek, SavdoChekMahsulot, Kassa, QarzDaftar, QarzTolov, Smena, Qaytarish

KASRLI_BIRLIKLAR = ('kg', 'litr', 'gramm', 'metr')


class SavdoXato(Exception):
    """Sotuvdagi validatsiya xatosi (xabar + HTTP kod)."""
    def __init__(self, message, code=400):
        self.message = message
        self.code = code
        super().__init__(message)


class _OmborYetarliEmas(Exception):
    """Atomik yozuv paytida qoldiq yetmay qolganda (poyga)."""
    def __init__(self, nomi):
        self.nomi = nomi
        super().__init__(nomi)


def _decimal(value, default='0'):
    try:
        d = Decimal(str(value if value not in (None, '') else default))
    except (InvalidOperation, ValueError, TypeError):
        raise SavdoXato("Summa noto'g'ri kiritilgan")
    if not d.is_finite() or abs(d) >= Decimal('1000000000'):
        raise SavdoXato("Summa noto'g'ri kiritilgan")
    return d


def _miqdor(value, birlik='dona', default='0'):
    """dona/quti → butun; kg/litr → 3 xona; manfiy → 0."""
    try:
        d = Decimal(str(value if value not in (None, '') else default))
    except (InvalidOperation, ValueError, TypeError):
        raise SavdoXato("Miqdor noto'g'ri kiritilgan")
    if not d.is_finite() or abs(d) >= Decimal('1000000000'):
        raise SavdoXato("Miqdor noto'g'ri kiritilgan")
    if d < 0:
        d = Decimal('0')
    if (birlik or '').lower() in KASRLI_BIRLIKLAR:
        return d.quantize(Decimal('0.001'))
    return d.quantize(Decimal('1'), rounding=ROUND_HALF_UP)


def butun_id(v):
    """So'rovdan kelgan identifikator -> int. 'abc', [], 1.5, manfiy yoki bazaga sig'maydigan son -> -1
    (hech bir yozuvga mos kelmaydi: so'rov 500 emas, "topilmadi" bilan tugaydi)."""
    if isinstance(v, bool):
        return -1
    if isinstance(v, int):
        return v if 0 < v < 2 ** 63 else -1
    s = str(v).strip() if isinstance(v, str) else ''
    return int(s) if s.isascii() and s.isdigit() and len(s) < 19 else -1


def _son(d):
    """Miqdorni chiroyli matn: 3.0→'3', 0.75→'0.75'."""
    try:
        d = Decimal(str(d))
    except (InvalidOperation, ValueError, TypeError):
        return str(d)
    if d == d.to_integral_value():
        return format(d.quantize(Decimal('1')), 'f')
    return format(d.normalize(), 'f')


def ochiq_smena(dokon):
    """Do'konning ochiq smenasi (yoki None)."""
    return Smena.objects.filter(dokon=dokon, holat='ochiq').order_by('-ochilgan').first()


def smena_och(dokon, sotuvchi, boshlangich=Decimal('0')):
    """Smena ochadi. Allaqachon ochiq bo'lsa — o'shani qaytaradi.
    DB constraint tufayli bir vaqtda ikkita ochiq smena bo'lmaydi."""
    mavjud = ochiq_smena(dokon)
    if mavjud:
        return mavjud, False
    if boshlangich is None or boshlangich < 0:
        boshlangich = Decimal('0')
    try:
        with transaction.atomic():
            smena = Smena.objects.create(
                dokon=dokon, sotuvchi=sotuvchi, boshlangich_naqd=boshlangich)
        return smena, True
    except IntegrityError:
        # Poyga — boshqa so'rov ochib ulgurdi
        return ochiq_smena(dokon), False


def smena_yop(dokon, real_naqd=None):
    """Ochiq smenani yopadi va yig'ma natijani (dict) qaytaradi.
    real_naqd berilsa naqd verka (kutilgan/farq) hisoblanadi. Ochiq smena
    bo'lmasa SavdoXato."""
    from .hisobot_service import _yig
    smena = ochiq_smena(dokon)
    if not smena:
        raise SavdoXato("Ochiq smena yo'q.", 400)

    yopilgan = timezone.now()
    # Shartli UPDATE: ikki marta bosilsa ham smena faqat bir marta yopiladi
    if not Smena.objects.filter(pk=smena.pk, holat='ochiq').update(holat='yopiq', yopilgan=yopilgan):
        raise SavdoXato("Smena allaqachon yopilgan.", 409)
    smena.holat = 'yopiq'
    smena.yopilgan = yopilgan

    data = _yig(dokon, smena.ochilgan, smena.yopilgan)

    if real_naqd is not None:
        if real_naqd < 0:
            real_naqd = Decimal('0')
        # Yashikdan chiqqan naqd: naqd chek qaytarishlari va qarz chekining (qisman to'langan qarzdan
        # ortib) kassadan berilgan qismi. Karta chekining puli kartaga qaytadi — yashikka tegmaydi.
        naqd_qaytarilgan = Qaytarish.objects.filter(
            dokon=dokon, chek__tolash_turi__in=('naqd', 'qarz'),
            yaratilgan__gte=smena.ochilgan, yaratilgan__lt=smena.yopilgan,
        ).aggregate(s=Sum('kassadan_summa'))['s'] or Decimal('0')
        # Smena davomida to'langan qarzlar ham kassa yashigiga naqd tushadi deb
        # hisoblanadi (qarz odatda naqd qaytariladi) — aks holda soxta "ortiqcha" chiqadi.
        qarz_naqd = QarzTolov.objects.filter(
            dokon=dokon, tolov_turi='naqd',
            sana__gte=smena.ochilgan, sana__lt=smena.yopilgan,
        ).aggregate(s=Sum('summa'))['s'] or Decimal('0')
        kutilgan = ((smena.boshlangich_naqd or Decimal('0'))
                    + (data['naqd'] or Decimal('0')) + qarz_naqd - naqd_qaytarilgan)
        smena.real_naqd = real_naqd
        smena.kutilgan_naqd = kutilgan
        smena.naqd_farq = real_naqd - kutilgan
        smena.save(update_fields=['real_naqd', 'kutilgan_naqd', 'naqd_farq'])

    return smena, data


def chek_topish(dokon, q):
    """Chekni raqami (#123 yoki 123) yoki UUID token bo'yicha topadi."""
    import uuid as _uuid
    q = (q or '').lstrip('#').strip()
    if q.isdigit():
        c = SavdoChek.objects.filter(dokon=dokon, id=int(q)).first()
        if c:
            return c
    try:
        return SavdoChek.objects.filter(dokon=dokon, token=_uuid.UUID(q)).first()
    except (ValueError, AttributeError, TypeError):
        return None


def qarz_tolash_yadro(dokon, qarz_id, summa=None, tolov_turi='naqd', qabul_qildi=None):
    """Qarzga to'lov qabul qiladi — QISMAN yoki TO'LIQ (summa=None -> qolganning hammasi).

    Atomik va qulf ostida: qolgan qarz kamayadi, tolangan_summa oshadi, QarzTolov yoziladi,
    kassa balansi oshadi. Qolgan 0 bo'lsa qarz yopiladi (to_langan=True).
    Qaytaradi: QarzTolov yoki None (qarz topilmadi / allaqachon to'langan).
    Noto'g'ri summa bo'lsa SavdoXato."""
    if not isinstance(tolov_turi, str) or tolov_turi not in ('naqd', 'karta'):
        tolov_turi = 'naqd'
    with transaction.atomic():
        qarz = (QarzDaftar.objects.select_for_update()
                .filter(id=butun_id(qarz_id), dokon=dokon, to_langan=False).first())
        if not qarz:
            return None
        qolgan = qarz.summa or Decimal('0')
        if summa is None:
            summa = qolgan
        try:
            summa = Decimal(str(summa)).quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError, TypeError):
            raise SavdoXato("Summa noto'g'ri", 400)
        if not summa.is_finite():
            raise SavdoXato("Summa noto'g'ri", 400)
        if summa <= 0:
            raise SavdoXato("To'lov summasi 0 dan katta bo'lishi kerak", 400)
        if summa > qolgan:
            raise SavdoXato(f"Qolgan qarz {_son(qolgan)} so'm — undan ko'p to'lab bo'lmaydi", 400)
        tolov = QarzTolov.objects.create(qarz=qarz, dokon=dokon, summa=summa,
                                         tolov_turi=tolov_turi, qabul_qildi=qabul_qildi)
        qarz.summa = qolgan - summa
        qarz.tolangan_summa = (qarz.tolangan_summa or Decimal('0')) + summa
        maydonlar = ['summa', 'tolangan_summa']
        if qarz.summa <= 0:
            qarz.summa = Decimal('0')
            qarz.to_langan = True
            qarz.to_langan_sana = timezone.now()
            maydonlar += ['to_langan', 'to_langan_sana']
        qarz.save(update_fields=maydonlar)
        Kassa.objects.get_or_create(dokon=dokon)
        Kassa.objects.filter(dokon=dokon).update(balans=F('balans') + summa)
    return tolov


def qaytarish_yarat(dokon, sotuvchi, chek, qatorlar, sabab='boshqa', izoh=''):
    """Chek bo'yicha tanlangan tovarlarni qaytaradi (refund).
    qatorlar: [{'cm_id':.., 'soni':..}, ...]. Tovar omborga qaytadi, pul kassadan
    (yoki to'lanmagan qarzdan) kamayadi. Qaytaradi: (qaytarish, jami_summa, kassadan)."""
    from .models import Qaytarish
    if not isinstance(sabab, str) or sabab not in dict(Qaytarish.SABAB):
        sabab = 'boshqa'
    izoh = str(izoh or '').strip()[:1000]
    # Tekshiruv ham, yozish ham BITTA tranzaksiyada va chek qulflangan holda:
    # bir vaqtda ikki qaytarish kelsa, ikkinchisi birinchisi tugashini kutadi va
    # yangilangan "qolgan" son bilan tekshiriladi (ortiqcha qaytarish yo'q).
    with transaction.atomic():
        chek = SavdoChek.objects.select_for_update().get(pk=chek.pk, dokon=dokon)
        return _qaytarish_ichki(dokon, sotuvchi, chek, qatorlar, sabab, izoh)


def _qaytarish_ichki(dokon, sotuvchi, chek, qatorlar, sabab, izoh):
    from .models import Qaytarish, QaytarishItem
    cm_map = {cm.id: cm for cm in chek.mahsulotlar.all()}

    # Avval cm_id bo'yicha sonlarni YIG'AMIZ — bitta so'rovda bir xil qator
    # ikki marta kelsa ham (takror), umumiy son bo'yicha tekshiriladi (over-refund yo'q).
    sonlar = {}
    for q in (qatorlar if isinstance(qatorlar, (list, tuple)) else []):
        if not isinstance(q, dict):
            continue
        cm = cm_map.get(butun_id(q.get('cm_id')))
        cid = cm.id if cm else None
        if not cm:
            continue
        birlik = cm.mahsulot.birlik if cm.mahsulot_id else 'dona'
        soni = _miqdor(q.get('soni', 0), birlik)
        if soni > 0:
            sonlar[cid] = sonlar.get(cid, Decimal('0')) + soni

    # Chegirmali chek (chegirma faqat qarz sotuvida): mijoz chek.jami ni to'lagan/qarz bo'lgan, tovar
    # narxlari yig'indisi esa chek.jami + chegirma. Qaytariladigan pul shu nisbatda kamayadi — aks holda
    # chegirma summasi kassadan "bekorga" chiqib ketardi (100 000 lik tovar, 80 000 lik chek -> 100 000 qaytarish).
    chek_jami = chek.jami or Decimal('0')
    yalpi = chek_jami + (chek.chegirma or Decimal('0'))
    nisbat = (chek_jami / yalpi) if (chek.chegirma or 0) > 0 and yalpi > 0 else None

    tanlangan = []
    jami_summa = Decimal('0')
    hammasi_qaytdi = True
    for cid, cm in cm_map.items():
        soni = sonlar.get(cid)
        qolgan = cm.qolgan_qaytarish
        if soni is None:
            hammasi_qaytdi = hammasi_qaytdi and qolgan <= 0
            continue
        birlik = cm.mahsulot.birlik if cm.mahsulot_id else 'dona'
        if soni > qolgan:
            raise SavdoXato(
                f"{cm.mahsulot_nomi}: {_son(soni)} {birlik} qaytarib bo'lmaydi "
                f"(mumkin: {_son(qolgan)} {birlik}).", 400)
        hammasi_qaytdi = hammasi_qaytdi and soni == qolgan
        satr_jami = cm.narx * soni
        if nisbat is not None:
            satr_jami = satr_jami * nisbat
        satr_jami = satr_jami.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        tanlangan.append((cm, soni, satr_jami))
        jami_summa += satr_jami

    if not tanlangan:
        raise SavdoXato("Kamida bitta mahsulot va sonini tanlang.", 400)

    # Jami qaytarishlar hech qachon chek summasidan oshmaydi; chek to'liq qaytarilganda yaxlitlash
    # qoldig'i (tiyin) ham shu qaytarishga qo'shiladi — chek aniq 0 ga yopiladi.
    oldin = chek.qaytarilgan_summa
    qolgan_pul = max(Decimal('0'), chek_jami - oldin)
    if jami_summa > qolgan_pul or (hammasi_qaytdi and nisbat is not None):
        farq = qolgan_pul - jami_summa
        jami_summa = qolgan_pul
        cm_, soni_, satr_ = tanlangan[-1]
        tanlangan[-1] = (cm_, soni_, max(Decimal('0'), satr_ + farq))

    # Qarz cheki: avval QOLGAN qarzdan ayiriladi; mijoz qarzning bir qismini to'lab
    # bo'lgan bo'lsa, ortib qolgan qism kassadan (naqd) qaytariladi.
    qarz = None
    qarzdan = Decimal('0')
    if chek.tolash_turi == 'qarz':
        qarz = QarzDaftar.objects.select_for_update().filter(dokon=dokon, chek=chek).first()
        if qarz and not qarz.to_langan:
            qarzdan = min(jami_summa, qarz.summa or Decimal('0'))
    kassadan_summa = jami_summa - qarzdan
    kassadan = kassadan_summa > 0

    with transaction.atomic():
        qaytarish = Qaytarish.objects.create(
            dokon=dokon, chek=chek, sotuvchi=sotuvchi,
            summa=jami_summa, sabab=sabab, izoh=izoh, kassadan=kassadan,
            kassadan_summa=max(kassadan_summa, Decimal('0')))
        for cm, soni, satr_jami in tanlangan:
            QaytarishItem.objects.create(
                qaytarish=qaytarish, chek_mahsulot=cm, mahsulot=cm.mahsulot,
                mahsulot_nomi=cm.mahsulot_nomi, soni=soni, narx=cm.narx, jami=satr_jami)
            if cm.mahsulot_id:
                Mahsulot.objects.filter(id=cm.mahsulot_id).update(soni=F('soni') + soni)
        if kassadan_summa > 0:
            Kassa.objects.get_or_create(dokon=dokon)
            Kassa.objects.filter(dokon=dokon).update(balans=F('balans') - kassadan_summa)
        if qarz is not None and qarzdan > 0:
            yangi = max(Decimal('0'), (qarz.summa or Decimal('0')) - qarzdan)
            qarz.summa = yangi
            if yangi == 0:
                qarz.to_langan = True
                qarz.to_langan_sana = timezone.now()
                qarz.save(update_fields=['summa', 'to_langan', 'to_langan_sana'])
            else:
                qarz.save(update_fields=['summa'])
    return qaytarish, jami_summa, kassadan


def chek_buyurtmadan(buyurtma, sotuvchi=None, tolash_turi='naqd'):
    """Olib ketilgan mijoz buyurtmasi uchun SAVDO CHEKI yaratadi (daromad + kassa).

    MUHIM: ombor buyurtma yaratilganda ALLAQACHON rezervlangan (kamaytirilgan) —
    shu yerda QAYTA kamaytirilmaydi (ikki marta kamayib ketmasligi uchun).
    Shu tufayli onlayn buyurtma ham hisobot/kassaга tushadi."""
    dokon = buyurtma.dokon
    jami = buyurtma.jami or Decimal('0')
    if tolash_turi not in ('naqd', 'karta', 'qarz'):
        tolash_turi = 'naqd'
    to_langan = jami if tolash_turi != 'qarz' else Decimal('0')
    with transaction.atomic():
        chek = SavdoChek.objects.create(
            dokon=dokon, sotuvchi=sotuvchi, jami=jami,
            to_langan=to_langan, tolash_turi=tolash_turi,
        )
        for it in buyurtma.itemlar.all():
            SavdoChekMahsulot.objects.create(
                chek=chek, mahsulot=it.mahsulot, mahsulot_nomi=it.mahsulot_nomi,
                ikpu=(it.mahsulot.ikpu if it.mahsulot_id else '') or '',
                sotib_olish_narxi=(it.mahsulot.sotib_olish_narxi if it.mahsulot_id else Decimal('0')) or Decimal('0'),
                soni=it.soni, narx=it.narx, jami=it.narx * it.soni,
            )
        if tolash_turi != 'qarz':
            Kassa.objects.get_or_create(dokon=dokon)
            Kassa.objects.filter(dokon=dokon).update(balans=F('balans') + to_langan)
    return chek


def karta_maydonlari(tolash_turi, karta_usul, terminal_ref):
    """Karta to'lovi usuli (pos/softpos/qr) va terminal chekidagi raqam (RRN) — faqat karta chekida."""
    if tolash_turi != 'karta':
        return {'karta_usul': '', 'terminal_ref': ''}
    import re
    usul = karta_usul if karta_usul in ('pos', 'softpos', 'qr') else ''
    ref = re.sub(r'[^0-9A-Za-z-]', '', str(terminal_ref or ''))[:32]
    return {'karta_usul': usul, 'terminal_ref': ref}


def savdo_yarat(dokon, sotuvchi, mahsulotlar_data, tolash_turi='naqd',
                chegirma=Decimal('0'), berilgan=Decimal('0'),
                mijoz_ism='', mijoz_telefon='', qaytarish_sana=None,
                oflayn=False, client_uuid=None, vaqt=None, karta_usul='', terminal_ref=''):
    """Bitta sotuvni ATOMIK yaratadi. mahsulotlar_data: [{'id':.., 'soni':..}, ...].

    Muvaffaqiyatda SavdoChek qaytaradi; xatoda SavdoXato ko'taradi.
    DIQQAT: ochiq smena borligini chaqiruvchi tekshirishi kerak.

    oflayn=True — internet yo'q paytda kassada BO'LIB O'TGAN sotuv (tovar mijozga berilgan):
    ombor yetmasa ham rad etilmaydi (qoldiq minusga tushadi — egasi kirim qiladi),
    client_uuid bo'yicha takror yuborilsa — mavjud chek qaytadi (idempotent), vaqt — qurilmadagi vaqt."""
    if client_uuid:
        bor = SavdoChek.objects.filter(dokon=dokon, client_uuid=client_uuid).first()
        if bor:
            return bor
    if not isinstance(tolash_turi, str) or tolash_turi not in ('naqd', 'karta', 'qarz'):
        tolash_turi = 'naqd'
    if not mahsulotlar_data or not isinstance(mahsulotlar_data, (list, tuple)):
        raise SavdoXato('Mahsulot tanlang', 400)
    if len(mahsulotlar_data) > 500:
        raise SavdoXato("Bitta chekda 500 tadan ko'p qator bo'lmaydi", 400)
    mijoz_ism = str(mijoz_ism or '').strip()[:200]
    mijoz_telefon = str(mijoz_telefon or '').strip()[:20]
    # Qarzni qaytarish sanasi: 'YYYY-MM-DD'. Noto'g'ri bo'lsa — onlayn sotuvda xato; oflayn sotuv allaqachon
    # bo'lib o'tgan (tovar berilgan), shuning uchun u sanasiz yoziladi.
    if qaytarish_sana in (None, ''):
        qaytarish_sana = None
    elif not hasattr(qaytarish_sana, 'year'):
        from datetime import date as _date
        try:
            qaytarish_sana = _date.fromisoformat(str(qaytarish_sana).strip()[:10])
        except ValueError:
            if not oflayn:
                raise SavdoXato("Qarzni qaytarish sanasi noto'g'ri (masalan: 2026-12-31)", 400)
            qaytarish_sana = None

    # Naqd va karta uchun chegirma yo'q (faqat qarzda)
    if tolash_turi != 'qarz':
        chegirma = Decimal('0')

    jami = Decimal('0')
    chek_items = []
    for item in mahsulotlar_data:
        try:
            mahsulot = Mahsulot.objects.get(id=butun_id(item['id']), dokon=dokon)
            soni = _miqdor(item['soni'], mahsulot.birlik)
        except Mahsulot.DoesNotExist:
            raise SavdoXato("Mahsulot topilmadi", 404)
        except (KeyError, TypeError, ValueError, OverflowError):
            raise SavdoXato("Mahsulot ma'lumoti noto'g'ri", 400)
        if soni <= 0:
            raise SavdoXato("Mahsulot soni 0 dan katta bo'lishi kerak", 400)
        if not oflayn and not mahsulot.faol:
            raise SavdoXato(f"{mahsulot.nomi} sotuvdan olingan (faol emas)", 400)
        if not oflayn and mahsulot.muddati_otgan:
            raise SavdoXato(f"{mahsulot.nomi}: yaroqlilik muddati tugagan — sotib bo'lmaydi!", 400)
        if not oflayn and mahsulot.soni < soni:
            raise SavdoXato(f"{mahsulot.nomi} yetarli emas (qoldi: {_son(mahsulot.soni)})", 400)
        narx = mahsulot.narx
        # Har qator tiyingacha yaxlitlanadi (0.333 kg x 12 999.99): chek jami = qatorlar yig'indisi,
        # xotiradagi qiymat bazadagi bilan bir xil (QR summasi bilan solishtirish adashmaydi)
        satr = (narx * soni).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        jami += satr
        chek_items.append((mahsulot, soni, narx, satr))

    # Chegirma 0..jami oralig'ida: manfiy chegirma qarzni sun'iy oshirmasin,
    # ortiqcha chegirma esa manfiy chek yaratmasin.
    chegirma = min(max(Decimal('0'), chegirma or Decimal('0')), jami)
    jami_chegirmali = max(Decimal('0'), jami - chegirma)
    to_langan = jami_chegirmali if tolash_turi != 'qarz' else Decimal('0')
    qaytim = (max(Decimal('0'), berilgan - jami_chegirmali)
              if tolash_turi == 'naqd' and berilgan > jami_chegirmali else Decimal('0'))

    try:
        with transaction.atomic():
            chek = SavdoChek.objects.create(
                dokon=dokon, sotuvchi=sotuvchi, jami=jami_chegirmali,
                chegirma=chegirma, to_langan=to_langan, qaytim=qaytim,
                tolash_turi=tolash_turi, client_uuid=client_uuid or None, oflayn=oflayn,
                **karta_maydonlari(tolash_turi, karta_usul, terminal_ref),
            )
            if vaqt:
                SavdoChek.objects.filter(id=chek.id).update(yaratilgan=vaqt)
                chek.yaratilgan = vaqt
            for mahsulot, soni, narx, satr in chek_items:
                if oflayn:
                    # Tovar allaqachon berilgan — ombor shartsiz kamayadi (minus bo'lishi mumkin)
                    Mahsulot.objects.filter(id=mahsulot.id).update(soni=F('soni') - soni)
                else:
                    kamaydi = Mahsulot.objects.filter(
                        id=mahsulot.id, soni__gte=soni
                    ).update(soni=F('soni') - soni)
                    if not kamaydi:
                        raise _OmborYetarliEmas(mahsulot.nomi)
                SavdoChekMahsulot.objects.create(
                    chek=chek, mahsulot=mahsulot, mahsulot_nomi=mahsulot.nomi,
                    ikpu=mahsulot.ikpu or '',
                    sotib_olish_narxi=mahsulot.sotib_olish_narxi or Decimal('0'),
                    soni=soni, narx=narx, jami=satr,
                )
            if tolash_turi != 'qarz':
                Kassa.objects.get_or_create(dokon=dokon)
                Kassa.objects.filter(dokon=dokon).update(balans=F('balans') + to_langan)
            else:
                QarzDaftar.objects.create(
                    dokon=dokon, qarzdor=qarzdor_top_yoki_yarat(dokon, mijoz_ism, mijoz_telefon),
                    mijoz_ism=mijoz_ism or "Noma'lum",
                    mijoz_telefon=mijoz_telefon, qaytarish_sana=qaytarish_sana,
                    chek=chek, summa=jami_chegirmali,
                )
    except _OmborYetarliEmas as e:
        raise SavdoXato(
            f"{e.nomi} yetarli emas — tovar boshqa mijozga sotilgan bo'lishi mumkin. "
            f"Savatni yangilang.", 409)
    return chek



# ─── Qarzdor (doimiy nasiyachi) ──────────────────────────────────────────────

def qarzdor_top_yoki_yarat(dokon, ism, telefon=''):
    """Telefon bo'lsa — telefon bo'yicha (oxirgi 9 raqam), bo'lmasa — aynan shu ism bo'yicha.
    'Karim' va 'Karimjon' bitta raqam bilan yozilsa — bitta qarzdor bo'ladi."""
    from .models import Qarzdor, telefon_kalit
    ism = (ism or "Noma'lum").strip()[:200] or "Noma'lum"
    k = telefon_kalit(telefon)
    if k:
        q = Qarzdor.objects.filter(dokon=dokon, telefon_kalit=k).first()
        if q:
            return q
        try:
            with transaction.atomic():
                return Qarzdor.objects.create(dokon=dokon, ism=ism, telefon=str(telefon)[:20])
        except IntegrityError:
            return Qarzdor.objects.get(dokon=dokon, telefon_kalit=k)
    q = Qarzdor.objects.filter(dokon=dokon, telefon_kalit='', ism__iexact=ism).first()
    return q or Qarzdor.objects.create(dokon=dokon, ism=ism)


def qarzdor_tolash(dokon, qarzdor_id, summa=None, tolov_turi='naqd', qabul_qildi=None):
    """Qarzdorning UMUMIY qarziga to'lov: eng eski qarz chekidan boshlab yopiladi.
    summa=None — hammasi. Qaytaradi: (to'langan_jami, yopilgan_cheklar_soni, qolgan)."""
    from .models import Qarzdor
    qd = Qarzdor.objects.filter(id=qarzdor_id, dokon=dokon).first()
    if not qd:
        raise SavdoXato("Qarzdor topilmadi", 404)
    ochiq = QarzDaftar.objects.filter(dokon=dokon, qarzdor=qd, to_langan=False).order_by('yaratilgan', 'id')
    qolgan_jami = sum((q.summa for q in ochiq), Decimal('0'))
    if qolgan_jami <= 0:
        raise SavdoXato("Bu mijozda qarz yo'q", 400)
    if summa in (None, ''):
        summa = qolgan_jami
    try:
        summa = Decimal(str(summa).replace(' ', '').replace(',', '.')).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError, TypeError):
        raise SavdoXato("Summa noto'g'ri", 400)
    if not summa.is_finite() or summa <= 0:
        raise SavdoXato("Summa noto'g'ri", 400)
    if summa > qolgan_jami:
        raise SavdoXato(f"Jami qarz {_son(qolgan_jami)} so'm — undan ko'p to'lab bo'lmaydi", 400)
    tolandi, yopildi = Decimal('0'), 0
    with transaction.atomic():
        for q in ochiq:
            if summa - tolandi <= 0:
                break
            ulush = min(q.summa, summa - tolandi)
            t = qarz_tolash_yadro(dokon, q.id, summa=ulush, tolov_turi=tolov_turi, qabul_qildi=qabul_qildi)
            if t:
                tolandi += t.summa
                if t.qarz.to_langan:
                    yopildi += 1
    return tolandi, yopildi, qolgan_jami - tolandi

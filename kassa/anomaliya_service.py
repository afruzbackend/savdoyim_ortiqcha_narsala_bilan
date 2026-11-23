# -*- coding: utf-8 -*-
"""Bepul "AI agent" — qoidalar asosidagi anomaliya aniqlash.
LLM/pul kerak emas: mavjud ma'lumotni tekshirib, muammolarni topadi.
Dashboardда ko'rsatiladi va Telegram botга yuboriladi.
"""
from datetime import timedelta
from django.utils import timezone
from django.db.models import Sum
from users.sana import kun_boshi, kun_oxiri


def _minus_matn(minus):
    nomlar = ', '.join(f"{m.nomi} ({m.soni.normalize():f})" for m in minus[:3])
    qoshimcha = f" va yana {len(minus) - 3} ta" if len(minus) > 3 else ""
    return (f"{len(minus)} ta mahsulot omborda minusda: {nomlar}{qoshimcha} — "
            "kirimni yozing yoki inventarizatsiya qiling")


def minus_ombor_xabari(dokon):
    """Oflayn sinxrondan keyin: minusga tushgan tovar bo'lsa do'kon egasiga bildirishnoma (kuniga bir marta)."""
    from mahsulot.models import Mahsulot
    from users.models import Bildirishnoma
    minus = list(Mahsulot.objects.filter(dokon=dokon, soni__lt=0).order_by('soni')[:20])
    if not minus:
        return None
    egasi = dokon.foydalanuvchi
    bugun = timezone.localdate()
    if Bildirishnoma.objects.filter(foydalanuvchi=egasi, matn__contains='omborda minusda',
                                    yaratilgan__gte=kun_boshi(bugun), yaratilgan__lt=kun_oxiri(bugun)).exists():
        return None
    return Bildirishnoma.yubor(egasi, ('Oflayn savdo: ' + _minus_matn(minus))[:255], havola='/product/inventarizatsiya/')


def anomaliyalar(dokon):
    """Do'kon uchun ogohlantirishlar ro'yxatini qaytaradi.
    Har biri: {'daraja': 'red|orange|blue', 'ikon': emoji, 'matn': str}."""
    from mahsulot.models import Mahsulot
    from kassa.models import QarzDaftar, SavdoChekMahsulot

    natija = []
    hozir = timezone.now()
    mahsulotlar = list(Mahsulot.objects.filter(dokon=dokon))

    # 0) Ombor minusda — oflayn sotuvda javondagi tovar tizimdagidan ko'p sotilgan (kirim yozilmagan yoki xato)
    minus = [m for m in mahsulotlar if m.soni < 0]
    if minus:
        natija.append({'daraja': 'red', 'ikon': '⚠️', 'matn': _minus_matn(minus)})

    # 1) Tugagan (0 dona)
    tugagan = [m for m in mahsulotlar if m.soni == 0 and m.faol]
    if tugagan:
        nomlar = ', '.join(m.nomi for m in tugagan[:3])
        qoshimcha = f" va yana {len(tugagan) - 3} ta" if len(tugagan) > 3 else ""
        natija.append({'daraja': 'red', 'ikon': '🔴',
                       'matn': f"{len(tugagan)} ta mahsulot tugagan: {nomlar}{qoshimcha}"})

    # 2) Kam qolgan (minimumdan past, lekin 0 emas)
    kam = [m for m in mahsulotlar if 0 < m.soni <= m.minimum_son]
    if kam:
        nomlar = ', '.join(f"{m.nomi} ({format(m.soni.normalize(), 'f')} {m.birlik})" for m in kam[:3])
        qoshimcha = f" va yana {len(kam) - 3} ta" if len(kam) > 3 else ""
        natija.append({'daraja': 'orange', 'ikon': '🟠',
                       'matn': f"{len(kam)} ta mahsulot kam qoldi: {nomlar}{qoshimcha}"})

    # 3) Muddati o'tgan
    otgan = [m for m in mahsulotlar if m.muddati_otgan]
    if otgan:
        nomlar = ', '.join(m.nomi for m in otgan[:3])
        natija.append({'daraja': 'red', 'ikon': '⛔',
                       'matn': f"{len(otgan)} ta mahsulotning muddati o'tgan — sotib bo'lmaydi: {nomlar}"})

    # 4) Muddati tez tugayapti (7 kun)
    tugayapti = [m for m in mahsulotlar if m.muddati_tugayapti]
    if tugayapti:
        nomlar = ', '.join(m.nomi for m in tugayapti[:3])
        natija.append({'daraja': 'orange', 'ikon': '⏳',
                       'matn': f"{len(tugayapti)} ta mahsulot muddati 7 kunda tugaydi: {nomlar}"})

    # 5) To'lanmagan qarz (jami katta bo'lsa)
    qarz = QarzDaftar.objects.filter(dokon=dokon, to_langan=False).aggregate(
        s=Sum('summa'))['s'] or 0
    qarz_soni = QarzDaftar.objects.filter(dokon=dokon, to_langan=False).count()
    if qarz and qarz >= 500000:  # 500 ming so'mdan oshsa
        natija.append({'daraja': 'orange', 'ikon': '📋',
                       'matn': f"To'lanmagan qarz: {int(qarz):,} so'm ({qarz_soni} ta mijoz)".replace(',', ' ')})

    # 6) O'lik mahsulot — 30 kunda umuman sotilmagan (zaxira bor)
    oy_oldin = hozir - timedelta(days=30)
    sotilgan_ids = set(SavdoChekMahsulot.objects.filter(
        chek__dokon=dokon, chek__yaratilgan__gte=oy_oldin, mahsulot__isnull=False
    ).values_list('mahsulot_id', flat=True))
    # Yangi qo'shilgan (30 kundan yosh) tovar "o'lik" emas — unda sotilish uchun vaqt bo'lmagan
    olik = [m for m in mahsulotlar if m.soni > 0 and m.faol and m.id not in sotilgan_ids
            and (getattr(m, 'yaratilgan', None) is None or m.yaratilgan < oy_oldin)]
    if len(olik) >= 3:  # kamida 3 ta bo'lsa xabar beramiz
        natija.append({'daraja': 'blue', 'ikon': '💤',
                       'matn': f"{len(olik)} ta mahsulot 30 kunda umuman sotilmadi (o'lik zaxira)"})

    return natija


def anomaliya_matn(dokon):
    """Telegram bot uchun matnli hisobot (yoki None — muammo yo'q)."""
    lst = anomaliyalar(dokon)
    if not lst:
        return None
    import html
    q = [f"🤖 <b>Ogohlantirish — {html.escape(dokon.dokon_nomi, quote=False)}</b>", ""]
    for a in lst:
        # matn ichida mahsulot nomlari (erkin matn) bor — Telegram HTML uchun ekranlanadi
        q.append(f"{a['ikon']} {html.escape(a['matn'], quote=False)}")
    q.append("\n💡 Tavsiya: 🔴/⛔ belgililariga zudlik bilan e'tibor bering.")
    return "\n".join(q)

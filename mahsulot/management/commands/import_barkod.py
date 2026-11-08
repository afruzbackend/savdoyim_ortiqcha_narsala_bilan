# -*- coding: utf-8 -*-
"""Open Food Facts'dan O'zbekiston (478...) barkodlari uchun TAKLIF fayli. Bazaga YOZMAYDI.

Manba: world.openfoodfacts.org — ochiq baza, ODbL litsenziyasi (manba "Biz haqimizda" sahifasida ko'rsatilgan).
Natija — barkodlar/taklif_off.csv (narxbozor taklifi bilan bir xil ustunlar: ... holat; asl_nomi).

    python manage.py import_barkod                    # taklif faylini yig'ish
    python manage.py barkodlar --yukla --fayl barkodlar/taklif_off.csv
    python manage.py barkodlar --saqla                # bazani barkodlar.csv ga

Faqat bazaga_mos kodlar (478 + nazorat raqami + qora ro'yxatda yo'q) olinadi — chet el barkodlari
umumiy bazaga tushmaydi (2026-11 da 400+ chet el kodi aynan shunday kirib qolgan edi).
"""
import csv
import time
from pathlib import Path

import requests
from django.core.management.base import BaseCommand

from mahsulot.barkod_baza import (FAYL, PAPKA, TAKLIF_USTUNLAR, bazaga_mos, qatorlarni_oqi, taklif_qatori)
from mahsulot.models import BarkodKatalog

OFF_URL = 'https://world.openfoodfacts.org/api/v2/search'   # eski cgi/search.pl tez-tez 503 beradi
HEADERS = {'User-Agent': 'Savdoyim/1.0 (barkod katalogi taklifi)'}
MAYDONLAR = 'code,product_name,product_name_uz,product_name_ru,product_name_en,brands,quantity,categories_tags'


def off_nomi(p):
    """O'zbekcha nom afzal; brend nomda bo'lmasa — boshiga ('365 kun Plombir')."""
    nomi = next((str(p.get(k) or '').strip() for k in ('product_name_uz', 'product_name', 'product_name_ru',
                                                         'product_name_en') if str(p.get(k) or '').strip()), '')
    brend = str(p.get('brands') or '').split(',')[0].strip()
    if brend and nomi and brend.lower() not in nomi.lower() and len(brend) <= 30:
        nomi = f'{brend} {nomi}'
    miqdor = str(p.get('quantity') or '').strip()
    return f'{nomi}, {miqdor}' if nomi and miqdor else nomi


class Command(BaseCommand):
    help = "Open Food Facts'dan 478... barkodlar uchun taklif CSV fayli (bazaga yozmaydi)"

    def add_arguments(self, parser):
        parser.add_argument('--sahifa', type=int, default=40, help="Eng ko'pi bilan nechta sahifa (100 tadan)")
        parser.add_argument('--davlat', default='Uzbekistan', help="OFF countries tegi")
        parser.add_argument('--kutish', type=float, default=7.0,
                            help="Sahifalar orasida kutish (OFF qidiruv API: daqiqasiga 10 so'rov)")
        parser.add_argument('--fayl', default=str(PAPKA / 'taklif_off.csv'), help="Natija fayli")

    def handle(self, *args, **o):
        from mahsulot.views import _off_kategoriya
        chiqish = Path(o['fayl'])
        bazada = set(BarkodKatalog.objects.values_list('barkod', flat=True))
        faylda = {d['barkod'] for d in qatorlarni_oqi(FAYL.name, FAYL.read_bytes())} if FAYL.exists() else set()
        oldin = set()
        if chiqish.exists():
            with open(chiqish, encoding='utf-8-sig', newline='') as f:
                oldin = {r['barkod'] for r in csv.DictReader(f, delimiter=';') if r.get('barkod')}
        korilgan = bazada | faylda | oldin
        yangi_fayl = not chiqish.exists()
        chiqish.parent.mkdir(parents=True, exist_ok=True)
        tayyor = tekshir = begona = bor = 0
        with open(chiqish, 'a', encoding='utf-8-sig' if yangi_fayl else 'utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=TAKLIF_USTUNLAR, delimiter=';')
            if yangi_fayl:
                w.writeheader()
            sahifalar_soni = o['sahifa']
            for sahifa in range(1, o['sahifa'] + 1):
                if sahifa > sahifalar_soni:
                    break
                mahsulotlar = None
                for urinish in range(4):          # OFF band bo'lsa (429/503) — kutib qayta urinamiz
                    try:
                        r = requests.get(OFF_URL, headers=HEADERS, timeout=40, params={
                            'countries_tags_en': o['davlat'].lower(), 'fields': MAYDONLAR,
                            'page_size': 100, 'page': sahifa})
                        if r.status_code in (429, 502, 503, 504):
                            time.sleep(o['kutish'] * (urinish + 2))
                            continue
                        r.raise_for_status()
                        javob = r.json()
                        mahsulotlar = javob.get('products', [])
                        sahifalar_soni = min(sahifalar_soni, int(javob.get('page_count') or sahifalar_soni))
                        break
                    except (requests.RequestException, ValueError) as e:
                        self.stderr.write(f"  sahifa {sahifa}: {type(e).__name__}, qayta urinish")
                        time.sleep(o['kutish'] * (urinish + 1))
                if mahsulotlar is None:
                    self.stderr.write(f"  sahifa {sahifa}: o'qilmadi — keyingi ishga tushirishda olinadi")
                    continue
                if not mahsulotlar:
                    break
                for p in mahsulotlar:
                    kod = str(p.get('code') or '').strip()
                    if not bazaga_mos(kod):
                        begona += 1
                        continue
                    if kod in korilgan:
                        bor += 1
                        continue
                    q = taklif_qatori(kod, off_nomi(p), _off_kategoriya(p))
                    if not q:
                        continue
                    korilgan.add(kod)
                    w.writerow(q)
                    f.flush()
                    if q['holat'] == 'tayyor':
                        tayyor += 1
                    else:
                        tekshir += 1
                self.stdout.write(f"  sahifa {sahifa}: {len(mahsulotlar)} ta (yangi: {tayyor + tekshir})")
                time.sleep(o['kutish'])
        self.stdout.write(self.style.SUCCESS(
            f"Tugadi: {tayyor} ta tayyor, {tekshir} ta tekshirish kerak; allaqachon bor: {bor}; "
            f"O'zbekiston kodi emas (olinmadi): {begona}. Fayl: {chiqish}"))

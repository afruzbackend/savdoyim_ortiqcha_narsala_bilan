# -*- coding: utf-8 -*-
"""NarxBozor ochiq EAN sahifalaridan O'zbekiston (478...) barkodlari uchun TAKLIF fayli.

Bazaga YOZMAYDI. Natija — barkodlar/taklif_narxbozor.csv (Excel'da ochiladi):
    barkod; nomi; hajm; birlik; kategoriya; rasm; holat; asl_nomi
`holat` = "tayyor" yoki "tekshir: <sabab>". Admin faylni ko'rib, keraksiz qatorlarni o'chiradi/tuzatadi, keyin:

    python manage.py import_narxbozor_barkod                 # taklif faylini yig'ish (uzilsa — qayta ishga tushiring)
    python manage.py barkodlar --yukla --fayl barkodlar/taklif_narxbozor.csv
    python manage.py barkodlar --saqla                       # bazani barkodlar.csv ga (deploy'da yo'qolmasin)

Manba: https://narxbozor.uz/sitemap-uz.xml -> /ean/<kod>/ (lotincha sahifa; robots.txt ruxsat beradi).
Saytni yuklamaslik uchun: 2 ta parallel so'rov, har biridan keyin kutish.
"""
import csv
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
from django.core.management.base import BaseCommand

from mahsulot.barkod_baza import (FAYL, PAPKA, TAKLIF_USTUNLAR as USTUNLAR, bazaga_mos, qatorlarni_oqi,
                                  taklif_qatori)
from mahsulot.models import BarkodKatalog

SITEMAP = 'https://narxbozor.uz/sitemap-uz.xml'
EAN_URL = 'https://narxbozor.uz/ean/{}/'
HEADERS = {'User-Agent': 'Savdoyim/1.0 (barkod katalogi taklifi)'}
URL_RE = re.compile(r'https://narxbozor\.uz/ean/(478\d{10})/')
TITLE_RE = re.compile(r'<title>(.*?)</title>', re.I | re.S)


class Command(BaseCommand):
    help = "NarxBozordan 478... barkodlar uchun taklif CSV fayli (bazaga yozmaydi)"

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=0, help="Eng ko'pi bilan nechta sahifa (0 — hammasi)")
        parser.add_argument('--kutish', type=float, default=0.5, help="Har so'rovdan keyin kutish, soniya")
        parser.add_argument('--ishchi', type=int, default=2, help="Parallel so'rovlar (1–4)")
        parser.add_argument('--fayl', default=str(PAPKA / 'taklif_narxbozor.csv'), help="Natija fayli")
        parser.add_argument('--qayta', action='store_true',
                            help="Saytga murojaat qilmay, fayldagi asl_nomi'dan nom/hajm/kategoriyani qayta hisoblash")

    def _qayta(self, chiqish):
        with open(chiqish, encoding='utf-8-sig', newline='') as f:
            eski = list(csv.DictReader(f, delimiter=';'))
        # Filtr tashlagan qator fayldan O'CHIRILMAYDI — "tashlandi" deb belgilanadi (yuklanmaydi, lekin keyin
        # qoidalar o'zgarsa asl_nomi'dan qayta baholanadi)
        yangi = [taklif_qatori(r['barkod'], r.get('asl_nomi') or r['nomi'])
                 or dict(r, holat='tashlandi: dori yoki yaroqsiz nom') for r in eski]
        yangi.sort(key=lambda q: (q['holat'] != 'tayyor', q['kategoriya'] or 'zzz', q['nomi'].lower()))
        with open(chiqish, 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, fieldnames=USTUNLAR, delimiter=';')
            w.writeheader()
            w.writerows(yangi)
        tayyor = sum(q['holat'] == 'tayyor' for q in yangi)
        self.stdout.write(self.style.SUCCESS(
            f"Qayta hisoblandi: {len(yangi)} ta ({tayyor} tayyor, {len(yangi) - tayyor} tekshirish kerak). Fayl: {chiqish}"))

    def handle(self, *args, **o):
        chiqish = Path(o['fayl'])
        if o['qayta']:
            if not chiqish.exists():
                self.stderr.write(self.style.ERROR(f"Fayl yo'q: {chiqish}"))
                return
            return self._qayta(chiqish)
        try:
            resp = requests.get(SITEMAP, headers=HEADERS, timeout=60)
            resp.raise_for_status()
        except requests.RequestException as exc:
            self.stderr.write(self.style.ERROR(f'Sitemap olinmadi: {exc}'))
            return

        kodlar = list(dict.fromkeys(k for k in URL_RE.findall(resp.text) if bazaga_mos(k)))
        bazada = set(BarkodKatalog.objects.values_list('barkod', flat=True))
        faylda = {d['barkod'] for d in qatorlarni_oqi(FAYL.name, FAYL.read_bytes())} if FAYL.exists() else set()
        oldin = set()
        if chiqish.exists():                       # uzilgan ishni davom ettirish
            with open(chiqish, encoding='utf-8-sig', newline='') as f:
                oldin = {r['barkod'] for r in csv.DictReader(f, delimiter=';') if r.get('barkod')}
        kerak = [k for k in kodlar if k not in bazada and k not in faylda and k not in oldin]
        if o['limit']:
            kerak = kerak[:o['limit']]
        self.stdout.write(f"Sitemap: {len(kodlar)} ta 478-kod · bazada/faylda bor: "
                          f"{len(set(kodlar) & (bazada | faylda))} · oldin yig'ilgan: {len(oldin & set(kodlar))} · "
                          f"endi olinadi: {len(kerak)}")
        if not kerak:
            return

        kutish = max(0.2, o['kutish'])
        sessiya = threading.local()

        def ol(kod):
            if not hasattr(sessiya, 's'):
                sessiya.s = requests.Session()
                sessiya.s.headers.update(HEADERS)
            for urinish in range(2):
                try:
                    r = sessiya.s.get(EAN_URL.format(kod), timeout=15)
                    if r.status_code == 404:
                        return kod, None
                    r.raise_for_status()
                    m = TITLE_RE.search(r.text)
                    return kod, (m.group(1) if m else '')
                except requests.RequestException:
                    time.sleep(2 * (urinish + 1))
                finally:
                    time.sleep(kutish)
            return kod, False                      # tarmoq xatosi — keyingi ishga tushirishda qayta urinadi

        yangi_fayl = not chiqish.exists()
        chiqish.parent.mkdir(parents=True, exist_ok=True)
        tayyor = tekshir = tashlandi = xato = 0
        with open(chiqish, 'a', encoding='utf-8-sig' if yangi_fayl else 'utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=USTUNLAR, delimiter=';')
            if yangi_fayl:
                w.writeheader()
            with ThreadPoolExecutor(max_workers=min(4, max(1, o['ishchi']))) as pool:
                for i, kelajak in enumerate(as_completed([pool.submit(ol, k) for k in kerak]), 1):
                    kod, sarlavha = kelajak.result()
                    if sarlavha is False:
                        xato += 1
                        continue
                    q = taklif_qatori(kod, sarlavha or '')
                    if not q:
                        tashlandi += 1
                        continue
                    w.writerow(q)
                    f.flush()                      # uzilsa ham yozilgani saqlanadi
                    if q['holat'] == 'tayyor':
                        tayyor += 1
                    else:
                        tekshir += 1
                    if i % 100 == 0:
                        self.stdout.write(f"  {i}/{len(kerak)}")

        self.stdout.write(self.style.SUCCESS(
            f"Tugadi: {tayyor} ta tayyor, {tekshir} ta tekshirish kerak, {tashlandi} ta yaroqsiz nom, "
            f"{xato} ta tarmoq xatosi (qayta ishga tushirsangiz — ular olinadi). Fayl: {chiqish}"))
        self.stdout.write("Keyingi qadam: faylni ko'rib chiqing, keyin "
                          f"`python manage.py barkodlar --yukla --fayl {chiqish}`")

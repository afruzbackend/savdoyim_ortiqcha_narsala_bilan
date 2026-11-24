# -*- coding: utf-8 -*-
"""Avval yuklangan (siqilmagan JPEG/PNG) rasmlarni bir martalik WebP'ga siqish.

    python manage.py rasmlarni_siq --sinov   # nima o'zgarishini ko'rsatadi, hech narsa yozmaydi
    python manage.py rasmlarni_siq           # siqadi, bazadagi yo'lni yangilaydi, eski faylni o'chiradi

Bir xil fayl bir nechta yozuvda bo'lsa (do'kon mahsuloti barkod katalogi rasmini ulashgan) —
hammasida yangi yo'lga almashtiriladi. Qayta ishga tushirsa bo'ladi: .webp lar o'tkazib yuboriladi.
"""
import os

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import models, transaction

from users.fayl_tozalash import fayl_maydonlari
from users.image_utils import OLCHAMLAR, STANDART, _siq


class Command(BaseCommand):
    help = "Eski rasmlarni WebP'ga siqadi (diskdagi joy va trafikni kamaytiradi)"

    def add_arguments(self, parser):
        parser.add_argument('--sinov', action='store_true', help="Faqat ko'rsatish, o'zgartirmaslik")

    def handle(self, *args, **opts):
        sinov = opts['sinov']
        rasm_maydonlari = [(m, f) for m, f in fayl_maydonlari()
                           if isinstance(m._meta.get_field(f), models.ImageField)]
        nomlar = set()
        for m, f in rasm_maydonlari:
            nomlar.update(n for n in m._default_manager.exclude(**{f: ''}).exclude(**{f'{f}__isnull': True})
                          .values_list(f, flat=True).distinct() if n)

        storage = rasm_maydonlari[0][0]._meta.get_field(rasm_maydonlari[0][1]).storage if rasm_maydonlari else None
        oldin = keyin = soni = xato = 0
        for nom in sorted(nomlar):
            if nom.lower().endswith('.webp') or not storage.exists(nom):
                continue
            papka = nom.split('/', 1)[0]
            max_tomon, sifat = OLCHAMLAR.get(papka, STANDART)
            try:
                with storage.open(nom, 'rb') as fh:
                    eski_hajm = storage.size(nom)
                    data = _siq(fh, max_tomon, sifat)
            except Exception as e:
                xato += 1
                self.stderr.write(f"  ✗ {nom}: {e}")
                continue
            if len(data) >= eski_hajm:
                continue                     # allaqachon kichik — tegmaymiz
            soni += 1
            oldin += eski_hajm
            keyin += len(data)
            self.stdout.write(f"  {nom}: {eski_hajm // 1024} KB -> {len(data) // 1024} KB")
            if sinov:
                continue
            yangi = storage.save(os.path.splitext(nom)[0] + '.webp', ContentFile(data))
            with transaction.atomic():
                for m, f in rasm_maydonlari:
                    # .update() — signal yo'q, fayl_tozalash eski faylni o'chirib yubormaydi
                    m._default_manager.filter(**{f: nom}).update(**{f: yangi})
            storage.delete(nom)

        mb = lambda b: b / 1024 / 1024  # noqa: E731
        self.stdout.write(self.style.SUCCESS(
            f"{'[SINOV] ' if sinov else ''}{soni} ta rasm: {mb(oldin):.1f} MB -> {mb(keyin):.1f} MB"
            f" (tejaldi {mb(oldin - keyin):.1f} MB){f', xato: {xato}' if xato else ''}"))

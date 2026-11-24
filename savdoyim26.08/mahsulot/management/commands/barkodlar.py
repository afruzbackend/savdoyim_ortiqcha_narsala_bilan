# -*- coding: utf-8 -*-
"""Barkod bazasi fayli (barkodlar/barkodlar.csv) bilan ishlash.

    python manage.py barkodlar --yukla            # fayl -> baza (yangi + bo'sh maydonlar)
    python manage.py barkodlar --yukla --ustidan  # fayldagi qiymatlar bazadagini almashtiradi
    python manage.py barkodlar --saqla            # baza -> fayl (+ rasmlar barkodlar/rasmlar/ ga)
    python manage.py barkodlar --tozala           # sinov/yaroqsiz barkodlarni o'chiradi, fayldagi tuzatishni qo'llaydi
"""
from django.core.management.base import BaseCommand, CommandError

from mahsulot import barkod_baza


class Command(BaseCommand):
    help = "Barkodlar faylini bazaga yuklash yoki bazani faylga saqlash"

    def add_arguments(self, parser):
        g = parser.add_mutually_exclusive_group(required=True)
        g.add_argument('--yukla', action='store_true', help="Fayldan bazaga")
        g.add_argument('--saqla', action='store_true', help="Bazadan faylga")
        g.add_argument('--tozala', action='store_true',
                       help="Yaroqsiz (sinov, nazorat raqami xato, ichki 2x) barkodlarni o'chirish")
        parser.add_argument('--ustidan', action='store_true', help="Yuklashda mavjud qiymatlarni almashtirish")
        parser.add_argument('--fayl', default=str(barkod_baza.FAYL), help="CSV yoki XLSX fayl yo'li")

    def handle(self, *args, **o):
        if o['saqla']:
            n = barkod_baza.faylga_yoz(o['fayl'])
            self.stdout.write(self.style.SUCCESS(f"{n} ta barkod faylga yozildi: {o['fayl']}"))
            return
        try:
            with open(o['fayl'], 'rb') as f:
                qatorlar = barkod_baza.qatorlarni_oqi(o['fayl'], f.read())
        except FileNotFoundError:
            raise CommandError(f"Fayl topilmadi: {o['fayl']}")
        except ValueError as e:
            raise CommandError(str(e))
        if o['tozala']:
            n = barkod_baza.tozala(qatorlar)
            self.stdout.write(self.style.SUCCESS(
                f"{n['ochirildi']} ta yaroqsiz barkod o'chirildi, {n['tuzatildi']} ta yozuv tuzatildi."))
            return
        n = barkod_baza.bazaga_yukla(qatorlar, ustidan=o['ustidan'])
        self.stdout.write(self.style.SUCCESS(
            f"Fayldan {len(qatorlar)} qator o'qildi: {n['qoshildi']} ta yangi, {n['yangilandi']} ta mavjud."))

# -*- coding: utf-8 -*-
"""MEDIA papkasidagi hech bir yozuvga tegishli bo'lmagan (yetim) fayllarni topadi va o'chiradi.

    python manage.py media_tozala            # faqat ko'rsatadi (hech narsa o'chirmaydi)
    python manage.py media_tozala --ochir    # o'chiradi

Faqat `--yosh` kundan eski fayllarga tegiladi (standart 1 kun): hozir yuklanayotgan fayl
yozuv saqlanguncha yetim ko'rinishi mumkin.
"""
import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from users.fayl_tozalash import fayl_maydonlari


class Command(BaseCommand):
    help = "MEDIA'dagi yetim fayllarni topish/o'chirish"

    def add_arguments(self, parser):
        parser.add_argument('--ochir', action='store_true', help="Topilganlarni o'chirish")
        parser.add_argument('--yosh', type=float, default=1.0, help="Shundan eski fayllar (kun)")

    def handle(self, *args, **opts):
        ildiz = str(settings.MEDIA_ROOT)
        if not os.path.isdir(ildiz):
            self.stdout.write("MEDIA papkasi yo'q — tozalanadigan narsa yo'q.")
            return
        ishlatilgan = set()
        for m, f in fayl_maydonlari():
            ishlatilgan.update(n for n in m._default_manager.exclude(**{f: ''}).exclude(**{f + '__isnull': True})
                               .values_list(f, flat=True))
        chegara = time.time() - opts['yosh'] * 86400
        yetim, hajm = [], 0
        for papka, _, fayllar in os.walk(ildiz):
            for nom in fayllar:
                yol = os.path.join(papka, nom)
                nisbiy = os.path.relpath(yol, ildiz).replace(os.sep, '/')
                if nisbiy in ishlatilgan or os.path.getmtime(yol) > chegara:
                    continue
                yetim.append(yol)
                hajm += os.path.getsize(yol)
        mb = hajm / 1024 / 1024
        if not yetim:
            self.stdout.write(self.style.SUCCESS("Yetim fayl yo'q."))
            return
        if not opts['ochir']:
            for y in yetim[:50]:
                self.stdout.write('  ' + os.path.relpath(y, ildiz))
            self.stdout.write(f"{len(yetim)} ta yetim fayl ({mb:.1f} MB). O'chirish uchun: --ochir")
            return
        for y in yetim:
            try:
                os.remove(y)
            except OSError:
                pass
        self.stdout.write(self.style.SUCCESS(f"{len(yetim)} ta yetim fayl o'chirildi ({mb:.1f} MB bo'shadi)."))

# -*- coding: utf-8 -*-
"""Muddati o'tgan nasiya bo'yicha kunlik eslatma.

    python manage.py nasiya_eslatma

Do'kon egasiga: "X distribyutorga Y so'm qarzingiz muddati o'tdi" (sayt + Telegram).
Distribyutorga: muddati o'tgan do'konlar ro'yxati (sayt). systemd timer har kuni ishga tushiradi.
"""
import html

from django.core.management.base import BaseCommand

from users.models import Bildirishnoma, TelegramLink
from yetkazib_beruvchi.models import NasiyaShart
from yetkazib_beruvchi.services import qarz_holati


def _pul(x):
    return f"{x:,.0f}".replace(',', ' ')


class Command(BaseCommand):
    help = "Muddati o'tgan distribyutor nasiyasi bo'yicha eslatma yuboradi"

    def handle(self, *args, **opts):
        from kassa.views import _telegramga_yubor
        dist_xulosa = {}
        n = 0
        for sh in NasiyaShart.objects.filter(kun__gt=0).select_related(
                'distribyutor__foydalanuvchi', 'dokon__foydalanuvchi'):
            h = qarz_holati(sh.distribyutor, sh.dokon)
            if h['muddati_otgan'] <= 0:
                continue
            n += 1
            matn = (f"{sh.distribyutor.kompaniya_nomi}: {_pul(h['muddati_otgan'])} so'm qarzingiz "
                    f"muddati o'tdi (jami qarz {_pul(h['qarz'])}).")
            try:
                Bildirishnoma.yubor(sh.dokon.foydalanuvchi, matn[:255], havola='/order/distribyutor-hisob/')
                link = TelegramLink.objects.filter(foydalanuvchi=sh.dokon.foydalanuvchi).first()
                if link:
                    _telegramga_yubor(link.chat_id, "⏰ <b>Nasiya eslatmasi</b>\n" + html.escape(matn, quote=False))
            except Exception:
                pass
            dist_xulosa.setdefault(sh.distribyutor, []).append((sh.dokon.dokon_nomi, h['muddati_otgan']))
        for d, royxat in dist_xulosa.items():
            jami = sum(x[1] for x in royxat)
            try:
                Bildirishnoma.yubor(d.foydalanuvchi,
                                    f"Muddati o'tgan qarz: {len(royxat)} ta do'kon, {_pul(jami)} so'm"[:255],
                                    havola='/distribyutor/hisob/')
            except Exception:
                pass
        self.stdout.write(f"[OK] {n} ta muddati o'tgan nasiya bo'yicha eslatma yuborildi")

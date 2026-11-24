"""Obuna to'lovlarini yakunlash va muddati tugayotgan obunalarni bog'langan kartadan (Payme) uzaytirish.

Serverda har soatda systemd taymer ishga tushiradi (deploy/systemd/savdoyim-obuna.timer).
  1) Kutilayotgan TezCheck to'lovlari holati so'raladi (webhook kelmagan / mijoz brauzerni yopgan bo'lsa ham
     to'langan obuna uzayadi).
  2) Javobi yo'qolgan karta to'lovlari Payme'dan so'rab yakunlanadi (pul yechilgan bo'lsa obuna uzayadi).
  3) Kartadan avto-yechish: har obunaga kuniga ko'pi bilan 1 urinish, ketma-ket 3 ta muvaffaqiyatsizdan keyin to'xtaydi.
"""
from django.core.management.base import BaseCommand

from obuna import payme
from obuna.services import (avto_yechish_bajar, karta_kutilayotganlarni_tekshir, kutilayotganlarni_tekshir,
                            tolov_ulanganmi)


class Command(BaseCommand):
    help = "Kutilayotgan obuna to'lovlarini yakunlash va obunani kartadan avtomatik uzaytirish."

    def handle(self, *args, **options):
        if tolov_ulanganmi():
            tolandi = kutilayotganlarni_tekshir(cheklov=500)
            self.stdout.write(f"Kutilayotgan TezCheck to'lovlari: {tolandi} tasi tasdiqlandi.")
        if not payme.ulanganmi():
            self.stdout.write("Payme Subscribe ulanmagan (PAYME_SUBSCRIBE_ID/KALIT) — avto-yechish o'tkazib yuborildi.")
            return
        aniqlandi = karta_kutilayotganlarni_tekshir(cheklov=200)
        self.stdout.write(f"Natijasi noma'lum karta to'lovlari: {aniqlandi} tasi tasdiqlandi.")
        yechildi, xato = avto_yechish_bajar()
        self.stdout.write(f"Obuna avto-yechish: {yechildi} ta muvaffaqiyatli, {xato} ta xato.")

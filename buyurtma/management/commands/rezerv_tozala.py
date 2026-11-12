"""Muddati o'tgan (REZERV_SOAT dan ko'p olib ketilmagan) mijoz buyurtmalarini bekor qilib, rezervni omborga qaytaradi.

Oldin bu faqat yangi buyurtma kelganda ishlardi — do'konga uzoq buyurtma kelmasa, tovar "band" bo'lib turaverardi.
Serverda har soatda systemd taymer ishga tushiradi (deploy/systemd/savdoyim-obuna.service).
"""
from django.core.management.base import BaseCommand

from buyurtma.services import OrderService


class Command(BaseCommand):
    help = "Muddati o'tgan mijoz buyurtmalari rezervini bo'shatish."

    def handle(self, *args, **options):
        jami = 0
        for _ in range(50):                 # har chaqiruv 200 tagacha; ko'pi bilan 10 000
            soni = OrderService.eskilarni_bekor_qil()
            jami += soni
            if soni < 200:
                break
        self.stdout.write(f"Muddati o'tgan buyurtmalar bekor qilindi: {jami} ta.")

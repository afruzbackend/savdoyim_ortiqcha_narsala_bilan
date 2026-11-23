"""Bepul obuna promokodlarini yaratadi (serverda ham shu buyruq bilan — kodlar migratsiyada saqlanmaydi).

    python manage.py promokod_yarat --soni 50 --oylar 1
    python manage.py promokod_yarat --soni 20 --oylar 3 --muddat 2027-06-30 --izoh "Startap tanlovi" --fayl /root/kodlar.txt

Kod ko'rinishi: SV-XXXXXXXXXX (10 belgi, 32 harfli alifbo ≈ 10^15 variant). Prefiksdan necha oylik ekanini
bilib bo'lmaydi. Kodlar ekranga (yoki --fayl ga) chiqadi — faylni git'ga qo'shmang.
"""
import datetime
import secrets

from django.core.management.base import BaseCommand, CommandError

from obuna.models import Promokod

ALIFBO = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'   # O/0, I/1 yo'q — qog'ozdan o'qishda adashilmasin


def yangi_kod():
    return 'SV-' + ''.join(secrets.choice(ALIFBO) for _ in range(10))


class Command(BaseCommand):
    help = "Bepul obuna promokodlarini yaratadi"

    def add_arguments(self, parser):
        parser.add_argument('--soni', type=int, default=10)
        parser.add_argument('--oylar', type=int, choices=[1, 3], default=1)
        parser.add_argument('--muddat', help="Amal qilish muddati (YYYY-MM-DD), ixtiyoriy")
        parser.add_argument('--izoh', default='')
        parser.add_argument('--fayl', help="Kodlarni shu faylga ham yozish (git'dan tashqarida saqlang)")

    def handle(self, *args, soni, oylar, muddat, izoh, fayl, **opts):
        if not 1 <= soni <= 1000:
            raise CommandError("--soni 1..1000 oralig'ida bo'lsin")
        amal = None
        if muddat:
            try:
                amal = datetime.date.fromisoformat(muddat)
            except ValueError:
                raise CommandError("--muddat YYYY-MM-DD ko'rinishida bo'lsin")
        kodlar = []
        while len(kodlar) < soni:
            kod = yangi_kod()
            if kod in kodlar or Promokod.objects.filter(kod=kod).exists():
                continue
            kodlar.append(kod)
        Promokod.objects.bulk_create([Promokod(kod=k, oylar=oylar, amal_muddati=amal, izoh=izoh[:200])
                                      for k in kodlar])
        matn = '\n'.join(kodlar)
        if fayl:
            with open(fayl, 'a', encoding='utf-8') as f:
                f.write(f"# {oylar} oylik, {soni} ta, {datetime.date.today()}{f' · {izoh}' if izoh else ''}\n{matn}\n")
            self.stdout.write(self.style.SUCCESS(f"{soni} ta {oylar} oylik promokod yaratildi -> {fayl}"))
        else:
            self.stdout.write(matn)
            self.stdout.write(self.style.SUCCESS(f"{soni} ta {oylar} oylik promokod yaratildi."))

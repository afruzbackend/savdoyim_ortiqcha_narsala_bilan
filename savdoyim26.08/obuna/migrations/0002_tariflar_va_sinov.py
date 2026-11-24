"""Boshlang'ich 3 ta tarif va mavjud do'konlarga 30 kunlik sinov muddati.
Narx va cheklovlarni keyin admin paneldan o'zgartirish mumkin."""
from datetime import timedelta
from decimal import Decimal

from django.db import migrations
from django.utils import timezone

TARIFLAR = [
    dict(kod='start', nomi='Start', narx=Decimal('99000'), max_sotuvchi=1, max_mahsulot=1000, ai=False,
         mashhur=False, tartib=1,
         tavsif="Kassa, ombor va qarz daftari\nHisobotlar va Telegram bot\nDistribyutorga buyurtma\n"
                "Mijozlar uchun onlayn vitrina"),
    dict(kod='biznes', nomi='Biznes', narx=Decimal('299000'), max_sotuvchi=5, max_mahsulot=10000, ai=False,
         mashhur=True, tartib=2,
         tavsif="Start tarifidagi hammasi\nKo'proq sotuvchi va mahsulot"),
    dict(kod='pro', nomi='Pro', narx=Decimal('499000'), max_sotuvchi=0, max_mahsulot=0, ai=True,
         mashhur=False, tartib=3,
         tavsif="Biznes tarifidagi hammasi\nCheklovsiz sotuvchi va mahsulot"),
]


def oldinga(apps, schema_editor):
    Tarif = apps.get_model('obuna', 'Tarif')
    Obuna = apps.get_model('obuna', 'Obuna')
    Dokon = apps.get_model('users', 'DokonEgasiProfil')
    for t in TARIFLAR:
        Tarif.objects.get_or_create(kod=t['kod'], defaults=t)
    tugash = timezone.now() + timedelta(days=30)
    bor = set(Obuna.objects.values_list('dokon_id', flat=True))
    Obuna.objects.bulk_create([Obuna(dokon_id=d, tugash=tugash)
                               for d in Dokon.objects.exclude(id__in=bor).values_list('id', flat=True)])


class Migration(migrations.Migration):
    dependencies = [('obuna', '0001_initial')]
    operations = [migrations.RunPython(oldinga, migrations.RunPython.noop)]

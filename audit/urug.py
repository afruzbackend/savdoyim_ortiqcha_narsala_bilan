"""Brauzer sinovi uchun vaqtinchalik audit bazasiga (5433-port) namunaviy ma'lumot yozadi.
Faqat AUDIT_HAQIQIY_BAZA=1 va DB_PORT=5433 bo'lganda ishlaydi — dev/prod bazaga tegmaydi."""
import os
import sys

assert os.environ.get('DB_PORT') == '5433' and os.environ.get('DB_NAME') == 'savdoyim_audit', "faqat audit bazasi"
os.environ['AUDIT_HAQIQIY_BAZA'] = '1'
os.environ['AUDIT_DB'] = 'postgres'
import muhit
from users.models import CustomUser

if CustomUser.objects.filter(username='demo_egasi').exists():
    print("urug' allaqachon bor")
    sys.exit(0)
A = muhit.olam('Demo')
B = muhit.olam('Boshqa')
# Obuna: demo do'kon egasi tarif tanlash oynasidan o'tgan (kassa va hisobotni ko'rish uchun); "Boshqa" — tanlamagan
from django.utils import timezone
from obuna.models import Tarif
from obuna.services import obuna_ol
ob = obuna_ol(A['dokon'])
ob.tarif = Tarif.objects.filter(faol=True).order_by('-narx').first()
ob.boshlandi = timezone.now()
ob.save()
print("tayyor:", CustomUser.objects.count(), "foydalanuvchi")

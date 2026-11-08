# -*- coding: utf-8 -*-
"""Har bir rol uchun SINOV akkauntlari (faqat lokal kompyuter, DEBUG=True).

    python manage.py test_akkauntlar

Akkauntlar `test.` bilan boshlanadi; haqiqiy foydalanuvchilarga tegilmaydi. Har ishga
tushirilganda parollar yangilanadi va TEST_AKKAUNTLAR.txt fayliga yoziladi (git'ga tushmaydi).
Do'kon, kassir, distribyutor, zavod, haydovchi va mijoz bir-biriga bog'lanadi; do'konga
dona va kg (tarozi, PLU) mahsulotlar, distribyutor va zavodga katalog qo'shiladi.
"""
import secrets
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from mahsulot.models import Kategoriya, Mahsulot
from users.models import (CustomUser, DistribyutorProfil, DokonEgasiProfil, MijozProfil,
                          SotuvchiProfil, YetkazibBeruvchiProfil, ZavodProfil)
from yetkazib_beruvchi.models import YetkazuvchiSorov

FAYL = Path(settings.BASE_DIR) / 'TEST_AKKAUNTLAR.txt'
_ALIFBO = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'

AKKAUNTLAR = [
    # username, rol, ism, izoh
    ('test.admin', None, 'Admin', "Admin panel (/ADMIN_URL), barcha ma'lumotlar"),
    ('test.dokon', 'dokon_egasi', 'Dilshod', "Do'kon egasi — kassa, ombor, hisobot, distribyutorga buyurtma"),
    ('test.kassir', 'sotuvchi', 'Kamola', "Kassir — test.dokon do'konida (tasdiqlangan)"),
    ('test.distribyutor', 'distribyutor', 'Doniyor', "Distribyutor — katalog, jo'natma, do'konlar qarzi"),
    ('test.zavod', 'zavod', 'Zafar', "Zavod — distribyutorlardan buyurtma, katalog"),
    ('test.haydovchi', 'yetkazib_beruvchi', 'Hasan', "Yetkazib beruvchi — test.distribyutor haydovchisi"),
    ('test.mijoz', 'mijoz', 'Malika', "Mijoz — do'konlardan buyurtma"),
]

DOKON_MAHSULOTLAR = [
    # nomi, kategoriya, birlik, narx, tannarx, soni, barkod
    ('Coca-Cola 1.5 L', 'ichimliklar', 'dona', 14000, 11500, 48, '5449000000439'),
    ('Non (patir)', 'non', 'dona', 5000, 3800, 30, ''),
    ('Sut 2.5% 1 L', 'sut', 'dona', 12000, 9800, 24, '4780000000011'),
    ('Shakar', 'un_yorma', 'kg', 13500, 11800, '25.500', ''),
    ('Guruch (Lazer)', 'un_yorma', 'kg', 21000, 18000, '40.250', ''),
    ('Pomidor', 'meva_sabzavot', 'kg', 16000, 12000, '18.750', ''),
    ('Mol go\'shti', 'gosht', 'kg', 120000, 98000, '7.400', ''),
]

DISTRIBYUTOR_KATALOG = [
    ('Coca-Cola 1.5 L (blok 6 ta)', 'ichimliklar', 'blok', 66000, 6, 120, '5449000000439'),
    ('Fanta 1 L (blok 12 ta)', 'ichimliklar', 'blok', 108000, 12, 80, '5449000011527'),
    ('Sprite 0.5 L (dona)', 'ichimliklar', 'dona', 6500, 1, 600, '5449000014535'),
]

ZAVOD_KATALOG = [
    ('Mineral suv 1.5 L (blok 6 ta)', 'ichimliklar', 'blok', 21000, 6, 2000, '4780000310150'),
    ('Mineral suv 0.5 L (blok 12 ta)', 'ichimliklar', 'blok', 30000, 12, 3000, '4780000310051'),
]


def _parol():
    return ''.join(secrets.choice(_ALIFBO) for _ in range(10))


class Command(BaseCommand):
    help = "Har bir rol uchun sinov akkauntlari (faqat lokal, DEBUG=True)"

    def add_arguments(self, parser):
        parser.add_argument('--majburan', action='store_true',
                            help="DEBUG=False bo'lsa ham yaratish (serverda ISHLATMANG)")

    def handle(self, *args, **opts):
        if not settings.DEBUG and not opts['majburan']:
            raise CommandError("Faqat lokal kompyuterda (DEBUG=True). Serverda sinov akkaunti ochilmaydi.")

        with transaction.atomic():
            parollar = {}
            userlar = {}
            for username, rol, ism, _ in AKKAUNTLAR:
                u, _ = CustomUser.objects.get_or_create(username=username)
                u.first_name = ism
                u.rol = rol
                u.tasdiqlangan = True
                u.is_active = True
                u.is_staff = u.is_superuser = rol is None
                u.telefon = '+99890' + str(1000000 + len(parollar))
                parollar[username] = _parol()
                u.set_password(parollar[username])
                u.save()
                userlar[username] = u

            dokon, _ = DokonEgasiProfil.objects.update_or_create(
                foydalanuvchi=userlar['test.dokon'],
                defaults={'dokon_nomi': "Test Market", 'manzil': "Toshkent, Chilonzor 9-kvartal",
                          'soliq_raqami': '301234567', 'latitude': 41.2856, 'longitude': 69.2044})
            SotuvchiProfil.objects.update_or_create(
                foydalanuvchi=userlar['test.kassir'],
                defaults={'dokon': dokon, 'sorov_holati': 'tasdiqlangan'})
            dist, _ = DistribyutorProfil.objects.update_or_create(
                foydalanuvchi=userlar['test.distribyutor'],
                defaults={'kompaniya_nomi': "Test Distribyutor", 'mchj_nomi': 'TEST DISTRIBUTION MCHJ',
                          'soliq_raqami': '302345678', 'mahsulot_turi': 'Ichimliklar',
                          'manzil': "Toshkent, Sergeli"})
            zavod, _ = ZavodProfil.objects.update_or_create(
                foydalanuvchi=userlar['test.zavod'],
                defaults={'kompaniya_nomi': "Test Zavod", 'soliq_raqami': '303456789',
                          'mahsulot_turi': 'Mineral suv', 'manzil': "Toshkent viloyati, Chirchiq",
                          'telefon': '+998901112233'})
            haydovchi, _ = YetkazibBeruvchiProfil.objects.update_or_create(
                foydalanuvchi=userlar['test.haydovchi'],
                defaults={'distribyutor': dist, 'mashina_turi': 'Damas', 'mashina_raqami': '01 T 777 TT'})
            YetkazuvchiSorov.objects.update_or_create(
                yetkazuvchi=haydovchi, distribyutor=dist, defaults={'holat': 'qabul_qilindi'})
            MijozProfil.objects.update_or_create(
                foydalanuvchi=userlar['test.mijoz'], defaults={'latitude': 41.2860, 'longitude': 69.2050})

            kat = {k.nomi: k for k in Kategoriya.objects.all()}
            for nomi, k, birlik, narx, tannarx, soni, barkod in DOKON_MAHSULOTLAR:
                Mahsulot.objects.update_or_create(
                    dokon=dokon, nomi=nomi,
                    defaults={'kategoriya': kat.get(k), 'birlik': birlik, 'narx': narx,
                              'sotib_olish_narxi': tannarx, 'soni': Decimal(str(soni)),
                              'barkod': barkod or None, 'faol': True})
            for nomi, k, birlik, narx, qadoq, soni, barkod in DISTRIBYUTOR_KATALOG:
                Mahsulot.objects.update_or_create(
                    distribyutor=dist, dokon=None, nomi=nomi,
                    defaults={'kategoriya': kat.get(k), 'birlik': birlik, 'narx': narx, 'barkod': barkod,
                              'qadoqdagi_soni': qadoq, 'soni': soni, 'faol': True})
            for nomi, k, birlik, narx, qadoq, soni, barkod in ZAVOD_KATALOG:
                Mahsulot.objects.update_or_create(
                    zavod=zavod, dokon=None, distribyutor=None, nomi=nomi,
                    defaults={'kategoriya': kat.get(k), 'birlik': birlik, 'narx': narx, 'barkod': barkod,
                              'qadoqdagi_soni': qadoq, 'soni': soni, 'faol': True})

        admin_url = '/' + settings.ADMIN_URL
        qatorlar = [
            "SAVDOYIM — SINOV AKKAUNTLARI (faqat shu kompyuter uchun; git'ga tushmaydi)",
            "Qayta yaratish / parollarni yangilash:  python manage.py test_akkauntlar",
            "Kirish: http://127.0.0.1:8000/user/login/",
            "",
        ]
        for username, rol, ism, izoh in AKKAUNTLAR:
            qatorlar.append(f"{username:<20} parol: {parollar[username]:<12} — {izoh}")
        qatorlar += ["", f"Admin panel: http://127.0.0.1:8000{admin_url}"]
        FAYL.write_text('\n'.join(qatorlar) + '\n', encoding='utf-8')
        self.stdout.write(self.style.SUCCESS(
            f"{len(AKKAUNTLAR)} ta sinov akkaunti tayyor. Login va parollar: {FAYL}"))

# -*- coding: utf-8 -*-
"""Soliq hisoboti: baza — sof savdo (qaytarishlar ayriladi), faqat o'z do'koni, faqat do'kon egasi."""
from decimal import Decimal

from django.test import TestCase

from kassa.models import Qaytarish, SavdoChek
from users.models import CustomUser, DokonEgasiProfil, SotuvchiProfil
from .models import SoliqSozlama


class SoliqTest(TestCase):

    def setUp(self):
        self.egasi = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi', tasdiqlangan=True)
        self.dokon = DokonEgasiProfil.objects.create(foydalanuvchi=self.egasi, dokon_nomi='D')
        boshqa_egasi = CustomUser.objects.create_user('boshqa', password='x', rol='dokon_egasi')
        self.boshqa = DokonEgasiProfil.objects.create(foydalanuvchi=boshqa_egasi, dokon_nomi='B')
        chek = SavdoChek.objects.create(dokon=self.dokon, jami=Decimal('100000'), to_langan=Decimal('100000'))
        Qaytarish.objects.create(dokon=self.dokon, chek=chek, summa=Decimal('20000'), kassadan_summa=Decimal('20000'))
        SavdoChek.objects.create(dokon=self.boshqa, jami=Decimal('999000'), to_langan=Decimal('999000'))

    def test_baza_sof_savdo_va_faqat_oz_dokoni(self):
        self.client.force_login(self.egasi)
        d = self.client.get('/tax/soliq/api/').json()
        self.assertEqual(d['stavka'], 12.0)
        for davr in ('kunlik', 'haftalik', 'oylik', 'yillik'):
            self.assertEqual(d[davr], {'savdo': 80000.0, 'soliq': 9600.0}, davr)     # 100 000 − 20 000; 12 %

    def test_stavka_ozgarsa_soliq_ham_ozgaradi(self):
        SoliqSozlama.objects.create(dokon=self.dokon, stavka=4.0)
        self.client.force_login(self.egasi)
        self.assertEqual(self.client.get('/tax/soliq/api/').json()['kunlik']['soliq'], 3200.0)

    def test_sahifa_ochiladi(self):
        self.client.force_login(self.egasi)
        r = self.client.get('/tax/soliq/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['kunlik']['savdo'], 80000.0)

    def test_sotuvchi_va_mehmon_kora_olmaydi(self):
        self.assertEqual(self.client.get('/tax/soliq/api/').status_code, 302)        # login'ga
        kassir = CustomUser.objects.create_user('kassir', password='x', rol='sotuvchi', tasdiqlangan=True)
        SotuvchiProfil.objects.create(foydalanuvchi=kassir, dokon=self.dokon, sorov_holati='tasdiqlangan')
        self.client.force_login(kassir)
        self.assertEqual(self.client.get('/tax/soliq/api/').status_code, 403)
        self.assertEqual(self.client.get('/tax/soliq/').status_code, 302)

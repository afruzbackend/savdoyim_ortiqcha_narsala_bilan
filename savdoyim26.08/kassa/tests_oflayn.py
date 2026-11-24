# -*- coding: utf-8 -*-
"""Oflayn kassa: internet yo'q paytdagi sotuvlarni serverga sinxronlash."""
import json
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil
from .models import Kassa, QarzDaftar, SavdoChek, Smena


class OflaynSinxTest(TestCase):

    def setUp(self):
        self.u = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi')
        self.d = DokonEgasiProfil.objects.create(foydalanuvchi=self.u, dokon_nomi='D')
        self.smena = Smena.objects.create(dokon=self.d, sotuvchi=self.u, holat='ochiq', boshlangich_naqd=Decimal('0'))
        # Smena 5 soat oldin ochilgan (ochilgan — auto_now_add, shuning uchun update bilan)
        Smena.objects.filter(id=self.smena.id).update(ochilgan=timezone.now() - timedelta(hours=5))
        self.non = Mahsulot.objects.create(dokon=self.d, nomi='Non', narx=Decimal('3000'), soni=Decimal('2'))
        self.client.force_login(self.u)

    def _sinx(self, sotuvlar):
        return self.client.post('/checkout/kassa/oflayn-sinx/', json.dumps({'sotuvlar': sotuvlar}),
                                content_type='application/json')

    def _sotuv(self, uid, soni=3, **kw):
        s = {'uuid': uid, 'vaqt': (timezone.now() - timedelta(hours=2)).isoformat(), 'tolash_turi': 'naqd',
             'mahsulotlar': [{'id': self.non.id, 'soni': str(soni)}]}
        s.update(kw)
        return s

    def test_sinx_takrorsiz_va_ombor_minusga_tushadi(self):
        r = self._sinx([self._sotuv('aaaaaaaa-1111')])
        self.assertEqual(r.json()['natijalar']['aaaaaaaa-1111'], 'ok')
        # internet qaytib, qurilma yana yuborsa — ikkinchi chek yaratilmaydi
        r = self._sinx([self._sotuv('aaaaaaaa-1111')])
        self.assertIn(r.json()['natijalar']['aaaaaaaa-1111'], ('ok', 'takror'))
        self.assertEqual(SavdoChek.objects.filter(dokon=self.d).count(), 1)
        self.non.refresh_from_db()
        self.assertEqual(self.non.soni, Decimal('-1'))     # 2 bor edi, 3 sotildi — rad etilmadi
        chek = SavdoChek.objects.get()
        self.assertTrue(chek.oflayn)
        self.assertLess(chek.yaratilgan, timezone.now() - timedelta(hours=1))   # qurilmadagi vaqt
        self.assertEqual(Kassa.objects.get(dokon=self.d).balans, Decimal('9000'))

    def test_qarz_va_begona_mahsulot(self):
        boshqa = DokonEgasiProfil.objects.create(
            foydalanuvchi=CustomUser.objects.create_user('b', password='x', rol='dokon_egasi'), dokon_nomi='B')
        begona = Mahsulot.objects.create(dokon=boshqa, nomi='X', narx=Decimal('1'), soni=Decimal('9'))
        r = self._sinx([
            self._sotuv('qarz-uuid-0001', tolash_turi='qarz', mijoz_ism='Karim aka', mijoz_telefon='901234567'),
            {'uuid': 'begona-uuid-01', 'tolash_turi': 'naqd', 'mahsulotlar': [{'id': begona.id, 'soni': '1'}]},
        ])
        n = r.json()['natijalar']
        self.assertEqual(n['qarz-uuid-0001'], 'ok')
        self.assertNotIn(n['begona-uuid-01'], ('ok', 'takror'))   # boshqa do'kon tovari — rad
        self.assertEqual(QarzDaftar.objects.get().mijoz_ism, 'Karim aka')
        begona.refresh_from_db()
        self.assertEqual(begona.soni, Decimal('9'))

    def test_kelajakdagi_vaqt_server_vaqtiga_almashadi(self):
        self._sinx([self._sotuv('kelajak-uuid-1', vaqt=(timezone.now() + timedelta(days=3)).isoformat())])
        self.assertLess(SavdoChek.objects.get().yaratilgan, timezone.now() + timedelta(minutes=1))

    def test_smena_yopiq_bolsa_yozilmaydi(self):
        Smena.objects.filter(id=self.smena.id).update(holat='yopiq', yopilgan=timezone.now())
        r = self._sinx([self._sotuv('yopiq-uuid-001')])
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()['smena_yopiq'])
        self.assertFalse(SavdoChek.objects.filter(dokon=self.d).exists())
        self.non.refresh_from_db()
        self.assertEqual(self.non.soni, Decimal('2'))                 # ombor o'zgarmadi

    def test_smenadan_oldingi_vaqt_server_vaqtiga_almashadi(self):
        """Sotuvni eski sanaga yozib, joriy smena verkasidan chetda qoldirib bo'lmaydi."""
        self._sinx([self._sotuv('eski-uuid-0001', soni=1, vaqt=(timezone.now() - timedelta(days=29)).isoformat())])
        chek = SavdoChek.objects.get()
        self.assertGreater(chek.yaratilgan, timezone.now() - timedelta(minutes=1))
        self.smena.refresh_from_db()
        self.assertGreaterEqual(chek.yaratilgan, self.smena.ochilgan)

    def test_kassa_sahifasida_oflayn_katalog(self):
        r = self.client.get('/checkout/kassa/')
        self.assertContains(r, 'id="oflKatalog"')
        self.assertContains(r, 'oflayn-sinx')
        sw = self.client.get('/sw.js').content.decode()
        self.assertIn('savdoyim-kassa', sw)


class MinusOmborTest(OflaynSinxTest):
    """Oflayn sotuv omborni minusga tushirsa — egasiga bildirishnoma (kuniga bir marta) va bosh sahifada ogohlantirish."""

    def test_minus_ombor_ogohlantirishi(self):
        from .anomaliya_service import anomaliyalar
        self._sinx([self._sotuv('minus-uuid-0001')])                 # 2 bor edi, 3 sotildi -> -1
        xabarlar = self.u.bildirishnomalar.filter(matn__contains='omborda minusda')
        self.assertEqual(xabarlar.count(), 1)
        self.assertIn('Non (-1)', xabarlar.get().matn)
        self._sinx([self._sotuv('minus-uuid-0002', soni=1)])         # yana sinxron — takror xabar yo'q
        self.assertEqual(xabarlar.count(), 1)
        ogoh = [a['matn'] for a in anomaliyalar(self.d)]
        self.assertTrue(any('omborda minusda' in m for m in ogoh))
        self.assertFalse(any('tugagan' in m for m in ogoh))           # minus "tugagan" deb ikki marta chiqmaydi

    def test_ombor_yetarli_bolsa_xabar_yoq(self):
        self._sinx([self._sotuv('yetarli-uuid-01', soni=1)])
        self.assertFalse(self.u.bildirishnomalar.filter(matn__contains='omborda minusda').exists())

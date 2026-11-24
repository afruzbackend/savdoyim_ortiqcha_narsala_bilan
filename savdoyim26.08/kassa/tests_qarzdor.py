# -*- coding: utf-8 -*-
"""Qarz daftar mijoz bo'yicha: Qarzdor kartochkasi, umumiy to'lov (FIFO)."""
import json
from decimal import Decimal

from django.test import TestCase

from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil
from .models import Qarzdor, QarzDaftar, QarzTolov, Smena
from .savdo_service import savdo_yarat


class QarzdorTest(TestCase):

    def setUp(self):
        self.u = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi')
        self.d = DokonEgasiProfil.objects.create(foydalanuvchi=self.u, dokon_nomi='D')
        Smena.objects.create(dokon=self.d, sotuvchi=self.u, holat='ochiq', boshlangich_naqd=Decimal('0'))
        self.non = Mahsulot.objects.create(dokon=self.d, nomi='Non', narx=Decimal('10000'), soni=Decimal('100'))
        self.client.force_login(self.u)

    def _qarz(self, ism, tel, soni=1):
        return savdo_yarat(self.d, self.u, [{'id': self.non.id, 'soni': soni}], tolash_turi='qarz',
                           mijoz_ism=ism, mijoz_telefon=tel)

    def test_bir_telefon_bitta_qarzdor(self):
        self._qarz('Karim', '+998 90 123 45 67')
        self._qarz('Karimjon aka', '901234567', soni=2)
        self._qarz('Anvar', '')
        self._qarz('anvar', '')
        self.assertEqual(Qarzdor.objects.filter(dokon=self.d).count(), 2)
        karim = Qarzdor.objects.get(telefon_kalit='901234567')
        self.assertEqual(karim.qarzlar.count(), 2)
        r = self.client.get('/checkout/kassa/qarzlar/')
        self.assertContains(r, '30 000')            # Karimning jami qarzi bir qatorda

    def test_umumiy_tolov_eng_eskidan_yopiladi(self):
        self._qarz('Karim', '901234567', soni=1)   # 10 000 (eski)
        self._qarz('Karim', '901234567', soni=3)   # 30 000 (yangi)
        k = Qarzdor.objects.get()
        r = self.client.post(f'/checkout/kassa/qarzdor/{k.id}/tolash/', json.dumps({'summa': '15 000'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['yopildi'], r.json()['qolgan']), (1, 25000.0))
        eski, yangi = QarzDaftar.objects.order_by('yaratilgan', 'id')
        self.assertTrue(eski.to_langan)
        self.assertEqual(yangi.summa, Decimal('25000'))
        self.assertEqual(QarzTolov.objects.count(), 2)
        # ortiqcha to'lab bo'lmaydi
        r = self.client.post(f'/checkout/kassa/qarzdor/{k.id}/tolash/', json.dumps({'summa': '999999'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get(f'/checkout/kassa/qarzdor/{k.id}/').status_code, 200)

    def test_royxat_bir_necha_tolovdan_keyin_togri(self):
        """Bir qarzga bir nechta to'lov: ro'yxatdagi qolgan qarz ko'paymasligi kerak
        (avval tolovlar JOIN'i tufayli summa to'lovlar soniga ko'paytirilardi)."""
        self._qarz('Karim', '901234567', soni=60)  # 600 000
        k = Qarzdor.objects.get()
        for _ in range(3):
            r = self.client.post(f'/checkout/kassa/qarzdor/{k.id}/tolash/', json.dumps({'summa': '1000'}),
                                 content_type='application/json')
            self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['qolgan'], 597000.0)
        r = self.client.get('/checkout/kassa/qarzlar/')
        d = r.context['qarzdorlar'][0]
        self.assertEqual((d.qolgan, d.jami_tolangan, d.ochiq_soni), (Decimal('597000'), Decimal('3000'), 1))
        self.assertEqual(r.context['jami_qarz'], Decimal('597000'))
        self.assertContains(r, '597 000')

    def test_qisman_tolangan_qarzdan_qaytarish_smena_verkasi(self):
        """600 000 qarz, 400 000 naqd to'landi, keyin 500 000 lik tovar qaytdi: 200 000 qolgan qarzdan,
        300 000 yashikdan beriladi. Smena verkasida yashikda 100 000 bo'lishi kerak — kamomad yo'q."""
        from .hisobot_service import _yig
        from .models import Qaytarish
        from .savdo_service import qarz_tolash_yadro, qaytarish_yarat, smena_yop
        chek = self._qarz('Karim', '901234567', soni=60)
        q = QarzDaftar.objects.get()
        qarz_tolash_yadro(self.d, q.id, summa='400000', tolov_turi='naqd', qabul_qildi=self.u)
        cm = chek.mahsulotlar.get()
        _, jami, kassadan = qaytarish_yarat(self.d, self.u, chek, [{'cm_id': cm.id, 'soni': 50}])
        self.assertEqual((jami, kassadan), (Decimal('500000'), True))
        self.assertEqual(Qaytarish.objects.get().kassadan_summa, Decimal('300000'))
        q.refresh_from_db()
        self.assertEqual((q.summa, q.to_langan), (Decimal('0'), True))
        smena = Smena.objects.get()
        from django.utils import timezone
        data = _yig(self.d, smena.ochilgan, timezone.now())
        self.assertEqual(data['kassaga_tushgan'], Decimal('-300000'))   # 500 000 emas: 200 000 qarzdan yopildi
        smena, _ = smena_yop(self.d, real_naqd=Decimal('100000'))
        self.assertEqual((smena.kutilgan_naqd, smena.naqd_farq), (Decimal('100000'), Decimal('0')))

    def test_begona_dokon_qarzdori(self):
        self._qarz('Karim', '901234567')
        k = Qarzdor.objects.get()
        boshqa = CustomUser.objects.create_user('b', password='x', rol='dokon_egasi')
        DokonEgasiProfil.objects.create(foydalanuvchi=boshqa, dokon_nomi='B')
        self.client.force_login(boshqa)
        self.assertEqual(self.client.get(f'/checkout/kassa/qarzdor/{k.id}/').status_code, 404)
        r = self.client.post(f'/checkout/kassa/qarzdor/{k.id}/tolash/', json.dumps({}), content_type='application/json')
        self.assertEqual(r.status_code, 404)

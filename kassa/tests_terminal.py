"""Kartadan to'lov: POS terminal va telefon terminal (bank SoftPOS ilovasi, NFC).
Pul bank orqali do'konga tushadi — tizim faqat sotuvni, usulni va terminal chek raqamini (RRN) yozadi."""
import json
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from dokon.models import DokonSozlama
from mahsulot.models import Mahsulot
from users.models import CustomUser, DokonEgasiProfil, SotuvchiProfil

from .hisobot_service import _yig
from .models import SavdoChek, Smena
from .savdo_service import karta_maydonlari

SAVDO = '/checkout/kassa/savdo/'
SOZLAMA = '/checkout/kassa/terminal/'


class TerminalTest(TestCase):

    def setUp(self):
        self.u = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi')
        self.d = DokonEgasiProfil.objects.create(foydalanuvchi=self.u, dokon_nomi='D')
        Smena.objects.create(dokon=self.d, sotuvchi=self.u, holat='ochiq', boshlangich_naqd=Decimal('0'))
        self.non = Mahsulot.objects.create(dokon=self.d, nomi='Non', narx=Decimal('5000'), soni=Decimal('100'))
        self.client.force_login(self.u)

    def _sot(self, **qosh):
        data = {'mahsulotlar': [{'id': self.non.id, 'soni': 2}], 'tolash_turi': 'karta', **qosh}
        r = self.client.post(SAVDO, json.dumps(data), content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return SavdoChek.objects.get(id=r.json()['chek_id'])

    def test_karta_maydonlari(self):
        self.assertEqual(karta_maydonlari('naqd', 'softpos', '123'), {'karta_usul': '', 'terminal_ref': ''})
        self.assertEqual(karta_maydonlari('karta', 'softpos', ' 4512-77<script>'),
                         {'karta_usul': 'softpos', 'terminal_ref': '4512-77script'})
        self.assertEqual(karta_maydonlari('karta', 'boshqa', 'x' * 50)['karta_usul'], '')
        self.assertEqual(len(karta_maydonlari('karta', 'pos', '9' * 50)['terminal_ref']), 32)

    def test_telefon_terminal_sotuvi_va_hisobot(self):
        c = self._sot(karta_usul='softpos', terminal_ref='531200045678')
        self.assertEqual((c.tolash_turi, c.karta_usul, c.terminal_ref, c.jami),
                         ('karta', 'softpos', '531200045678', Decimal('10000')))
        self._sot(karta_usul='pos')
        naqd = self._sot(karta_usul='softpos', tolash_turi='naqd')        # naqdda usul yozilmaydi
        self.assertEqual(naqd.karta_usul, '')
        data = _yig(self.d, timezone.now() - timezone.timedelta(hours=1), timezone.now())
        self.assertEqual((data['karta'], data['karta_telefon'], data['naqd']),
                         (Decimal('20000'), Decimal('10000'), Decimal('10000')))

    def test_oflayn_sotuv_usuli_saqlanadi(self):
        r = self.client.post('/checkout/kassa/oflayn-sinx/', json.dumps({'sotuvlar': [{
            'uuid': 'oflayn-0001', 'vaqt': timezone.now().isoformat(), 'tolash_turi': 'karta', 'karta_usul': 'softpos',
            'terminal_ref': '777', 'mahsulotlar': [{'id': self.non.id, 'soni': 1}]}]}), content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        c = SavdoChek.objects.get(client_uuid='oflayn-0001')
        self.assertEqual((c.karta_usul, c.terminal_ref), ('softpos', '777'))

    def test_sozlama_sahifasi(self):
        self.assertContains(self.client.get(SOZLAMA), 'Kartani qanday qabul qilasiz')
        r = self.client.post(SOZLAMA, {'karta_qabul': 'ikkalasi', 'softpos_ilova': '  MARTA  ',
                                       'softpos_havola': 'intent://pay?sum={summa_tiyin}#Intent;scheme=marta;end'})
        self.assertRedirects(r, SOZLAMA, fetch_redirect_response=False)
        s = DokonSozlama.objects.get(dokon=self.d)
        self.assertEqual((s.karta_qabul, s.softpos_ilova, s.pos_bor, s.softpos_bor), ('ikkalasi', 'MARTA', True, True))
        # Xavfli havola saqlanmaydi
        for yomon in ('javascript:alert(1)', 'data:text/html,x', 'marta://pay?x="><b>', 'oddiy matn'):
            self.client.post(SOZLAMA, {'karta_qabul': 'softpos', 'softpos_ilova': 'X', 'softpos_havola': yomon})
            s.refresh_from_db()
            self.assertEqual(s.softpos_havola, 'intent://pay?sum={summa_tiyin}#Intent;scheme=marta;end', yomon)

    def test_kassada_telefon_paneli(self):
        r = self.client.get('/checkout/kassa/')
        self.assertNotContains(r, 'id="ktSoftpos"')                     # standart — faqat POS
        self.assertContains(r, 'name="karta_usul" value="pos"')
        DokonSozlama.objects.create(dokon=self.d, karta_qabul='softpos', softpos_ilova='MARTA',
                                    softpos_havola='marta://pay?amount={summa}')
        r = self.client.get('/checkout/kassa/')
        self.assertContains(r, 'id="ktSoftpos"')
        self.assertContains(r, 'MARTAni ochish')
        self.assertContains(r, '"marta://pay?amount={summa}"')          # json_script orqali, xavfsiz

    def test_sotuvchi_sozlay_olmaydi(self):
        sot = CustomUser.objects.create_user('sot', password='x', rol='sotuvchi')
        SotuvchiProfil.objects.create(foydalanuvchi=sot, dokon=self.d, sorov_holati='tasdiqlangan')
        self.client.force_login(sot)
        self.assertEqual(self.client.get(SOZLAMA).status_code, 302)
        self.client.post(SOZLAMA, {'karta_qabul': 'softpos'})
        self.assertFalse(DokonSozlama.objects.filter(dokon=self.d, karta_qabul='softpos').exists())

    def test_onboardingda_faqat_terminal(self):
        """Faqat terminal ishlatadigan do'kon P2P karta raqamini yozmasa ham keyingi qadamga o'tadi."""
        r = self.client.post('/dokon/boshlash/', {'qadam': 'karta', 'amal': 'saqla', 'karta_qabul': 'softpos',
                                                  'karta_raqam': '', 'karta_egasi': 'VALI'})
        self.assertRedirects(r, '/dokon/boshlash/?qadam=telegram', fetch_redirect_response=False)
        self.assertEqual(DokonSozlama.objects.get(dokon=self.d).karta_qabul, 'softpos')

    def test_savdo_qilish_himoyalangan(self):
        """savdo_qilish: faqat POST va faqat kirgan foydalanuvchi (dekoratorlar joyida)."""
        self.assertEqual(self.client.get(SAVDO).status_code, 405)
        self.client.logout()
        r = self.client.post(SAVDO, json.dumps({'mahsulotlar': [{'id': self.non.id, 'soni': 1}]}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 302)
        self.assertFalse(SavdoChek.objects.exists())

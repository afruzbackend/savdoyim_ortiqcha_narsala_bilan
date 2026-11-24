"""Do'kon egasining boshlang'ich sozlashi: karta -> Telegram bot -> ish vaqti / ombor prognozi."""
from datetime import time

from django.test import TestCase, override_settings

from kassa.models import AvtoHisobotSozlama, DokonOnlaynSozlama
from obuna.services import obuna_ol
from users.models import CustomUser, DokonEgasiProfil, TelegramLink
from users.telegram_ulash import tokendan_user, tokenni_ishlat, ulash_tokeni

from .models import DokonSozlama

URL = '/dokon/boshlash/'
KARTA = '8600 0000 0000 0007'          # Luhn to'g'ri sinov raqami


class BoshlashTest(TestCase):

    def setUp(self):
        self.u = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi', first_name='Vali')
        self.d = DokonEgasiProfil.objects.create(foydalanuvchi=self.u, dokon_nomi='D')
        obuna_ol(self.d)
        self.client.force_login(self.u)

    @override_settings(OBUNA_MAJBURIY=True)
    def test_tarifdan_keyin_sozlashga_yonaltiradi(self):
        from django.utils import timezone
        ob = obuna_ol(self.d)
        ob.boshlandi = timezone.now()
        ob.save()
        r = self.client.get('/checkout/kassa/')
        self.assertRedirects(r, URL, fetch_redirect_response=False)
        # API va AJAX to'xtatilmaydi
        self.assertNotEqual(self.client.get('/checkout/kassa/', HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 302)
        DokonEgasiProfil.objects.filter(pk=self.d.pk).update(sozlash_tugadi=True)
        self.assertNotEqual(self.client.get('/checkout/kassa/').get('Location'), URL)

    def test_toliq_oqim(self):
        r = self.client.get(URL)
        self.assertContains(r, "Kartadan to'lovni qanday olasiz")
        self.assertIn('wasm-unsafe-eval', r['Content-Security-Policy'])     # skaner (OCR) shu sahifada
        # noto'g'ri raqam — o'sha qadamda qoladi
        r = self.client.post(URL, {'qadam': 'karta', 'amal': 'saqla', 'karta_raqam': '8600 0000 0000 0001',
                                   'karta_egasi': 'VALI ALIYEV'})
        self.assertRedirects(r, URL + '?qadam=karta', fetch_redirect_response=False)
        r = self.client.post(URL, {'qadam': 'karta', 'amal': 'saqla', 'karta_raqam': KARTA, 'karta_egasi': 'VALI ALIYEV'})
        self.assertRedirects(r, URL + '?qadam=telegram', fetch_redirect_response=False)
        s = DokonOnlaynSozlama.objects.get(dokon=self.d)
        self.assertEqual((s.karta_raqam, s.karta_egasi), ('8600000000000007', 'VALI ALIYEV'))

        self.assertEqual(self.client.get(URL + 'tg-holat/').json(), {'ulangan': False})
        r = self.client.post(URL, {'qadam': 'telegram', 'amal': 'otkaz'})
        self.assertRedirects(r, URL + '?qadam=vaqt', fetch_redirect_response=False)

        self.assertContains(self.client.get(URL + '?qadam=vaqt'), 'Ombor prognozi nechida kelsin')
        r = self.client.post(URL, {'qadam': 'vaqt', 'amal': 'saqla', 'ochilish': '07:30', 'yopilish': '22:00',
                                   'ombor_vaqt': '06:45', 'kunlik_yoq': 'on'})
        self.assertRedirects(r, '/', fetch_redirect_response=False)
        soz = DokonSozlama.objects.get(dokon=self.d)
        self.assertEqual((soz.ish_vaqti_boshlanish, soz.ish_vaqti_tugash), (time(7, 30), time(22)))
        a = AvtoHisobotSozlama.objects.get(dokon=self.d)
        self.assertEqual((a.kunlik_vaqt, a.ombor_vaqt, a.kunlik_yoq, a.ombor_yoq), (time(22), time(6, 45), True, False))
        self.d.refresh_from_db()
        self.assertTrue(self.d.sozlash_tugadi)

    def test_hammasini_keyinroq(self):
        r = self.client.post(URL, {'qadam': 'karta', 'amal': 'hammasi_keyin'})
        self.assertRedirects(r, '/', fetch_redirect_response=False)
        self.d.refresh_from_db()
        self.assertTrue(self.d.sozlash_tugadi)
        self.assertFalse(DokonOnlaynSozlama.objects.filter(dokon=self.d).exists())

    def test_boshqa_rol_kirmaydi(self):
        sot = CustomUser.objects.create_user('sot', password='x', rol='sotuvchi')
        self.client.force_login(sot)
        self.assertRedirects(self.client.get(URL), '/', fetch_redirect_response=False)
        self.assertEqual(self.client.get(URL + 'tg-holat/').status_code, 403)


class TelegramUlashTokenTest(TestCase):

    def setUp(self):
        self.u = CustomUser.objects.create_user('egasi', password='x', rol='dokon_egasi')

    def test_token(self):
        t = ulash_tokeni(self.u, hozir=1_800_000_000)
        self.assertLessEqual(len(t), 64)
        self.assertRegex(t, r'^[A-Za-z0-9_-]+$')                        # Telegram start parametri talabi
        self.assertEqual(tokendan_user(t, hozir=1_800_000_000 + 60), self.u)
        self.assertIsNone(tokendan_user(t, hozir=1_800_000_000 + 16 * 60))   # muddati o'tgan
        soxta = t[:-1] + ('0' if t[-1] != '0' else '1')
        self.assertIsNone(tokendan_user(soxta, hozir=1_800_000_000 + 60))    # imzo buzilgan
        self.assertIsNone(tokendan_user('u1_2_abc'))
        boshqa = t.replace(f'u{self.u.pk:x}_', f'u{self.u.pk + 1:x}_')
        self.assertIsNone(tokendan_user(boshqa, hozir=1_800_000_000 + 60))   # boshqa foydalanuvchi id
        self.assertTrue(tokenni_ishlat(t))
        self.assertFalse(tokenni_ishlat(t))                              # bir martalik

    def test_ulangach_holat(self):
        DokonEgasiProfil.objects.create(foydalanuvchi=self.u, dokon_nomi='D')
        TelegramLink.objects.create(foydalanuvchi=self.u, chat_id=12345)
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(URL + 'tg-holat/').json(), {'ulangan': True})
        self.assertContains(self.client.get(URL + '?qadam=telegram'), 'Bot ulandi')

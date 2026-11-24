# -*- coding: utf-8 -*-
"""Chat: xonaga faqat ishtirokchilar kiradi, xabar matni ekranlanadi, qidiruv admin hisoblarini ko'rsatmaydi."""
import json

from django.test import TestCase

from users.models import CustomUser
from .models import ChatXabar, ChatXona


class ChatTest(TestCase):

    def setUp(self):
        self.ali = CustomUser.objects.create_user('ali', password='x', rol='mijoz', first_name='Ali')
        self.vali = CustomUser.objects.create_user('vali', password='x', rol='distribyutor', first_name='Vali')
        self.begona = CustomUser.objects.create_user('begona', password='x', rol='mijoz')
        self.xona = ChatXona.objects.create()
        self.xona.ishtirokchilar.add(self.ali, self.vali)

    def _yubor(self, matn):
        return self.client.post(f'/chat/chat/{self.xona.id}/yuborish/', json.dumps({'matn': matn}),
                                content_type='application/json')

    def test_ishtirokchi_yozadi_va_ikkinchisi_oqiydi(self):
        self.client.force_login(self.ali)
        self.assertEqual(self._yubor('Salom').status_code, 200)
        self.client.force_login(self.vali)
        xabarlar = self.client.get(f'/chat/chat/{self.xona.id}/xabarlar/').json()['xabarlar']
        self.assertEqual([(x['matn'], x['men']) for x in xabarlar], [('Salom', False)])
        self.assertFalse(ChatXabar.objects.get().o_qildi)
        self.assertEqual(self.client.get(f'/chat/chat/{self.xona.id}/').status_code, 200)
        self.assertTrue(ChatXabar.objects.get().o_qildi)                 # xonani ochganda o'qilgan bo'ladi

    def test_begona_oqiy_ham_yoza_ham_olmaydi(self):
        ChatXabar.objects.create(xona=self.xona, yuboruvchi=self.ali, matn='maxfiy narx')
        self.client.force_login(self.begona)
        r = self.client.get(f'/chat/chat/{self.xona.id}/')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(f'/chat/chat/{self.xona.id}/xabarlar/').status_code, 403)
        self.assertEqual(self._yubor('kirdim').status_code, 403)
        self.assertEqual(ChatXabar.objects.count(), 1)
        self.assertNotContains(self.client.get('/chat/chat/'), 'maxfiy narx')

    def test_kirmagan_foydalanuvchi_loginga_yonaltiriladi(self):
        self.assertEqual(self.client.get(f'/chat/chat/{self.xona.id}/xabarlar/').status_code, 302)
        self.assertEqual(self._yubor('x').status_code, 302)
        self.assertFalse(ChatXabar.objects.exists())

    def test_bosh_uzun_va_buzuq_xabar_rad_etiladi(self):
        self.client.force_login(self.ali)
        self.assertEqual(self._yubor('   ').status_code, 400)
        self.assertEqual(self._yubor('a' * 2001).status_code, 400)
        r = self.client.post(f'/chat/chat/{self.xona.id}/yuborish/', '[1, 2]', content_type='application/json')
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f'/chat/chat/{self.xona.id}/yuborish/', '{buzuq', content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(ChatXabar.objects.exists())

    def test_xabardagi_html_sahifada_ekranlanadi(self):
        ChatXabar.objects.create(xona=self.xona, yuboruvchi=self.ali, matn='<script>alert(1)</script>')
        self.client.force_login(self.vali)
        r = self.client.get(f'/chat/chat/{self.xona.id}/')
        self.assertNotContains(r, '<script>alert(1)</script>')
        self.assertContains(r, '&lt;script&gt;alert(1)&lt;/script&gt;')

    def test_qidiruv_admin_va_boshqa_mijozni_korsatmaydi(self):
        CustomUser.objects.create_user('alibek_admin', password='x', is_staff=True)
        CustomUser.objects.create_user('alisher', password='x', rol='mijoz')
        CustomUser.objects.create_user('alimardon', password='x', rol='distribyutor')
        self.client.force_login(self.begona)                             # mijoz qidiryapti
        topilgan = {n['username'] for n in self.client.get('/chat/chat/qidiruv/?q=ali').json()['natijalar']}
        self.assertEqual(topilgan, {'vali', 'alimardon'})                # admin ham, mijozlar ham yo'q

    def test_chat_boshlash_takror_xona_ochmaydi(self):
        self.client.force_login(self.ali)
        self.client.get(f'/chat/chat/boshla/{self.vali.id}/')
        self.client.get(f'/chat/chat/boshla/{self.vali.id}/')
        self.assertEqual(ChatXona.objects.count(), 1)                    # mavjud xona qayta ishlatildi

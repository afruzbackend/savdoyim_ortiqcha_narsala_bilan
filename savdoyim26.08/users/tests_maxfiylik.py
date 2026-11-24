# -*- coding: utf-8 -*-
"""Maxfiylik: ochiq huquqiy sahifalar, ma'lumotlarni yuklab olish, hisobni o'chirish so'rovi."""
import json

from django.test import TestCase

from users.models import CustomUser


class MaxfiylikTest(TestCase):

    def setUp(self):
        self.u = CustomUser.objects.create_user('karim', password='parol12345', rol='mijoz', telefon='+998901112233')
        self.admin = CustomUser.objects.create_user('admin', password='parol12345', is_staff=True)

    def test_huquqiy_sahifalar_ochiq(self):
        for url, matn in (('/user/maxfiylik/', 'Shaxsga doir'), ('/user/shartlar/', 'fiskal chek')):
            r = self.client.get(url)
            self.assertContains(r, matn)
        self.assertContains(self.client.get('/user/register/'), 'name="rozilik"')

    def test_eksport_faqat_ozinikini_beradi_va_parolsiz(self):
        self.assertEqual(self.client.get('/user/malumotlarim/eksport/').status_code, 302)   # mehmon — login
        self.client.force_login(self.u)
        r = self.client.get('/user/malumotlarim/eksport/')
        self.assertIn('attachment', r['Content-Disposition'])
        d = json.loads(r.content.decode('utf-8'))
        self.assertEqual(d['hisob']['username'], 'karim')
        self.assertEqual(d['hisob']['telefon'], '+998901112233')
        self.assertNotIn('password', d['hisob'])
        self.assertNotIn('admin', r.content.decode('utf-8'))

    def test_ochirish_sorovi_va_bekor_qilish(self):
        self.client.force_login(self.u)
        self.assertEqual(self.client.get('/user/malumotlarim/ochirish/').status_code, 405)   # faqat POST
        self.client.post('/user/malumotlarim/ochirish/')
        self.u.refresh_from_db()
        self.assertIsNotNone(self.u.ochirish_sorovi)
        self.assertTrue(self.admin.bildirishnomalar.filter(matn__contains='karim').exists())
        self.assertContains(self.client.get('/user/settings/'), "So'rovni bekor qilish")
        self.client.post('/user/malumotlarim/ochirish/', {'bekor': '1'})
        self.u.refresh_from_db()
        self.assertIsNone(self.u.ochirish_sorovi)

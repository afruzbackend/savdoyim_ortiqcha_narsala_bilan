from django.core.cache import cache
from django.test import TestCase


class ParolOldindanTekshiruvTest(TestCase):
    """Ro'yxatdan o'tish 1-qadami: parol server qoidalari bilan darhol tekshiriladi."""
    url = '/user/register/check-password/'

    def setUp(self):
        cache.clear()

    def _tekshir(self, parol, username='ali.valiyev', ism='Ali'):
        return self.client.post(self.url, {'password': parol, 'username': username, 'ism': ism},
                                content_type='application/json').json()

    def test_qisqa_parol_rad(self):
        d = self._tekshir('abc12')
        self.assertFalse(d['ok'])
        self.assertIn('8', d['reason'])

    def test_faqat_raqam_rad(self):
        self.assertFalse(self._tekshir('12345678')['ok'])

    def test_oddiy_parol_rad(self):
        self.assertFalse(self._tekshir('password1')['ok'])

    def test_usernamega_oxshash_rad(self):
        self.assertFalse(self._tekshir('ali.valiyev1', username='ali.valiyev')['ok'])

    def test_yaxshi_parol_otadi(self):
        self.assertTrue(self._tekshir('Savdo2026!xyz')['ok'])

    def test_faqat_post(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

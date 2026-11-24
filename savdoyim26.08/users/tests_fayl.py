"""Rasm almashtirilsa / yozuv o'chirilsa eski fayl diskda yetim qolmasligi."""
import os
import shutil
import tempfile
from decimal import Decimal
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings

from mahsulot.models import Mahsulot


def _rasm(nom='a.jpg'):
    from PIL import Image
    buf = BytesIO()
    Image.new('RGB', (20, 20), (240, 124, 30)).save(buf, 'JPEG')
    return SimpleUploadedFile(nom, buf.getvalue(), content_type='image/jpeg')


class FaylTozalashTest(TestCase):

    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.ovr = override_settings(MEDIA_ROOT=self.media)
        self.ovr.enable()

    def tearDown(self):
        self.ovr.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def _yol(self, ff):
        return os.path.join(self.media, ff.name)

    def test_rasm_almashtirilsa_eskisi_ochadi(self):
        m = Mahsulot.objects.create(nomi='A', narx=Decimal('1'), rasm=_rasm('eski.jpg'))
        eski = self._yol(m.rasm)
        self.assertTrue(os.path.exists(eski))
        with self.captureOnCommitCallbacks(execute=True):
            m.rasm = _rasm('yangi.jpg')
            m.save()
        self.assertFalse(os.path.exists(eski))
        self.assertTrue(os.path.exists(self._yol(m.rasm)))

    def test_yozuv_ochirilsa_fayl_ochadi(self):
        m = Mahsulot.objects.create(nomi='A', narx=Decimal('1'), rasm=_rasm())
        yol = self._yol(m.rasm)
        with self.captureOnCommitCallbacks(execute=True):
            m.delete()
        self.assertFalse(os.path.exists(yol))

    def test_boshqa_yozuv_ishlatayotgan_fayl_ochirilmaydi(self):
        a = Mahsulot.objects.create(nomi='Distribyutor', narx=Decimal('1'), rasm=_rasm())
        b = Mahsulot.objects.create(nomi="Do'kon nusxasi", narx=Decimal('1'), rasm=a.rasm.name)
        with self.captureOnCommitCallbacks(execute=True):
            a.delete()
        self.assertTrue(os.path.exists(self._yol(b.rasm)))

    def test_boshqa_maydon_saqlansa_rasmga_tegilmaydi(self):
        m = Mahsulot.objects.create(nomi='A', narx=Decimal('1'), rasm=_rasm())
        with self.captureOnCommitCallbacks(execute=True):
            m.narx = Decimal('2')
            m.save(update_fields=['narx'])
            m.nomi = 'B'
            m.save()
        self.assertTrue(os.path.exists(self._yol(m.rasm)))

    def test_media_tozala_yetimlarni_topadi(self):
        m = Mahsulot.objects.create(nomi='A', narx=Decimal('1'), rasm=_rasm())
        yetim = os.path.join(self.media, 'mahsulotlar', 'yetim.jpg')
        with open(yetim, 'wb') as f:
            f.write(b'x')
        call_command('media_tozala', '--yosh', '0', stdout=open(os.devnull, 'w'))
        self.assertTrue(os.path.exists(yetim))                       # faqat ko'rsatadi
        call_command('media_tozala', '--ochir', '--yosh', '0', stdout=open(os.devnull, 'w'))
        self.assertFalse(os.path.exists(yetim))
        self.assertTrue(os.path.exists(self._yol(m.rasm)))            # ishlatilayotgani qoladi

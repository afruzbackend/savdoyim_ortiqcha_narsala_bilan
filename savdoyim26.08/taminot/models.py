"""Ta'minot zanjiri: Zavod -> Distribyutor.

ZavodBuyurtma  — distribyutor zavod katalogidan buyurtma beradi; zavod qabul qilib jo'natadi
                 (zavod ombori kamayadi), distribyutor qabul qilganda o'z katalogiga KIRIM bo'ladi.
Kirim          — distribyutor omboriga tovar kelishi (zavoddan yoki platformada yo'q
                 yetkazib beruvchidan). Ombor F() bilan oshadi, tannarx yangilanadi.
"""
from django.db import models

from users.models import CustomUser, DistribyutorProfil, ZavodProfil
from mahsulot.models import Mahsulot
from yetkazib_beruvchi.models import TOLOV_USULLARI


class ZavodBuyurtma(models.Model):
    HOLAT = [
        ('yangi', 'Yangi'),
        ('qabul_qilindi', 'Zavod qabul qildi'),
        ('jonatildi', "Jo'natildi"),
        ('yetkazildi', 'Qabul qilindi (omborga tushdi)'),
        ('bekor', 'Bekor qilindi'),
    ]
    distribyutor = models.ForeignKey(DistribyutorProfil, on_delete=models.CASCADE,
                                     related_name='zavod_buyurtmalari')
    zavod = models.ForeignKey(ZavodProfil, on_delete=models.CASCADE, related_name='buyurtmalar')
    holat = models.CharField(max_length=20, choices=HOLAT, default='yangi')
    izoh = models.TextField(blank=True)
    jami = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    tolov_usuli = models.CharField("To'lov", max_length=10, choices=TOLOV_USULLARI, blank=True)
    yaratilgan = models.DateTimeField(auto_now_add=True)
    yangilangan = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Zavod buyurtmasi'
        verbose_name_plural = 'Zavod buyurtmalari'
        ordering = ['-yaratilgan']

    def __str__(self):
        return f"Z-buyurtma #{self.id}: {self.distribyutor} -> {self.zavod}"


class ZavodBuyurtmaQator(models.Model):
    buyurtma = models.ForeignKey(ZavodBuyurtma, on_delete=models.CASCADE, related_name='qatorlar')
    mahsulot = models.ForeignKey(Mahsulot, on_delete=models.SET_NULL, null=True, blank=True)
    mahsulot_nomi = models.CharField(max_length=200)
    barkod = models.CharField(max_length=50, blank=True)
    birlik = models.CharField(max_length=20, default='dona')
    soni = models.DecimalField(max_digits=12, decimal_places=3)
    narx = models.DecimalField(max_digits=12, decimal_places=2)

    @property
    def summa(self):
        return self.soni * self.narx


class Kirim(models.Model):
    """Distribyutor omboriga tovar kirimi (nakladnoy)."""
    distribyutor = models.ForeignKey(DistribyutorProfil, on_delete=models.CASCADE, related_name='kirimlar')
    zavod = models.ForeignKey(ZavodProfil, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='kirimlar')
    zavod_buyurtma = models.OneToOneField(ZavodBuyurtma, on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name='kirim')
    yetkazib_beruvchi_nomi = models.CharField(max_length=200, blank=True,
                                              help_text="Platformada yo'q ta'minotchi nomi")
    hujjat_raqami = models.CharField(max_length=60, blank=True, help_text="Nakladnoy / ESF raqami")
    izoh = models.CharField(max_length=255, blank=True)
    jami = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    kiritdi = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    yaratilgan = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Kirim'
        verbose_name_plural = 'Kirimlar'
        ordering = ['-yaratilgan']

    @property
    def manba(self):
        return self.zavod.kompaniya_nomi if self.zavod_id else (self.yetkazib_beruvchi_nomi or '—')

    def __str__(self):
        return f"Kirim #{self.id} ({self.manba})"


class KirimQator(models.Model):
    kirim = models.ForeignKey(Kirim, on_delete=models.CASCADE, related_name='qatorlar')
    mahsulot = models.ForeignKey(Mahsulot, on_delete=models.SET_NULL, null=True, blank=True)
    mahsulot_nomi = models.CharField(max_length=200)
    soni = models.DecimalField(max_digits=12, decimal_places=3)
    tannarx = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    @property
    def summa(self):
        return self.soni * self.tannarx

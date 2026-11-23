"""Savdoyim SaaS obunasi: do'kon platformadan foydalanish uchun oylik to'laydi.

Har do'kon egasi birinchi kirishda: tarif tanlaydi -> kartasini bog'laydi (Payme, 1 oydan keyin
avtomatik yechishga rozilik) -> 30 kun bepul sinaydi yoki darhol to'laydi. Imkoniyatlar tarifga
qarab ochiladi. To'lov platformaning (Savdoyim) kassasiga tushadi.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

from users.shifr import ShifrlanganMaydon


class Tarif(models.Model):
    nomi = models.CharField(max_length=50)
    kod = models.SlugField(max_length=30, unique=True)
    narx = models.DecimalField("Oylik narx (so'm)", max_digits=12, decimal_places=2)
    max_sotuvchi = models.PositiveIntegerField("Sotuvchilar soni", default=0, help_text="0 — cheksiz")
    max_mahsulot = models.PositiveIntegerField("Mahsulotlar soni", default=0, help_text="0 — cheksiz")
    # ── Tarifga qarab ochiladigan imkoniyatlar ──
    eksport = models.BooleanField("Excel/PDF eksport va Excel'dan import", default=False)
    avto_hisobot = models.BooleanField("Telegramga avtomatik kunlik hisobot", default=False)
    onlayn_qr = models.BooleanField("Kassada onlayn QR to'lov", default=True)
    ai = models.BooleanField("AI hisobot yordamchisi", default=False)
    vitrina_ustun = models.BooleanField("Mijozlar vitrinasida birinchi o'rinda", default=False)
    tavsif = models.TextField("Qo'shimcha imkoniyatlar", blank=True, help_text="Har qatorda bittadan")
    mashhur = models.BooleanField("Tavsiya etiladi (ajratib ko'rsatiladi)", default=False)
    tartib = models.PositiveSmallIntegerField(default=0)
    faol = models.BooleanField(default=True)

    class Meta:
        ordering = ['tartib', 'narx']
        verbose_name = 'Tarif'
        verbose_name_plural = 'Tariflar'

    def __str__(self):
        return f"{self.nomi} — {self.narx:,.0f} so'm".replace(',', ' ')

    @property
    def tavsif_qatorlar(self):
        return [q.strip() for q in self.tavsif.splitlines() if q.strip()]


class Obuna(models.Model):
    dokon = models.OneToOneField('users.DokonEgasiProfil', on_delete=models.CASCADE, related_name='obuna')
    tarif = models.ForeignKey(Tarif, on_delete=models.PROTECT, null=True, blank=True)
    tugash = models.DateTimeField("Amal qilish muddati", db_index=True)
    sinov = models.BooleanField("Bepul sinov muddatida", default=False)
    boshlandi = models.DateTimeField("Obuna tanlangan vaqt", null=True, blank=True,
                                     help_text="Bo'sh — do'kon egasi kirganda tarif tanlash oynasi chiqadi")
    # ── Avtomatik to'lov (Payme Subscribe): karta tokeni shifrlangan, karta raqami faqat maskada ──
    karta_token = ShifrlanganMaydon(blank=True, default='')
    karta_raqam = models.CharField("Karta (maska)", max_length=24, blank=True)
    karta_muddat = models.CharField(max_length=5, blank=True)
    avto_yechish = models.BooleanField("Har oy kartadan avtomatik yechish", default=False)
    rozilik = models.DateTimeField("Avto-yechishga rozilik berilgan vaqt", null=True, blank=True)
    urinish = models.PositiveSmallIntegerField("Ketma-ket muvaffaqiyatsiz yechish", default=0)
    oxirgi_urinish = models.DateTimeField(null=True, blank=True)
    yangilangan = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Obuna'
        verbose_name_plural = 'Obunalar'

    def __str__(self):
        return f"{self.dokon} — {self.tarif.nomi if self.tarif_id else 'tanlanmagan'} ({self.tugash:%d.%m.%Y})"

    @property
    def faol(self):
        return self.tugash > timezone.now()

    @property
    def qolgan_kun(self):
        """Butun kunlar (yuqoriga yaxlitlangan): bugun tugasa — 1. Tugagan bo'lsa 0."""
        soniya = (self.tugash - timezone.now()).total_seconds()
        return max(0, int(-(-soniya // 86400)))

    @property
    def karta_bor(self):
        return bool(self.karta_token)


class ObunaTolov(models.Model):
    HOLAT = [('kutilmoqda', 'Kutilmoqda'), ('tolandi', "To'landi"), ('bekor', 'Bekor')]
    USUL = [
        ('tezcheck', "To'lov sahifasi (TezCheck)"),
        ('karta', "Bog'langan karta (Payme)"),
        ('promokod', "Promokod (bepul)"),
    ]

    dokon = models.ForeignKey('users.DokonEgasiProfil', on_delete=models.CASCADE, related_name='obuna_tolovlari')
    tarif = models.ForeignKey(Tarif, on_delete=models.PROTECT)
    oylar = models.PositiveSmallIntegerField(default=1)
    summa = models.DecimalField(max_digits=14, decimal_places=2)
    usul = models.CharField(max_length=10, choices=USUL, default='tezcheck')
    holat = models.CharField(max_length=12, choices=HOLAT, default='kutilmoqda', db_index=True)
    tashqi_id = models.CharField("To'lov tizimidagi ID", max_length=64, blank=True)
    tolov_url = models.URLField(max_length=500, blank=True)
    kanal = models.CharField(max_length=20, blank=True)
    avto = models.BooleanField("Avtomatik (oylik) yechish", default=False)
    xato = models.CharField(max_length=255, blank=True)
    yaratdi = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    yaratilgan = models.DateTimeField(auto_now_add=True)
    tolangan = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-yaratilgan']
        verbose_name = "Obuna to'lovi"
        verbose_name_plural = "Obuna to'lovlari"

    def __str__(self):
        return f"OB-{self.id}: {self.dokon} — {self.tarif.nomi} × {self.oylar} oy ({self.get_holat_display()})"


class Promokod(models.Model):
    kod = models.CharField("Promokod", max_length=32, unique=True, db_index=True)
    oylar = models.PositiveSmallIntegerField("Necha oylik bepul", default=1, choices=[(1, '1 oylik'), (3, '3 oylik')])
    faol = models.BooleanField("Faolmi", default=True)
    ishlatildi = models.BooleanField("Ishlatilganmi", default=False)
    ishlatgan_dokon = models.ForeignKey(
        'users.DokonEgasiProfil', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='ishlatilgan_promokodlar'
    )
    ishlatilgan_vaqt = models.DateTimeField("Ishlatilgan vaqti", null=True, blank=True)
    yaratilgan = models.DateTimeField(auto_now_add=True)
    amal_muddati = models.DateField("Amal qilish muddati", null=True, blank=True)
    izoh = models.CharField("Izoh", max_length=200, blank=True)

    class Meta:
        ordering = ['-yaratilgan']
        verbose_name = 'Promokod'
        verbose_name_plural = 'Promokodlar'

    def __str__(self):
        holat = f"ishlatildi: {self.ishlatgan_dokon}" if self.ishlatildi else ("Faol" if self.faol else "Nofaol")
        return f"{self.kod} ({self.oylar} oy) — {holat}"


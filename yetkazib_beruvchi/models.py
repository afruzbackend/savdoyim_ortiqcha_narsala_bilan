from django.db import models
from users.models import YetkazibBeruvchiProfil, DistribyutorProfil, DokonEgasiProfil
from users.shifr import ShifrlanganMaydon
from mahsulot.models import Mahsulot
import uuid

# Jo'natilgan tovar uchun to'lov qanday bo'ldi — jo'natishda yoki yetkazilgandan keyin tanlanadi.
# Bo'sh — hali belgilanmagan (yetkazilgach egasiga eslatma boradi).
TOLOV_USULLARI = [
    ('naqd', "To'landi (naqd)"),
    ('otkazma', "Bank o'tkazmasi"),
    ('nasiya', "Nasiya (keyin to'laydi)"),
]


class Jonatma(models.Model):
    HOLAT = [
        ('qabul_kutilmoqda', 'Qabul Kutilmoqda'),
        ('qabul_qilindi', 'Qabul Qilindi'),
        ('yolda', "Yo'lda"),
        ('yetkazildi', 'Yetkazildi'),
        ('bekor', 'Bekor Qilindi'),
    ]

    distribyutor = models.ForeignKey(
        DistribyutorProfil, on_delete=models.CASCADE, related_name='jonatmalar'
    )
    yetkazuvchi = models.ForeignKey(
        YetkazibBeruvchiProfil, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='jonatmalar'
    )
    barkod = models.CharField(max_length=50, unique=True, blank=True)
    holat = models.CharField(max_length=20, choices=HOLAT, default='qabul_kutilmoqda')
    izoh = models.TextField(blank=True)
    jami_summa = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    tolov_usuli = models.CharField("To'lov", max_length=10, choices=TOLOV_USULLARI, blank=True)

    # ── Yetkazish manzili (distribyutor belgilaydi yoki do'kon so'rovidan avtomatik) ──
    manzil_dokon = models.ForeignKey(
        DokonEgasiProfil, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='kelgan_jonatmalar',
        help_text="Yetkaziladigan do'kon (manzil shu do'kondan olinadi)"
    )
    lat = models.FloatField(null=True, blank=True, help_text="Qo'lda belgilangan manzil kengligi")
    lng = models.FloatField(null=True, blank=True, help_text="Qo'lda belgilangan manzil uzunligi")
    manzil_txt = models.CharField(max_length=300, blank=True, help_text="Qo'lda kiritilgan manzil matni")

    # Do'kon buyurtmasi asosida yaratilgan bo'lsa — qaysi buyurtma (qabulda u ham yopiladi)
    buyurtma = models.ForeignKey(
        'buyurtma.Buyurtma', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='jonatmalar'
    )
    chiqish_sana = models.DateField(null=True, blank=True, help_text="Ombordan chiqqan kun")
    dokon_qabul = models.BooleanField(default=False, help_text="Do'kon QR orqali qabul qildimi (omborga qo'shildi)")
    qabul_sana = models.DateTimeField(null=True, blank=True, help_text="Do'kon qabul qilgan vaqt (qarz shu sanadan)")
    # Qisman qabulda qarz shu summa bo'yicha (None bo'lsa jami_summa)
    qabul_summa = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)

    # GPS kuzatuv: haydovchi yukni olgan va yetkazgan vaqt (yo'l chizig'i shu oraliqdagi nuqtalardan)
    olingan_vaqt = models.DateTimeField(null=True, blank=True)
    yetkazilgan_vaqt = models.DateTimeField(null=True, blank=True)
    # "Yetkazildi" bosilgan joydan manzilgacha masofa (metr). Katta bo'lsa — distribyutorga ogohlantirish
    yetkazish_masofa = models.PositiveIntegerField(null=True, blank=True)

    yaratilgan = models.DateTimeField(auto_now_add=True)
    yangilangan = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.barkod:
            self.barkod = str(uuid.uuid4()).replace('-', '').upper()[:12]
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Jo'natma #{self.id} | {self.barkod}"

    class Meta:
        verbose_name = "Jo'natma"
        ordering = ['-yaratilgan']

    # ── Yetkazish manzili ──
    def _manba_dokon(self):
        """Aniq belgilangan do'kon, aks holda mahsulotlardan kelib chiqadigan do'kon."""
        if self.manzil_dokon_id:
            return self.manzil_dokon
        for m in self.mahsulotlar.all():
            if m.mahsulot_id and getattr(m.mahsulot, 'dokon_id', None):
                return m.mahsulot.dokon
        return None

    @property
    def manzil_nomi(self):
        d = self._manba_dokon()
        return d.dokon_nomi if d else ''

    @property
    def manzil_matn(self):
        if self.manzil_txt:
            return self.manzil_txt
        d = self._manba_dokon()
        return (d.manzil or d.dokon_nomi or '') if d else ''

    @property
    def manzil_lat(self):
        if self.lat is not None:
            return self.lat
        d = self._manba_dokon()
        return d.latitude if d else None

    @property
    def manzil_lng(self):
        if self.lng is not None:
            return self.lng
        d = self._manba_dokon()
        return d.longitude if d else None

    @property
    def xaritada_bormi(self):
        """Xaritada ko'rsatish uchun koordinatasi bormi."""
        return self.manzil_lat is not None and self.manzil_lng is not None


class JonatmaMahsulot(models.Model):
    jonatma = models.ForeignKey(
        Jonatma, on_delete=models.CASCADE, related_name='mahsulotlar'
    )
    mahsulot = models.ForeignKey(
        Mahsulot, on_delete=models.SET_NULL, null=True, blank=True
    )
    mahsulot_nomi = models.CharField(max_length=200)
    barkod = models.CharField(max_length=50, blank=True, help_text="Mahsulot barkodi")
    soni = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    birlik = models.CharField(max_length=20, default='dona', help_text="dona / kg")
    narx = models.DecimalField(max_digits=12, decimal_places=2)
    tugash_sana = models.DateField(null=True, blank=True, help_text="Yaroqlilik (tugash) muddati")
    qadoq = models.PositiveIntegerField(default=1, help_text="1 birlik (blok/quti) ichida nechta dona")
    # Do'kon haqiqatan qabul qilgan son (kam kelgan / brak ayrilgan). None — hali qabul qilinmagan
    qabul_soni = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)

    def __str__(self):
        return f"{self.mahsulot_nomi} x{self.soni}"

    class Meta:
        verbose_name = "Jo'natma Mahsulot"


class DistribyutorTolov(models.Model):
    """Do'konning distribyutorga to'lovi (nasiya hisob-kitobi).

    Do'kon qarzi = qabul qilingan jo'natmalar summasi − shu to'lovlar.
    To'lovni distribyutor yoki uning yetkazuvchisi (pulni olgan kishi) kiritadi;
    do'kon egasi faqat ko'radi (akt-sverka)."""
    TOLOV_TURI = [
        ('naqd', 'Naqd'),
        ('karta', 'Karta'),
        ('otkazma', "Bank o'tkazmasi"),
        ('payme', 'Payme (onlayn)'),
        ('click', 'Click (onlayn)'),
        ('uzum', 'Uzum (onlayn)'),
    ]
    distribyutor = models.ForeignKey(
        DistribyutorProfil, on_delete=models.CASCADE, related_name='tolovlar'
    )
    dokon = models.ForeignKey(
        DokonEgasiProfil, on_delete=models.CASCADE, related_name='distribyutor_tolovlari'
    )
    jonatma = models.ForeignKey(
        Jonatma, on_delete=models.SET_NULL, null=True, blank=True, related_name='tolovlar'
    )
    summa = models.DecimalField(max_digits=15, decimal_places=2)
    tolov_turi = models.CharField(max_length=10, choices=TOLOV_TURI, default='naqd')
    izoh = models.CharField(max_length=255, blank=True)
    kiritdi = models.ForeignKey(
        'users.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+'
    )
    # Haydovchi olgan pul — kechqurun ofisga topshirilguncha False (inkassa nazorati)
    topshirildi = models.BooleanField(default=True)
    topshirilgan = models.DateTimeField(null=True, blank=True)
    yaratilgan = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Distribyutor to'lovi"
        verbose_name_plural = "Distribyutor to'lovlari"
        ordering = ['-yaratilgan']
        indexes = [models.Index(fields=['distribyutor', 'dokon'])]

    def __str__(self):
        return f"{self.dokon} → {self.distribyutor}: {self.summa}"


class NasiyaShart(models.Model):
    """Distribyutor har bir mijoz do'kon uchun nasiya shartini belgilaydi.
    limit 0 — cheklanmagan; kun 0 — muddatsiz."""
    distribyutor = models.ForeignKey(DistribyutorProfil, on_delete=models.CASCADE, related_name='nasiya_shartlari')
    dokon = models.ForeignKey(DokonEgasiProfil, on_delete=models.CASCADE, related_name='nasiya_shartlari')
    limit = models.DecimalField("Nasiya limiti (so'm)", max_digits=15, decimal_places=2, default=0)
    kun = models.PositiveIntegerField("To'lov muddati (kun)", default=0)
    bloklash = models.BooleanField("Limit/muddat buzilsa jo'natishni to'xtatish", default=False)
    yangilangan = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Nasiya sharti"
        verbose_name_plural = "Nasiya shartlari"
        constraints = [models.UniqueConstraint(fields=['distribyutor', 'dokon'], name='uniq_nasiya_shart')]


class YetkazuvchiSorov(models.Model):
    """Yetkazuvchi distribyutorga ishlash uchun so'rov yuboradi"""
    HOLAT = [
        ('kutilmoqda', 'Kutilmoqda'),
        ('qabul_qilindi', 'Qabul Qilindi'),
        ('rad_etildi', 'Rad Etildi'),
    ]
    yetkazuvchi = models.ForeignKey(
        YetkazibBeruvchiProfil, on_delete=models.CASCADE, related_name='sorovlar'
    )
    distribyutor = models.ForeignKey(
        DistribyutorProfil, on_delete=models.CASCADE, related_name='yetkazuvchi_sorovlar'
    )
    holat = models.CharField(max_length=20, choices=HOLAT, default='kutilmoqda')
    yaratilgan = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('yetkazuvchi', 'distribyutor')
        verbose_name = "Yetkazuvchi So'rov"

    def __str__(self):
        return f"{self.yetkazuvchi} → {self.distribyutor}"


class HaydovchiJoylashuv(models.Model):
    """Haydovchining GPS nuqtasi. Yuk olingandan yetkazilguncha telefon har ~10 soniyada yuboradi;
    distribyutor, manzil do'koni va tovar zavodi xaritada jonli ko'radi. 30 kundan eskisi o'chiriladi."""
    yetkazuvchi = models.ForeignKey(YetkazibBeruvchiProfil, on_delete=models.CASCADE, related_name='joylashuvlar')
    lat = models.FloatField()
    lng = models.FloatField()
    aniqlik = models.FloatField(null=True, blank=True, help_text="GPS aniqligi, metr")
    tezlik = models.FloatField(null=True, blank=True, help_text="m/s")
    vaqt = models.DateTimeField(db_index=True)
    # Oldingi nuqtadan imkonsiz sakrash/tezlik (soxta joylashuv ilovasi yoki GPS xatosi) — kuzatuvda belgilanadi
    shubhali = models.CharField(max_length=120, blank=True)

    class Meta:
        verbose_name = "Haydovchi joylashuvi"
        indexes = [models.Index(fields=['yetkazuvchi', 'vaqt'])]
        ordering = ['vaqt']


class OnlaynTolovSozlama(models.Model):
    """Distribyutorning Payme / Click kassasi. Pul to'g'ridan-to'g'ri distribyutor hisobiga tushadi —
    Savdoyim faqat to'lovni qarzga yozadi. Kalitlarni distribyutor o'zi Payme Business / Click kabinetidan oladi."""
    distribyutor = models.OneToOneField(DistribyutorProfil, on_delete=models.CASCADE, related_name='onlayn_tolov')
    payme_merchant_id = models.CharField("Payme kassa ID", max_length=64, blank=True)
    payme_kalit = ShifrlanganMaydon("Payme kalit (KEY)", max_length=128, blank=True)
    payme_test = models.BooleanField("Payme test rejimi", default=True)
    click_service_id = models.CharField("Click service_id", max_length=32, blank=True)
    click_merchant_id = models.CharField("Click merchant_id", max_length=32, blank=True)
    click_secret = ShifrlanganMaydon("Click SECRET_KEY", max_length=128, blank=True)
    # TezCheck — bitta ulanish bilan Click, Payme, Uzum va Uzcard/Humo kartalari (to'lov sahifasida mijoz tanlaydi)
    tezcheck_api_kalit = ShifrlanganMaydon("TezCheck API kaliti", max_length=200, blank=True)
    tezcheck_kassa_kodi = models.CharField("TezCheck kassa kodi", max_length=64, blank=True)
    tezcheck_webhook_sir = ShifrlanganMaydon("TezCheck webhook siri", max_length=200, blank=True)
    # "Ulanishni tekshirish"da kassadan olingan usullar [{"code": "click", "name": "Click"}, ...] —
    # do'kon sahifasida faqat shu tizimlar logosi ko'rinadi
    tezcheck_usullar = models.JSONField("TezCheck kassadagi usullar", default=list, blank=True)
    tezcheck_sinov = models.BooleanField("TezCheck sinov to'lovlarini ham qabul qilish", default=False,
                                         help_text="Faqat ulanishni tekshirish uchun: sinov to'lovi ham qarzni kamaytiradi")
    yangilangan = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Onlayn to'lov sozlamasi"

    @property
    def payme_yoqilgan(self):
        return bool(self.payme_merchant_id and self.payme_kalit)

    @property
    def click_yoqilgan(self):
        return bool(self.click_service_id and self.click_merchant_id and self.click_secret)

    @property
    def tezcheck_yoqilgan(self):
        # Webhook ixtiyoriy: to'lov holati TezCheck API'dan ham so'raladi (do'kon sahifaga qaytganda)
        return bool(self.tezcheck_api_kalit and self.tezcheck_kassa_kodi)

    @property
    def birortasi_yoqilgan(self):
        return self.payme_yoqilgan or self.click_yoqilgan or self.tezcheck_yoqilgan


class OnlaynTolov(models.Model):
    """Do'konning distribyutorga onlayn to'lovi (Payme yoki Click). Muvaffaqiyatli bo'lsa —
    DistribyutorTolov yoziladi va qarz kamayadi. Bekor qilinsa (Payme refund) — o'sha yozuv o'chadi."""
    PROVAYDER = [('payme', 'Payme'), ('click', 'Click'), ('tezcheck', 'TezCheck')]
    KANAL_NOMI = {'payme': 'Payme', 'click': 'Click', 'uzum': 'Uzum', 'karta': 'Uzcard/Humo', 'uzcard': 'Uzcard', 'humo': 'Humo'}
    HOLAT = [('yangi', 'Yangi'), ('kutilmoqda', "To'lov jarayonida"), ('tolandi', "To'landi"), ('bekor', 'Bekor')]
    distribyutor = models.ForeignKey(DistribyutorProfil, on_delete=models.CASCADE, related_name='onlayn_tolovlar')
    dokon = models.ForeignKey(DokonEgasiProfil, on_delete=models.CASCADE, related_name='onlayn_tolovlar')
    provayder = models.CharField(max_length=10, choices=PROVAYDER)
    summa = models.DecimalField(max_digits=15, decimal_places=2)
    holat = models.CharField(max_length=12, choices=HOLAT, default='yangi')
    tashqi_id = models.CharField(max_length=64, blank=True, db_index=True,
                                 help_text="Payme tranzaksiya id, Click click_trans_id yoki TezCheck hisob (link_...) id")
    # TezCheck: mijoz to'lov sahifasida tanlagan tizim (provider_code) va to'lov havolasi (faqat bir marta beriladi)
    kanal = models.CharField(max_length=20, blank=True)
    tolov_url = models.URLField(max_length=500, blank=True)
    # Payme holati: 1 yaratildi, 2 bajarildi, -1 bekor, -2 bajarilgandan keyin bekor (refund)
    payme_holat = models.SmallIntegerField(null=True, blank=True)
    payme_yaratildi = models.BigIntegerField(null=True, blank=True)   # ms (Payme formatida)
    payme_bajarildi = models.BigIntegerField(null=True, blank=True)
    payme_bekor = models.BigIntegerField(null=True, blank=True)
    bekor_sabab = models.SmallIntegerField(null=True, blank=True)
    tolov = models.OneToOneField(DistribyutorTolov, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='onlayn')
    yaratdi = models.ForeignKey('users.CustomUser', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    yaratilgan = models.DateTimeField(auto_now_add=True)
    tolangan = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Onlayn to'lov"
        verbose_name_plural = "Onlayn to'lovlar"
        ordering = ['-yaratilgan']

    @property
    def usul_nomi(self):
        """'Payme', 'Click'; TezCheck orqali bo'lsa haqiqiy tizim bilan: 'Uzum (TezCheck)'."""
        if self.provayder != 'tezcheck':
            return self.get_provayder_display()
        kanal = (self.kanal or '').lower()
        k = self.KANAL_NOMI.get(kanal, kanal.capitalize())
        return f"{k} (TezCheck)" if k else "TezCheck"

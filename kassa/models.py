import uuid
from decimal import Decimal
from django.db import models
from django.utils import timezone
from datetime import time as _time, timedelta
from users.models import DokonEgasiProfil, CustomUser
from users.shifr import ShifrlanganMaydon
from mahsulot.models import Mahsulot


class AvtoHisobotSozlama(models.Model):
    """Do'kon egasi tanlagan avtomatik Telegram hisobot sozlamalari.
    - kunlik_vaqt: har kuni shu vaqtda kunlik savdo hisoboti botga yuboriladi
    - ombor_vaqt: har kuni ertalab shu vaqtda ombor prognozi (X kun qoldi) yuboriladi
    """
    dokon = models.OneToOneField(DokonEgasiProfil, on_delete=models.CASCADE,
                                 related_name='avto_hisobot')
    kunlik_yoq = models.BooleanField(default=True)      # kunlik hisobot yoqilganmi
    kunlik_vaqt = models.TimeField(default=_time(21, 0))
    ombor_yoq = models.BooleanField(default=True)       # ombor prognozi yoqilganmi
    ombor_vaqt = models.TimeField(default=_time(8, 0))
    oxirgi_kunlik = models.DateField(null=True, blank=True)   # takror yubormaslik uchun
    oxirgi_ombor = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = 'Avto hisobot sozlama'
        verbose_name_plural = 'Avto hisobot sozlamalar'

    def __str__(self):
        return f"{self.dokon.dokon_nomi} avto-hisobot"


class Smena(models.Model):
    """Sotuvchi smenasi. Smena ochiq bo'lmasa kassada sotib bo'lmaydi.
    Yopilganda o'sha smena hisoboti do'kon egasiga Telegramga yuboriladi."""
    HOLAT = [('ochiq', 'Ochiq'), ('yopiq', 'Yopiq')]
    dokon = models.ForeignKey(DokonEgasiProfil, on_delete=models.CASCADE, related_name='smenalar')
    sotuvchi = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True)
    ochilgan = models.DateTimeField(auto_now_add=True)
    yopilgan = models.DateTimeField(null=True, blank=True)
    holat = models.CharField(max_length=10, choices=HOLAT, default='ochiq')

    # ── Pul verkasi (Z-hisobot) ──
    # Smena ochilganda kassadagi boshlang'ich naqd (float).
    boshlangich_naqd = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Smena yopilganda kassir REAL sanagan naqd.
    real_naqd = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    # Tizim kutgan naqd (boshlang'ich + naqd sotuv − naqd qaytarish) — yopishda saqlanadi.
    kutilgan_naqd = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    # Farq = real − kutilgan (manfiy = kamomad, musbat = ortiqcha).
    naqd_farq = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ['-ochilgan']
        verbose_name = 'Smena'
        verbose_name_plural = 'Smenalar'
        constraints = [
            models.UniqueConstraint(
                fields=['dokon'], condition=models.Q(holat='ochiq'),
                name='bitta_dokonda_faqat_bitta_ochiq_smena',
            ),
        ]

    def __str__(self):
        return f"{self.dokon.dokon_nomi} · {self.ochilgan:%d.%m %H:%M} ({self.holat})"

    @property
    def eskirgan(self):
        """Ochiq smena 20 soatdan oshgan — kecha yopilmay qolgan (kunlik naqd verka buziladi)."""
        return self.holat == 'ochiq' and self.ochilgan < timezone.now() - timedelta(hours=20)

    @property
    def verka_holati(self):
        """'yoq' | 'mos' | 'kamomad' | 'ortiqcha' — naqd sanoq natijasi."""
        if self.real_naqd is None or self.naqd_farq is None:
            return 'yoq'
        if self.naqd_farq == 0:
            return 'mos'
        return 'kamomad' if self.naqd_farq < 0 else 'ortiqcha'


class Kassa(models.Model):
    dokon = models.OneToOneField(
        DokonEgasiProfil, on_delete=models.CASCADE, related_name='kassa'
    )
    balans = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    yangilangan = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.dokon.dokon_nomi} kassa"

    class Meta:
        verbose_name = 'Kassa'


class SavdoChek(models.Model):
    TOLASH = [
        ('naqd', 'Naqd'),
        ('karta', 'Karta'),
        ('qarz', 'Qarz'),
    ]
    dokon = models.ForeignKey(DokonEgasiProfil, on_delete=models.CASCADE)
    sotuvchi = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True
    )
    jami = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    chegirma = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    to_langan = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    qaytim = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    tolash_turi = models.CharField(max_length=10, choices=TOLASH, default='naqd')
    # Karta to'lovi qaysi yo'l bilan olindi (bank ko'chirmasi bilan solishtirish va hisobot uchun)
    KARTA_USUL = [('pos', 'POS terminal'), ('softpos', 'Telefon (NFC)'), ('qr', 'QR / onlayn')]
    karta_usul = models.CharField(max_length=8, choices=KARTA_USUL, blank=True, default='')
    # Terminal chekidagi raqam (RRN / chek №) — ixtiyoriy; bank ko'chirmasida aynan shu raqam bo'ladi
    terminal_ref = models.CharField(max_length=32, blank=True, default='')
    token = models.UUIDField(default=uuid.uuid4, editable=False, db_index=True, null=True)
    # Oflayn kassada yaratilgan sotuvning qurilmadagi ID'si — sinxronda takror yozilmasligi uchun
    client_uuid = models.CharField(max_length=40, null=True, blank=True, unique=True)
    oflayn = models.BooleanField(default=False, help_text="Internet yo'q paytda qilingan sotuv")
    yaratilgan = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Chek #{self.id}"

    class Meta:
        verbose_name = 'Savdo Chek'
        # Hisobot/dashboard/soliq: "shu do'konning shu oraliqdagi cheklari" — eng tez o'sadigan jadval
        indexes = [models.Index(fields=['dokon', 'yaratilgan'], name='savdochek_dokon_sana')]

    @property
    def qaytarilgan_summa(self):
        """Shu chek bo'yicha jami qaytarilgan pul."""
        return self.qaytarishlar.aggregate(s=models.Sum('summa'))['s'] or Decimal('0')

    @property
    def qaytarish_holati(self):
        """'yoq' | 'qisman' | 'toliq' — chek qaytarilganmi."""
        q = self.qaytarilgan_summa
        if not q:
            return 'yoq'
        return 'toliq' if q >= self.jami else 'qisman'


class SavdoChekMahsulot(models.Model):
    chek = models.ForeignKey(
        SavdoChek, on_delete=models.CASCADE, related_name='mahsulotlar'
    )
    mahsulot = models.ForeignKey(
        Mahsulot, on_delete=models.SET_NULL, null=True, blank=True
    )
    mahsulot_nomi = models.CharField(max_length=200)
    ikpu = models.CharField(max_length=17, blank=True, default='')   # sotuv paytidagi IKPU (o'zgarmaydi)
    sotib_olish_narxi = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text="Sotuv paytidagi tan narx (aniq foyda hisobi uchun muhrlanadi)"
    )
    soni = models.DecimalField(max_digits=12, decimal_places=3)
    narx = models.DecimalField(max_digits=12, decimal_places=2)
    jami = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    def __str__(self):
        return f"{self.mahsulot_nomi} x{self.soni}"

    class Meta:
        verbose_name = 'Chek Mahsulot'

    @property
    def qaytarilgan_soni(self):
        """Bu qatordan hozirgacha necha dona qaytarilgan."""
        return self.qaytarish_itemlari.aggregate(s=models.Sum('soni'))['s'] or 0

    @property
    def qolgan_qaytarish(self):
        """Yana necha dona qaytarish mumkin (sotilgan − qaytarilgan)."""
        return self.soni - self.qaytarilgan_soni


class Qaytarish(models.Model):
    """Sotilgan mahsulotni qaytarish (refund).
    Asl chek O'ZGARMAYDI — bu alohida audit yozuvi. Har qaytarishda tovar
    omborga qaytadi va pul kassadan chiqadi (yoki qarzdan kamayadi)."""
    SABAB = [
        ('nuqson', 'Nuqsonli / buzuq tovar'),
        ('mijoz', 'Mijoz fikri o\'zgardi'),
        ('xato', 'Kassir xatosi'),
        ('muddat', 'Muddati o\'tgan'),
        ('boshqa', 'Boshqa sabab'),
    ]
    dokon = models.ForeignKey(DokonEgasiProfil, on_delete=models.CASCADE,
                              related_name='qaytarishlar')
    chek = models.ForeignKey(SavdoChek, on_delete=models.CASCADE,
                             related_name='qaytarishlar')
    sotuvchi = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True)
    summa = models.DecimalField(max_digits=15, decimal_places=2, default=0)  # qaytarilgan pul
    sabab = models.CharField(max_length=10, choices=SABAB, default='boshqa')
    izoh = models.TextField(blank=True)
    # Pul qayerdan chiqdi: kassadan (naqd/karta) yoki qarzdan kamaydimi
    kassadan = models.BooleanField(default=True)
    # Kassadan AYNAN qancha chiqdi. Qisman to'langan qarz chekida qaytarishning bir qismi qolgan qarzdan
    # ayiriladi, faqat ortig'i kassadan beriladi — smena verkasi va hisobot shu summani oladi.
    kassadan_summa = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    yaratilgan = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-yaratilgan']
        verbose_name = 'Qaytarish'
        verbose_name_plural = 'Qaytarishlar'

    def __str__(self):
        return f"Qaytarish #{self.id} · chek #{self.chek_id}"


class QaytarishItem(models.Model):
    qaytarish = models.ForeignKey(Qaytarish, on_delete=models.CASCADE,
                                  related_name='mahsulotlar')
    chek_mahsulot = models.ForeignKey(
        SavdoChekMahsulot, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='qaytarish_itemlari'
    )
    mahsulot = models.ForeignKey(Mahsulot, on_delete=models.SET_NULL, null=True, blank=True)
    mahsulot_nomi = models.CharField(max_length=200)
    soni = models.DecimalField(max_digits=12, decimal_places=3)
    narx = models.DecimalField(max_digits=12, decimal_places=2)
    jami = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    def __str__(self):
        return f"{self.mahsulot_nomi} x{self.soni} (qaytdi)"


def telefon_kalit(telefon):
    """Telefonni solishtirish kaliti: oxirgi 9 raqam (+998 90 123-45-67 == 901234567)."""
    raqam = ''.join(ch for ch in str(telefon or '') if ch.isdigit())
    return raqam[-9:] if len(raqam) >= 7 else ''


class Qarzdor(models.Model):
    """Nasiyaga oladigan doimiy mijoz — barcha qarz cheklari shu kartochkaga yig'iladi."""
    dokon = models.ForeignKey(DokonEgasiProfil, on_delete=models.CASCADE, related_name='qarzdorlar')
    ism = models.CharField(max_length=200)
    telefon = models.CharField(max_length=20, blank=True)
    telefon_kalit = models.CharField(max_length=9, blank=True, db_index=True)
    izoh = models.CharField(max_length=255, blank=True)
    yaratilgan = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Qarzdor'
        verbose_name_plural = 'Qarzdorlar'
        constraints = [models.UniqueConstraint(
            fields=['dokon', 'telefon_kalit'], condition=~models.Q(telefon_kalit=''),
            name='uniq_dokon_qarzdor_telefon')]

    def save(self, *args, **kwargs):
        self.telefon_kalit = telefon_kalit(self.telefon)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.ism


class QarzDaftar(models.Model):
    dokon = models.ForeignKey(DokonEgasiProfil, on_delete=models.CASCADE)
    qarzdor = models.ForeignKey(Qarzdor, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='qarzlar')
    mijoz_ism = models.CharField(max_length=200)
    mijoz_telefon = models.CharField(max_length=20, blank=True)
    chek = models.ForeignKey(
        SavdoChek, on_delete=models.SET_NULL, null=True, blank=True
    )
    # summa — QOLGAN (to'lanmagan) qarz. Qisman to'lovda kamayadi, 0 bo'lganda to_langan=True.
    # Dastlabki qarz = summa + tolangan_summa (jami_qarz).
    summa = models.DecimalField(max_digits=15, decimal_places=2)
    tolangan_summa = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    to_langan = models.BooleanField(default=False)
    to_langan_sana = models.DateTimeField(blank=True, null=True)
    qaytarish_sana = models.DateField(blank=True, null=True,
                                      help_text="Mijoz qarzni qaytarishga va'da bergan sana")
    izoh = models.TextField(blank=True)
    yaratilgan = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.mijoz_ism} - {self.summa}"

    @property
    def jami_qarz(self):
        """Dastlabki qarz summasi (qolgan + to'langan)."""
        return (self.summa or 0) + (self.tolangan_summa or 0)

    class Meta:
        verbose_name = 'Qarz Daftar'

class QarzTolov(models.Model):
    """Qarzga qilingan har bir to'lov (qisman yoki to'liq) — tarix va smena verkasi uchun."""
    TOLOV_TURI = [('naqd', 'Naqd'), ('karta', 'Karta')]
    qarz = models.ForeignKey(QarzDaftar, on_delete=models.CASCADE, related_name='tolovlar')
    dokon = models.ForeignKey(DokonEgasiProfil, on_delete=models.CASCADE, related_name='qarz_tolovlari')
    summa = models.DecimalField(max_digits=15, decimal_places=2)
    tolov_turi = models.CharField(max_length=10, choices=TOLOV_TURI, default='naqd')
    qabul_qildi = models.ForeignKey('users.CustomUser', on_delete=models.SET_NULL, null=True, blank=True)
    sana = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "Qarz to'lovi"
        verbose_name_plural = "Qarz to'lovlari"
        ordering = ['-sana']

    def __str__(self):
        return f"{self.qarz_id}: {self.summa}"


class DokonOnlaynSozlama(models.Model):
    """Do'konning o'z to'lov kassasi: kassada QR orqali onlayn to'lov — pul to'g'ridan-to'g'ri DO'KONGA tushadi
    (Payme Business). TezCheck bu yerda yo'q: u faqat platforma obunasi uchun.
    Kalit bazada shifrlangan (users/shifr.py), sahifaga hech qachon to'liq chiqmaydi."""
    dokon = models.OneToOneField(DokonEgasiProfil, on_delete=models.CASCADE, related_name='onlayn_sozlama')
    payme_merchant_id = models.CharField("Payme kassa ID", max_length=64, blank=True)
    payme_kalit = ShifrlanganMaydon("Payme kassa kaliti", max_length=200, blank=True)
    payme_sinov = models.BooleanField("Payme sinov (test) kassasi", default=False)
    # ── Karta orqali (P2P): bank API'siz — mijoz Payme/Click/bank ilovasida shu kartaga o'tkazadi,
    # do'kon egasi SMS'dan pul tushganini ko'rib tasdiqlaydi. Raqam bazada shifrlangan.
    karta_raqam = ShifrlanganMaydon("Karta raqami", max_length=19, blank=True)
    karta_egasi = models.CharField("Karta egasi (F.I.Sh.)", max_length=100, blank=True)
    karta_sotuvchi_tasdiqlaydi = models.BooleanField(
        "Sotuvchi ham «Pul tushdi» ni bosa oladi", default=False,
        help_text="O'chiq bo'lsa — faqat do'kon egasi tasdiqlaydi (SMS egasining telefoniga keladi)")
    yangilangan = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Do'kon onlayn to'lov sozlamasi"

    @property
    def payme_yoqilgan(self):
        return bool(self.payme_merchant_id and self.payme_kalit)

    @property
    def karta_yoqilgan(self):
        return bool(self.karta_raqam and self.karta_egasi)

    @property
    def birortasi_yoqilgan(self):
        return self.payme_yoqilgan or self.karta_yoqilgan


class KassaOnlaynTolov(models.Model):
    """Kassadagi QR to'lov: do'konning Payme kassasiga chek yoki do'kon kartasiga P2P o'tkazma
    (eski yozuvlarda — TezCheck). To'langach sotuv (SavdoChek) shu yozuvga bog'lanadi.

    Karta (P2P) holatlari: kutilmoqda -> (mijoz «To'ladim» bosdi) tekshirilmoqda -> (egasi SMS'ni ko'rib) tolandi | bekor."""
    HOLAT = [('kutilmoqda', "To'lov kutilmoqda"), ('tekshirilmoqda', "Mijoz to'ladi - tekshirilmoqda"),
             ('tolandi', "To'landi"), ('bekor', 'Bekor'),
             ('qaytarish_kutilmoqda', "Qaytarish kutilmoqda (qo'lda)")]
    PROVAYDER = [('tezcheck', 'TezCheck'), ('payme', "Payme (to'g'ridan-to'g'ri)"), ('karta', "Karta (P2P)")]
    KANAL_NOMI = {'payme': 'Payme', 'click': 'Click', 'uzum': 'Uzum', 'karta': 'Karta'}
    dokon = models.ForeignKey(DokonEgasiProfil, on_delete=models.CASCADE, related_name='kassa_onlayn_tolovlar')
    summa = models.DecimalField(max_digits=15, decimal_places=2)
    holat = models.CharField(max_length=24, choices=HOLAT, default='kutilmoqda')
    provayder = models.CharField(max_length=10, choices=PROVAYDER, default='payme')
    tashqi_id = models.CharField(max_length=64, blank=True, db_index=True,
                                 help_text="Payme tranzaksiya id")
    tolov_url = models.CharField(max_length=500, blank=True)
    kanal = models.CharField(max_length=20, blank=True, help_text="Mijoz tanlagan tizim: click/payme/uzum/karta")
    chek = models.OneToOneField(SavdoChek, on_delete=models.SET_NULL, null=True, blank=True, related_name='onlayn_tolov')
    yaratdi = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True)
    yaratilgan = models.DateTimeField(auto_now_add=True)
    tolangan = models.DateTimeField(null=True, blank=True)
    # Payme Merchant API tranzaksiya holati: 0 — yo'q, 1 — yaratildi, 2 — bajarildi, -1/-2 — bekor
    payme_holat = models.SmallIntegerField(default=0)
    payme_yaratildi = models.BigIntegerField(null=True, blank=True)
    payme_bajarildi = models.BigIntegerField(null=True, blank=True)
    payme_bekor = models.BigIntegerField(null=True, blank=True)
    bekor_sabab = models.SmallIntegerField(null=True, blank=True)
    # Qo'lda tekshirish kerak bo'lgan holatlar (refund bajarilmadi, savat summasi mos emas) izohi
    izoh = models.CharField(max_length=255, blank=True)
    # ── Karta (P2P) ──
    # Ochiq to'lov sahifasi kaliti (/checkout/tolov/<token>/) — QR shu sahifaga olib boradi. Payme yozuvlarida bo'sh.
    token = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    # QR yaratilgan paytdagi karta (egasi keyin kartani almashtirsa ham, mijoz ko'rgan karta saqlanadi)
    karta_raqam = ShifrlanganMaydon(max_length=19, blank=True)
    karta_egasi = models.CharField(max_length=100, blank=True)
    mijoz_toladi = models.DateTimeField(null=True, blank=True, help_text="Mijoz «To'ladim» ni bosgan vaqt")
    tasdiqladi = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='tasdiqlagan_karta_tolovlar', help_text="«Pul tushdi» ni bosgan")

    class Meta:
        verbose_name = "Kassa QR to'lovi"
        verbose_name_plural = "Kassa QR to'lovlari"
        ordering = ['-id']

    def __str__(self):
        return f"KS-{self.id}: {self.summa} ({self.holat})"

    @property
    def usul_nomi(self):
        return self.KANAL_NOMI.get(self.kanal, self.kanal.capitalize() if self.kanal else 'QR')

    @property
    def karta_oxiri(self):
        return (self.karta_raqam or '')[-4:]

import re

from django.db import models
from users.models import DokonEgasiProfil

# Ochish havolasida ruxsat etilmagan sxemalar (kassir brauzerida skript ishga tushmasin)
_TAQIQ_SXEMA = ('javascript', 'data', 'vbscript', 'file', 'blob', 'about')


class DokonSozlama(models.Model):
    dokon = models.OneToOneField(
        DokonEgasiProfil, on_delete=models.CASCADE, related_name='sozlama'
    )
    ish_vaqti_boshlanish = models.TimeField(default='08:00')
    ish_vaqti_tugash = models.TimeField(default='21:00')
    dam_olish_kuni = models.CharField(max_length=20, blank=True)
    ochiq = models.BooleanField(default=True)

    # ── Kartadan to'lov qabul qilish ──
    # Pul HAR DOIM bank orqali to'g'ridan-to'g'ri do'kon hisobiga tushadi — Savdoyim faqat sotuvni yozadi.
    #  pos      — oddiy POS terminal (bank bergan qurilma)
    #  softpos  — telefonning o'zi terminal: bankning SoftPOS ilovasi (NFC, Android) — mijoz kartani tegizadi
    KARTA_QABUL = [('pos', 'POS terminal'), ('softpos', 'Telefon — NFC (SoftPOS)'), ('ikkalasi', 'Ikkalasi ham')]
    karta_qabul = models.CharField("Kartadan to'lov", max_length=10, choices=KARTA_QABUL, default='pos')
    softpos_ilova = models.CharField("SoftPOS ilova nomi", max_length=60, blank=True,
                                     help_text="Kassada tugmada ko'rinadi, masalan: MARTA")
    # Bank ilovani summa bilan ochish usulini bersa (deep link / intent), shu yerga yoziladi:
    # {summa} — so'm, {summa_tiyin} — tiyin, {chek} — kassadagi sotuv belgisi. Bo'sh — summa nusxalanadi,
    # kassir ilovani o'zi ochadi. Kassa kodi o'zgarmaydi: yangi bank = faqat shu havola.
    softpos_havola = models.CharField("SoftPOS ochish havolasi", max_length=300, blank=True)

    @property
    def pos_bor(self):
        return self.karta_qabul in ('pos', 'ikkalasi')

    @property
    def softpos_bor(self):
        return self.karta_qabul in ('softpos', 'ikkalasi')

    @staticmethod
    def havola_xatosi(havola):
        """Ochish havolasi xavfsizmi: sxema bor va skript/fayl sxemasi emas. Xato matni yoki None."""
        havola = (havola or '').strip()
        if not havola:
            return None
        m = re.match(r'^([a-zA-Z][a-zA-Z0-9+.\-]*):', havola)
        if not m or m.group(1).lower() in _TAQIQ_SXEMA:
            return "Havola intent://, https:// yoki ilova sxemasi (masalan marta://) bilan boshlanishi kerak"
        if any(c in havola for c in '<>"\'` '):
            return "Havolada bo'sh joy, qo'shtirnoq yoki < > bo'lmasin"
        return None

    def __str__(self):
        return f"{self.dokon.dokon_nomi} sozlamalari"

    class Meta:
        verbose_name = 'Dokon Sozlama'

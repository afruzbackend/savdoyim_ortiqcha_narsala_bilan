# -*- coding: utf-8 -*-
"""Rasmlarni yuklashda avtomatik kichraytirish/siqish yordamchisi.

Telefon suratlari ko'pincha 3-5 MB bo'ladi, lekin sayt ularni kichik
kartochka/thumbnail sifatida ko'rsatadi. Bu funksiya faqat SHU so'rovda
yuklangan yangi faylni (UploadedFile) siqadi — bazadan o'qilgan eski
rasm qayta siqilmaydi (masalan `save(update_fields=[...])` da).

Natija — WebP (bir xil sifatda JPEG'dan ~30% kichik, barcha zamonaviy
brauzerlar ko'rsatadi). Bazaga faqat fayl YO'LI yoziladi, rasmning o'zi
diskda turadi — baza og'irlashmaydi.

Server yukini kamaytirish uchun:
  * brauzer rasmni yuklashdan OLDIN o'zi kichraytiradi (static/js/asos.js);
  * JPEG `draft()` bilan kerakli o'lchamga yaqin qilib o'qiladi — 12 MP
    suratni to'liq ochmaydi (RAM va CPU bir necha barobar kam);
  * juda katta (soxta/"bomba") rasmlar umuman ochilmaydi.
"""
import os
from io import BytesIO

from django.core.files.base import ContentFile, File

# Bundan katta rasm (piksel soni) ochilmaydi — "decompression bomb" va RAM tugashidan himoya.
# 50 MP — eng zo'r telefon kamerasidan ham katta.
MAX_PIKSEL = 50_000_000

# Har bir rasm turi uchun (eng katta tomon px, WebP sifati). Modellar shu qiymatlarni ishlatadi,
# `manage.py rasmlarni_siq` ham eski rasmlarni shu o'lchamlarga keltiradi.
OLCHAMLAR = {
    'mahsulotlar': (1000, 78),     # mahsulot rasmi (kartochka + ko'rish sahifasi)
    'sharh_rasmlar': (900, 75),    # sharh rasmlari
    'barkodlar': (800, 78),        # umumiy barkod katalogi
    'users': (400, 78),            # avatar
    'dokon_logolar': (400, 80),    # do'kon logosi
}
STANDART = (1000, 78)


def _siq(manba, max_tomon, sifat):
    """Rasmni ochib, kichraytirib WebP baytlarini qaytaradi. Rasm bo'lmasa — Exception."""
    from PIL import Image, ImageOps

    img = Image.open(manba)
    if img.width * img.height > MAX_PIKSEL:
        raise ValueError('Rasm juda katta')
    # JPEG'ni kerakli o'lchamga yaqin qilib dekodlash (1/2, 1/4, 1/8) — tez va kam RAM
    if img.format == 'JPEG':
        img.draft('RGB', (max_tomon * 2, max_tomon * 2))
    img = ImageOps.exif_transpose(img)  # telefon suratini to'g'ri buramiz
    # Shaffof fon (PNG logo) saqlanadi, qolgani RGB
    if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
        img = img.convert('RGBA')
    else:
        img = img.convert('RGB')
    img.thumbnail((max_tomon, max_tomon), Image.LANCZOS)  # faqat kichraytiradi
    buf = BytesIO()
    # method=4 — siqish/CPU muvozanati (6 juda sekin). EXIF (GPS joylashuv!) yozilmaydi.
    img.save(buf, format='WEBP', quality=sifat, method=4)
    return buf.getvalue()


def rasm_optimallash(field, max_tomon=None, sifat=None):
    """`field` (ImageField qiymati) yangi yuklangan bo'lsa — uni WebP'ga
    aylantirib, eng katta tomonini `max_tomon` px gacha kichraytiradi va
    `sifat` bilan siqadi. O'zgartirish model .save() dan OLDIN, xotirada
    bajariladi (fayl hali storage'ga yozilmagan).
    `max_tomon`/`sifat` berilmasa — OLCHAMLAR dan upload_to papkasiga qarab olinadi."""
    # Faqat hali diskka yozilmagan YANGI faylni siqamiz (yuklangan UploadedFile yoki
    # kod bergan ContentFile — Open Food Facts, barkod importi). Bazadagi eski rasm qayta siqilmaydi.
    # Diskdan o'chib ketgan eski rasm .file ga murojaatda FileNotFoundError beradi — saqlash buzilmasin.
    if not field or getattr(field, '_committed', True):
        return
    try:
        if not isinstance(getattr(field, 'file', None), File):
            return
    except OSError:
        return
    try:
        import PIL  # noqa: F401
    except Exception:
        # Pillow bo'lmasa rasmni tekshirib bo'lmaydi — xavfsizlik uchun saqlamaymiz
        setattr(field.instance, field.field.attname, '')
        return

    if max_tomon is None or sifat is None:
        papka = str(getattr(field.field, 'upload_to', '') or '').strip('/')
        st_tomon, st_sifat = OLCHAMLAR.get(papka, STANDART)
        max_tomon = max_tomon or st_tomon
        sifat = sifat or st_sifat

    try:
        field.file.seek(0)
        data = _siq(field.file, max_tomon, sifat)
    except Exception:
        # Rasm emas (yoki buzuq/juda katta) — faylni SAQLAMAYMIZ (HTML/skript yuklashdan himoya)
        setattr(field.instance, field.field.attname, '')
        return

    asos = os.path.splitext(os.path.basename(field.name))[0]
    field.save(f'{asos}.webp', ContentFile(data), save=False)


def rasm_haqiqiymi(fayl):
    """Yuklangan fayl haqiqiy rasm ekanini Pillow bilan tekshiradi (kengaytmaga ishonmaydi)."""
    try:
        from PIL import Image
        pos = fayl.tell() if hasattr(fayl, 'tell') else 0
        Image.open(fayl).verify()
        fayl.seek(pos)
        return True
    except Exception:
        return False

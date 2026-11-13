# -*- coding: utf-8 -*-
"""Fayl yuklash xavfsizligi — zararli/katta fayllarni to'sadi."""
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator

# Ruxsat etilgan hujjat turlari (distribyutor hujjatlari uchun)
hujjat_kengaytma = FileExtensionValidator(
    allowed_extensions=['pdf', 'jpg', 'jpeg', 'png', 'doc', 'docx', 'xls', 'xlsx']
)

# Ruxsat etilgan rasm turlari
rasm_kengaytma = FileExtensionValidator(
    allowed_extensions=['jpg', 'jpeg', 'png', 'webp', 'gif']
)


def fayl_hajmi(f, max_mb=5):
    """Fayl hajmini cheklaydi (standart 5 MB)."""
    if f and hasattr(f, 'size') and f.size > max_mb * 1024 * 1024:
        raise ValidationError(f"Fayl juda katta — {max_mb} MB dan oshmasin.")


def hujjat_hajmi(f):
    fayl_hajmi(f, max_mb=10)


def koordinata(qiymat, chegara):
    """Kenglik (chegara=90) / uzunlik (chegara=180): '41,31' -> 41.31; bo'sh -> None.
    Son emas, NaN/Infinity yoki chegaradan tashqari bo'lsa ValueError."""
    import math
    if qiymat is None or (isinstance(qiymat, str) and not qiymat.strip()):
        return None
    if isinstance(qiymat, bool):
        raise ValueError("koordinata son emas")
    try:
        son = float(str(qiymat).strip().replace(',', '.'))
    except (TypeError, ValueError):
        raise ValueError("koordinata son emas")
    if not math.isfinite(son) or abs(son) > chegara:
        raise ValueError("koordinata chegaradan tashqarida")
    return son


def telefon_kaliti(telefon):
    """Telefonni solishtirish kaliti: oxirgi 9 raqam ('+998 90 123-45-67' == '901234567').
    To'liq raqam bo'lmasa (9 tadan kam raqam) — bo'sh satr."""
    raqam = ''.join(ch for ch in str(telefon or '') if ch.isdigit())
    return raqam[-9:] if len(raqam) >= 9 else ''

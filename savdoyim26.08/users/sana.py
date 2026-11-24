"""Sana bo'yicha filtr uchun vaqt chegaralari.

`yaratilgan__date__gte=sana` yozilsa PostgreSQL har bir qatorni sanaga aylantiradi va
(dokon, yaratilgan) indeksini ishlata olmaydi. O'rniga mahalliy vaqt bo'yicha aniq
chegara beriladi:  yaratilgan__gte=kun_boshi(sana), yaratilgan__lt=kun_oxiri(sana).
"""
from datetime import datetime, time, timedelta

from django.utils import timezone


def kun_boshi(sana):
    """Sana boshlanishi (mahalliy 00:00) — `__gte` uchun."""
    return timezone.make_aware(datetime.combine(sana, time.min), timezone.get_current_timezone())


def kun_oxiri(sana):
    """Keyingi kun boshlanishi — `__lt` uchun (sana oxirigacha hammasi kiradi)."""
    return kun_boshi(sana + timedelta(days=1))

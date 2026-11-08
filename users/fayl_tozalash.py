"""Yuklangan fayllar (rasm, logo, hujjat) diskda yetim qolib, joyni to'ldirmasligi uchun.

Rasmlar bazada emas — MEDIA_ROOT papkasida fayl bo'lib turadi, bazada faqat yo'li saqlanadi.
Django esa yozuv o'chirilganda yoki rasm almashtirilganda eski faylni o'chirmaydi. Shu modul:
  • yozuv o'chirilsa — uning fayllarini,
  • fayl maydoni boshqa faylga almashtirilsa — eskisini
tranzaksiya muvaffaqiyatli yakunlangach o'chiradi. Fayl boshqa biror yozuvda ishlatilayotgan bo'lsa
(masalan do'kon mahsuloti distribyutor rasmini ulashgan) — o'chirilmaydi.
"""
import logging

from django.apps import apps
from django.db import models, transaction
from django.db.models.signals import post_delete, pre_save

logger = logging.getLogger(__name__)


def fayl_maydonlari():
    """[(model, maydon_nomi), ...] — loyihadagi barcha FileField/ImageField'lar."""
    natija = []
    for m in apps.get_models():
        for f in m._meta.get_fields():
            if isinstance(f, models.FileField) and not f.auto_created:
                natija.append((m, f.name))
    return natija


def ishlatilmoqda(nom):
    """Fayl nomi biror yozuvda hali ham turibdimi."""
    return any(m._default_manager.filter(**{f: nom}).exists() for m, f in fayl_maydonlari())


def _ochir(storage, nom):
    if not nom:
        return
    try:
        if not ishlatilmoqda(nom) and storage.exists(nom):
            storage.delete(nom)
    except Exception:
        logger.warning("Faylni o'chirib bo'lmadi: %s", nom, exc_info=True)


def _keyin_ochir(storage, nom):
    transaction.on_commit(lambda: _ochir(storage, nom))


def _ochirilganda(sender, instance, **kwargs):
    for f in sender._meta.get_fields():
        if isinstance(f, models.FileField) and not f.auto_created:
            ff = getattr(instance, f.name, None)
            if ff and ff.name:
                _keyin_ochir(ff.storage, ff.name)


def _saqlanganda(sender, instance, raw=False, **kwargs):
    if raw or not instance.pk:
        return
    maydonlar = [f for f in sender._meta.get_fields() if isinstance(f, models.FileField) and not f.auto_created]
    if not maydonlar:
        return
    update_fields = kwargs.get('update_fields')
    if update_fields is not None:
        maydonlar = [f for f in maydonlar if f.name in update_fields]
        if not maydonlar:
            return
    eski = sender._default_manager.filter(pk=instance.pk).values(*[f.attname for f in maydonlar]).first()
    if not eski:
        return
    for f in maydonlar:
        eski_nom = eski.get(f.attname) or ''
        yangi = getattr(instance, f.attname)
        yangi_nom = getattr(yangi, 'name', yangi) or ''
        if eski_nom and eski_nom != yangi_nom:
            _keyin_ochir(f.storage, eski_nom)


def ulash():
    for m in {m for m, _ in fayl_maydonlari()}:
        uid = f'savdoyim_fayl_{m._meta.label_lower}'
        post_delete.connect(_ochirilganda, sender=m, dispatch_uid=uid + '_del', weak=False)
        pre_save.connect(_saqlanganda, sender=m, dispatch_uid=uid + '_save', weak=False)

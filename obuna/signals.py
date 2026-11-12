from django.db.models.signals import post_save
from django.dispatch import receiver

from users.models import DokonEgasiProfil


@receiver(post_save, sender=DokonEgasiProfil, dispatch_uid='obuna_sinov_berish')
def yangi_dokonga_sinov(sender, instance, created, raw=False, **kwargs):
    """Yangi do'kon — SINOV_KUNLARI kun bepul (barcha imkoniyatlar bilan)."""
    if created and not raw:
        from .services import obuna_ol
        obuna_ol(instance)

from django.apps import AppConfig
from django.core import checks


@checks.register(checks.Tags.security, deploy=True)
def tezcheck_webhook_siri(app_configs, **kwargs):
    """TezCheck ulangan, lekin webhook siri yo'q -> obuna to'lovlari faqat sahifa/cron orqali tasdiqlanadi."""
    from django.conf import settings
    if (getattr(settings, 'SAAS_TEZCHECK_API_KALIT', '') and getattr(settings, 'SAAS_TEZCHECK_KASSA_KODI', '')
            and not getattr(settings, 'SAAS_TEZCHECK_WEBHOOK_SIR', '')):
        return [checks.Warning(
            "SAAS_TEZCHECK_WEBHOOK_SIR bo'sh: obuna webhooklari 401 bilan rad etiladi.",
            hint="TezCheck kabinetidagi webhook sirini .env ga yozing (to'lov darhol tasdiqlanishi uchun).",
            id='obuna.W001')]
    return []


class ObunaConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'obuna'
    verbose_name = 'Obuna (SaaS)'

    def ready(self):
        from . import signals  # noqa: F401  — yangi do'konga sinov muddati

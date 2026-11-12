"""Kassada onlayn QR to'lov — barcha tariflarda (Start ham): do'kon uchun asosiy kerakli imkoniyat."""
from django.db import migrations


def oldinga(apps, schema_editor):
    apps.get_model('obuna', 'Tarif').objects.update(onlayn_qr=True)


class Migration(migrations.Migration):
    dependencies = [('obuna', '0003_imkoniyat_va_karta')]
    operations = [migrations.RunPython(oldinga, migrations.RunPython.noop)]

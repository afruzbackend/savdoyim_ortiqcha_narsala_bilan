# Tarozi mahsulotlariga PLU raqami (111, 435 ...) — kassada raqam yoki tarozi barkodi bilan topish.

import django.core.validators
from django.db import migrations, models
from django.db.models import Q

KASRLI = ('kg', 'litr', 'gramm', 'metr')


def mavjudlarga_plu(apps, schema_editor):
    Mahsulot = apps.get_model('mahsulot', 'Mahsulot')
    keyingi = {}
    for m in (Mahsulot.objects.filter(dokon__isnull=False, plu__isnull=True)
              .order_by('dokon_id', 'nomi')):
        if (m.birlik or '').lower() not in KASRLI:
            continue
        n = keyingi.get(m.dokon_id, 100)
        m.plu = n
        m.save(update_fields=['plu'])
        keyingi[m.dokon_id] = n + 1


class Migration(migrations.Migration):

    dependencies = [
        ('mahsulot', '0017_zavod_distribyutor'),
    ]

    operations = [
        migrations.AddField(
            model_name='mahsulot',
            name='plu',
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name='PLU raqami', validators=[
                django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(99999)]),
        ),
        migrations.RunPython(mavjudlarga_plu, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='mahsulot',
            constraint=models.UniqueConstraint(condition=Q(plu__isnull=False), fields=('dokon', 'plu'),
                                               name='uniq_dokon_plu'),
        ),
    ]

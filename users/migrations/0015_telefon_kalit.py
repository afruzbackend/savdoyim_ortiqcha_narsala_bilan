from django.db import migrations, models


def kalitlarni_toldir(apps, schema_editor):
    """Mavjud foydalanuvchilar: telefonning oxirgi 9 raqami (9 tadan kam bo'lsa — bo'sh)."""
    CustomUser = apps.get_model('users', 'CustomUser')
    yangilanadi = []
    for u in CustomUser.objects.exclude(telefon__isnull=True).exclude(telefon='').only('id', 'telefon').iterator():
        raqam = ''.join(ch for ch in u.telefon if ch.isdigit())
        if len(raqam) >= 9:
            u.telefon_kalit = raqam[-9:]
            yangilanadi.append(u)
    CustomUser.objects.bulk_update(yangilanadi, ['telefon_kalit'], batch_size=500)


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0014_dokon_sozlash_tugadi'),
    ]

    operations = [
        migrations.AddField(
            model_name='customuser',
            name='telefon_kalit',
            field=models.CharField(blank=True, db_index=True, default='', editable=False, max_length=9),
        ),
        migrations.RunPython(kalitlarni_toldir, migrations.RunPython.noop),
    ]

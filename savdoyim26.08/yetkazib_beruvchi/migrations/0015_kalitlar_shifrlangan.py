"""To'lov kalitlari bazada shifrlanadi (users/shifr.py) + TezCheck kassasidagi usullar ro'yxati.

Mavjud ochiq kalitlar shu migratsiyada shifrlanadi (o'qishda eski ochiq qiymat ham tushuniladi)."""
from django.db import migrations, models

import users.shifr

MAXFIY = ('payme_kalit', 'click_secret', 'tezcheck_api_kalit', 'tezcheck_webhook_sir')


def shifrla(apps, schema_editor):
    Sozlama = apps.get_model('yetkazib_beruvchi', 'OnlaynTolovSozlama')
    for s in Sozlama.objects.all():
        # Maydon o'qishda ochadi, yozishda shifrlaydi — qayta saqlash ochiq qiymatni shifrlaydi
        Sozlama.objects.filter(id=s.id).update(**{m: getattr(s, m) for m in MAXFIY})


def ochiq_qaytar(apps, schema_editor):
    from users.shifr import ochir
    from django.db import connection
    Sozlama = apps.get_model('yetkazib_beruvchi', 'OnlaynTolovSozlama')
    jadval = Sozlama._meta.db_table
    with connection.cursor() as c:
        for s in Sozlama.objects.all():
            for m in MAXFIY:
                c.execute(f'UPDATE {jadval} SET {m} = %s WHERE id = %s', [ochir(getattr(s, m)) or '', s.id])


class Migration(migrations.Migration):

    dependencies = [
        ('yetkazib_beruvchi', '0014_tezcheck'),
    ]

    operations = [
        migrations.AlterField(
            model_name='onlayntolovsozlama', name='payme_kalit',
            field=users.shifr.ShifrlanganMaydon(blank=True, max_length=128, verbose_name='Payme kalit (KEY)'),
        ),
        migrations.AlterField(
            model_name='onlayntolovsozlama', name='click_secret',
            field=users.shifr.ShifrlanganMaydon(blank=True, max_length=128, verbose_name='Click SECRET_KEY'),
        ),
        migrations.AlterField(
            model_name='onlayntolovsozlama', name='tezcheck_api_kalit',
            field=users.shifr.ShifrlanganMaydon(blank=True, max_length=200, verbose_name='TezCheck API kaliti'),
        ),
        migrations.AlterField(
            model_name='onlayntolovsozlama', name='tezcheck_webhook_sir',
            field=users.shifr.ShifrlanganMaydon(blank=True, max_length=200, verbose_name='TezCheck webhook siri'),
        ),
        migrations.AddField(
            model_name='onlayntolovsozlama', name='tezcheck_usullar',
            field=models.JSONField(blank=True, default=list, verbose_name='TezCheck kassadagi usullar'),
        ),
        migrations.RunPython(shifrla, ochiq_qaytar),
    ]

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('yetkazib_beruvchi', '0009_nasiyashart'),
        ('users', '0011_alter_customuser_rol_zavodprofil'),
    ]

    operations = [
        migrations.AddField(
            model_name='jonatma',
            name='olingan_vaqt',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='jonatma',
            name='yetkazilgan_vaqt',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='HaydovchiJoylashuv',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('lat', models.FloatField()),
                ('lng', models.FloatField()),
                ('aniqlik', models.FloatField(blank=True, help_text='GPS aniqligi, metr', null=True)),
                ('tezlik', models.FloatField(blank=True, help_text='m/s', null=True)),
                ('vaqt', models.DateTimeField(db_index=True)),
                ('yetkazuvchi', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                                  related_name='joylashuvlar', to='users.yetkazibberuvchiprofil')),
            ],
            options={
                'verbose_name': 'Haydovchi joylashuvi',
                'ordering': ['vaqt'],
                'indexes': [models.Index(fields=['yetkazuvchi', 'vaqt'], name='yetkazib_be_yetkazu_9544c1_idx')],
            },
        ),
    ]

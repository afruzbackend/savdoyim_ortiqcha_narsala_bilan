# Zavod -> Distribyutor + do'kon bilan nasiya hisob-kitobi (DistribyutorTolov)
# va jo'natmaning qaysi buyurtma asosida yaratilgani.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

from users.migratsiya_yordam import indeks_nomini_yangila


class Migration(migrations.Migration):

    dependencies = [
        ('yetkazib_beruvchi', '0005_alter_jonatmamahsulot_soni'),
        ('users', '0010_zavod_distribyutor'),
        ('buyurtma', '0009_zavod_distribyutor'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RenameField('jonatma', 'zavod', 'distribyutor'),
        migrations.RenameField('yetkazuvchisorov', 'zavod', 'distribyutor'),
        migrations.AlterField(
            model_name='jonatma',
            name='distribyutor',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                    related_name='jonatmalar', to='users.distribyutorprofil'),
        ),
        migrations.AlterField(
            model_name='yetkazuvchisorov',
            name='distribyutor',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                    related_name='yetkazuvchi_sorovlar', to='users.distribyutorprofil'),
        ),
        indeks_nomini_yangila('yetkazib_beruvchi_jonatma', 'zavod_id', 'distribyutor_id'),
        indeks_nomini_yangila('yetkazib_beruvchi_yetkazuvchisorov', 'zavod_id', 'distribyutor_id'),
        migrations.AlterField(
            model_name='jonatma',
            name='chiqish_sana',
            field=models.DateField(blank=True, help_text='Ombordan chiqqan kun', null=True),
        ),
        migrations.AddField(
            model_name='jonatma',
            name='buyurtma',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='jonatmalar', to='buyurtma.buyurtma'),
        ),
        migrations.CreateModel(
            name='DistribyutorTolov',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('summa', models.DecimalField(decimal_places=2, max_digits=15)),
                ('tolov_turi', models.CharField(choices=[('naqd', 'Naqd'), ('karta', 'Karta'),
                                                         ('otkazma', "Bank o'tkazmasi")],
                                                default='naqd', max_length=10)),
                ('izoh', models.CharField(blank=True, max_length=255)),
                ('yaratilgan', models.DateTimeField(auto_now_add=True)),
                ('distribyutor', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                                   related_name='tolovlar', to='users.distribyutorprofil')),
                ('dokon', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            related_name='distribyutor_tolovlari', to='users.dokonegasiprofil')),
                ('jonatma', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                              related_name='tolovlar', to='yetkazib_beruvchi.jonatma')),
                ('kiritdi', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                              related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': "Distribyutor to'lovi",
                'verbose_name_plural': "Distribyutor to'lovlari",
                'ordering': ['-yaratilgan'],
                'indexes': [models.Index(fields=['distribyutor', 'dokon'], name='yetkazib_be_distrib_a557f3_idx')],
            },
        ),
    ]

import django.db.models.deletion
from django.db import migrations, models

from users.migratsiya_yordam import indeks_nomini_yangila


class Migration(migrations.Migration):

    dependencies = [
        ('mahsulot', '0016_mahsulot_ikpu'),
        ('users', '0010_zavod_distribyutor'),
    ]

    operations = [
        migrations.RenameField('mahsulot', 'zavod', 'distribyutor'),
        migrations.AlterField(
            model_name='mahsulot',
            name='distribyutor',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='mahsulotlar', to='users.distribyutorprofil'),
        ),
        indeks_nomini_yangila('mahsulot_mahsulot', 'zavod_id', 'distribyutor_id'),
    ]

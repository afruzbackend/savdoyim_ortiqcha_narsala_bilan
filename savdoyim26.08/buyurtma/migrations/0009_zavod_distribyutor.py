import django.db.models.deletion
from django.db import migrations, models

from users.migratsiya_yordam import indeks_nomini_yangila


class Migration(migrations.Migration):

    dependencies = [
        ('buyurtma', '0008_alter_mijozbuyurtmaitem_soni_alter_savatitem_soni'),
        ('users', '0010_zavod_distribyutor'),
    ]

    operations = [
        migrations.RenameField('buyurtma', 'zavod', 'distribyutor'),
        migrations.AlterField(
            model_name='buyurtma',
            name='distribyutor',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    related_name='buyurtmalar', to='users.distribyutorprofil'),
        ),
        indeks_nomini_yangila('buyurtma_buyurtma', 'zavod_id', 'distribyutor_id'),
    ]

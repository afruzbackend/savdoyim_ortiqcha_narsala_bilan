# Zavod roli -> Distribyutor (bozor asosan distribyutorlar bilan ishlaydi).
# Ma'lumot yo'qolmaydi: jadval/ustunlar qayta nomlanadi, rol qiymatlari ko'chiriladi.

import django.core.validators
import django.db.models.deletion
import users.validators
from users.migratsiya_yordam import indeks_nomini_yangila
from django.conf import settings
from django.db import migrations, models


def rol_oldinga(apps, schema_editor):
    CustomUser = apps.get_model('users', 'CustomUser')
    CustomUser.objects.filter(rol='zavod').update(rol='distribyutor')


def rol_orqaga(apps, schema_editor):
    CustomUser = apps.get_model('users', 'CustomUser')
    CustomUser.objects.filter(rol='distribyutor').update(rol='zavod')


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0009_alter_customuser_rasm_alter_dokonegasiprofil_logo_and_more'),
        # Toza bazada ZavodProfil'ga FK qo'shadigan barcha eski migratsiyalar
        # qayta nomlashdan OLDIN bajarilishi shart.
        ('mahsulot', '0016_mahsulot_ikpu'),
        ('buyurtma', '0008_alter_mijozbuyurtmaitem_soni_alter_savatitem_soni'),
        ('yetkazib_beruvchi', '0005_alter_jonatmamahsulot_soni'),
    ]

    operations = [
        migrations.RenameModel('ZavodProfil', 'DistribyutorProfil'),
        migrations.RenameField('distribyutorprofil', 'zavod_nomi', 'kompaniya_nomi'),
        migrations.AlterField(
            model_name='distribyutorprofil',
            name='foydalanuvchi',
            field=models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                       related_name='distribyutor_profil', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='distribyutorprofil',
            name='hujjatlar',
            field=models.FileField(blank=True, null=True, upload_to='distribyutor_hujjatlar/', validators=[
                django.core.validators.FileExtensionValidator(
                    allowed_extensions=['pdf', 'jpg', 'jpeg', 'png', 'doc', 'docx', 'xls', 'xlsx']),
                users.validators.hujjat_hajmi]),
        ),
        migrations.AlterModelOptions(
            name='distribyutorprofil',
            options={'verbose_name': 'Distribyutor Profil'},
        ),
        migrations.RenameField('yetkazibberuvchiprofil', 'zavod', 'distribyutor'),
        indeks_nomini_yangila('users_yetkazibberuvchiprofil', 'zavod_id', 'distribyutor_id'),
        migrations.AlterField(
            model_name='customuser',
            name='rol',
            field=models.CharField(blank=True, choices=[
                ('dokon_egasi', 'Dokon Egasi'), ('sotuvchi', 'Sotuvchi'),
                ('distribyutor', 'Distribyutor'), ('mijoz', 'Mijoz'),
                ('yetkazib_beruvchi', 'Yetkazib Beruvchi')], max_length=30, null=True),
        ),
        migrations.RunPython(rol_oldinga, rol_orqaga),
    ]

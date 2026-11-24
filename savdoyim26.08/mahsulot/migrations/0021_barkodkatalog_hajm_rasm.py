import django.db.models.deletion
import users.validators
from django.conf import settings
from django.db import migrations, models


def hajmlarni_tol(apps, schema_editor):
    """Mavjud yozuvlar uchun hajmni nomdan ajratib olamiz ('Pepsi 0.5 L' -> '0.5 L')."""
    from mahsulot.models import hajm_ajrat
    BarkodKatalog = apps.get_model('mahsulot', 'BarkodKatalog')
    for b in BarkodKatalog.objects.filter(hajm='').only('id', 'nomi').iterator():
        h = hajm_ajrat(b.nomi)
        if h:
            BarkodKatalog.objects.filter(id=b.id).update(hajm=h)


class Migration(migrations.Migration):

    dependencies = [
        ('mahsulot', '0020_mahsulot_qadoqdagi_soni'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='barkodkatalog',
            name='hajm',
            field=models.CharField(blank=True, help_text='Masalan: 1.5 L, 500 g, 12 dona', max_length=30),
        ),
        migrations.AddField(
            model_name='barkodkatalog',
            name='birlik',
            field=models.CharField(blank=True, default='dona', max_length=20),
        ),
        migrations.AddField(
            model_name='barkodkatalog',
            name='rasm',
            field=models.ImageField(blank=True, null=True, upload_to='barkodlar/',
                                    validators=[users.validators.rasm_kengaytma, users.validators.fayl_hajmi]),
        ),
        migrations.AddField(
            model_name='barkodkatalog',
            name='qoshgan',
            field=models.ForeignKey(blank=True, help_text="Kim qo'shgan (o'zinikini tahrirlay oladi)", null=True,
                                    on_delete=django.db.models.deletion.SET_NULL, related_name='+',
                                    to=settings.AUTH_USER_MODEL),
        ),
        migrations.RunPython(hajmlarni_tol, migrations.RunPython.noop),
    ]

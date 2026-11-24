# Jo'natma do'kon tomonidan qabul qilingan vaqt — akt-sverka shu sana bo'yicha tartiblanadi
# (`yangilangan` auto_now har saqlashda o'zgaradi va qoldiq tartibini buzardi).

from django.db import migrations, models
from django.db.models import F


def mavjudlarni_toldir(apps, schema_editor):
    Jonatma = apps.get_model('yetkazib_beruvchi', 'Jonatma')
    Jonatma.objects.filter(dokon_qabul=True, qabul_sana__isnull=True).update(qabul_sana=F('yangilangan'))


class Migration(migrations.Migration):

    dependencies = [
        ('yetkazib_beruvchi', '0006_zavod_distribyutor'),
    ]

    operations = [
        migrations.AddField(
            model_name='jonatma',
            name='qabul_sana',
            field=models.DateTimeField(blank=True, help_text="Do'kon qabul qilgan vaqt (qarz shu sanadan)", null=True),
        ),
        migrations.RunPython(mavjudlarni_toldir, migrations.RunPython.noop),
    ]

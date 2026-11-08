from django.db import migrations, models

HOLAT = [
    ('yangi', 'Yangi buyurtma'),
    ('qabul_qilindi', 'Qabul qilindi'),
    ('tayyorlanmoqda', "Yig'ilmoqda"),
    ('tayyor', 'Tayyor'),
    ('olib_ketildi', 'Olib ketildi'),
    ('bekor', 'Bekor qilindi'),
]


class Migration(migrations.Migration):
    """Mijoz buyurtmasiga "Qabul qilindi" bosqichi (yangi -> qabul qilindi -> yig'ilmoqda -> tayyor)."""

    dependencies = [
        ('buyurtma', '0009_zavod_distribyutor'),
    ]

    operations = [
        migrations.AlterField(
            model_name='mijozbuyurtma',
            name='holat',
            field=models.CharField(choices=HOLAT, db_index=True, default='yangi', max_length=20),
        ),
        migrations.AlterField(
            model_name='buyurtmastatustarix',
            name='holat',
            field=models.CharField(choices=HOLAT, max_length=20),
        ),
    ]

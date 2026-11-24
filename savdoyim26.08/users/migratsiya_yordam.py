"""Migratsiyalar uchun yordamchi amallar.

PostgreSQL'da RenameField ustunni qayta nomlaydi, lekin Django yaratgan indeks nomini
(masalan `mahsulot_mahsulot_zavod_id_1f58f713`) eski holicha qoldiradi. Keyin o'sha jadvalga
eski nomdagi maydon (`zavod`) yana qo'shilsa, Django xuddi shu nomli indeks yaratmoqchi bo'ladi
va migratsiya "relation ... already exists" bilan yiqiladi. SQLite'da jadval qayta quriladi,
shuning uchun muammo faqat PostgreSQL'da ko'rinadi.
"""
from django.db import migrations

_SQL = """
SELECT i.relname
FROM pg_index x
JOIN pg_class i ON i.oid = x.indexrelid
JOIN pg_class t ON t.oid = x.indrelid
JOIN pg_namespace n ON n.oid = t.relnamespace AND n.nspname = current_schema()
JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = x.indkey[0]
WHERE t.relname = %s AND x.indnatts = 1 AND NOT x.indisprimary AND NOT x.indisunique
  AND a.attname = %s AND i.relname LIKE %s
"""


def indeks_nomini_yangila(jadval, eski_ustun, yangi_ustun):
    """`yangi_ustun` dagi, nomida hali `eski_ustun` turgan oddiy indeksni Django'ning
    yangi ustun uchun beradigan nomiga o'zgartiradi. Qayta ishlatilsa ham xavfsiz."""
    def oldinga(apps, schema_editor):
        if schema_editor.connection.vendor != 'postgresql':
            return
        qn = schema_editor.quote_name
        with schema_editor.connection.cursor() as c:
            c.execute(_SQL, [jadval, yangi_ustun, f'%\\_{eski_ustun}\\_%'])
            for (nom,) in c.fetchall():
                yangi_nom = schema_editor._create_index_name(jadval, [yangi_ustun])
                if yangi_nom != nom:
                    c.execute(f'ALTER INDEX {qn(nom)} RENAME TO {qn(yangi_nom)}')

    return migrations.RunPython(oldinga, migrations.RunPython.noop, elidable=True)

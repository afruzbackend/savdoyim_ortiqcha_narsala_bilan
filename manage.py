#!/usr/bin/env python
import os
import sys


# Bazasiz ishlamaydigan buyruqlar — avval ulanish tekshiriladi
_BAZALI_BUYRUQLAR = {'runserver', 'migrate', 'createsuperuser', 'changepassword', 'telegram_bot',
                     'loaddata', 'dumpdata', 'showmigrations'}


def _baza_tekshir():
    """runserver'dan oldin bazaga ulanib ko'radi. Ulanmasa — 100 qatorli traceback o'rniga
    nima qilish kerakligini aytib chiqadi (autoreload'da faqat bir marta, tashqi jarayonda)."""
    import django
    django.setup()
    from django.db import connection
    try:
        connection.ensure_connection()
        return
    except Exception as e:
        matn = str(e) or type(e).__name__
    s = connection.settings_dict
    pg = 'postgresql' in s['ENGINE']
    past = matn.lower()
    print("\n" + "=" * 64)
    print(f"  BAZAGA ULANIB BO'LMADI — '{sys.argv[1]}' bajarilmadi")
    print("=" * 64)
    if pg:
        print(f"  PostgreSQL: {s.get('HOST') or 'localhost'}:{s.get('PORT') or 5432}  "
              f"baza={s.get('NAME')}  user={s.get('USER')}")
    if pg and ('password authentication failed' in past or 'parol' in past):
        print("\n  Sabab: parol noto'g'ri.  .env dagi DB_PASSWORD ni tekshiring.")
    elif pg and 'does not exist' in past and 'database' in past:
        print(f"\n  Sabab: '{s.get('NAME')}' bazasi yo'q. Yarating (pgAdmin yoki psql):")
        print(f"     CREATE DATABASE {s.get('NAME')} ENCODING 'UTF8';")
        print("  so'ng:  python manage.py migrate")
    elif pg:
        print("\n  Sabab: PostgreSQL xizmati ishlamayapti.")
        print("  Windows: PowerShell'ni ADMINISTRATOR sifatida oching va yozing:")
        print("     Start-Service postgresql-x64-18")
        print("  (yoki: Win+R -> services.msc -> postgresql-x64-18 -> Start)")
        print("\n  Vaqtincha PostgreSQL'siz ishlash uchun .env da:  DB_ENGINE=sqlite")
    print(f"\n  Texnik xabar: {matn.strip().splitlines()[0]}")
    print("=" * 64 + "\n")
    sys.exit(1)


def main():
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError("Django o'rnatilmagan!") from exc
    if (len(sys.argv) > 1 and sys.argv[1] in _BAZALI_BUYRUQLAR
            and os.environ.get('RUN_MAIN') != 'true'):
        _baza_tekshir()
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()

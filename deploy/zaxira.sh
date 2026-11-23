#!/usr/bin/env bash
# Savdoyim zaxirasi: PostgreSQL dump (manage.py backup_db) + media arxivi.
# systemd timer har kuni ishga tushiradi (deploy/systemd/savdoyim-zaxira.timer).
# Qo'lda: sudo -u savdoyim /srv/savdoyim/app/deploy/zaxira.sh
#
# MUHIM: zaxira shu kompyuterning o'zida turadi. Disk buzilsa — zaxira ham yo'qoladi.
# Shuning uchun .env da bittasini yoqing:
#   ZAXIRA_S3=s3://bucket-nomi/savdoyim   — AWS S3'ga (serverga IAM rol biriktiriladi: deploy/aws/AWS.md)
#   ZAXIRA_NUSXA_PAPKA=/mnt/fleshka/...   — tashqi disk/fleshkaga
# Zaxira tiklanishini tekshirish: sudo bash deploy/zaxira_tekshir.sh
set -euo pipefail

APP=/srv/savdoyim/app
PY=/srv/savdoyim/venv/bin/python
KEEP_DB=${ZAXIRA_SAQLASH:-14}      # nechta kunlik baza zaxirasi qoladi
KEEP_MEDIA=${ZAXIRA_MEDIA_SAQLASH:-4}

cd "$APP"
mkdir -p backups

# 1) Baza
"$PY" manage.py backup_db --keep "$KEEP_DB"

# 2) Yuklangan rasmlar (har kuni emas — dushanba kunlari yoki birinchi marta)
if [ "$(date +%u)" = "1" ] || ! ls backups/media_*.tar.gz >/dev/null 2>&1; then
    tar -czf "backups/media_$(date +%F).tar.gz" -C "$APP" media
    ls -1t backups/media_*.tar.gz | tail -n +$((KEEP_MEDIA + 1)) | xargs -r rm -f
fi

# 3) Ixtiyoriy: tashqi diskka nusxa (.env da ZAXIRA_NUSXA_PAPKA=/mnt/fleshka/savdoyim)
if [ -f .env ]; then
    NUSXA=$(grep -E '^ZAXIRA_NUSXA_PAPKA=' .env | cut -d= -f2- || true)
    if [ -n "${NUSXA:-}" ] && [ -d "$NUSXA" ]; then
        cp -u backups/* "$NUSXA"/ && echo "[OK] Nusxa: $NUSXA"
    fi
fi

chmod 600 backups/* 2>/dev/null || true

# 4) Ixtiyoriy: boshqa joyga (AWS S3) nusxa — .env da ZAXIRA_S3=s3://bucket-nomi/savdoyim
#    Xato bo'lsa skript xato bilan tugaydi (systemctl --failed da ko'rinadi) — tashqi nusxa jim to'xtab qolmasin.
#    Eski fayllarni S3'ning o'zi o'chiradi (bucket "Lifecycle rule"); bu yerdan hech narsa o'chirilmaydi.
if [ -f .env ]; then
    S3=$(grep -E '^ZAXIRA_S3=' .env | cut -d= -f2- | tr -d '"'"'"' \r' || true)
    if [ -n "${S3:-}" ]; then
        command -v aws >/dev/null || { echo "[XATO] ZAXIRA_S3 berilgan, lekin aws CLI o'rnatilmagan (sudo apt install awscli)"; exit 1; }
        aws s3 sync backups/ "${S3%/}/" --exclude '*' --include '*.sql' --include '*.sqlite3' --include '*.enc' --include 'media_*.tar.gz' \
            --sse AES256 --only-show-errors
        echo "[OK] S3 nusxa: $S3"
    fi
fi
echo "[OK] Zaxira tugadi: $(date '+%F %T')"

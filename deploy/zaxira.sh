#!/usr/bin/env bash
# Savdoyim zaxirasi: PostgreSQL dump (manage.py backup_db) + media arxivi.
# systemd timer har kuni ishga tushiradi (deploy/systemd/savdoyim-zaxira.timer).
# Qo'lda: sudo -u savdoyim /srv/savdoyim/app/deploy/zaxira.sh
#
# MUHIM: zaxira shu kompyuterning o'zida turadi. Disk buzilsa — zaxira ham yo'qoladi.
# Haftada bir marta backups/ papkasini fleshka/boshqa kompyuterga ko'chiring
# yoki ZAXIRA_NUSXA_PAPKA ga tashqi diskni ko'rsating (pastda).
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
echo "[OK] Zaxira tugadi: $(date '+%F %T')"

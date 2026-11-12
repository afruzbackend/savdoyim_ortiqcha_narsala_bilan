#!/usr/bin/env bash
# Zaxirani TIKLAB KO'RISH sinovi: eng yangi (yoki ko'rsatilgan) .sql zaxirani vaqtinchalik bazaga
# tiklaydi, asosiy jadvallardagi qatorlar sonini ishlab turgan baza bilan solishtiradi va vaqtinchalik
# bazani o'chiradi. Ishlab turgan bazaga TEGMAYDI.
#
#   sudo bash /srv/savdoyim/app/deploy/zaxira_tekshir.sh                 # eng yangi zaxira
#   sudo bash /srv/savdoyim/app/deploy/zaxira_tekshir.sh backups/x.sql   # aniq fayl
#
# Oyiga bir marta va har katta yangilanishdan keyin ishga tushiring: tiklanmaydigan zaxira — zaxira emas.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "sudo bilan ishga tushiring"; exit 1; }

APP=/srv/savdoyim/app
SINOV=savdoyim_tiklash_sinov
JADVALLAR="users_customuser users_dokonegasiprofil mahsulot_mahsulot kassa_savdochek kassa_qarzdaftar yetkazib_beruvchi_jonatma obuna_obuna"

cd "$APP"
FAYL="${1:-$(ls -1t backups/*.sql 2>/dev/null | head -1 || true)}"
[ -n "$FAYL" ] && [ -f "$FAYL" ] || { echo "[XATO] Zaxira fayli topilmadi (backups/*.sql)"; exit 1; }
ASOSIY=$(grep -E '^DB_NAME=' .env | cut -d= -f2- | tr -d '"'"'"' \r')
[ -n "$ASOSIY" ] || { echo "[XATO] .env da DB_NAME yo'q"; exit 1; }
[ "$ASOSIY" != "$SINOV" ] || { echo "[XATO] Sinov bazasi nomi asosiy baza bilan bir xil"; exit 1; }

YOSH_SOAT=$(( ( $(date +%s) - $(stat -c %Y "$FAYL") ) / 3600 ))
echo "Zaxira: $FAYL ($(du -h "$FAYL" | cut -f1), $YOSH_SOAT soat oldin)"
[ "$YOSH_SOAT" -le 30 ] || echo "[DIQQAT] Zaxira 30 soatdan eski — kunlik zaxira ishlayaptimi? (systemctl status savdoyim-zaxira.timer)"

tozala() { sudo -u postgres dropdb --if-exists "$SINOV" >/dev/null 2>&1 || true; }
trap tozala EXIT
tozala
sudo -u postgres createdb -E UTF8 "$SINOV"

echo "Tiklanmoqda (vaqtinchalik baza: $SINOV)..."
# Fayl root nomidan o'qiladi (backups/ papkasi 700), psql — postgres nomidan
sudo -u postgres psql -q -v ON_ERROR_STOP=1 -d "$SINOV" < "$FAYL" >/dev/null

son() { sudo -u postgres psql -At -d "$1" -c "SELECT count(*) FROM $2" 2>/dev/null || echo "?"; }

XATO=0
printf '%-32s %12s %12s\n' "Jadval" "Zaxirada" "Hozir"
for j in $JADVALLAR; do
    z=$(son "$SINOV" "$j"); h=$(son "$ASOSIY" "$j")
    printf '%-32s %12s %12s\n' "$j" "$z" "$h"
    [ "$z" != "?" ] || XATO=1
done
JAMI=$(sudo -u postgres psql -At -d "$SINOV" -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
echo "Tiklangan jadvallar soni: $JAMI"
[ "$JAMI" -gt 20 ] || XATO=1

if [ "$XATO" -eq 0 ]; then
    echo "[OK] Zaxira tiklanadi. (\"Hozir\" ustuni kattaroq bo'lishi normal — zaxiradan keyin qo'shilgan yozuvlar.)"
else
    echo "[XATO] Zaxira to'liq tiklanmadi — yuqoridagi \"?\" qatorlarni tekshiring"; exit 1
fi

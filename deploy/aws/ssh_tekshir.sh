#!/usr/bin/env bash
# Serverda xavfsizlik holatini tekshiradi (va kerak bo'lsa tuzatadi):
#   sudo bash deploy/aws/ssh_tekshir.sh
# • SSH: parol bilan kirish O'CHIQ, faqat kalit
# • ufw: tashqaridan faqat 80 va 443 ochiq
# • Tinglayotgan portlar ro'yxati
set -uo pipefail
[ "$(id -u)" -eq 0 ] || { echo "sudo bilan ishga tushiring"; exit 1; }
XATO=0
ok()  { echo "  ✅ $*"; }
yoq() { echo "  ❌ $*"; XATO=1; }

echo "━━━ SSH ━━━"
[ -f /etc/ssh/sshd_config.d/00-savdoyim.conf ] || {
    install -m 644 "$(dirname "$0")/sshd-savdoyim.conf" /etc/ssh/sshd_config.d/00-savdoyim.conf
    if sshd -t; then systemctl reload ssh && echo "  (00-savdoyim.conf o'rnatildi)"
    else rm -f /etc/ssh/sshd_config.d/00-savdoyim.conf; echo "  sshd sintaksis xatosi — o'rnatilmadi"; fi; }
S=$(sshd -T 2>/dev/null)
echo "$S" | grep -qx 'passwordauthentication no'      && ok "parol bilan kirish o'chiq"   || yoq "PasswordAuthentication yoqilgan!"
echo "$S" | grep -qx 'kbdinteractiveauthentication no' && ok "klaviatura-interaktiv o'chiq" || yoq "KbdInteractiveAuthentication yoqilgan!"
echo "$S" | grep -qx 'pubkeyauthentication yes'       && ok "kalit bilan kirish yoqilgan"   || yoq "PubkeyAuthentication o'chiq!"
echo "$S" | grep -qx 'permitrootlogin no'             && ok "root kira olmaydi"             || yoq "PermitRootLogin yoqilgan!"

echo "━━━ Firewall (ufw) ━━━"
if [ -f /etc/savdoyim-ssh-yopiq ]; then
    # SSH SSM orqali — 22-port qoidasi kerak emas
    ufw status | grep -qE '^(22|OpenSSH)' && { ufw delete allow OpenSSH >/dev/null 2>&1; ufw delete allow 22/tcp >/dev/null 2>&1; echo "  (22-port qoidasi olib tashlandi)"; }
fi
ufw status | grep -q 'Status: active' && ok "ufw yoqilgan" || yoq "ufw o'chiq!"
BOSHQA=$(ufw status | awk 'NR>4 && $2 ~ /ALLOW/ {print $1}' | grep -vE '^(80|443)(/tcp)?$|^Nginx' | sort -u)
[ -z "$BOSHQA" ] && ok "faqat 80/443 ochiq" || yoq "qo'shimcha ochiq qoidalar: $(echo $BOSHQA)"

echo "━━━ Tashqi interfeysda tinglayotgan portlar ━━━"
ss -tlnH | awk '{print $4}' | grep -vE '^(127\.|\[::1\]|::1)' | sort -u | sed 's/^/  /'
echo "  (22 ko'rinsa ham normal — Security Group va ufw uni tashqaridan to'sadi)"

echo "━━━ SSM agent ━━━"
systemctl is-active --quiet snap.amazon-ssm-agent.amazon-ssm-agent && ok "ishlayapti (ssh savdoyim ishlaydi)" \
    || yoq "SSM agent ishlamayapti — SSH ulanish uzilishi mumkin!"

echo
[ $XATO -eq 0 ] && echo "✅ Hammasi joyida" || { echo "❌ Yuqoridagi muammolarni tuzating"; exit 1; }

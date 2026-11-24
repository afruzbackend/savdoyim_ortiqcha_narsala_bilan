#!/bin/bash
# EC2 birinchi marta yonganda (cloud-init) BIR MARTA ishlaydi — aws_yaratish.sh beradi.
# Maqsad: server internetga chiqqan birinchi soniyadan SSH faqat kalit bilan, firewall faqat 80/443.
set -eu

# ── SSH: faqat kalit, parol va root kirish o'chiq ──
# sshd_config.d dagi fayllardan BIRINCHI qiymat ishlaydi -> "00-" boshqa (50-cloud-init) dan ustun
cat > /etc/ssh/sshd_config.d/00-savdoyim.conf <<'EOF'
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitEmptyPasswords no
PermitRootLogin no
AuthenticationMethods publickey
MaxAuthTries 3
LoginGraceTime 30
X11Forwarding no
EOF
# Sintaksis xato bo'lsa — faylni olib tashlaymiz (aks holda ssh umuman ishlamay qolishi mumkin)
if sshd -t; then systemctl reload ssh || true; else rm -f /etc/ssh/sshd_config.d/00-savdoyim.conf; fi

# ── Firewall (Security Group'dan tashqari 2-qatlam): faqat 80 va 443 ──
# SSH SSM tunneli orqali localhost'ga keladi (ufw loopback'ni to'smaydi) — 22 ochilmaydi.
apt-get update -q
DEBIAN_FRONTEND=noninteractive apt-get install -y -q ufw
ufw default deny incoming
ufw default allow outgoing
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
# ornatish.sh shu belgini ko'rib 22-portni ochmaydi
touch /etc/savdoyim-ssh-yopiq

# ── SSM agent (Ubuntu AMI'da snap bilan bor) yoqilgan bo'lsin ──
snap start --enable amazon-ssm-agent 2>/dev/null || systemctl enable --now snap.amazon-ssm-agent.amazon-ssm-agent || true

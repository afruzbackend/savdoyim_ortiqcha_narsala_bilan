#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════
#  Savdoyim — AWS'da server yaratish (O'Z KOMPYUTERINGIZDA, Git Bash'da ishga tushiring)
#
#  Natija:
#    • EC2 (Ubuntu 24.04), disk shifrlangan, o'chirishdan himoyalangan
#    • Elastic IP — server qayta yonsa ham IP o'zgarmaydi
#    • Security Group: tashqaridan FAQAT 80 va 443 ochiq (22-port YO'Q)
#    • SSH — faqat kalit bilan (parol o'chirilgan), 22-port ochilmasdan
#      AWS Systems Manager (SSM) tunneli orqali ulanadi
#
#  Kerak: AWS CLI v2 (aws configure qilingan) + Session Manager plugin
#    https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html
#    https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html
#
#  Ishlatish:
#    bash deploy/aws/aws_yaratish.sh
#  Sozlash (ixtiyoriy):
#    AWS_REGION=eu-central-1 INSTANCE_TUR=t3.small DISK_GB=30 bash deploy/aws/aws_yaratish.sh
#
#  Qayta ishga tushirsa bo'ladi: bor resurslar (kalit, rol, SG, server, IP) qayta yaratilmaydi.
# ═══════════════════════════════════════════════════════════════════════
set -euo pipefail

REGION="${AWS_REGION:-eu-central-1}"
TUR="${INSTANCE_TUR:-t3.small}"          # 2 GB RAM. Mijozlar ko'paysa: t3.medium (4 GB)
DISK="${DISK_GB:-30}"
NOM=savdoyim
ROL=savdoyim-ec2-ssm
SG_NOM=savdoyim-web
KALIT="$HOME/.ssh/savdoyim_aws"
export AWS_DEFAULT_REGION="$REGION" AWS_PAGER=""

qadam() { echo; echo "━━━ $* ━━━"; }
# Windows'dagi aws.exe Git Bash yo'lini (/c/Users/...) tushunmaydi
wyol() { if command -v cygpath >/dev/null 2>&1; then cygpath -w "$1"; else echo "$1"; fi; }
BU_PAPKA="$(cd "$(dirname "$0")" && pwd)"

command -v aws >/dev/null || { echo "AWS CLI topilmadi (yuqoridagi havoladan o'rnating)"; exit 1; }
command -v session-manager-plugin >/dev/null || command -v session-manager-plugin.exe >/dev/null \
    || echo "⚠️  Session Manager plugin topilmadi — server yaratiladi, lekin SSH uchun uni o'rnatish shart."
aws sts get-caller-identity --query Account --output text >/dev/null \
    || { echo "AWS'ga ulanib bo'lmadi: 'aws configure' qiling"; exit 1; }

qadam "1/6 SSH kalit (faqat sizning kompyuteringizda qoladi)"
mkdir -p "$HOME/.ssh"
if [ ! -f "$KALIT" ]; then
    echo "Kalitga parol (passphrase) qo'yish tavsiya etiladi — kalit o'g'irlansa ham ishlatib bo'lmaydi."
    ssh-keygen -t ed25519 -f "$KALIT" -C "savdoyim-aws"
fi
if ! aws ec2 describe-key-pairs --key-names $NOM >/dev/null 2>&1; then
    # Faqat OCHIQ kalit AWS'ga yuboriladi; yopiq kalit kompyuteringizdan chiqmaydi
    aws ec2 import-key-pair --key-name $NOM --public-key-material "fileb://$(wyol "$KALIT.pub")" >/dev/null
    echo "Kalit AWS'ga yuklandi: $NOM"
else
    echo "Kalit AWS'da bor: $NOM"
fi

qadam "2/6 IAM rol (SSM orqali ulanish uchun — 22-port kerak bo'lmaydi)"
if ! aws iam get-role --role-name $ROL >/dev/null 2>&1; then
    aws iam create-role --role-name $ROL --assume-role-policy-document \
        '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
    aws iam attach-role-policy --role-name $ROL \
        --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
fi
if ! aws iam get-instance-profile --instance-profile-name $ROL >/dev/null 2>&1; then
    aws iam create-instance-profile --instance-profile-name $ROL >/dev/null
    aws iam add-role-to-instance-profile --instance-profile-name $ROL --role-name $ROL
    echo "Rol yaratildi, AWS'da tarqalishini kutamiz (15 s)..."; sleep 15
fi

qadam "3/6 Security Group: faqat 80 va 443"
VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)
[ "$VPC" != "None" ] || { echo "Default VPC yo'q — AWS konsolida 'Create default VPC' qiling"; exit 1; }
SG=$(aws ec2 describe-security-groups --filters Name=group-name,Values=$SG_NOM Name=vpc-id,Values="$VPC" \
     --query 'SecurityGroups[0].GroupId' --output text)
if [ "$SG" = "None" ]; then
    SG=$(aws ec2 create-security-group --group-name $SG_NOM --vpc-id "$VPC" \
         --description "Savdoyim: faqat HTTP 80 va HTTPS 443" --query GroupId --output text)
    aws ec2 authorize-security-group-ingress --group-id "$SG" --ip-permissions \
        'IpProtocol=tcp,FromPort=80,ToPort=80,IpRanges=[{CidrIp=0.0.0.0/0}],Ipv6Ranges=[{CidrIpv6=::/0}]' \
        'IpProtocol=tcp,FromPort=443,ToPort=443,IpRanges=[{CidrIp=0.0.0.0/0}],Ipv6Ranges=[{CidrIpv6=::/0}]' >/dev/null
fi
# Tekshiruv: 80/443 dan boshqa ochiq port bo'lsa — to'xtaymiz (kimdir qo'lda 22 ni ochgan bo'lishi mumkin)
PORTLAR=$(aws ec2 describe-security-groups --group-ids "$SG" \
          --query 'SecurityGroups[0].IpPermissions[].[IpProtocol,FromPort,ToPort]' --output text | sort -u | tr '\t\n' ': ')
echo "Ochiq: $PORTLAR"
if echo "$PORTLAR" | tr ' ' '\n' | grep -v '^$' | grep -qvE '^tcp:(80:80|443:443)$'; then
    echo "❌ $SG_NOM da 80/443 dan boshqa qoida bor. AWS konsolida o'chiring va qayta ishga tushiring."; exit 1
fi

qadam "4/6 EC2 server"
ID=$(aws ec2 describe-instances --filters Name=tag:Name,Values=$NOM \
     Name=instance-state-name,Values=pending,running,stopping,stopped \
     --query 'Reservations[0].Instances[0].InstanceId' --output text)
if [ "$ID" = "None" ]; then
    AMI=$(aws ssm get-parameter --query Parameter.Value --output text \
          --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id)
    ID=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$TUR" --key-name $NOM \
         --security-group-ids "$SG" --iam-instance-profile Name=$ROL \
         --metadata-options HttpTokens=required,HttpEndpoint=enabled,HttpPutResponseHopLimit=1 \
         --block-device-mappings "[{\"DeviceName\":\"/dev/sda1\",\"Ebs\":{\"VolumeSize\":$DISK,\"VolumeType\":\"gp3\",\"Encrypted\":true,\"DeleteOnTermination\":false}}]" \
         --user-data "file://$(wyol "$BU_PAPKA/user-data.sh")" \
         --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NOM}]" \
                              "ResourceType=volume,Tags=[{Key=Name,Value=$NOM-disk}]" \
         --query 'Instances[0].InstanceId' --output text)
    echo "Server yaratildi: $ID — ishga tushishini kutamiz..."
fi
HOLAT=$(aws ec2 describe-instances --instance-ids "$ID" --query 'Reservations[0].Instances[0].State.Name' --output text)
[ "$HOLAT" = "stopping" ] && aws ec2 wait instance-stopped --instance-ids "$ID" && HOLAT=stopped
[ "$HOLAT" = "stopped" ] && aws ec2 start-instances --instance-ids "$ID" >/dev/null
aws ec2 wait instance-running --instance-ids "$ID"
# Tasodifan "Terminate" bosilsa ham server o'chmaydi
aws ec2 modify-instance-attribute --instance-id "$ID" --disable-api-termination

qadam "5/6 Elastic IP (o'zgarmas IP)"
ALLOC=$(aws ec2 describe-addresses --filters Name=tag:Name,Values=$NOM --query 'Addresses[0].AllocationId' --output text)
if [ "$ALLOC" = "None" ]; then
    ALLOC=$(aws ec2 allocate-address --domain vpc \
            --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=$NOM}]" \
            --query AllocationId --output text)
fi
aws ec2 associate-address --instance-id "$ID" --allocation-id "$ALLOC" --allow-reassociation >/dev/null
IP=$(aws ec2 describe-addresses --allocation-ids "$ALLOC" --query 'Addresses[0].PublicIp' --output text)
echo "Elastic IP: $IP  (server $ID ga biriktirildi)"

qadam "6/6 SSH sozlamasi (~/.ssh/config)"
if ! grep -q "^Host $NOM\$" "$HOME/.ssh/config" 2>/dev/null; then
    if command -v cygpath >/dev/null 2>&1; then
        # Windows OpenSSH: ProxyCommand PowerShell orqali (AWS rasmiy tavsiyasi)
        PROXY="C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe \"aws ssm start-session --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p --region $REGION\""
    else
        PROXY="sh -c \"aws ssm start-session --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p --region $REGION\""
    fi
    cat >> "$HOME/.ssh/config" <<EOF

# Savdoyim AWS serveri — 22-port ochiq EMAS, ulanish SSM tunneli orqali, faqat kalit bilan
Host $NOM
    HostName $ID
    User ubuntu
    IdentityFile ~/.ssh/savdoyim_aws
    IdentitiesOnly yes
    PreferredAuthentications publickey
    ProxyCommand $PROXY
EOF
    echo "~/.ssh/config ga 'Host $NOM' qo'shildi"
else
    echo "~/.ssh/config da 'Host $NOM' bor (server ID: $ID — mos kelishini tekshiring)"
fi

cat <<EOF

✅ TAYYOR
   Server:     $ID ($TUR, $REGION)
   Elastic IP: $IP
   Ochiq port: faqat 80, 443

Keyingi qadamlar (deploy/aws/AWS.md):
  1) Domen DNS'ida A yozuv:  savdoyim.uz -> $IP   (www ham)
  2) 2-3 daqiqa kuting (server birinchi marta sozlanadi), keyin ulaning:
        ssh $NOM
  3) Serverda: kodni oling va  sudo bash deploy/ornatish.sh savdoyim.uz
  4) HTTPS:  sudo apt install -y certbot python3-certbot-nginx
             sudo certbot --nginx -d savdoyim.uz -d www.savdoyim.uz --redirect
EOF

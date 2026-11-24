# Savdoyim — AWS'da ishga tushirish (Elastic IP, faqat 80/443, SSH faqat kalit bilan)

```
Internet ──► Elastic IP :80/:443 ──► nginx ──► gunicorn ──► Django ──► PostgreSQL (faqat localhost)
                                         │
                                         └─ /media/ rasmlar — nginx keshidan (Django'ni qiynamaydi)

Siz (PowerShell) ── ssh savdoyim ──► AWS SSM tunneli ──► server localhost:22
                    (kalit bilan)     (22-port internetga OCHILMAYDI)
```

| Talab | Qanday bajarilgan |
|---|---|
| **Elastic IP** | `aws_yaratish.sh` ajratadi va serverga biriktiradi — server o'chib-yonsa ham IP o'zgarmaydi |
| **Faqat 80 va 443** | Security Group'da faqat shu ikki qoida + serverda `ufw` (2-qatlam). Skript boshqa qoida topsa to'xtaydi |
| **SSH faqat kalit bilan** | `PasswordAuthentication no`, `KbdInteractiveAuthentication no`, `PermitRootLogin no`, `AuthenticationMethods publickey` — server birinchi yonganda (user-data) qo'yiladi |
| **SSH uchun 22-port ochiq emas** | Ulanish AWS Systems Manager tunneli orqali — SSH kaliti baribir majburiy |

---

## 1. Kompyuteringizga o'rnating (bir marta)

1. **AWS CLI v2** — https://awscli.amazonaws.com/AWSCLIV2.msi
2. **Session Manager plugin** — https://s3.amazonaws.com/session-manager-downloads/plugin/latest/windows/SessionManagerPluginSetup.exe
3. AWS konsolida *IAM → Users → Security credentials → Create access key* (CLI uchun), keyin PowerShell'da:

```bash
aws configure
```

Region so'raganda: `eu-central-1` (Frankfurt — O'zbekistonga yaqinlaridan biri).

## 2. Serverni yaratish (bitta buyruq, Git Bash'da)

```bash
bash deploy/aws/aws_yaratish.sh
```

Skript: SSH kalit yaratadi (`~/.ssh/savdoyim_aws` — **parol qo'yishni tavsiya qilamiz**), faqat ochiq kalitni
AWS'ga yuboradi, Security Group (80/443), EC2 (Ubuntu 24.04, `t3.small`, 30 GB shifrlangan disk), Elastic IP
yaratadi va `~/.ssh/config` ga `Host savdoyim` yozadi. Oxirida Elastic IP ni chiqaradi.

Boshqa o'lcham kerak bo'lsa: `INSTANCE_TUR=t3.medium DISK_GB=50 bash deploy/aws/aws_yaratish.sh`

## 3. Domen

Domen DNS panelida: `A  savdoyim.uz  →  <Elastic IP>` va `A  www  →  <Elastic IP>`.

## 4. Serverga ulanish va o'rnatish

2–3 daqiqa kuting (server birinchi marta sozlanadi), keyin **PowerShell**'da (Git Bash'da emas):

```bash
ssh savdoyim
```

Serverda — kodni olish va o'rnatish ([../DEPLOY.md](../DEPLOY.md), 2-bo'limdan boshlab):

```bash
sudo mkdir -p /srv/savdoyim && sudo chown $USER /srv/savdoyim
```

```bash
git clone https://github.com/afruzbackend/savdoyimtoliq.git /srv/savdoyim/src
```

```bash
cd /srv/savdoyim/src && sudo bash deploy/ornatish.sh savdoyim.uz
```

HTTPS (Let's Encrypt, bepul, o'zi yangilanadi):

```bash
sudo apt install -y certbot python3-certbot-nginx
```

```bash
sudo certbot --nginx -d savdoyim.uz -d www.savdoyim.uz --redirect
```

Xavfsizlikni tekshirish (SSH paroli o'chiqmi, faqat 80/443 ochiqmi):

```bash
sudo bash /srv/savdoyim/app/deploy/aws/ssh_tekshir.sh
```

Eski (siqilmagan) rasmlar bo'lsa — bir marta WebP'ga siqing (avval `--sinov` bilan ko'ring):

```bash
cd /srv/savdoyim/app && sudo -u savdoyim /srv/savdoyim/venv/bin/python manage.py rasmlarni_siq --sinov
```

## Admin panel (Django admin) — internetdan YOPIQ

Admin manzili (`ADMIN_URL`) internetdan **404** qaytaradi — skanerlar uni boshqa yo'q sahifalardan
ajrata olmaydi, login sahifasi ham yo'q (parol tanlab ko'rishning o'zi imkonsiz). U faqat serverning
o'zidan ochiladi: gunicorn `127.0.0.1:8001` portini ham tinglaydi (tashqaridan ko'rinmaydi, SG da ham yopiq).

Kirish — SSH tunnel (kalit + SSM orqali, parol yo'q):

```bash
ssh -N -L 8001:127.0.0.1:8001 savdoyim
```

Terminal ochiq turganda brauzerda: `http://localhost:8001/<ADMIN_URL>` (`.env` dagi qiymat).
Tunnel shifrlangan; terminalni yopsangiz — admin yana yopiq.

Kundalik ishlar (barkod bazasi) uchun admin kerak emas — ular saytning o'zida, oddiy login bilan:
staff hisobi bilan kirsangiz chap menyuda **Admin → Barkod bazasi** chiqadi.

## Server va bazani qiynamaslik — nima qilingan

- **Rasmlar bazada emas** — diskda turadi, bazada faqat fayl yo'li (bir qator matn).
- **Brauzer rasmni yuklashdan oldin o'zi siqadi** (1600px, JPEG) — 5 MB surat ~200–400 KB bo'lib keladi.
- **Server yakuniy siqadi — WebP**: mahsulot 1000px, sharh 900px, barkod 800px, avatar/logo 400px.
  Odatiy surat 50–150 KB. EXIF (GPS joylashuv) o'chiriladi. 50 MP dan katta "bomba" rasmlar rad etiladi.
- **nginx rasm keshi**: har rasmni Django kuniga ~1 marta beradi, qolganini nginx diskdan beradi.
  Tekshirish: `curl -sI https://savdoyim.uz/media/mahsulotlar/....webp | grep X-Cache` → `HIT`.
- **Baza ulanishi qayta ishlatiladi** (`CONN_MAX_AGE=60`) — har so'rovda yangi PostgreSQL jarayoni ochilmaydi.
- **30 soniyadan uzoq SQL so'rov to'xtatiladi** — bitta og'ir so'rov butun bazani bloklamaydi
  (migratsiyaga bu cheklov qo'llanmaydi).
- PostgreSQL faqat `localhost` da — tashqaridan umuman ko'rinmaydi.

## Muhim eslatmalar

- **Elastic IP serverga biriktirilgan turganda bepul emas** (2024-yildan AWS har bir IPv4 uchun ~3.6 $/oy oladi) —
  bu normal. Serverni butunlay o'chirsangiz, IP ni ham *Release* qiling, aks holda pul ketaveradi.
- `~/.ssh/savdoyim_aws` (yopiq kalit) — yagona kirish yo'li. **Zaxira nusxasini** fleshkaga saqlang;
  yo'qolsa serverga faqat AWS konsoli (*Session Manager → Start session*) orqali kirasiz.
- Disk `DeleteOnTermination=false` va server o'chirishdan himoyalangan — tasodifan ma'lumot yo'qolmaydi.
- Kunlik zaxira (`savdoyim-zaxira.timer`) serverda ishlaydi; qo'shimcha ravishda AWS konsolida
  *EC2 → Lifecycle Manager* bilan diskning kunlik snapshot'ini yoqing.

## Tashqi zaxira (S3) — bir marta sozlanadi

Zaxira serverning o'z diskida turadi: disk yoki server yo'qolsa, u ham yo'qoladi. Nusxasi S3'da tursin.

1. **Bucket:** *S3 → Create bucket* (server bilan bir region). *Block all public access* — yoqiq,
   *Bucket Versioning* — Enable. *Management → Lifecycle rule*: 90 kundan eski fayllar o'chirilsin.
2. **IAM rol:** *IAM → Roles → Create role → AWS service → EC2*. Quyidagi siyosatni (inline policy) qo'shing —
   server faqat shu bucket'ga YOZA oladi, o'chira olmaydi (server buzib kirilsa ham zaxira butun qoladi):

   ```json
   {"Version": "2012-10-17", "Statement": [
     {"Effect": "Allow", "Action": ["s3:PutObject"], "Resource": "arn:aws:s3:::BUCKET-NOMI/savdoyim/*"},
     {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": "arn:aws:s3:::BUCKET-NOMI"}
   ]}
   ```

   So'ng *EC2 → Instances → Actions → Security → Modify IAM role* orqali rolni serverga biriktiring
   (kalit diskda saqlanmaydi).
3. **Serverda:**

   ```bash
   sudo apt install -y awscli
   ```

   `.env` ga `ZAXIRA_S3=s3://BUCKET-NOMI/savdoyim` qo'shing va sinab ko'ring:

   ```bash
   sudo systemctl start savdoyim-zaxira && sudo journalctl -u savdoyim-zaxira -n 20 --no-pager
   ```

   Jurnalda `[OK] S3 nusxa` chiqishi kerak. Xato bo'lsa xizmat "failed" bo'ladi: `systemctl --failed`.
4. **Tiklanishini tekshirish** (oyiga bir marta; ishlab turgan bazaga tegmaydi):

   ```bash
   sudo bash /srv/savdoyim/app/deploy/zaxira_tekshir.sh
   ```

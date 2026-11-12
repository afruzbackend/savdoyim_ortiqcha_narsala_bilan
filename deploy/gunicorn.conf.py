# Gunicorn sozlamasi (systemd: deploy/systemd/savdoyim.service ishlatadi).
# Eski kompyuter uchun tejamkor: CPU yadrosiga qarab worker soni, lekin 5 tadan oshmaydi.
import multiprocessing
import os

bind = [os.environ.get('GUNICORN_BIND', 'unix:/run/savdoyim/gunicorn.sock')]
# Django admin uchun ICHKI port — faqat 127.0.0.1 (internetdan ko'rinmaydi, AWS'da SG ham yopiq).
# Admin SSH tunnel orqali kiradi: ssh -L 8001:127.0.0.1:8001 savdoyim -> http://localhost:8001/<ADMIN_URL>
# Bu portga nginx ulanmaydi, shuning uchun bu yerdan kelgan so'rovda X-Forwarded-For bo'lmaydi —
# users.middleware.AdminFaqatIchkidan aynan shunga qarab admin'ni ochadi. O'chirish: ADMIN_TUNNEL_PORT=
_admin_port = os.environ.get('ADMIN_TUNNEL_PORT', '8001').strip()
if _admin_port:
    bind.append(f'127.0.0.1:{_admin_port}')
workers = int(os.environ.get('GUNICORN_WORKERS', min(multiprocessing.cpu_count() * 2 + 1, 5)))
threads = int(os.environ.get('GUNICORN_THREADS', 2))
worker_class = 'gthread'

# PDF/Excel hisobot va AI tahlil 30+ soniya olishi mumkin
timeout = 120
graceful_timeout = 30
keepalive = 5

# Xotira oqishidan himoya: har worker ~1000 so'rovdan keyin yangilanadi
max_requests = 1000
max_requests_jitter = 100

# Loglar systemd jurnaliga (journalctl -u savdoyim)
accesslog = '-'
errorlog = '-'
loglevel = 'warning'
access_log_format = '%({x-forwarded-for}i)s "%(r)s" %(s)s %(b)s %(M)sms'

# nginx bilan bitta mashinada — sarlavhalarga ishonamiz
forwarded_allow_ips = '127.0.0.1'

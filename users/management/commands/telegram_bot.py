# -*- coding: utf-8 -*-
"""
Savdoyim Telegram bot.

Ishga tushirish:
    python manage.py telegram_bot

Shart: .env faylida TELEGRAM_BOT_TOKEN to'ldirilgan bo'lishi kerak.
Tokenni @BotFather dan olasiz.

Imkoniyatlar:
  • Tizim login/parol bilan kirish (bazaga ulangan)
  • 📊 Bugungi hisobot (PDF / Excel)
  • 📅 Istalgan sana bo'yicha hisobot (o'sha kungi savdo, kassaga tushgan pul)
  • 🏆 Eng ko'p sotilgan mahsulotlar
  • 💰 Kassa holati va qarzlar
"""
import datetime as dt
import logging
import threading
import time as _time_mod

from django.core.management.base import BaseCommand
from django.conf import settings
from django.contrib.auth import authenticate
from django.utils import timezone

from users.models import TelegramLink

logger = logging.getLogger(__name__)
from users.services import login_bloklangan, login_xato_qayd, login_tozala, LOGIN_BLOK_DAQIQA
from kassa.hisobot_service import (
    dokon_aniqla as _dokon_aniqla, kunlik_hisobot, oraliq_top, kassa_holati,
    ombor_prognoz, hisobot_pdf, hisobot_excel, pul, qarz_eslatma_matn,
)

# Login jarayonidagi vaqtinchalik holat (chat_id -> {...})
HOLAT = {}


def dokon_aniqla(user):
    """Bot hisobot, kassa va eksport beradi — bular FAQAT do'kon egasiga (sotuvchiga emas)."""
    if not user or not user.is_active or getattr(user, 'rol', None) != 'dokon_egasi':
        return None
    return _dokon_aniqla(user)


OBUNA_TUGAGAN = ("🔒 Obuna muddati tugagan — hisobotlar vaqtincha ishlamaydi.\n"
                 "Saytda <b>Obuna</b> bo'limidan yangilang.")


def obuna_tugagan(dokon):
    from obuna.services import faolmi
    return dokon is not None and not faolmi(dokon)


def h(matn):
    """Telegram HTML rejimi uchun foydalanuvchi matnini ekranlash."""
    import html
    return html.escape(str(matn if matn is not None else ''), quote=False)


# ═══════════════════════════════════════════════════════════
#  YORDAMCHILAR
# ═══════════════════════════════════════════════════════════
def sana_pars(matn):
    """'15.07.2026' kabi matndan sanani o'qiydi. Bo'lmasa None."""
    matn = (matn or '').strip()
    for fmt in ('%d.%m.%Y', '%d.%m.%y', '%d/%m/%Y', '%d-%m-%Y', '%Y-%m-%d'):
        try:
            return dt.datetime.strptime(matn, fmt).date()
        except ValueError:
            continue
    return None


def bogliq_user(chat_id):
    """chat_id bo'yicha bog'langan foydalanuvchini qaytaradi (yoki None)."""
    link = (TelegramLink.objects
            .select_related('foydalanuvchi')
            .filter(chat_id=chat_id)
            .first())
    if not link:
        return None
    TelegramLink.objects.filter(pk=link.pk).update(oxirgi_faollik=timezone.now())
    return link.foydalanuvchi


class Command(BaseCommand):
    help = "Savdoyim Telegram botni ishga tushiradi (long polling)."

    def add_arguments(self, parser):
        parser.add_argument(
            '--server-bilan', action='store_true', dest='server_bilan',
            help="runserver ichidan ishga tushirilgan (lokal): shu token bilan boshqa joyda bot "
                 "ishlayotgan bo'lsa (409 Conflict) bu nusxa o'zini to'xtatadi.")

    def handle(self, *args, **options):
        server_bilan = options.get('server_bilan', False)
        token = getattr(settings, 'TELEGRAM_BOT_TOKEN', '') or ''
        if not token:
            self.stderr.write(self.style.ERROR(
                "[XATO] TELEGRAM_BOT_TOKEN topilmadi!\n"
                "   .env fayliga @BotFather dan olingan tokenni qo'ying:\n"
                "   TELEGRAM_BOT_TOKEN=1234567:AA...\n"
            ))
            return

        import telebot
        from telebot import types

        class _XatoUshlagich(telebot.ExceptionHandler):
            """Baza o'chiq bo'lsa har xabarda 100 qatorli traceback o'rniga bitta qator;
            bot to'xtamaydi va baza qaytganda o'zi ishlashda davom etadi."""
            _oxirgi = 0.0

            def handle(self, exception):
                from django.db import OperationalError, close_old_connections
                # 409: shu token bilan boshqa joyda (masalan serverda) bot ishlayapti. Ikkalasi
                # navbatma-navbat bir-birini uzib, ikkalasi ham javob bermay qoladi. Lokal
                # (runserver) nusxa chetga chiqadi — asosiy (server) bot ishlashda davom etadi.
                if getattr(exception, 'error_code', None) == 409:
                    if server_bilan:
                        logger.warning("[telegram_bot] Shu token bilan boshqa joyda bot ishlayapti (409) — "
                                       "lokal bot to'xtatildi. Lokal sinov uchun alohida token ishlating "
                                       "yoki .env da RUN_BOT_WITH_SERVER=False qiling.")
                        bot.stop_polling()
                        return True
                    if _time_mod.time() - self._oxirgi > 60:
                        self._oxirgi = _time_mod.time()
                        logger.warning("[telegram_bot] 409: shu token bilan boshqa joyda ham bot ishlayapti "
                                       "(masalan lokal runserver). Ulardan birini to'xtating.")
                    return False
                if not isinstance(exception, OperationalError):
                    return False
                close_old_connections()
                if _time_mod.time() - self._oxirgi > 60:
                    self._oxirgi = _time_mod.time()
                    logger.warning("[telegram_bot] bazaga ulanib bo'lmadi (PostgreSQL ishlayaptimi?): %s",
                                   str(exception).splitlines()[0])
                return True

        bot = telebot.TeleBot(token, parse_mode='HTML', exception_handler=_XatoUshlagich())

        # ── Menyu klaviaturasi ──
        def asosiy_menyu():
            kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
            kb.row("📊 Bugungi hisobot", "📅 Sana bo'yicha")
            kb.row("🏆 Top mahsulotlar", "📦 Ombor")
            kb.row("💰 Kassa holati", "👤 Profil")
            kb.row("🚪 Chiqish")
            return kb

        def format_hisobot(data):
            sana = data['sana'].strftime('%d.%m.%Y')
            q = [
                f"🧾 <b>{h(data['dokon_nomi'])}</b>",
                f"📅 {sana}",
                "",
                f"💰 Jami savdo: <b>{pul(data['jami_savdo'])}</b>",
                f"🏦 Kassaga tushgan: <b>{pul(data['kassaga_tushgan'])}</b>",
                f"🧾 Cheklar: <b>{data['chek_soni']} ta</b>",
                "",
                f"💵 Naqd: {pul(data['naqd'])}",
                f"💳 Karta: {pul(data['karta'])}"
                + (f" (📱 telefon: {pul(data['karta_telefon'])})" if data.get('karta_telefon') else ''),
                f"📋 Qarz: {pul(data['qarz'])}",
            ]
            if data['top']:
                q.append("")
                q.append("🏆 <b>Eng ko'p sotilgan:</b>")
                for i, m in enumerate(data['top'][:5], 1):
                    q.append(f"  {i}. {h(m['mahsulot_nomi'])} — {m['jami_soni']} dona · {pul(m['summa'])}")
            return "\n".join(q)

        def hujjat_tugmalari(sana):
            kb = types.InlineKeyboardMarkup()
            kb.row(
                types.InlineKeyboardButton("📄 PDF", callback_data=f"pdf|{sana.isoformat()}"),
                types.InlineKeyboardButton("📗 Excel", callback_data=f"xlsx|{sana.isoformat()}"),
            )
            return kb

        # ─────────────────────────────────────────
        #  /start
        # ─────────────────────────────────────────
        # Guruh/kanalda bot ishlamaydi: parol guruhga yozilmasin, kassa/hisobot guruh a'zolariga ko'rinmasin.
        @bot.message_handler(func=lambda m: m.chat.type != 'private', commands=['start', 'login', 'help'])
        def guruhda(msg):
            bot.reply_to(msg, "🔒 Savdoyim bot faqat shaxsiy chatda ishlaydi — botga to'g'ridan-to'g'ri yozing.")

        @bot.message_handler(commands=['start'], chat_types=['private'])
        def start(msg):
            # Saytdagi "Botni ulash" tugmasi: /start <token> — parolsiz, bir bosishda bog'lanadi
            qism = (msg.text or '').split(maxsplit=1)
            if len(qism) == 2:
                from users.services import telegram_bogla
                from users.telegram_ulash import tokendan_user, tokenni_ishlat
                egasi = tokendan_user(qism[1])
                if egasi and dokon_aniqla(egasi) is not None and tokenni_ishlat(qism[1].strip()):
                    telegram_bogla(egasi, msg.chat.id, msg.from_user.username or '')
                    HOLAT.pop(msg.chat.id, None)
                    bot.send_message(
                        msg.chat.id,
                        f"✅ Bot ulandi, <b>{h(egasi.first_name or egasi.username)}</b>!\n"
                        "Endi kunlik hisobot, ombor prognozi va ogohlantirishlar shu yerga keladi.",
                        reply_markup=asosiy_menyu())
                    return
                bot.send_message(msg.chat.id, "⚠️ Ulash havolasi eskirgan yoki ishlatilgan. "
                                              "Saytda «Botni ulash» tugmasini qayta bosing yoki /login.")
            user = bogliq_user(msg.chat.id)
            if user:
                bot.send_message(
                    msg.chat.id,
                    f"Assalomu alaykum, <b>{h(user.first_name or user.username)}</b>! 👋\n"
                    f"Savdoyim botiga xush kelibsiz.\nQuyidagi menyudan tanlang:",
                    reply_markup=asosiy_menyu())
            else:
                HOLAT[msg.chat.id] = {'step': 'username'}
                bot.send_message(
                    msg.chat.id,
                    "🔐 <b>Savdoyim botiga kirish</b>\n\n"
                    "Tizimga kirish uchun <b>login (username)</b> ingizni yuboring:",
                    reply_markup=types.ReplyKeyboardRemove())

        @bot.message_handler(commands=['login'], chat_types=['private'])
        def login_cmd(msg):
            HOLAT[msg.chat.id] = {'step': 'username'}
            bot.send_message(msg.chat.id, "Login (username) ingizni yuboring:",
                             reply_markup=types.ReplyKeyboardRemove())

        @bot.message_handler(commands=['help'], chat_types=['private'])
        def help_cmd(msg):
            bot.send_message(
                msg.chat.id,
                "ℹ️ <b>Savdoyim bot</b>\n\n"
                "/start — boshlash / menyu\n"
                "/login — qayta kirish\n"
                "/logout — chiqish\n\n"
                "Menyu tugmalari orqali hisobotlarni PDF yoki Excel'da olasiz.")

        @bot.message_handler(commands=['logout'], chat_types=['private'])
        def logout_cmd(msg):
            TelegramLink.objects.filter(chat_id=msg.chat.id).delete()
            HOLAT.pop(msg.chat.id, None)
            bot.send_message(msg.chat.id, "🚪 Tizimdan chiqdingiz. Qayta kirish: /login",
                             reply_markup=types.ReplyKeyboardRemove())

        # ── Tezkor buyruqlar (menyusiz to'g'ridan-to'g'ri) ──
        def _talab_login(chat_id):
            user = bogliq_user(chat_id)
            if not user:
                HOLAT[chat_id] = {'step': 'username'}
                bot.send_message(chat_id, "🔐 Avval tizimga kiring. Login (username)ingizni yuboring:")
            return user

        @bot.message_handler(commands=['bugun'], chat_types=['private'])
        def bugun_cmd(msg):
            if _talab_login(msg.chat.id):
                _hisobot_yubor(msg.chat.id, timezone.localdate())

        @bot.message_handler(commands=['top'], chat_types=['private'])
        def top_cmd(msg):
            u = _talab_login(msg.chat.id)
            if u:
                _top_yubor(msg.chat.id, u)

        @bot.message_handler(commands=['ombor'], chat_types=['private'])
        def ombor_cmd(msg):
            u = _talab_login(msg.chat.id)
            if u:
                _ombor_yubor(msg.chat.id, u)

        @bot.message_handler(commands=['kassa'], chat_types=['private'])
        def kassa_cmd(msg):
            u = _talab_login(msg.chat.id)
            if u:
                _kassa_yubor(msg.chat.id, u)

        # ─────────────────────────────────────────
        #  Matnli xabarlar (login jarayoni + menyu)
        # ─────────────────────────────────────────
        @bot.message_handler(content_types=['text'], chat_types=['private'])
        def matn(msg):
            chat_id = msg.chat.id
            text = (msg.text or '').strip()
            holat = HOLAT.get(chat_id)

            # ── LOGIN JARAYONI ──
            if holat and holat.get('step') == 'username':
                holat['username'] = text
                holat['step'] = 'password'
                bot.send_message(chat_id, "🔑 Endi <b>parol</b>ingizni yuboring:")
                return

            if holat and holat.get('step') == 'password':
                from users.views import login_nomini_aniqla
                username = login_nomini_aniqla(holat.get('username', ''))
                # Parol xabarini xavfsizlik uchun o'chiramiz
                try:
                    bot.delete_message(chat_id, msg.message_id)
                except Exception:
                    pass
                HOLAT.pop(chat_id, None)
                # Web/API bilan umumiy hisoblagich — bot orqali parolni cheksiz tanlab bo'lmaydi
                manba = f"tg{chat_id}"
                if login_bloklangan(manba, username):
                    bot.send_message(
                        chat_id, f"⛔ Juda ko'p urinish. {LOGIN_BLOK_DAQIQA} daqiqadan keyin qayta urining.")
                    return
                user = authenticate(username=username, password=text)
                if not user:
                    login_xato_qayd(manba, username)
                    bot.send_message(chat_id, "❌ Login yoki parol noto'g'ri. Qayta urinish: /login")
                    return
                login_tozala(manba, username)
                if dokon_aniqla(user) is None:
                    bot.send_message(
                        chat_id,
                        "⚠️ Bu bot faqat <b>do'kon egasi</b> uchun (hisobot va kassa ma'lumotlari).")
                    return
                from users.services import telegram_bogla
                telegram_bogla(user, chat_id, msg.from_user.username or '')
                bot.send_message(
                    chat_id,
                    f"✅ Xush kelibsiz, <b>{h(user.first_name or user.username)}</b>!\n"
                    f"Muvaffaqiyatli kirdingiz.",
                    reply_markup=asosiy_menyu())
                return

            # ── SANA KIRITISH ──
            if holat and holat.get('step') == 'sana':
                sana = sana_pars(text)
                if not sana:
                    bot.send_message(chat_id, "❌ Sana formati noto'g'ri. Masalan: <b>15.07.2026</b>")
                    return
                HOLAT.pop(chat_id, None)
                _hisobot_yubor(chat_id, sana)
                return

            # ── MENYU ──
            user = bogliq_user(chat_id)
            if not user:
                HOLAT[chat_id] = {'step': 'username'}
                bot.send_message(chat_id, "🔐 Avval tizimga kiring. Login (username) ingizni yuboring:")
                return

            if text.startswith("📊"):
                _hisobot_yubor(chat_id, timezone.localdate())
            elif text.startswith("📅"):
                HOLAT[chat_id] = {'step': 'sana'}
                bugun = timezone.localdate().strftime('%d.%m.%Y')
                bot.send_message(chat_id,
                                 f"📅 Qaysi kun hisoboti kerak?\nSanani yuboring (masalan: <b>{bugun}</b>)")
            elif text.startswith("🏆"):
                _top_yubor(chat_id, user)
            elif text.startswith("📦"):
                _ombor_yubor(chat_id, user)
            elif text.startswith("💰"):
                _kassa_yubor(chat_id, user)
            elif text.startswith("👤"):
                _profil_yubor(chat_id, user)
            elif text.startswith("🚪"):
                bot.send_message(chat_id, "Chiqish uchun /logout buyrug'ini yuboring.")
            else:
                bot.send_message(chat_id, "Menyudan tanlang 👇", reply_markup=asosiy_menyu())

        # ─────────────────────────────────────────
        #  Yordamchi funksiyalar (hisobot yuborish)
        # ─────────────────────────────────────────
        def _hisobot_yubor(chat_id, sana):
            user = bogliq_user(chat_id)
            if not user:
                return
            dokon = dokon_aniqla(user)
            if obuna_tugagan(dokon):
                bot.send_message(chat_id, OBUNA_TUGAGAN)
                return
            data = kunlik_hisobot(dokon, sana)
            bot.send_message(chat_id, format_hisobot(data),
                             reply_markup=hujjat_tugmalari(sana))

        def _top_yubor(chat_id, user):
            dokon = dokon_aniqla(user)
            if obuna_tugagan(dokon):
                bot.send_message(chat_id, OBUNA_TUGAGAN)
                return
            gacha = timezone.localdate()
            dan = gacha - dt.timedelta(days=30)
            data = oraliq_top(dokon, dan, gacha, top_limit=10)
            if not data['top']:
                bot.send_message(chat_id, "So'nggi 30 kunda savdo topilmadi.")
                return
            q = ["🏆 <b>Eng ko'p sotilgan (30 kun)</b>",
                 f"{dan.strftime('%d.%m')} — {gacha.strftime('%d.%m.%Y')}",
                 f"Umumiy savdo: <b>{pul(data['jami_savdo'])}</b>", ""]
            for i, m in enumerate(data['top'], 1):
                q.append(f"{i}. {h(m['mahsulot_nomi'])} — <b>{m['jami_soni']} dona</b> · {pul(m['summa'])}")
            bot.send_message(chat_id, "\n".join(q))

        def _ombor_yubor(chat_id, user):
            dokon = dokon_aniqla(user)
            if obuna_tugagan(dokon):
                bot.send_message(chat_id, OBUNA_TUGAGAN)
                return
            royxat = ombor_prognoz(dokon, ogohlantirish_kun=7)
            if not royxat:
                bot.send_message(chat_id, "✅ Ombor to'liq. Yaqin kunlarda tugaydigan mahsulot yo'q.")
                return
            q = ["🤖 <b>Aqlli ombor bashorati</b>",
                 "So'nggi savdolar (talab) bo'yicha taxminan qachon tugaydi:\n"]
            for m in royxat:
                trend = {'osish': ' 📈', 'pasayish': ' 📉'}.get(m.get('trend'), '')
                if m['qolgan_kun'] is not None:
                    if m['qolgan_kun'] <= 2:
                        belgi = "🔴"
                    elif m['qolgan_kun'] <= 7:
                        belgi = "🟠"
                    else:
                        belgi = "🟡"
                    sana = m['tugash_sana'].strftime('%d.%m.%Y') if m.get('tugash_sana') else '—'
                    kun_matn = f"~{m['qolgan_kun']} kunda · {sana} da tugaydi"
                else:
                    belgi = "⚪️"
                    kun_matn = "minimumdan past"
                q.append(
                    f"{belgi} <b>{h(m['nomi'])}</b>{trend}\n"
                    f"     Qoldi: {m['soni']} {h(m['birlik'])} · kunlik talab: {m['kunlik_sotuv']} · {kun_matn}")
            q.append("\n💡 Tavsiya: 🔴/🟠 belgililariga zudlik bilan buyurtma bering.")
            q.append("📈 = talab o'smoqda, 📉 = pasaymoqda.")
            bot.send_message(chat_id, "\n".join(q))

        def _kassa_yubor(chat_id, user):
            dokon = dokon_aniqla(user)
            if obuna_tugagan(dokon):
                bot.send_message(chat_id, OBUNA_TUGAGAN)
                return
            k = kassa_holati(dokon)
            bugun = kunlik_hisobot(dokon, timezone.localdate())
            bot.send_message(
                chat_id,
                f"💰 <b>Kassa holati</b>\n\n"
                f"🏦 Kassa balansi: <b>{pul(k['balans'])}</b>\n"
                f"📋 To'lanmagan qarzlar: <b>{pul(k['qarz_jami'])}</b>\n\n"
                f"📊 Bugun kassaga tushgan: <b>{pul(bugun['kassaga_tushgan'])}</b>\n"
                f"🧾 Bugungi cheklar: <b>{bugun['chek_soni']} ta</b>")

        def _profil_yubor(chat_id, user):
            dokon = dokon_aniqla(user)
            bot.send_message(
                chat_id,
                f"👤 <b>Profil</b>\n\n"
                f"Login: <b>{h(user.username)}</b>\n"
                f"Ism: {h(user.first_name or '—')}\n"
                f"Rol: {user.get_rol_display() or '—'}\n"
                f"Do'kon: {h(getattr(dokon, 'dokon_nomi', '—'))}")

        # ─────────────────────────────────────────
        #  Inline tugmalar (PDF / Excel)
        # ─────────────────────────────────────────
        @bot.callback_query_handler(func=lambda c: True)
        def callback(c):
            chat_id = c.message.chat.id
            if c.message.chat.type != 'private':
                bot.answer_callback_query(c.id, "Faqat shaxsiy chatda")
                return
            user = bogliq_user(chat_id)
            if not user:
                bot.answer_callback_query(c.id, "Avval tizimga kiring: /login")
                return
            try:
                tur, sana_str = c.data.split('|', 1)
                sana = dt.date.fromisoformat(sana_str)
            except Exception:
                bot.answer_callback_query(c.id, "Xatolik")
                return

            dokon = dokon_aniqla(user)
            if obuna_tugagan(dokon):
                bot.answer_callback_query(c.id, "Obuna muddati tugagan")
                return
            data = kunlik_hisobot(dokon, sana)
            nom_sana = sana.strftime('%Y-%m-%d')
            bot.answer_callback_query(c.id, "⏳ Hujjat tayyorlanmoqda...")
            try:
                if tur == 'pdf':
                    buf = hisobot_pdf(data)
                    bot.send_document(chat_id, buf,
                                      visible_file_name=f"hisobot_{nom_sana}.pdf",
                                      caption=f"📄 {sana.strftime('%d.%m.%Y')} hisoboti")
                elif tur == 'xlsx':
                    buf = hisobot_excel(data)
                    bot.send_document(chat_id, buf,
                                      visible_file_name=f"hisobot_{nom_sana}.xlsx",
                                      caption=f"📗 {sana.strftime('%d.%m.%Y')} hisoboti")
            except Exception:
                # Xato yutilmasin — jurnalga yoziladi (sabab topilishi uchun), foydalanuvchiga qisqa xabar
                logger.exception("telegram_bot: hujjat yasashda xato (chat=%s)", chat_id)
                bot.send_message(chat_id, "❌ Hujjat yasashda xatolik. Birozdan keyin qayta urining.")

        # ─────────────────────────────────────────
        # ── Avtomatik hisobot rejalashtiruvchisi (scheduler) ──
        from kassa.models import AvtoHisobotSozlama

        def _ombor_matn(royxat):
            q = ["🌅 <b>Ertalabki aqlli ombor bashorati</b>", "Tez tugaydigan mahsulotlar:\n"]
            for m in royxat:
                trend = {'osish': ' 📈', 'pasayish': ' 📉'}.get(m.get('trend'), '')
                if m['qolgan_kun'] is not None:
                    belgi = "🔴" if m['qolgan_kun'] <= 2 else ("🟠" if m['qolgan_kun'] <= 7 else "🟡")
                    sana = m['tugash_sana'].strftime('%d.%m') if m.get('tugash_sana') else '—'
                    kun = f"~{m['qolgan_kun']} kun · {sana} da tugaydi"
                else:
                    belgi, kun = "⚪️", "minimumdan past"
                q.append(f"{belgi} <b>{h(m['nomi'])}</b>{trend} — {m['soni']} {h(m['birlik'])} · {kun}")
            return "\n".join(q)

        def _avto_tekshir():
            now = timezone.localtime()
            bugun = now.date()
            hozir = now.time().replace(second=0, microsecond=0)
            sozlamalar = list(AvtoHisobotSozlama.objects.select_related('dokon', 'dokon__foydalanuvchi'))
            # Bog'lanishlar bitta so'rovda (har 30 soniyada har do'konga alohida so'rov ketmasin)
            linklar = {l.foydalanuvchi_id: l for l in TelegramLink.objects.filter(
                foydalanuvchi_id__in=[x.dokon.foydalanuvchi_id for x in sozlamalar])}
            for s in sozlamalar:
                if not ((s.kunlik_yoq and s.oxirgi_kunlik != bugun) or (s.ombor_yoq and s.oxirgi_ombor != bugun)):
                    continue                                   # bugungi ish bajarilgan — bazaga murojaat yo'q
                link = linklar.get(s.dokon.foydalanuvchi_id)
                if not link or obuna_tugagan(s.dokon):        # obuna tugagan — avto-hisobot yuborilmaydi
                    continue
                from obuna.services import imkoniyat
                if not imkoniyat(s.dokon, 'avto_hisobot'):     # tarifda yo'q (Biznes'dan boshlab)
                    continue
                # Kunlik savdo hisoboti
                if s.kunlik_yoq and hozir >= s.kunlik_vaqt and s.oxirgi_kunlik != bugun:
                    try:
                        data = kunlik_hisobot(s.dokon, bugun)
                        matn = "🕘 <b>Avtomatik kunlik hisobot</b>\n\n" + format_hisobot(data)
                        # Qarz eslatmasi (muddati o'tgan / bugun keladigan)
                        eslatma = qarz_eslatma_matn(s.dokon, bugun)
                        if eslatma:
                            matn += "\n\n" + eslatma
                        bot.send_message(link.chat_id, matn)
                        s.oxirgi_kunlik = bugun
                        s.save(update_fields=['oxirgi_kunlik'])
                    except Exception:
                        logger.exception("[telegram_bot] avto kunlik hisobot yuborilmadi (dokon=%s)", s.dokon_id)
                # Ertalabki ombor prognozi
                if s.ombor_yoq and hozir >= s.ombor_vaqt and s.oxirgi_ombor != bugun:
                    try:
                        royxat = ombor_prognoz(s.dokon, ogohlantirish_kun=7)
                        if royxat:
                            bot.send_message(link.chat_id, _ombor_matn(royxat))
                        s.oxirgi_ombor = bugun
                        s.save(update_fields=['oxirgi_ombor'])
                    except Exception:
                        logger.exception("[telegram_bot] avto ombor prognozi yuborilmadi (dokon=%s)", s.dokon_id)

        def _scheduler_loop():
            from django.db import close_old_connections
            while True:
                # Uzilgan/eskirgan ulanish (baza qayta ishga tushgan) har aylanishda yangilanadi —
                # aks holda avto-hisobotlar jimgina to'xtab qolardi
                close_old_connections()
                try:
                    _avto_tekshir()
                except Exception as e:
                    logger.warning("[telegram_bot] avto-hisobot aylanishida xato: %s", str(e).splitlines()[:1])
                finally:
                    close_old_connections()
                _time_mod.sleep(30)

        threading.Thread(target=_scheduler_loop, daemon=True).start()

        # "/" menyusidagi buyruqlar ro'yxati (Telegram UI da ko'rinadi)
        try:
            bot.set_my_commands([
                types.BotCommand("start", "Menyu / boshlash"),
                types.BotCommand("bugun", "Bugungi hisobot"),
                types.BotCommand("top", "Top sotilgan mahsulotlar"),
                types.BotCommand("ombor", "Ombor prognozi"),
                types.BotCommand("kassa", "Kassa holati"),
                types.BotCommand("login", "Tizimga kirish"),
                types.BotCommand("logout", "Tizimdan chiqish"),
                types.BotCommand("help", "Yordam"),
            ])
        except Exception:
            pass

        self.stdout.write(self.style.SUCCESS("Savdoyim bot ishga tushdi. To'xtatish: Ctrl+C"))
        bot.infinity_polling(skip_pending=True, timeout=30)

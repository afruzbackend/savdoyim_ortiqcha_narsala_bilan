/* ══════════════════════════════════════════════════════════════
   Savdoyim — Ko'p tilli tizim (UZ / RU / EN)
   Bayroq bosilganda butun sayt to'liq o'sha tilga o'tadi.
   Asos til — o'zbekcha (sahifadagi matnning o'zi).
   ────────────────────────────────────────────────────────────── */
(function () {
  "use strict";

  /* ── Tarjima lug'ati: kalit = o'zbekcha matn (asos) ────────── */
  /* ── Tarjima lug'ati alohida faylda: i18n-dict.js (~240 KB). U FAQAT rus/ingliz tili tanlanganda
     yuklanadi — o'zbekcha (asosiy til) sahifada lug'at ham, butun DOM'ni aylanish ham kerak emas. ── */
  let DICT = window.SAVDOYIM_I18N_DICT || {};
  const DICT_URL = (function () {
    const src = document.currentScript && document.currentScript.src;
    return src ? src.replace(/i18n\.js(?=\?|$)/, 'i18n-dict.js') : '/static/i18n-dict.js';
  })();
  let dictKutish = null;
  function dictYukla() {
    if (window.SAVDOYIM_I18N_DICT) { DICT = window.SAVDOYIM_I18N_DICT; return Promise.resolve(); }
    if (!dictKutish) {
      dictKutish = new Promise(function (tayyor) {
        const sc = document.createElement('script');
        sc.src = DICT_URL;
        sc.async = true;
        sc.onload = function () { DICT = window.SAVDOYIM_I18N_DICT || {}; tayyor(); };
        sc.onerror = function () { dictKutish = null; tayyor(); };   // tarmoq yo'q — sahifa o'zbekcha qoladi
        document.head.appendChild(sc);
      });
    }
    return dictKutish;
  }
  // Tilni qo'llash: o'zbekchaga qaytish lug'atsiz (asl matn tiklanadi); RU/EN — lug'at yuklangach
  function tilniQolla(lang) {
    if (lang === 'uz') { apply('uz'); return; }
    dictYukla().then(function () { apply(lang); initObserver(); });
  }

  /* ── Bayroqlar (SVG) — Windows'da emoji ishlamaydi, shuning uchun SVG ── */
  const FLAGS = {
    uz: '<svg viewBox="0 0 30 20" width="22" height="15" aria-hidden="true"><rect width="30" height="20" rx="2" fill="#fff"/><rect width="30" height="6.2" y="0" fill="#1eb0e6"/><rect width="30" height="6.2" y="13.8" fill="#12a04a"/><rect width="30" height="0.7" y="6.2" fill="#ce1126"/><rect width="30" height="0.7" y="13.1" fill="#ce1126"/><circle cx="6" cy="3.1" r="1.9" fill="#fff"/><circle cx="6.9" cy="3.1" r="1.9" fill="#1eb0e6"/></svg>',
    ru: '<svg viewBox="0 0 30 20" width="22" height="15" aria-hidden="true"><rect width="30" height="20" rx="2" fill="#fff"/><rect width="30" height="6.67" y="6.67" fill="#0039a6"/><rect width="30" height="6.66" y="13.34" fill="#d52b1e"/></svg>',
    en: '<svg viewBox="0 0 60 30" width="22" height="15" aria-hidden="true"><clipPath id="uk-r"><rect width="60" height="30" rx="3"/></clipPath><g clip-path="url(#uk-r)"><rect width="60" height="30" fill="#012169"/><path d="M0,0 60,30 M60,0 0,30" stroke="#fff" stroke-width="6"/><path d="M0,0 60,30 M60,0 0,30" clip-path="url(#uk-t)" stroke="#c8102e" stroke-width="4"/><clipPath id="uk-t"><path d="M30,15 60,0 60,30 30,15 60,30 0,30 30,15 0,30 0,0 30,15 0,0 60,0z"/></clipPath><path d="M30,0 v30 M0,15 h60" stroke="#fff" stroke-width="10"/><path d="M30,0 v30 M0,15 h60" stroke="#c8102e" stroke-width="6"/></g></svg>'
  };

  const LANGS = [
    { code: "uz", label: "O'zbek" },
    { code: "ru", label: "Русский" },
    { code: "en", label: "English" }
  ];

  const STORAGE_KEY = "savdoyim-lang";
  function getLang() {
    try { return localStorage.getItem(STORAGE_KEY) || "uz"; } catch (e) { return "uz"; }
  }
  function setLang(l) {
    try { localStorage.setItem(STORAGE_KEY, l); } catch (e) { /* private rejim */ }
  }

  /* ── Raqam/o'zgaruvchili matnlar uchun naqshlar (regex) ──────────
     Aniq moslik topilmasa ishlatiladi. Har bir naqsh: re + har til uchun
     funksiya (m — regex natijasi, tr — ichki qismni tarjima qiluvchi). */
  function ruPlural(n, one, few, many) {
    const x = Math.abs(parseInt(String(n).replace(/\D/g, ""), 10) || 0);
    const d10 = x % 10, d100 = x % 100;
    if (d10 === 1 && d100 !== 11) return one;
    if (d10 >= 2 && d10 <= 4 && (d100 < 12 || d100 > 14)) return few;
    return many;
  }
  // "N ta <ot>" uchun otlar: uz -> [ru1, ru2-4, ru5+, en1, enN]
  const COUNT_NOUNS = {
    "mahsulot": ["товар", "товара", "товаров", "product", "products"],
    "tovar": ["товар", "товара", "товаров", "item", "items"],
    "buyurtma": ["заказ", "заказа", "заказов", "order", "orders"],
    "chek": ["чек", "чека", "чеков", "receipt", "receipts"],
    "ochiq chek": ["открытый чек", "открытых чека", "открытых чеков", "open receipt", "open receipts"],
    "do'kon": ["магазин", "магазина", "магазинов", "store", "stores"],
    "mijoz": ["клиент", "клиента", "клиентов", "customer", "customers"],
    "sotuvchi": ["продавец", "продавца", "продавцов", "seller", "sellers"],
    "xodim": ["сотрудник", "сотрудника", "сотрудников", "employee", "employees"],
    "qarzdor": ["должник", "должника", "должников", "debtor", "debtors"],
    "jo'natma": ["отгрузка", "отгрузки", "отгрузок", "shipment", "shipments"],
    "sotuv": ["продажа", "продажи", "продаж", "sale", "sales"],
    "pozitsiya": ["позиция", "позиции", "позиций", "item", "items"],
    "xabar": ["сообщение", "сообщения", "сообщений", "message", "messages"],
    "bildirishnoma": ["уведомление", "уведомления", "уведомлений", "notification", "notifications"],
    "kun": ["день", "дня", "дней", "day", "days"],
    "soat": ["час", "часа", "часов", "hour", "hours"],
    "daqiqa": ["минута", "минуты", "минут", "minute", "minutes"],
    "minut": ["минута", "минуты", "минут", "minute", "minutes"],
    "soniya": ["секунда", "секунды", "секунд", "second", "seconds"],
    "oy": ["месяц", "месяца", "месяцев", "month", "months"],
    "marta": ["раз", "раза", "раз", "time", "times"],
    "dona": ["шт.", "шт.", "шт.", "pc", "pcs"],
    "kirim": ["приход", "прихода", "приходов", "receipt", "receipts"],
    "yetkazuvchi": ["поставщик", "поставщика", "поставщиков", "supplier", "suppliers"],
    "distribyutor": ["дистрибьютор", "дистрибьютора", "дистрибьюторов", "distributor", "distributors"],
    "zavod": ["завод", "завода", "заводов", "factory", "factories"],
    "sharh": ["отзыв", "отзыва", "отзывов", "review", "reviews"],
    "smena": ["смена", "смены", "смен", "shift", "shifts"],
    "qator": ["строка", "строки", "строк", "row", "rows"],
    "rasm": ["фото", "фото", "фото", "photo", "photos"],
    "qaytarish": ["возврат", "возврата", "возвратов", "return", "returns"],
    "oflayn sotuv": ["офлайн-продажа", "офлайн-продажи", "офлайн-продаж", "offline sale", "offline sales"],
    "skan": ["скан", "скана", "сканов", "scan", "scans"],
    "to'lov": ["оплата", "оплаты", "оплат", "payment", "payments"],
    "baho": ["оценка", "оценки", "оценок", "rating", "ratings"],
    "qarz cheki": ["долговой чек", "долговых чека", "долговых чеков", "debt receipt", "debt receipts"]
  };
  const NUM = "([\\d][\\d\\s.,]*)";
  const PATTERNS = [
    // "5 ta mahsulot", "3 ta ochiq chek"  (+ ixtiyoriy qo'shimcha: "3 ta mahsulot kam qoldi")
    { re: new RegExp("^" + NUM + "\\s*ta\\s+(.+)$"), fn(m, lang, tr) {
        const n = m[1].trim(), rest = m[2];
        const keys = Object.keys(COUNT_NOUNS).sort((a, b) => b.length - a.length);
        for (const k of keys) {
          if (rest === k || rest.startsWith(k + " ")) {
            const f = COUNT_NOUNS[k];
            const tail = rest.slice(k.length).trim();
            const tailTr = tail ? tr(tail) : "";
            if (tail && tailTr == null) return null;
            const isOne = String(n).replace(/\s/g, "") === "1";
            const noun = lang === "ru" ? ruPlural(n, f[0], f[1], f[2]) : (isOne ? f[3] : f[4]);
            return n + " " + noun + (tailTr ? " " + tailTr.charAt(0).toLowerCase() + tailTr.slice(1) : "");
          }
        }
        return null;
      } },
    // "N ta" (yolg'iz)
    { re: new RegExp("^" + NUM + "\\s*ta$"), fn(m, lang) { return m[1].trim() + (lang === "ru" ? " шт." : " pcs"); } },
    // "<Matn>: <qiymat>"  masalan "Qoldi: 499", "Jami: 12 000 so'm", "Kod amal qilish muddati: 60 soniya"
    { re: /^([^:]{2,60}):\s+(.+)$/, fn(m, lang, tr) {
        const head = tr(m[1].trim());
        if (head == null) return null;
        const val = tr(m[2].trim());
        return head + ": " + (val != null ? val : m[2]);
      } },
    // "12 000 so'm" / "12 000 so‘m" / "12 000 UZS"
    { re: /^(-?[\d][\d\s.,]*)\s*so['ʻ‘’`]m$/, fn(m, lang) { return m[1].trim() + (lang === "ru" ? " сум" : " sum"); } },
    // "60 soniya", "5 daqiqa", "3 kun", "2 soat" (+ "oldin"/"qoldi")
    { re: new RegExp("^" + NUM + "\\s*(soniya|sekund|daqiqa|minut|soat|kun|hafta|oy|yil)(?:\\s+(oldin|qoldi|ichida|davomida))?$"), fn(m, lang) {
        const n = m[1].trim();
        const U = {
          soniya: ["секунда", "секунды", "секунд", "second"], sekund: ["секунда", "секунды", "секунд", "second"],
          daqiqa: ["минута", "минуты", "минут", "minute"], minut: ["минута", "минуты", "минут", "minute"],
          soat: ["час", "часа", "часов", "hour"], kun: ["день", "дня", "дней", "day"],
          hafta: ["неделя", "недели", "недель", "week"], oy: ["месяц", "месяца", "месяцев", "month"],
          yil: ["год", "года", "лет", "year"]
        }[m[2]];
        const one = n === "1";
        const unit = lang === "ru" ? ruPlural(n, U[0], U[1], U[2]) : U[3] + (one ? "" : "s");
        const suf = m[3] || "";
        if (lang === "ru") {
          if (suf === "oldin") return n + " " + unit + " назад";
          if (suf === "qoldi") return "осталось " + n + " " + unit;
          if (suf === "ichida" || suf === "davomida") return "за " + n + " " + unit;
          return n + " " + unit;
        }
        if (suf === "oldin") return n + " " + unit + " ago";
        if (suf === "qoldi") return n + " " + unit + " left";
        if (suf === "ichida" || suf === "davomida") return "in " + n + " " + unit;
        return n + " " + unit;
      } },
    // "Sahifa 2 / 5", "2-sahifa"
    { re: /^Sahifa\s+(\d+)\s*\/\s*(\d+)$/, fn(m, lang) { return (lang === "ru" ? "Страница " : "Page ") + m[1] + " / " + m[2]; } },
    // "#123 buyurtma" / "Buyurtma #123" kabi: "<so'z> #N"
    { re: /^(.+?)\s+(#\s?\d+)$/, fn(m, lang, tr) { const h = tr(m[1]); return h != null ? h + " " + m[2] : null; } },
    // "(5)" kabi qavsli son oxirida: "Qarzdorlar (5)"
    { re: /^(.+?)\s*(\(\s*[\d\s.,]+\s*\))$/, fn(m, lang, tr) { const h = tr(m[1]); return h != null ? h + " " + m[2] : null; } },
    // ── Kassa / buyurtma: nom yoki son atrofidagi matnlar (nom tarjima qilinmaydi) ──
    { re: /^(.+?): \+([\d.,]+) (\S+) — savatda: (.+)$/, fn(m, lang, tr) {
        return m[1] + ": +" + m[2] + " " + (tr(m[3]) || m[3]) + (lang === "ru" ? " — в корзине: " : " — in cart: ") + m[4]; } },
    { re: /^(.+?) — ([\d\s.,]+) UZS · savatda: (.+)$/, fn(m, lang) {
        return m[1] + " — " + m[2] + (lang === "ru" ? " UZS · в корзине: " : " UZS · in cart: ") + m[3]; } },
    { re: /^(.+?) — savatda: (.+)$/, fn(m, lang) { return m[1] + (lang === "ru" ? " — в корзине: " : " — in cart: ") + m[2]; } },
    { re: /^(.+?): omborda qolmagan$/, fn(m, lang) { return m[1] + (lang === "ru" ? ": нет на складе" : ": out of stock"); } },
    { re: /^(.+?) — qoldi tugagan \((.+)\)$/, fn(m, lang) { return m[1] + (lang === "ru" ? " — закончился (" : " — out of stock (") + m[2] + ")"; } },
    { re: /^(.+?) — topilmadi$/, fn(m, lang) { return m[1] + (lang === "ru" ? " — не найдено" : " — not found"); } },
    { re: /^PLU (\d+) topilmadi$/, fn(m, lang) { return "PLU " + m[1] + (lang === "ru" ? " не найден" : " not found"); } },
    { re: /^Qo'shildi — jami (\d+) ta skan$/, fn(m, lang) {
        return lang === "ru" ? "Добавлено — всего " + m[1] + " " + ruPlural(m[1], "скан", "скана", "сканов")
                             : "Added — " + m[1] + " scan" + (m[1] === "1" ? "" : "s") + " in total"; } },
    { re: /^([\d\s.,]+) so'm \/ (\S+)(?: · omborda ([\d.,]+) (\S+))?$/, fn(m, lang, tr) {
        const b = tr(m[2]) || m[2];
        let out = m[1] + (lang === "ru" ? " сум / " : " sum / ") + b;
        if (m[3]) out += (lang === "ru" ? " · на складе " : " · in stock ") + m[3] + " " + (tr(m[4]) || m[4]);
        return out; } },
    { re: /^Qancha (\S+)\? \(masalan 0\.75\)$/, fn(m, lang, tr) {
        const b = tr(m[1]) || m[1];
        return lang === "ru" ? "Сколько " + b + "? (например 0.75)" : "How many " + b + "? (e.g. 0.75)"; } },
    { re: /^(\d+) xil tovar$/, fn(m, lang) {
        return lang === "ru" ? m[1] + " поз. товара" : m[1] + (m[1] === "1" ? " item" : " items"); } },
    { re: /^(.+) qo'shildi va savatga solindi!$/, fn(m, lang) {
        return lang === "ru" ? m[1] + " — добавлено в корзину" : m[1] + " — added to the cart"; } },
    { re: /^(\d+) xil · ([\d.,]+) dona ·$/, fn(m, lang) {
        return lang === "ru" ? m[1] + " поз. · " + m[2] + " шт. ·" : m[1] + " kinds · " + m[2] + " pcs ·"; } },
    { re: /^~(\d+) daqiqa yig'ish$/, fn(m, lang) { return lang === "ru" ? "~" + m[1] + " мин. на сборку" : "~" + m[1] + " min to pick"; } },
    { re: /^~(\d+) daqiqada tayyor$/, fn(m, lang) { return lang === "ru" ? "готово через ~" + m[1] + " мин." : "ready in ~" + m[1] + " min"; } },
    { re: /^(.+?) ga o'tkazish$/, fn(m, lang, tr) { const h = tr(m[1]) || m[1]; return lang === "ru" ? "Перевести: " + h : "Move to: " + h; } },
    { re: /^(\d+) kun kechikdi$/, fn(m, lang) {
        return lang === "ru" ? "просрочено на " + m[1] + " " + ruPlural(m[1], "день", "дня", "дней")
                             : m[1] + " day" + (m[1] === "1" ? "" : "s") + " overdue"; } },
    { re: /^(.+?) da boshlangan ·$/, fn(m, lang) { return (lang === "ru" ? "начата " : "started ") + m[1] + " ·"; } },
    { re: /^(.+?) qoldi · (.+)$/, fn(m, lang, tr) {
        const q = tr(m[1]) || m[1];
        return (lang === "ru" ? "осталось " : "left: ") + q + " · " + m[2]; } },
    // "Isuzu NQR Muzlatkichli" — mashina modeli + muzlatkichli
    { re: /^(.+) Muzlatkichli$/, fn(m, lang) { return m[1] + (lang === "ru" ? " (рефрижератор)" : " (refrigerated)"); } },
    // "12 kg", "5 dona", "3.5 litr", "20 km", "30 mln"
    { re: /^([\d][\d\s.,]*)\s*(kg|dona|litr|gramm|metr|blok|quti|qop|km|mln|mlrd)$/, fn(m, lang) {
        const U = {kg: ["кг", "kg"], dona: ["шт.", "pcs"], litr: ["л", "L"], gramm: ["г", "g"], metr: ["м", "m"],
                   blok: ["бл.", "blocks"], quti: ["кор.", "boxes"], qop: ["меш.", "sacks"], km: ["км", "km"],
                   mln: ["млн", "M"], mlrd: ["млрд", "B"]}[m[2]];
        return m[1].trim() + " " + (lang === "ru" ? U[0] : U[1]); } }
  ];

  /* ── Lug'atdan qidirish (bag'rikeng) ── */
  const HAS = Object.prototype.hasOwnProperty;
  function lookup(table, core, depth) {
    depth = depth || 0;
    if (!core || depth > 4) return null;
    // 1) to'g'ridan-to'g'ri
    if (HAS.call(table, core)) return table[core];
    // 2) ichki bo'shliqlarni (yangi qator, chekinish) bittaga qisqartirib
    const flat = core.replace(/\s+/g, " ");
    if (flat !== core) {
      if (HAS.call(table, flat)) return table[flat];
      return lookup(table, flat, depth + 1);
    }
    // 3) apostrof variantlari: ʼ ’ ʻ ‘ ` -> '
    const ap = core.replace(/[ʼ’ʻ‘`]/g, "'");
    if (ap !== core && HAS.call(table, ap)) return table[ap];
    // 4) oldidagi emoji/belgi prefiksi ("🥤 Ichimliklar") yoki "1. " raqamli tartib
    const pm = core.match(/^([^\p{L}\p{N}]+|\d+[.)]\s+)([\p{L}\p{N}][\s\S]*)$/u);
    if (pm) {
      const inner = lookup(table, pm[2].trim(), depth + 1);
      if (inner != null) return pm[1] + inner;
    }
    // 5) oxiridagi "...", "…", ":", "*", "!", " →", " ✓" kabi belgilar
    const sm = core.match(/^([\s\S]*?[\p{L}\p{N})\]»"'])(\s*[^\p{L}\p{N}()\[\]«»"'\s][^\p{L}\p{N}()\[\]«»"']*)$/u);
    if (sm && sm[1]) {
      const inner = lookup(table, sm[1].trim(), depth + 1);
      if (inner != null) return inner + sm[2];
    }
    return null;
  }

  function lookupOrPattern(lang, core, depth) {
    const table = DICT[lang];
    const hit = lookup(table, core);
    if (hit != null) return hit;
    if ((depth || 0) > 2) return null;
    const flat = core.replace(/\s+/g, " ");
    const tr = s => lookupOrPattern(lang, s, (depth || 0) + 1);
    for (const p of PATTERNS) {
      const m = flat.match(p.re);
      if (m) {
        const out = p.fn(m, lang, tr);
        if (out != null) return out;
      }
    }
    // Naqshlarni emoji/belgi prefiksisiz ("☁️ 5 ta ...") va oxiridagi ":" / "!" siz qayta sinash
    const pm = flat.match(/^([^\p{L}\p{N}]+)([\p{L}\p{N}][\s\S]*)$/u);
    if (pm) {
      const r = lookupOrPattern(lang, pm[2], (depth || 0) + 1);
      if (r != null) return pm[1] + r;
    }
    const sm = flat.match(/^([\s\S]*?[\p{L}\p{N})])(\s*[:.!…*]+)$/u);
    if (sm) {
      const r = lookupOrPattern(lang, sm[1], (depth || 0) + 1);
      if (r != null) return r + sm[2];
    }
    return null;
  }

  function translateString(str, lang) {
    if (lang === "uz" || str == null) return str;
    if (!DICT[lang]) return str;
    // Chetidagi bo'shliqlarni saqlagan holda faqat o'rtadagi matnni tarjima qilamiz
    const m = String(str).match(/^(\s*)([\s\S]*?)(\s*)$/);
    const lead = m[1], core = m[2], trail = m[3];
    if (!core || !/\p{L}/u.test(core)) return str;
    const hit = lookupOrPattern(lang, core);
    return hit != null ? lead + hit + trail : str;
  }

  /* ── DOM: asl (uz) matnni saqlab, tarjimani qo'llash ──────────
     Asl matnlar WeakMap'da: tugun -> { orig, out }.
     Agar tugun qiymati biz yozgan "out" ga teng bo'lsa — asl matn o'zgarmagan;
     aks holda boshqa skript yangi (o'zbekcha) matn yozgan, uni yangi asl deb olamiz. */
  const SKIP_SELECTOR = "script,style,noscript,textarea,code,pre,[data-i18n-skip],[contenteditable=''],[contenteditable='true']";
  const ATTRS = ["placeholder", "title", "aria-label", "label", "value", "alt"];
  const textOrig = new WeakMap();   // Text -> { orig, out }
  const attrOrig = new WeakMap();   // Element -> { attr: { orig, out } }
  let curLang = "uz";
  let observer = null;

  function isSkipped(el) {
    return !el || !!el.closest(SKIP_SELECTOR);
  }

  function attrApplies(el, attr) {
    if (attr === "value") {
      return el.tagName === "INPUT" && (el.type === "submit" || el.type === "button" || el.type === "reset");
    }
    if (attr === "label") return el.tagName === "OPTGROUP" || el.tagName === "OPTION";
    if (attr === "alt") return el.tagName === "IMG" || el.tagName === "INPUT";
    return true;
  }

  function processText(node, lang) {
    const cur = node.nodeValue;
    if (cur == null) return;
    const rec = textOrig.get(node);
    const orig = (rec && cur === rec.out) ? rec.orig : cur;
    if (!rec && !/\p{L}/u.test(orig)) return;
    const out = translateString(orig, lang);
    if (out !== cur) {
      // <option> qiymati matndan olinadigan bo'lsa — serverga tarjima ketmasin
      const p = node.parentElement;
      if (p && p.tagName === "OPTION" && !p.hasAttribute("value") && out !== orig) {
        p.setAttribute("value", orig.replace(/\s+/g, " ").trim());
      }
      node.nodeValue = out;
    }
    if (rec || out !== orig) textOrig.set(node, { orig, out });
  }

  function processAttr(el, attr, lang) {
    if (!attrApplies(el, attr)) return;
    const cur = el.getAttribute(attr);
    let recs = attrOrig.get(el);
    const rec = recs && recs[attr];
    if (cur == null) { if (rec) delete recs[attr]; return; }
    const orig = (rec && cur === rec.out) ? rec.orig : cur;
    if (!rec && !/\p{L}/u.test(orig)) return;
    const out = translateString(orig, lang);
    if (out !== cur) el.setAttribute(attr, out);
    if (rec || out !== orig) {
      if (!recs) { recs = {}; attrOrig.set(el, recs); }
      recs[attr] = { orig, out };
    }
  }

  const textFilter = {
    acceptNode(node) {
      if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
      return isSkipped(node.parentElement) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
    }
  };
  const ATTR_SELECTOR = "[placeholder],[title],[aria-label],optgroup[label],option[label],input[type=submit][value],input[type=button][value],input[type=reset][value],img[alt]";

  function processTree(root, lang) {
    if (!root) return;
    if (root.nodeType === 3) {
      if (root.nodeValue && root.nodeValue.trim() && !isSkipped(root.parentElement)) processText(root, lang);
      return;
    }
    if (root.nodeType !== 1 && root.nodeType !== 9 && root.nodeType !== 11) return;
    if (root.nodeType === 1 && isSkipped(root)) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, textFilter);
    let n;
    while ((n = walker.nextNode())) processText(n, lang);
    const els = root.querySelectorAll ? Array.from(root.querySelectorAll(ATTR_SELECTOR)) : [];
    if (root.nodeType === 1 && root.matches(ATTR_SELECTOR)) els.push(root);
    els.forEach(el => {
      if (el.closest("[data-i18n-skip]")) return;
      for (const a of ATTRS) if (el.hasAttribute(a)) processAttr(el, a, lang);
    });
  }

  // O'zimiz yozgan o'zgarishlar kuzatuvchiga qaytib kelmasligi uchun
  function withoutObserver(fn) {
    if (observer) observer.disconnect();
    try { fn(); } finally {
      if (observer) startObserver();
    }
  }

  function apply(lang) {
    curLang = lang;
    withoutObserver(() => {
      processTree(document.body, lang);
      const titleEl = document.querySelector("head > title");
      if (titleEl) processTree(titleEl, lang);
    });
    document.documentElement.setAttribute("lang", lang);
    updateSwitcherUI(lang);
  }

  /* ── Dinamik kontent: showToast, JS bilan chizilgan ro'yxatlar, modallar ── */
  function onMutations(records) {
    if (curLang === "uz") return;
    const lang = curLang;
    withoutObserver(() => {
      const seen = new Set();
      for (const r of records) {
        if (r.type === "childList") {
          r.addedNodes.forEach(nd => {
            if (seen.has(nd)) return;
            seen.add(nd);
            processTree(nd, lang);
          });
        } else if (r.type === "characterData") {
          const nd = r.target;
          if (seen.has(nd)) continue;
          seen.add(nd);
          if (nd.parentElement && !isSkipped(nd.parentElement)) processText(nd, lang);
        } else if (r.type === "attributes") {
          const el = r.target;
          if (el.closest && !el.closest("[data-i18n-skip]")) processAttr(el, r.attributeName, lang);
        }
      }
    });
  }

  function startObserver() {
    if (!observer || !document.body) return;
    observer.observe(document.body, {
      childList: true, subtree: true, characterData: true,
      attributes: true, attributeFilter: ["placeholder", "title", "aria-label", "label", "value"]
    });
  }

  function initObserver() {
    if (typeof MutationObserver === "undefined" || observer) return;
    observer = new MutationObserver(onMutations);
    startObserver();
  }

  /* ── Til almashtirgich (bayroqli) UI ── */
  let switcherEl = null;

  function buildSwitcher() {
    const wrap = document.createElement("div");
    wrap.className = "lang-switch";
    wrap.setAttribute("data-i18n-skip", "");
    wrap.innerHTML = LANGS.map(l =>
      `<button type="button" class="lang-btn" data-lang="${l.code}" title="${l.label}" aria-label="${l.label}">
         <span class="lang-flag">${FLAGS[l.code]}</span>
         <span class="lang-code">${l.code.toUpperCase()}</span>
       </button>`
    ).join("");
    wrap.addEventListener("click", e => {
      const btn = e.target.closest(".lang-btn");
      if (!btn) return;
      // Telefonda tepadagi panelda faqat joriy bayroq ko'rinadi: uni bosish ro'yxatni ochadi/yopadi
      if (btn.classList.contains("active")) { wrap.classList.toggle("ochiq"); return; }
      wrap.classList.remove("ochiq");
      const lang = btn.getAttribute("data-lang");
      setLang(lang);
      tilniQolla(lang);
    });
    document.addEventListener("click", e => {
      if (!wrap.contains(e.target)) wrap.classList.remove("ochiq");
    });
    return wrap;
  }

  function updateSwitcherUI(lang) {
    if (!switcherEl) return;
    switcherEl.querySelectorAll(".lang-btn").forEach(b => {
      b.classList.toggle("active", b.getAttribute("data-lang") === lang);
    });
  }

  function mountSwitcher() {
    switcherEl = buildSwitcher();
    const right = document.querySelector(".topbar-right");
    if (right) {
      right.insertBefore(switcherEl, right.firstChild);
    } else {
      // topbar yo'q sahifalarda (login, register, ...) — o'ng yuqoriga qo'yamiz
      switcherEl.classList.add("lang-switch-floating");
      document.body.appendChild(switcherEl);
    }
  }

  function init() {
    mountSwitcher();
    const lang = getLang();
    if (lang === "uz") {               // asosiy til: tarjima qilinadigan narsa yo'q — DOM'ga tegmaymiz
      document.documentElement.setAttribute("lang", "uz");
      updateSwitcherUI("uz");
      return;
    }
    tilniQolla(lang);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  // Ochiq API: refresh() — butun sahifani qayta tarjima qilish,
  // setLang(l) — tilni almashtirish, t(str[, lang]) — matnni tarjima qilish (JS ichida)
  // Brauzerning alert/confirm/prompt oynalari ham tanlangan tilda chiqsin
  ["alert", "confirm", "prompt"].forEach(function (nom) {
    const asl = window[nom];
    if (typeof asl !== "function") return;
    window[nom] = function (xabar) {
      const args = Array.prototype.slice.call(arguments);
      if (typeof xabar === "string") args[0] = translateString(xabar, getLang());
      return asl.apply(window, args);
    };
  });

  window.SavdoyimI18n = {
    refresh() { tilniQolla(getLang()); },
    setLang(l) { setLang(l); tilniQolla(l); },
    t(str, lang) { return translateString(str, lang || getLang()); },
    lang() { return getLang(); }
  };
})();

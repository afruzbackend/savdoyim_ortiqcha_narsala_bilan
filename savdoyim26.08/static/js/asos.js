/* Savdoyim — umumiy JS (base.html dan ko'chirildi): sidebar, showToast, apiPost/apiGet, dialoglar,
   fayl/vaqt maydonlari va h.k. Sahifa skriptlari bu funksiyalarni global nom bilan chaqiradi. */
/* ── Sidebar ── */
function toggleSidebar() {
  document.getElementById('sidebar').classList.toggle('open');
  document.getElementById('overlay').classList.toggle('open');
}
function closeSidebar() {
  document.getElementById('sidebar').classList.remove('open');
  document.getElementById('overlay').classList.remove('open');
}
/* ── Yig'iladigan nav guruhi (Buyurtmalar, Sotuvchilar) ── */
function navGroupToggle(btn) {
  const grp = btn.closest('.nav-group');
  if (grp) grp.classList.toggle('open');
}

/* ── Menyuda faqat BITTA band faol: joriy manzilga eng aniq mos keluvchi havola.
   (Shablondagi "'buyurtma' in request.path" kabi shartlar bir nechta bandni birdan yoqib qo'yardi.) ── */
(function navFaol() {
  const yol = location.pathname;
  const linklar = [...document.querySelectorAll('.sidebar a.nav-item[href]')];
  let eng = null, ball = -1;
  linklar.forEach(a => {
    const u = new URL(a.getAttribute('href'), location.href);
    if (u.origin !== location.origin) return;
    const p = u.pathname, b = p === yol ? 100000 + p.length
      : (p !== '/' && yol.startsWith(p.endsWith('/') ? p : p + '/')) ? p.length : -1;
    if (b > ball) { ball = b; eng = a; }
  });
  linklar.forEach(a => a.classList.toggle('active', a === eng));
  document.querySelectorAll('.sidebar .nav-group').forEach(g => {
    const ichida = !!eng && g.contains(eng);
    const btn = g.querySelector('.nav-group-btn');
    if (btn) btn.classList.toggle('active', ichida);
    if (ichida) g.classList.add('open');
  });
})();

/* ── Theme (rejim + rang kombinatsiyasi) ── */
(function() {
  // Kunduzgi/tungi rejim — templates/_tema_bosh.html (avtomatik, vaqtga qarab)
  svRangQol(localStorage.getItem('sv-rang'));   // meta theme-color ham yangilanadi
})();

function toggleTheme() {
  svTema.almashtir();   // avtomatik rejimda — faqat keyingi quyosh chiqishi/botishigacha
}

/* Asosiy rangni o'rnatish (Sozlamalar → rang g'ildiragi). Bo'sh — standart sabzi rang. */
function setAccent(hex) {
  const h = svRangQol(hex);
  try {
    if (h === SV_STANDART_RANG) localStorage.removeItem('sv-rang');
    else localStorage.setItem('sv-rang', h);
  } catch (e) {}
  return h;
}
/* Sozlamalar: 'auto' (vaqtga qarab) | 'light' | 'dark' */
function setMode(mode) {
  svTema.ornat(mode);
}

/* ── Mavzuli dialoglar (brauzerning confirm/prompt/alert oynalari o'rniga) ──
   svTasdiq(matn, {sarlavha, ha, yoq, xavfli, ikon}) -> Promise<boolean>
   svSora(matn, standart, {sarlavha, turi, inputmode, ha})   -> Promise<string|null>
   svTanlov(matn, [{qiymat, matn, ikon}], {sarlavha})        -> Promise<qiymat|null> */
function _svDialog(o) {
  return new Promise(hal => {
    const oldingi = document.activeElement;
    const fon = document.createElement('div');
    fon.className = 'sv-dlg-fon';
    const tugmalar = o.tanlovlar
      ? o.tanlovlar.map((t, i) => `<button type="button" class="btn ${i === 0 ? 'btn-primary' : 'btn-outline'}" data-q="${i}">${t.ikon ? `<i class="fas ${t.ikon}"></i> ` : ''}${escHtml(t.matn)}</button>`).join('')
        + `<button type="button" class="btn btn-outline" data-q="yoq">Bekor qilish</button>`
      : (o.faqatOk ? '' : `<button type="button" class="btn btn-outline" data-q="yoq">${escHtml(o.yoq || 'Bekor qilish')}</button>`)
        + `<button type="button" class="btn ${o.xavfli ? 'btn-xavfli' : 'btn-primary'}" data-q="ha">${escHtml(o.ha || 'Ha')}</button>`;
    fon.innerHTML = `<div class="sv-dlg${o.xavfli ? ' xavfli' : ''}" role="dialog" aria-modal="true">
      <div class="sv-dlg-ikon"><i class="fas ${o.ikon || (o.xavfli ? 'fa-triangle-exclamation' : 'fa-circle-question')}"></i></div>
      ${o.sarlavha ? `<div class="sv-dlg-sarlavha">${escHtml(o.sarlavha)}</div>` : ''}
      <div class="sv-dlg-matn">${escHtml(o.matn || '')}</div>
      ${o.sorov ? `<input class="form-control" type="${o.turi || 'text'}" ${o.inputmode ? `inputmode="${o.inputmode}"` : ''}>` : ''}
      <div class="sv-dlg-tugmalar">${tugmalar}</div></div>`;
    document.body.appendChild(fon);
    const inp = fon.querySelector('input');
    if (inp) { inp.value = o.standart == null ? '' : o.standart; setTimeout(() => { inp.focus(); inp.select(); }, 30); }
    else setTimeout(() => (fon.querySelector('[data-q="ha"], [data-q="0"]') || fon.querySelector('button')).focus(), 30);
    function yop(natija) {
      document.removeEventListener('keydown', klav, true);
      fon.remove();
      if (oldingi && oldingi.focus) try { oldingi.focus(); } catch (e) {}
      hal(natija);
    }
    function javob(q) {
      if (q === 'yoq') return yop(o.sorov ? null : (o.tanlovlar ? null : false));
      if (o.tanlovlar) return yop(o.tanlovlar[+q].qiymat);
      yop(o.sorov ? inp.value : true);
    }
    fon.addEventListener('click', e => {
      const b = e.target.closest('[data-q]');
      if (b) javob(b.dataset.q);
      else if (e.target === fon) javob('yoq');
    });
    function klav(e) {
      if (e.key === 'Escape') { e.preventDefault(); javob('yoq'); }
      else if (e.key === 'Enter' && !o.tanlovlar && (inp ? document.activeElement === inp : true)) { e.preventDefault(); javob('ha'); }
      else if (e.key === 'Tab') {   // fokus dialog ichida qolsin
        const f = [...fon.querySelectorAll('button, input')];
        const i = f.indexOf(document.activeElement);
        e.preventDefault();
        f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
      }
    }
    document.addEventListener('keydown', klav, true);
  });
}
function svTasdiq(matn, o) { return _svDialog(Object.assign({matn}, o || {})); }
function svSora(matn, standart, o) { return _svDialog(Object.assign({matn, standart, sorov: true, ikon: 'fa-pen', ha: 'Saqlash'}, o || {})); }
function svTanlov(matn, tanlovlar, o) { return _svDialog(Object.assign({matn, tanlovlar}, o || {})); }
function svXabar(matn, o) { return _svDialog(Object.assign({matn, faqatOk: true, ha: 'Tushunarli', ikon: 'fa-circle-info'}, o || {})); }

/* ── Tizimdan chiqish — tasdiqlash so'raladi ── */
document.addEventListener('submit', async e => {
  const f = e.target;
  if (!f.action || !/\/logout\/?$/.test(new URL(f.action, location.href).pathname) || f.dataset.tasdiqlandi) return;
  e.preventDefault();
  if (f.dataset.sorayapti) return;   // ikki marta bosilsa — ikkinchi oyna ochilmasin
  f.dataset.sorayapti = '1';
  const ok = await svTasdiq("Hisobingizdan chiqasiz. Qayta kirish uchun login va parol kerak bo'ladi.",
    {sarlavha: "Tizimdan chiqmoqchimisiz?", ha: 'Ha, chiqish', yoq: 'Qolish', xavfli: true, ikon: 'fa-right-from-bracket'});
  delete f.dataset.sorayapti;
  if (ok) { f.dataset.tasdiqlandi = '1'; f.submit(); }
}, true);

/* ── data-tasdiq="matn" li yuborish tugmasi: avval o'z oynamizda tasdiq so'raladi ── */
document.addEventListener('submit', async e => {
  const f = e.target, b = e.submitter;
  if (!b || !b.dataset.tasdiq || f.dataset.tasdiqlandi) return;
  e.preventDefault();
  const ok = await svTasdiq(b.dataset.tasdiq, {sarlavha: b.dataset.tasdiqSarlavha || 'Tasdiqlaysizmi?', ha: 'Ha', yoq: "Yo'q"});
  if (ok) { f.dataset.tasdiqlandi = '1'; f.requestSubmit(b); delete f.dataset.tasdiqlandi; }
});

/* ── Barkod bazasi: skaner qilinganda nom/hajm/rasm (bir sahifada qayta so'ramaymiz) ── */
const _bkKesh = {};
async function barkodMalumot(kod) {
  kod = String(kod || '').trim();
  if (!kod) return {topildi: false};
  if (_bkKesh[kod]) return _bkKesh[kod];
  try {
    const d = await (await fetch('/product/mahsulot/barkod-info/?barkod=' + encodeURIComponent(kod))).json();
    if (d.topildi) _bkKesh[kod] = d;
    return d;
  } catch (e) { return {topildi: false}; }
}
/* Skaner natijasi kartochkasi: rasm + nom + hajm (HTML) */
function barkodKarta(d, qoshimcha) {
  const rasm = d.rasm ? `<img src="${escHtml(d.rasm)}" alt="" loading="lazy">` : '<i class="fas fa-box"></i>';
  return `<div class="bk-karta"><div class="bk-rasm">${rasm}</div><div class="bk-matn">
    <b>${escHtml(d.nomi || '')}</b><span>${[d.hajm, d.barkod].filter(Boolean).map(escHtml).join(' · ')}</span>
    ${qoshimcha ? `<small>${qoshimcha}</small>` : ''}</div></div>`;
}

/* ── Miqdor maydonlari: dona/quti/blok — faqat butun son; kg/litr/metr — kasr (0.001) ──
   Foydalanish: <select data-birlik-tanlov> va miqdor inputlariga data-miqdor atributi. */
const KASRLI_BIRLIKLAR = ['kg', 'litr', 'gramm', 'metr'];
function miqdorQadaminiSozla(sel) {
  const forma = sel.closest('form') || document;
  const kasr = KASRLI_BIRLIKLAR.includes((sel.value || '').toLowerCase());
  forma.querySelectorAll('input[data-miqdor]').forEach(inp => {
    inp.step = kasr ? '0.001' : '1';
    if (!kasr && inp.value !== '' && !Number.isInteger(+inp.value)) inp.value = Math.round(+inp.value) || 0;
  });
}
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('select[data-birlik-tanlov]').forEach(sel => {
    miqdorQadaminiSozla(sel);
    sel.addEventListener('change', () => miqdorQadaminiSozla(sel));
  });
  // for/id'siz label'lar — label'dan keyingi birinchi maydonga bog'lanadi (id bo'lmasa beriladi):
  // label bosilganda maydon fokuslanadi, ekran o'qigich maydon nomini aytadi. Yangi formalar ham o'zi qamraladi.
  document.querySelectorAll('label.form-label:not([for])').forEach((lbl, i) => {
    let el = lbl.nextElementSibling, qadam = 0;
    while (el && qadam++ < 3 && !el.matches('input,select,textarea') && !el.querySelector('input,select,textarea')) {
      el = el.nextElementSibling;
    }
    if (!el) return;
    const m = el.matches('input,select,textarea') ? el
      : el.querySelector('input:not([type=hidden]):not([type=checkbox]):not([type=radio]),select,textarea');
    if (!m || (m.labels && m.labels.length) || m.type === 'hidden') return;
    if (!m.id) m.id = 'sv-maydon-' + i;
    lbl.htmlFor = m.id;
  });
  document.querySelectorAll('input[type="file"].form-control').forEach(svFaylMaydon);
  document.querySelectorAll('input[type="time"]').forEach(svVaqtMaydon);
  // flatpickr (altInput) asl maydonni yashiradi va ko'rinadigan nusxa yaratadi — label o'sha nusxaga
  // bog'lansin: bosilganda kalendar ochiladi, ekran o'qigich maydon nomini aytadi.
  document.querySelectorAll('input.flatpickr-input[type="hidden"][id]').forEach(asl => {
    const alt = asl.nextElementSibling, lbl = document.querySelector(`label[for="${asl.id}"]`);
    if (!alt || alt.tagName !== 'INPUT') return;
    if (!alt.id) alt.id = asl.id + '_kor';
    if (lbl) lbl.htmlFor = alt.id;
    if (!alt.getAttribute('aria-label')) alt.setAttribute('aria-label', (lbl && lbl.textContent.trim()) || asl.getAttribute('aria-label') || 'Sana');
  });
});

/* ── Vaqt maydoni: brauzerning "--:--" tanlagichi o'rniga 30 daqiqalik ro'yxat (sayt uslubidagi select) ── */
function svVaqtMaydon(inp) {
  const sel = document.createElement('select');
  sel.name = inp.name; sel.id = inp.id; sel.className = inp.className || 'form-control';
  if (inp.getAttribute('aria-label')) sel.setAttribute('aria-label', inp.getAttribute('aria-label'));
  if (inp.required) sel.required = true;
  const joriy = (inp.value || '').slice(0, 5);
  const vaqtlar = [];
  for (let s = 0; s < 24; s++) for (const d of ['00', '30']) vaqtlar.push(String(s).padStart(2, '0') + ':' + d);
  if (joriy && !vaqtlar.includes(joriy)) { vaqtlar.push(joriy); vaqtlar.sort(); }
  sel.innerHTML = vaqtlar.map(v => `<option value="${v}"${v === joriy ? ' selected' : ''}>${v}</option>`).join('');
  inp.replaceWith(sel);
}

/* ── Son maydoniga bosilganda ichidagi qiymat (masalan eski 0) to'liq belgilanadi —
   yozish boshlanishi bilan almashadi, 0 ni qo'lda o'chirish shart emas. ── */
document.addEventListener('focusin', e => {
  const t = e.target;
  if (t && t.tagName === 'INPUT' && (t.type === 'number' || t.inputMode === 'decimal' || t.inputMode === 'numeric')
      && /^0([.,]0*)?$/.test(t.value)) {
    setTimeout(() => { try { t.select(); } catch (x) {} }, 0);
  }
});

/* ── Fayl tanlash maydoni: brauzerning standart tugmasi ("Выбор файла") o'rniga sayt uslubidagi
   bosiladigan/sudrab tashlanadigan maydon. <input type="file" class="form-control"> o'zi shunga aylanadi. ── */
function svFaylMaydon(inp) {
  if (inp.closest('.sv-fayl')) return;
  const tur = (inp.accept || '').split(',').map(s => s.trim().replace(/^\./, '').toUpperCase()).filter(Boolean).join(', ');
  const izoh = (tur ? tur + ' · ' : '') + 'bosing yoki shu yerga tashlang';
  const quti = document.createElement('label');
  quti.className = 'sv-fayl';
  quti.innerHTML = `<span class="sv-fayl-ikon"><i class="fas fa-file-arrow-up"></i></span>
    <span class="sv-fayl-matn"><b>Fayl tanlang</b><span>${escHtml(izoh)}</span></span>`;
  inp.classList.remove('form-control');
  inp.parentNode.insertBefore(quti, inp);
  quti.appendChild(inp);
  const nom = quti.querySelector('b'), sub = quti.querySelector('.sv-fayl-matn span');
  inp.addEventListener('change', () => {
    const f = inp.files && inp.files[0];
    quti.classList.toggle('tanlangan', !!f);
    nom.textContent = f ? f.name : 'Fayl tanlang';
    sub.textContent = f ? (f.size / 1024 < 1024 ? Math.ceil(f.size / 1024) + ' KB' : (f.size / 1048576).toFixed(1) + ' MB') + ' · almashtirish uchun bosing' : izoh;
  });
  ['dragenter', 'dragover'].forEach(t => quti.addEventListener(t, e => { e.preventDefault(); quti.classList.add('ustida'); }));
  ['dragleave', 'drop'].forEach(t => quti.addEventListener(t, () => quti.classList.remove('ustida')));
  quti.addEventListener('drop', e => {
    e.preventDefault();
    if (e.dataTransfer.files.length) { inp.files = e.dataTransfer.files; inp.dispatchEvent(new Event('change')); }
  });
}

/* ── Aqlli qidiruv (mijoz tomoni): lotin/kirill farqsiz, o'/oʻ bir xil, so'zlar tartibi muhim emas.
   svMos('Pepsi 0,5 л', 'пепси 0.5') -> true. Server tomondagi mahsulot.barkod_baza.qidiruv_norm bilan bir xil. ── */
const _SV_KIRILL = {'а':'a','б':'b','в':'v','г':'g','д':'d','е':'e','ё':'yo','ж':'j','з':'z','и':'i','й':'y','к':'k','л':'l',
  'м':'m','н':'n','о':'o','п':'p','р':'r','с':'s','т':'t','у':'u','ф':'f','х':'x','ц':'s','ч':'ch','ш':'sh','щ':'sh','ъ':'',
  'ы':'i','ь':'','э':'e','ю':'yu','я':'ya','ў':'o','қ':'q','ғ':'g','ҳ':'h'};
function svNorm(s) {
  return String(s == null ? '' : s).toLowerCase().replace(/[а-яёўқғҳ]/g, c => _SV_KIRILL[c] ?? c)
    .replace(/[ʻʼ'`‘’]/g, '').replace(/(\d),(\d)/g, '$1.$2').replace(/(\d)([a-z])/g, '$1 $2')
    .replace(/[^a-z0-9. ]+/g, ' ').replace(/h/g, 'x').replace(/w/g, 'v').replace(/\s+/g, ' ').trim();
}
function svMos(matn, q) {
  const m = svNorm(matn), sozlar = svNorm(q).split(' ').filter(Boolean);
  return sozlar.every(s => m.includes(s));
}

/* ── Toast ── */
/* Saytdagi BARCHA xabarlar shu bitta funksiya orqali (server xabarlari ham, AJAX javoblari ham).
   Xabardan keyin sahifa yangilansa yoki boshqa sahifaga o'tilsa — xabar yo'qolmaydi: oxirgi 2.5 soniyada
   chiqqanlari saqlanib, yangi sahifada qayta ko'rsatiladi (bir xil matn ikki marta chiqmaydi). */
const _svToastlar = [];
function showToast(msg, type = 'success', _qayta = false) {
  const matn = String(msg == null ? '' : msg).replace(/^[✅❌⚠️💾]\s*/u, '');
  const quti = document.getElementById('toast-container');
  if ([...quti.children].some(x => x.dataset.matn === matn)) return;   // takror chiqmasin
  const t  = document.createElement('div');
  t.className = `toast toast-${type}`;
  t.dataset.matn = matn;
  const ic = type === 'success' ? 'circle-check' : type === 'error' ? 'circle-xmark' : 'circle-info';
  t.setAttribute('role', type === 'error' ? 'alert' : 'status');
  t.innerHTML = `<i class="fas fa-${ic}"></i>`;
  t.appendChild(document.createTextNode(matn));
  while (quti.children.length >= 3) quti.firstChild.remove();   // ekran xabarlarga to'lib ketmasin
  quti.appendChild(t);
  if (!_qayta) _svToastlar.push({matn, type, vaqt: Date.now()});
  const ket = () => { t.classList.add('ketyapti'); setTimeout(() => t.remove(), 250); };
  t.addEventListener('click', ket);                               // bosilsa darhol yopiladi
  setTimeout(ket, type === 'error' ? 5000 : 3200);
}
window.addEventListener('pagehide', () => {
  const yangi = _svToastlar.filter(x => Date.now() - x.vaqt < 2500).map(x => ({matn: x.matn, type: x.type}));
  try { if (yangi.length) sessionStorage.setItem('sv_toast_keyin', JSON.stringify(yangi)); } catch (e) {}
});
document.addEventListener('DOMContentLoaded', () => {
  let keyin = [];
  try { keyin = JSON.parse(sessionStorage.getItem('sv_toast_keyin')) || []; sessionStorage.removeItem('sv_toast_keyin'); } catch (e) {}
  setTimeout(() => keyin.forEach(x => showToast(x.matn, x.type, true)), 0);   // server xabarlaridan keyin
});

/* ── Helpers ── */
function getCookie(name) {
  let v = document.cookie.match('(^|;)\\s*' + name + '\\s*=\\s*([^;]+)');
  return v ? v.pop() : '';
}
/* Server javobini xavfsiz o'qiydi: JSON bo'lmasa (500 sahifa, sessiya tugagan,
   internet yo'q) — JS sinmaydi, foydalanuvchiga tushunarli xato qaytadi. */
async function _apiJavob(r) {
  if (r.redirected && r.url.includes('/user/login')) {
    return { status: 'error', success: false, error: "Sessiya tugagan — qaytadan kiring.", message: "Sessiya tugagan — qaytadan kiring." };
  }
  let d = null;
  try { d = await r.json(); } catch (e) { d = null; }
  if (d && typeof d === 'object') {
    if (!r.ok && !d.error) d.error = d.message || d.detail || `Xatolik (${r.status})`;
    return d;
  }
  const xabar = {403: "Ruxsat yo'q yoki sahifa eskirgan — sahifani yangilang.", 404: "Topilmadi.",
                 413: "Fayl juda katta.", 429: "Juda ko'p urinish — biroz kuting.",
                 500: "Serverda xatolik. Birozdan keyin qayta urinib ko'ring."}[r.status]
                || `Kutilmagan javob (${r.status}).`;
  return { status: 'error', success: false, error: xabar, message: xabar };
}
function _tarmoqXato() {
  const x = navigator.onLine === false ? "Internet aloqasi yo'q." : "Server bilan aloqa uzildi.";
  return { status: 'error', success: false, error: x, message: x };
}
async function apiPost(url, data) {
  try {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken'),
                 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify(data)
    });
    return await _apiJavob(r);
  } catch (e) { return _tarmoqXato(); }
}
async function apiGet(url) {
  try {
    const r = await fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' } });
    return await _apiJavob(r);
  } catch (e) { return _tarmoqXato(); }
}

/* ── Rasmni YUKLASHDAN OLDIN brauzerning o'zida kichraytirish ──
   Telefon surati 3-8 MB bo'ladi; uni serverga yuborish internetni, serverni (Pillow CPU/RAM)
   qiynaydi. Har qanday <input type="file"> da rasm tanlansa, u 1600px / JPEG 82% ga
   (odatda 150-400 KB) siqiladi va inputdagi fayl almashtiriladi. Sahifaning o'z
   onchange/change ishlovchilari keyin — siqilgan fayl bilan ishlaydi.
   Server baribir yakuniy siqishni (WebP) o'zi qiladi — bu faqat yukni kamaytiradi. */
(function rasmSiqish() {
  const MAX_TOMON = 1600, SIFAT = 0.82, KICHIK = 250 * 1024;   // 250 KB dan kichigi tegilmaydi
  if (!window.DataTransfer || !HTMLCanvasElement.prototype.toBlob) return;

  function siq(fayl) {
    return new Promise(resolve => {
      if (!/^image\/(jpeg|png|webp|heic|heif)$/i.test(fayl.type) || fayl.size < KICHIK) return resolve(fayl);
      const url = URL.createObjectURL(fayl);
      const img = new Image();
      img.onload = () => {
        try {
          const k = Math.min(1, MAX_TOMON / Math.max(img.naturalWidth, img.naturalHeight));
          const w = Math.round(img.naturalWidth * k), h = Math.round(img.naturalHeight * k);
          const c = document.createElement('canvas');
          c.width = w; c.height = h;
          const ctx = c.getContext('2d');
          ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, w, h);   // shaffof PNG qora bo'lib qolmasin
          ctx.drawImage(img, 0, 0, w, h);
          c.toBlob(b => {
            URL.revokeObjectURL(url);
            if (!b || b.size >= fayl.size) return resolve(fayl);   // siqish foyda bermadi
            const nom = (fayl.name || 'rasm').replace(/\.[^.]+$/, '') + '.jpg';
            resolve(new File([b], nom, { type: 'image/jpeg', lastModified: Date.now() }));
          }, 'image/jpeg', SIFAT);
        } catch (e) { URL.revokeObjectURL(url); resolve(fayl); }
      };
      img.onerror = () => { URL.revokeObjectURL(url); resolve(fayl); };   // brauzer ocholmadi (HEIC) — asl fayl
      img.src = url;
    });
  }

  // capture bosqichida ushlaymiz: sahifa ishlovchilari (onchange="prev(this)") hali ishlamagan bo'ladi
  window.addEventListener('change', async e => {
    const inp = e.target;
    if (!(inp instanceof HTMLInputElement) || inp.type !== 'file' || !inp.files || !inp.files.length) return;
    if (inp._siqildi) { inp._siqildi = false; return; }        // o'zimiz qayta yuborgan hodisa
    if (inp.dataset.siqma !== undefined) return;               // data-siqma — siqish kerak emas
    const fayllar = [...inp.files];
    if (!fayllar.some(f => /^image\//i.test(f.type) && f.size >= KICHIK)) return;
    e.stopImmediatePropagation();
    let yangi = fayllar;
    try { yangi = await Promise.all(fayllar.map(siq)); } catch (err) { /* asl fayllar qoladi */ }
    try {
      const dt = new DataTransfer();
      yangi.forEach(f => dt.items.add(f));
      inp.files = dt.files;
    } catch (err) { /* eski brauzer — asl fayl yuboriladi, server o'zi siqadi */ }
    inp._siqildi = true;
    inp.dispatchEvent(new Event('change', { bubbles: true }));
  }, true);
})();

/* ── Telefonda tepadagi panel tugmalari faqat ikonka bo'lib qoladi — yozuvi aria-label/title'ga o'tadi ── */
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.topbar-right > .btn').forEach(b => {
    const matn = b.textContent.replace(/\s+/g, ' ').trim();
    if (!matn) return;
    if (!b.hasAttribute('aria-label')) b.setAttribute('aria-label', matn);
    if (!b.hasAttribute('title')) b.setAttribute('title', matn);
  });
});

/* ── Telefonda jadval → kartochka (CSS: table.sv-kj, asos.css) ──
   Har katakka ustun nomi (data-label) yoziladi; birinchi ustun kartochka sarlavhasi bo'ladi.
   Jadval JS bilan qayta chizilsa ham (tbody.innerHTML) qayta belgilanadi.
   Istisno: <table class="no-karta"> yoki chek (chop etiladigan) jadvallar. */
(function () {
  // Sarlavha qatori: <thead> ning oxirgi qatori yoki (thead yo'q bo'lsa) faqat <th> lardan iborat birinchi qator
  function sarlavhaQatori(t) {
    if (t.tHead && t.tHead.rows.length) return t.tHead.rows[t.tHead.rows.length - 1];
    const birinchi = t.rows[0];
    if (birinchi && birinchi.cells.length && [...birinchi.cells].every(c => c.tagName === 'TH')) {
      birinchi.classList.add('sv-kj-sarlavha');
      return birinchi;
    }
    return null;
  }
  function sarlavhalar(t) {
    const qator = sarlavhaQatori(t);
    if (!qator) return null;
    const nomlar = [];
    for (const th of qator.cells) {
      const n = (th.textContent || '').replace(/\s+/g, ' ').trim();
      for (let i = 0; i < (th.colSpan || 1); i++) nomlar.push(n);
    }
    return nomlar;
  }
  function belgila(t) {
    if (t.classList.contains('no-karta') || t.closest('.no-karta, .chek-print, .sidebar')) return;
    const nomlar = sarlavhalar(t);
    if (!nomlar || nomlar.length < 2) return;
    t.classList.add('sv-kj');
    for (const tb of [...t.tBodies, t.tFoot].filter(Boolean)) {
      for (const tr of tb.rows) {
        if (tr.classList.contains('sv-kj-sarlavha')) continue;
        let ust = 0;
        [...tr.cells].forEach((td, i) => {
          if (!td.hasAttribute('data-label')) td.setAttribute('data-label', td.colSpan > 1 ? '' : (nomlar[ust] || ''));
          if (i === 0 && tr.cells.length > 1) td.classList.add('sv-kj-bosh');
          ust += td.colSpan || 1;
        });
      }
    }
  }
  // Telefonda 16px dan mayda yoziladigan maydon — iPhone unga bosilganda butun sahifani kattalashtirib yuboradi.
  // Sahifalarning o'z uslublari (masalan inventarizatsiyadagi son maydoni) har xil bo'lgani uchun JS bilan to'g'rilanadi.
  const TELEFON = window.matchMedia('(max-width: 768px)');
  const MAYDON = 'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=range]):not([type=color]):not([type=file]), textarea, select';
  function maydonlar(ildiz) {
    if (!TELEFON.matches) return;
    (ildiz || document).querySelectorAll(MAYDON).forEach(el => {
      if (el.dataset.svShrift) return;
      el.dataset.svShrift = '1';
      if (parseFloat(getComputedStyle(el).fontSize) < 16) el.style.fontSize = '16px';
    });
  }
  function hammasi(ildiz) {
    (ildiz || document).querySelectorAll('.content table, .main table').forEach(belgila);
    maydonlar(ildiz);
  }
  window.svJadvalKarta = hammasi;
  document.addEventListener('DOMContentLoaded', () => {
    hammasi();
    let kutish = null;
    const kuz = new MutationObserver(() => {
      clearTimeout(kutish);
      kutish = setTimeout(() => hammasi(), 60);
    });
    const c = document.querySelector('.content') || document.body;
    kuz.observe(c, { childList: true, subtree: true });
  });
})();

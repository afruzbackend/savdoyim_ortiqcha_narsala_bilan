/* iOS uslubidagi emoji — barcha qurilmalarda bir xil.
   iPhone/iPad/Mac: hech narsa qilinmaydi — u yerda haqiqiy Apple emojisi bor.
   Windows/Android: emoji belgisi Microsoft Fluent Emoji 3D rasmiga almashtiriladi (MIT litsenziya; hajmli,
   yumaloq — iOS uslubiga eng yaqin. Apple'ning o'z rasmlarini tarqatish litsenziya bo'yicha mumkin emas).
   Har rasm ~3 KB WebP, brauzer keshida qoladi. Topilmasa yoki internet yo'q bo'lsa — oddiy matn emoji qoladi.

   Qoida — iOS kabi: ⚠ ❤ ☀ kabi belgilar U+FE0F'siz ham emoji; faqat tipografik belgilar
   (© ® ™ ‼ strelkalar ▶ ◀ ✔ ✖ ...; MATN_QOLSIN) matn bo'lib qoladi — "© 2026" rasmga aylanmaydi.
   Rasm nomi: to'liq ketma-ketlik kodlari, matn-standartli belgidan keyin fe0f (☀️ -> 2600-fe0f.webp).
   O'chirish: elementga class="emj-yoq". */
(function () {
  'use strict';
  const ua = navigator.userAgent || '';
  const apple = /iPhone|iPad|iPod|Macintosh|Mac OS X/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  if (apple || !('replaceChildren' in Element.prototype)) return;

  const CDN = 'https://cdn.jsdelivr.net/npm/@lobehub/fluent-emoji-3d@1.1.0/assets/';
  const QISM = '(?:\\p{Emoji_Presentation}|\\p{Extended_Pictographic}\\uFE0F)\\p{Emoji_Modifier}?' +
               '|\\p{Extended_Pictographic}\\p{Emoji_Modifier}?';
  // iOS kabi: ⚠ ❤ ☀ ✈ kabi belgilar FE0F'siz ham emoji. Faqat tipografik belgilar matn bo'lib qoladi.
  const MATN_QOLSIN = new Set([...'©®™‼⁉ℹ↔↕↖↗↘↙↩↪⌨⏏▪▫▶◀◻◼☑✔✖✳✴❇➡⬅⬆⬇〰〽㊗㊙Ⓜ']);
  const NAQSH = new RegExp(
    '\\p{Regional_Indicator}{2}' +                                   // bayroq
    '|[#*0-9]\\uFE0F?\\u20E3' +                                       // 1️⃣ #️⃣
    '|(?:' + QISM + ')[\\u{E0020}-\\u{E007F}]*(?:\\u200D\\p{Extended_Pictographic}\\uFE0F?\\p{Emoji_Modifier}?)*',
    'gu');
  const TEZ = /[©®‼-㊙]|[\u{1F000}-\u{1FAFF}]|⃣/u;   // tezkor oldindan tekshiruv
  const MATN = /\p{Emoji}/u, TASVIR = /\p{Emoji_Presentation}/u, TERI = /[\u{1F3FB}-\u{1F3FF}]/u;
  const OTKAZ = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'INPUT', 'OPTION', 'SELECT', 'CODE', 'PRE', 'NOSCRIPT', 'TITLE', 'svg']);

  function fayl(seq) {
    const cps = [...seq].filter(c => c !== '️');
    const qism = [];
    cps.forEach((c, i) => {
      qism.push(c.codePointAt(0).toString(16).padStart(4, '0'));
      const keyingi = cps[i + 1];
      if (MATN.test(c) && !TASVIR.test(c) && c !== '‍' && c !== '⃣' && !TERI.test(c)
          && !(keyingi && TERI.test(keyingi)) && !/[\u{E0020}-\u{E007F}]/u.test(c)) qism.push('fe0f');
    });
    return CDN + qism.join('-') + '.webp';
  }

  function rasm(emoji) {
    const img = document.createElement('img');
    img.className = 'emj';
    img.alt = emoji;
    img.draggable = false;
    img.decoding = 'async';
    img.src = fayl(emoji);
    img.onerror = () => img.replaceWith(document.createTextNode(emoji));
    return img;
  }

  function otkazilsinmi(el) {
    for (let e = el; e && e !== document.body; e = e.parentNode) {
      if (e.nodeType !== 1) continue;
      if (OTKAZ.has(e.nodeName) || e.isContentEditable || (e.classList && e.classList.contains('emj-yoq'))) return true;
    }
    return false;
  }

  function matnni(node) {
    const t = node.nodeValue;
    if (!t || !TEZ.test(t) || otkazilsinmi(node.parentNode)) return;
    NAQSH.lastIndex = 0;
    if (!NAQSH.test(t)) return;
    NAQSH.lastIndex = 0;
    const frag = document.createDocumentFragment();
    let oxirgi = 0, m;
    let almashdi = false;
    while ((m = NAQSH.exec(t))) {
      if (MATN_QOLSIN.has(m[0])) continue;                  // "© 2026", "▶" — matn bo'lib qoladi
      if (m.index > oxirgi) frag.appendChild(document.createTextNode(t.slice(oxirgi, m.index)));
      frag.appendChild(rasm(m[0]));
      oxirgi = m.index + m[0].length;
      almashdi = true;
    }
    if (!almashdi) return;
    if (oxirgi < t.length) frag.appendChild(document.createTextNode(t.slice(oxirgi)));
    node.parentNode.replaceChild(frag, node);
  }

  function aylan(ildiz) {
    if (!ildiz) return;
    if (ildiz.nodeType === 3) return matnni(ildiz);
    if (ildiz.nodeType !== 1 || otkazilsinmi(ildiz)) return;
    const w = document.createTreeWalker(ildiz, NodeFilter.SHOW_TEXT, {
      acceptNode: n => (n.nodeValue && TEZ.test(n.nodeValue)) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT});
    const top = [];
    while (w.nextNode()) top.push(w.currentNode);
    top.forEach(matnni);
  }

  let navbat = new Set(), rejali = false;
  function rejala(n) {
    navbat.add(n);
    if (rejali) return;
    rejali = true;
    setTimeout(() => {          // rAF emas: fon/chizilmayotgan oynada rAF umuman ishlamaydi
      const ish = navbat; navbat = new Set(); rejali = false;
      ish.forEach(x => { if (x.isConnected) aylan(x); });
    });
  }

  function boshla() {
    aylan(document.body);
    new MutationObserver(ozgarish => {
      for (const o of ozgarish) {
        if (o.type === 'characterData') rejala(o.target);
        else o.addedNodes.forEach(n => { if (!(n.nodeType === 1 && n.classList.contains('emj'))) rejala(n); });
      }
    }).observe(document.body, {childList: true, subtree: true, characterData: true});
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boshla);
  else boshla();
  window.svEmoji = {fayl, aylan};
})();

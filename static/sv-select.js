/* ══════════════════════════════════════════════════════════════
   Savdoyim — mavzuli ochiladigan ro'yxat (brauzerning standart <select> oynasi o'rniga)

   Asl <select> joyida qoladi (forma yuborish, onchange, required, label ishlayveradi),
   faqat ko'rinmaydi; yonida mavzuga mos tugma va ro'yxat chiziladi.
   • Klaviatura: Enter/Bo'sh joy/↓ — ochish, ↑/↓ — yurish, Enter — tanlash, Esc — yopish, harf — qidirish
   • 8 tadan ko'p variantda qidiruv maydoni
   • Kod select.value = ... qilsa yoki variantlar o'zgarsa (JS, tarjima) — tugma o'zi yangilanadi
   • Telefon/planshetda (barmoq bilan boshqariladigan) tizimning o'z tanlash oynasi qoladi
   Kerak bo'lmasa: <select data-native>
   ────────────────────────────────────────────────────────────── */
(function () {
  "use strict";
  if (!window.matchMedia || !matchMedia("(pointer: fine)").matches) return;

  const SKIP = "select[multiple], select[size]:not([size='1']), select[data-native]";
  const yangi = new WeakMap();   // select -> tugma
  let ochiq = null;              // {sel, tugma, panel, royxat, faol}

  // ── Kod select.value / selectedIndex o'rnatganda ham tugma yangilansin ──
  ["value", "selectedIndex"].forEach(nom => {
    const d = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, nom);
    if (!d || !d.set) return;
    Object.defineProperty(HTMLSelectElement.prototype, nom, {
      configurable: true, enumerable: d.enumerable, get: d.get,
      set(v) { d.set.call(this, v); if (yangi.has(this)) yangila(this); }
    });
  });

  function matn(sel) {
    const o = sel.options[sel.selectedIndex];
    return o ? o.text : "";
  }

  function yangila(sel) {
    const t = yangi.get(sel);
    if (!t) return;
    t.querySelector(".sv-sel-matn").textContent = matn(sel) || " ";
    t.classList.toggle("sv-sel-bosh", !sel.value);
    const o = t.getAttribute("aria-disabled") === "true";
    if (sel.disabled !== o) t.setAttribute("aria-disabled", sel.disabled ? "true" : "false");
    t.tabIndex = sel.disabled ? -1 : 0;
    // select yashirilgan/ko'rsatilgan bo'lsa (style.display) — tugma ham
    t.style.display = sel.style.display === "none" ? "none" : "";
  }

  function boyit(sel) {
    if (yangi.has(sel) || sel.matches(SKIP)) return;
    const t = document.createElement("div");
    t.className = (sel.className ? sel.className + " " : "") + "sv-sel";
    t.setAttribute("role", "combobox");
    t.setAttribute("aria-haspopup", "listbox");
    t.setAttribute("aria-expanded", "false");
    const lbl = sel.id && document.querySelector(`label[for="${CSS.escape(sel.id)}"]`);
    t.setAttribute("aria-label", sel.getAttribute("aria-label") || (lbl ? lbl.textContent.trim() : "") || sel.name || "");
    if (sel.getAttribute("style")) t.setAttribute("style", sel.getAttribute("style"));
    if (sel.title) t.title = sel.title;
    t.innerHTML = '<span class="sv-sel-matn"></span><i class="fas fa-chevron-down sv-sel-belgi" aria-hidden="true"></i>';
    sel.classList.add("sv-sel-asl");
    sel.tabIndex = -1;
    sel.setAttribute("aria-hidden", "true");
    sel.after(t);
    yangi.set(sel, t);
    yangila(sel);

    t.addEventListener("click", () => { if (!sel.disabled) (ochiq && ochiq.sel === sel ? yop() : och(sel)); });
    t.addEventListener("keydown", e => {
      if (sel.disabled) return;
      if (!ochiq || ochiq.sel !== sel) {
        if (["Enter", " ", "ArrowDown", "ArrowUp"].includes(e.key)) { e.preventDefault(); och(sel); }
        return;
      }
      panelKlav(e);
    });
    sel.addEventListener("change", () => yangila(sel));
    sel.addEventListener("focus", () => t.focus());   // <label for> bosilganda
    new MutationObserver(() => yangila(sel)).observe(sel, {
      childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["disabled", "style", "class"]
    });
    if (sel.form) sel.form.addEventListener("reset", () => setTimeout(() => yangila(sel)));
  }

  // ── Ochiladigan panel ──
  function och(sel) {
    yop();
    const t = yangi.get(sel);
    const panel = document.createElement("div");
    panel.className = "sv-sel-panel";
    panel.setAttribute("role", "listbox");
    const qidiruv = sel.options.length > 8;
    panel.innerHTML = (qidiruv ? '<div class="sv-sel-qidir"><i class="fas fa-magnifying-glass"></i><input type="text" placeholder="Qidirish..." aria-label="Qidirish"></div>' : "")
      + '<div class="sv-sel-royxat"></div>';
    document.body.appendChild(panel);
    ochiq = {sel, tugma: t, panel, royxat: panel.querySelector(".sv-sel-royxat"), faol: sel.selectedIndex, filtr: ""};
    chiz();
    joyla();
    t.setAttribute("aria-expanded", "true");
    t.classList.add("sv-sel-ochiq");
    const inp = panel.querySelector("input");
    if (inp) {
      inp.addEventListener("input", () => { ochiq.filtr = inp.value.trim().toLowerCase(); ochiq.faol = -1; chiz(); keyingi(1); });
      inp.addEventListener("keydown", panelKlav);
      setTimeout(() => inp.focus(), 0);
    }
    panel.addEventListener("mousedown", e => e.preventDefault());   // fokus tugmadan ketmasin
    panel.addEventListener("click", e => {
      const el = e.target.closest(".sv-sel-opt");
      if (el && !el.classList.contains("sv-sel-opt-off")) tanla(+el.dataset.i);
    });
  }

  function chiz() {
    const {sel, royxat, filtr} = ochiq;
    let html = "", guruh = null;
    [...sel.options].forEach((o, i) => {
      if (o.hidden) return;
      if (filtr && !o.text.toLowerCase().includes(filtr)) return;
      const g = o.parentElement.tagName === "OPTGROUP" ? o.parentElement : null;
      if (g !== guruh) { guruh = g; if (g) html += `<div class="sv-sel-guruh">${esc(g.label)}</div>`; }
      const off = o.disabled || (g && g.disabled);
      html += `<div class="sv-sel-opt${i === sel.selectedIndex ? " sv-sel-tanlangan" : ""}${i === ochiq.faol ? " sv-sel-faol" : ""}${off ? " sv-sel-opt-off" : ""}"`
        + ` role="option" data-i="${i}" aria-selected="${i === sel.selectedIndex}"><span>${esc(o.text) || "&nbsp;"}</span>`
        + (i === sel.selectedIndex ? '<i class="fas fa-check"></i>' : "") + "</div>";
    });
    royxat.innerHTML = html || '<div class="sv-sel-yoq">Topilmadi</div>';
    const f = royxat.querySelector(".sv-sel-faol") || royxat.querySelector(".sv-sel-tanlangan");
    if (f) f.scrollIntoView({block: "nearest"});
  }

  function joyla() {
    if (!ochiq) return;
    const {tugma, panel} = ochiq;
    const r = tugma.getBoundingClientRect();
    const past = innerHeight - r.bottom, tepa = r.top;
    panel.style.minWidth = r.width + "px";
    panel.style.left = Math.max(8, Math.min(r.left, innerWidth - Math.max(r.width, panel.offsetWidth) - 8)) + "px";
    const balandlik = Math.min(panel.scrollHeight, 320);
    if (past < balandlik + 12 && tepa > past) {
      panel.style.top = ""; panel.style.bottom = (innerHeight - r.top + 6) + "px"; panel.style.maxHeight = (tepa - 16) + "px";
    } else {
      panel.style.bottom = ""; panel.style.top = (r.bottom + 6) + "px"; panel.style.maxHeight = (past - 16) + "px";
    }
  }

  function tanla(i) {
    const {sel, tugma} = ochiq;
    const oldin = sel.selectedIndex;
    sel.selectedIndex = i;
    yop();
    tugma.focus();
    if (oldin !== i) {
      sel.dispatchEvent(new Event("input", {bubbles: true}));
      sel.dispatchEvent(new Event("change", {bubbles: true}));
    }
  }

  function yop() {
    if (!ochiq) return;
    ochiq.panel.remove();
    ochiq.tugma.setAttribute("aria-expanded", "false");
    ochiq.tugma.classList.remove("sv-sel-ochiq");
    ochiq = null;
  }

  function korinadigan() {
    return [...ochiq.royxat.querySelectorAll(".sv-sel-opt:not(.sv-sel-opt-off)")].map(e => +e.dataset.i);
  }
  function keyingi(qadam) {
    const v = korinadigan();
    if (!v.length) return;
    let k = v.indexOf(ochiq.faol);
    k = k < 0 ? (qadam > 0 ? 0 : v.length - 1) : Math.max(0, Math.min(v.length - 1, k + qadam));
    ochiq.faol = v[k];
    chiz();
  }

  let qidirSoz = "", qidirVaqt = 0;
  function panelKlav(e) {
    if (!ochiq) return;
    if (e.key === "ArrowDown") { e.preventDefault(); keyingi(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); keyingi(-1); }
    else if (e.key === "Home") { e.preventDefault(); ochiq.faol = -1; keyingi(1); }
    else if (e.key === "End") { e.preventDefault(); ochiq.faol = -1; keyingi(-1); }
    else if (e.key === "Enter") { e.preventDefault(); if (ochiq.faol >= 0) tanla(ochiq.faol); }
    else if (e.key === "Escape") { e.preventDefault(); const t = ochiq.tugma; yop(); t.focus(); }
    else if (e.key === "Tab") yop();
    else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && e.target.tagName !== "INPUT") {
      // harf yozib tez topish
      const hozir = Date.now();
      qidirSoz = (hozir - qidirVaqt > 700 ? "" : qidirSoz) + e.key.toLowerCase();
      qidirVaqt = hozir;
      const opts = ochiq.sel.options;
      for (const i of korinadigan()) if (opts[i].text.toLowerCase().startsWith(qidirSoz)) { ochiq.faol = i; chiz(); break; }
    }
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  }

  document.addEventListener("mousedown", e => {
    if (ochiq && !ochiq.panel.contains(e.target) && !ochiq.tugma.contains(e.target)) yop();
  }, true);
  addEventListener("resize", () => yop());
  document.addEventListener("scroll", e => { if (ochiq && !ochiq.panel.contains(e.target)) joyla(); }, true);

  function hammasi(ildiz) {
    (ildiz.matches && ildiz.matches("select") ? [ildiz] : [...(ildiz.querySelectorAll ? ildiz.querySelectorAll("select") : [])]).forEach(boyit);
  }
  function boshla() {
    hammasi(document);
    new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(n => { if (n.nodeType === 1) hammasi(n); })))
      .observe(document.body, {childList: true, subtree: true});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boshla);
  else boshla();

  window.SvSelect = {yangila: sel => yangila(sel), boyit};
})();

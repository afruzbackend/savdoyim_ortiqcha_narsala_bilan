/* Karta raqamini kamerada o'qish — Uzcard (8600, 5614), Humo (9860), Visa (4), Mastercard (5x, 2x).
   OCR: Tesseract.js, faqat QURILMANING O'ZIDA ishlaydi — surat hech qayerga yuborilmaydi.
   Faqat raqam o'qiladi. 16 xonali raqam Luhn tekshiruvidan o'tsa va ketma-ket 2 marta bir xil
   chiqsa — maydonga yoziladi (tasodifiy xato raqam tushib qolmaydi).
   Sahifa CSP'si: users.middleware.karta_skaner_csp (wasm + cdn.jsdelivr.net).
   Ishlatish: kartaSkaner.och(inputElement) */
window.kartaSkaner = (function () {
  'use strict';
  const TESS = 'https://cdn.jsdelivr.net/npm/tesseract.js@5.1.1/dist/tesseract.min.js';
  const BOSH = /^(8600|5614|9860|4|5[1-5]|2[2-7])/;
  let skript = null, ishchiVada = null;

  function luhn(r) {
    let s = 0;
    for (let i = 0; i < r.length; i++) {
      let d = +r[r.length - 1 - i];
      if (i % 2) { d *= 2; if (d > 9) d -= 9; }
      s += d;
    }
    return s % 10 === 0;
  }

  function qidir(qatorlar) {
    const topildi = new Set();
    for (const r of qatorlar) {
      for (let i = 0; i + 16 <= r.length; i++) {
        const k = r.slice(i, i + 16);
        if (BOSH.test(k) && luhn(k)) topildi.add(k);
      }
    }
    return [...topildi];
  }

  function nomzodlar(matn) {
    const qatorlar = String(matn || '').split('\n').map(q => q.replace(/\D/g, ''));
    const top = qidir(qatorlar);
    // Raqam ikki qatorga bo'linib o'qilgan bo'lsa — qo'shni qatorlarni juftlab (butun matnni emas:
    // u sana/ism raqamlari bilan qo'shilib soxta nomzod beradi)
    return top.length ? top : qidir(qatorlar.slice(1).map((q, i) => qatorlar[i] + q));
  }

  function skriptYukla() {
    if (window.Tesseract) return Promise.resolve();
    if (!skript) {
      skript = new Promise((ok, xato) => {
        const s = document.createElement('script');
        s.src = TESS; s.crossOrigin = 'anonymous'; s.referrerPolicy = 'no-referrer';
        s.onload = ok;
        s.onerror = () => { skript = null; xato(new Error('OCR yuklanmadi')); };
        document.head.appendChild(s);
      });
    }
    return skript;
  }

  function ishchiOl() {
    if (!ishchiVada) {
      ishchiVada = (async () => {
        await skriptYukla();
        const w = await Tesseract.createWorker('eng', 1);
        await w.setParameters({tessedit_char_whitelist: '0123456789 ', tessedit_pageseg_mode: '6'});
        return w;
      })().catch(e => { ishchiVada = null; throw e; });
    }
    return ishchiVada;
  }

  function uslub() {
    if (document.getElementById('ksUslub')) return;
    const st = document.createElement('style');
    st.id = 'ksUslub';
    st.textContent = `
      .ks-fon{position:fixed;inset:0;z-index:10000;background:#000;display:flex;flex-direction:column}
      .ks-fon video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
      .ks-ramka{position:absolute;left:50%;top:44%;transform:translate(-50%,-50%);width:min(88vw,520px);aspect-ratio:1.586;
        border-radius:16px;box-shadow:0 0 0 200vmax rgba(0,0,0,.55);border:2px solid rgba(255,255,255,.9)}
      .ks-ramka::after{content:'';position:absolute;left:6%;right:6%;top:52%;height:2px;background:rgba(var(--accent-rgb,240,124,30),.9);
        box-shadow:0 0 12px rgba(var(--accent-rgb,240,124,30),.9);animation:ksChiziq 1.6s ease-in-out infinite alternate}
      @keyframes ksChiziq{from{top:42%}to{top:66%}}
      .ks-holat{position:absolute;left:16px;right:16px;bottom:calc(28px + env(safe-area-inset-bottom));text-align:center;color:#fff;
        font:600 15px/1.45 inherit;text-shadow:0 1px 3px rgba(0,0,0,.6)}
      .ks-holat small{display:block;font-weight:500;font-size:12.5px;opacity:.8;margin-top:4px}
      .ks-yop{position:absolute;top:calc(14px + env(safe-area-inset-top));right:14px;width:44px;height:44px;border-radius:50%;border:0;
        background:rgba(0,0,0,.5);color:#fff;font-size:24px;line-height:1;cursor:pointer}
      .ks-sarlavha{position:absolute;top:calc(22px + env(safe-area-inset-top));left:16px;right:70px;color:#fff;font-weight:800;font-size:16px}`;
    document.head.appendChild(st);
  }

  async function och(input) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      return xabar('Kamera bu brauzerda ishlamaydi (sayt HTTPS orqali ochilgan bo\'lishi kerak). Raqamni qo\'lda yozing.');
    }
    uslub();
    const fon = document.createElement('div');
    fon.className = 'ks-fon';
    fon.setAttribute('role', 'dialog');
    fon.setAttribute('aria-label', 'Kartani skanerlash');
    fon.innerHTML = '<video playsinline muted autoplay></video><div class="ks-ramka"></div>' +
      '<div class="ks-sarlavha">Kartani ramkaga to\'g\'rilang</div>' +
      '<button type="button" class="ks-yop" aria-label="Yopish">&times;</button>' +
      '<div class="ks-holat" aria-live="polite">Kamera ochilmoqda…</div>';
    document.body.appendChild(fon);
    const video = fon.querySelector('video'), ramka = fon.querySelector('.ks-ramka'), holat = fon.querySelector('.ks-holat');
    const kv = document.createElement('canvas');
    let oqim = null, ochiq = true, oxirgi = '', marta = 0, teskari = false;

    function yop() {
      if (!ochiq) return;
      ochiq = false;
      if (oqim) oqim.getTracks().forEach(t => t.stop());
      document.removeEventListener('keydown', esc);
      fon.remove();
    }
    function esc(e) { if (e.key === 'Escape') yop(); }
    fon.querySelector('.ks-yop').onclick = yop;
    document.addEventListener('keydown', esc);
    const yoz = (m, kichik) => { holat.innerHTML = ''; holat.append(m); if (kichik) { const s = document.createElement('small'); s.textContent = kichik; holat.append(s); } };

    try {
      oqim = await navigator.mediaDevices.getUserMedia({
        audio: false, video: {facingMode: {ideal: 'environment'}, width: {ideal: 1920}, height: {ideal: 1080}}});
    } catch (e) {
      yop();
      return xabar(e && e.name === 'NotAllowedError' ? 'Kameraga ruxsat berilmadi. Brauzer sozlamasidan ruxsat bering yoki raqamni qo\'lda yozing.'
                                                      : 'Kamerani ochib bo\'lmadi. Raqamni qo\'lda yozing.');
    }
    if (!ochiq) { oqim.getTracks().forEach(t => t.stop()); return; }
    video.srcObject = oqim;
    yoz('Raqam o\'quvchi tayyorlanmoqda…', 'Birinchi marta ~3 MB yuklanadi');

    let ishchi;
    try { ishchi = await ishchiOl(); } catch (e) {
      yop();
      return xabar('Raqam o\'quvchini yuklab bo\'lmadi (internetni tekshiring). Raqamni qo\'lda yozing.');
    }
    yoz('Kartaning raqamli tomonini ramkaga to\'g\'rilang', 'Yorug\' joyda, yaltiramasin');

    function kadr() {
      const vw = video.videoWidth, vh = video.videoHeight;
      if (!vw || !vh) return null;
      // Ekrandagi ramka -> video koordinatalari (object-fit: cover)
      const r = video.getBoundingClientRect(), g = ramka.getBoundingClientRect();
      const sc = Math.max(r.width / vw, r.height / vh);
      const ox = (r.width - vw * sc) / 2, oy = (r.height - vh * sc) / 2;
      let x = (g.left - r.left - ox) / sc, y = (g.top - r.top - oy) / sc, w = g.width / sc, h = g.height / sc;
      x = Math.max(0, x); y = Math.max(0, y); w = Math.min(vw - x, w); h = Math.min(vh - y, h);
      const en = Math.min(1400, Math.max(900, w)), k = en / w;
      kv.width = Math.round(en); kv.height = Math.round(h * k);
      const c = kv.getContext('2d', {willReadFrequently: true});
      c.drawImage(video, x, y, w, h, 0, 0, kv.width, kv.height);
      // Kulrang + kontrastni cho'zish; har ikkinchi kadr teskari (to'q kartada och raqam)
      const im = c.getImageData(0, 0, kv.width, kv.height), d = im.data;
      let mn = 255, mx = 0;
      for (let i = 0; i < d.length; i += 4) {
        const v = (d[i] * 0.299 + d[i + 1] * 0.587 + d[i + 2] * 0.114) | 0;
        d[i] = v; if (v < mn) mn = v; if (v > mx) mx = v;
      }
      const kf = 255 / Math.max(1, mx - mn);
      for (let i = 0; i < d.length; i += 4) {
        let v = (d[i] - mn) * kf;
        if (teskari) v = 255 - v;
        d[i] = d[i + 1] = d[i + 2] = v;
      }
      c.putImageData(im, 0, 0);
      teskari = !teskari;
      return kv;
    }

    while (ochiq) {
      const rasm = kadr();
      if (!rasm) { await new Promise(r => setTimeout(r, 200)); continue; }
      let matn = '';
      try { matn = (await ishchi.recognize(rasm)).data.text; } catch (e) { matn = ''; }
      if (!ochiq) break;
      const top = nomzodlar(matn);
      if (top.length) {
        const k = top[0];
        marta = (k === oxirgi) ? marta + 1 : 1;
        oxirgi = k;
        if (marta >= 2) {
          input.value = k.replace(/(\d{4})(?=\d)/g, '$1 ');
          input.dispatchEvent(new Event('input', {bubbles: true}));
          input.dispatchEvent(new Event('change', {bubbles: true}));
          if (navigator.vibrate) navigator.vibrate(80);
          yop();
          if (window.showToast) showToast('Karta raqami o\'qildi: ' + k.slice(0, 4) + ' •••• ' + k.slice(-4) + '. Tekshirib qo\'ying.', 'success');
          input.focus();
          return;
        }
        yoz('Raqam topildi, tasdiqlanmoqda…', k.slice(0, 4) + ' •••• •••• ' + k.slice(-4));
      }
      await new Promise(r => setTimeout(r, 120));
    }
  }

  function xabar(m) {
    if (window.svTasdiq) return svTasdiq(m, {sarlavha: 'Skanerlash', ha: 'Tushunarli', faqatOk: true, ikon: 'fa-camera'});
    if (window.showToast) return showToast(m, 'error');
  }

  return {och, nomzodlar, luhn};
})();

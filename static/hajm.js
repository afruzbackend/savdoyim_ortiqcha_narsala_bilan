/* Hajm tanlovi: avval kategoriya tanlanadi, keyin shu kategoriyaga mos tayyor hajmlar chiqadi
   (ichimlik -> 0.25 L, 0.33 L, 0.5 L, 1 L ...). Chip bosilsa hajm qo'yiladi; ro'yxatda yo'g'ini qo'lda yozsa bo'ladi.
   Foydalanish:
     hajmChiplar(konteyner, kategoriya, joriyHajm, tanlanganda)  — chiplarni chizadi
     nomgaHajm('Pepsi 1 L', '0.5 L') -> 'Pepsi 0.5 L'             — nomdagi eski hajmni almashtiradi
     nomdanHajm('Pepsi 0.5 L') -> '0.5 L' */
const SV_HAJMLAR = {
  ichimliklar:   ['0.25 L', '0.33 L', '0.45 L', '0.5 L', '1 L', '1.5 L', '2 L', '2.5 L', '5 L'],
  sut:           ['0.2 L', '0.5 L', '0.9 L', '1 L', '200 g', '400 g', '500 g'],
  non:           ['300 g', '400 g', '500 g', '600 g', '1 dona'],
  gosht:         ['250 g', '500 g', '1 kg', '2 kg'],
  baliq:         ['150 g', '240 g', '500 g', '1 kg'],
  tuxum:         ['10 dona', '20 dona', '30 dona'],
  un_yorma:      ['400 g', '800 g', '900 g', '1 kg', '2 kg', '5 kg', '10 kg', '25 kg', '50 kg'],
  makaron:       ['60 g', '90 g', '400 g', '450 g', '500 g', '1 kg'],
  shirinlik:     ['35 g', '50 g', '90 g', '100 g', '200 g', '500 g', '1 kg'],
  choy_qahva:    ['25 dona', '100 dona', '50 g', '90 g', '100 g', '200 g', '250 g'],
  yog:           ['0.5 L', '0.9 L', '1 L', '3 L', '5 L', '200 g', '500 g'],
  konserva:      ['240 g', '325 g', '400 g', '500 g', '720 ml', '1 L'],
  muzlatilgan:   ['70 g', '80 g', '400 g', '500 g', '800 g', '1 kg'],
  yarim_tayyor:  ['400 g', '500 g', '800 g', '1 kg'],
  meva_sabzavot: ['250 g', '500 g', '1 kg'],
  ziravorlar:    ['10 g', '50 g', '100 g', '250 g', '350 g', '1 kg'],
  gazaklar:      ['35 g', '50 g', '75 g', '100 g', '150 g'],
  gigiyena:      ['75 ml', '200 ml', '250 ml', '400 ml', '500 ml', '90 g', '1 dona'],
  maishiy_kimyo: ['450 ml', '500 ml', '1 L', '400 g', '3 kg', '6 kg'],
  tamaki:        ['1 dona', '10 dona'],
  bolalar:       ['90 g', '200 g', '200 ml', '300 g', '400 g', '800 g'],
  hayvonlar:     ['1 dona'],
  hayvon_ozuqa:  ['75 g', '85 g', '400 g', '1 kg', '10 kg'],
  boshqa:        [],
};
const _HAJM_RE = /(\d+(?:[.,]\d+)?)\s*(ml|l|л|litr|g|gr|г|kg|кг|dona|ta|шт)(?![a-zа-я])/gi;

function hajmNorm(h) {
  return String(h || '').toLowerCase().replace(',', '.').replace(/\s+/g, '');
}
function nomdanHajm(nomi) {
  const m = [...String(nomi || '').matchAll(_HAJM_RE)];
  if (!m.length) return '';
  const x = m[m.length - 1];
  const b = {l: 'L', 'л': 'L', litr: 'L', ml: 'ml', g: 'g', gr: 'g', 'г': 'g', kg: 'kg', 'кг': 'kg', ta: 'dona', 'шт': 'dona'}[x[2].toLowerCase()] || x[2].toLowerCase();
  return x[1].replace(',', '.') + ' ' + b;
}
function nomgaHajm(nomi, hajm) {
  const asos = String(nomi || '').replace(_HAJM_RE, ' ').replace(/\(\s*\)/g, ' ').replace(/\s{2,}/g, ' ').trim();
  return hajm ? (asos + ' ' + hajm).trim() : asos;
}
function hajmChiplar(konteyner, kategoriya, joriy, tanlanganda) {
  if (!konteyner) return;
  const royxat = SV_HAJMLAR[kategoriya] || [];
  konteyner.innerHTML = '';
  konteyner.hidden = !royxat.length;
  royxat.forEach(h => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'hajm-chip' + (hajmNorm(h) === hajmNorm(joriy) ? ' on' : '');
    b.textContent = h;
    b.addEventListener('click', () => {
      const on = !b.classList.contains('on');
      konteyner.querySelectorAll('.hajm-chip').forEach(c => c.classList.remove('on'));
      b.classList.toggle('on', on);
      tanlanganda(on ? h : '');
    });
    konteyner.appendChild(b);
  });
}

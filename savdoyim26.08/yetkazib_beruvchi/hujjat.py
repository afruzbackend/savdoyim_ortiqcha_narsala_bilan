"""Jo'natma hujjatlari: hisob-faktura (PDF).

Bu qog'oz/PDF nusxa — Didox yoki Faktura.uz ga elektron hisob-faktura kiritish uchun asos bo'ladi
(sotuvchi, xaridor, IKPU, birlik, soni, narx, QQS). Elektron imzo bilan yuborish — keyingi integratsiya.
"""
import io
from decimal import Decimal

from django.utils import timezone

from kassa.hisobot_service import _shrift_royxatga


def _pul(x):
    return f"{Decimal(x or 0):,.2f}".replace(',', ' ')


def hisob_faktura_qatorlari(j):
    """[{n, nomi, ikpu, birlik, soni, narx, summa, qqs}] va jami: qabul qilingan bo'lsa — haqiqatan qabul qilingan son."""
    stavka = Decimal(j.distribyutor.qqs_stavka or 0)
    qatorlar, jami, jami_qqs = [], Decimal('0'), Decimal('0')
    for n, jm in enumerate(j.mahsulotlar.select_related('mahsulot').all(), 1):
        soni = jm.qabul_soni if (j.dokon_qabul and jm.qabul_soni is not None) else jm.soni
        if soni <= 0:
            continue
        summa = (soni * jm.narx).quantize(Decimal('0.01'))
        qqs = (summa * stavka / (100 + stavka)).quantize(Decimal('0.01')) if stavka else Decimal('0')
        qatorlar.append({'n': n, 'nomi': jm.mahsulot_nomi, 'ikpu': (jm.mahsulot.ikpu if jm.mahsulot_id else '') or '—',
                         'birlik': jm.birlik, 'soni': soni.normalize(), 'narx': jm.narx, 'summa': summa, 'qqs': qqs})
        jami += summa
        jami_qqs += qqs
    return qatorlar, jami, jami_qqs, stavka


def hisob_faktura_pdf(j):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    shrift = 'AppFont' if _shrift_royxatga() else 'Helvetica'
    qalin = 'AppFont-Bold' if shrift == 'AppFont' else 'Helvetica-Bold'
    oddiy = ParagraphStyle('o', fontName=shrift, fontSize=9, leading=12)
    sarlavha = ParagraphStyle('s', fontName=qalin, fontSize=14, leading=18, alignment=1)

    d, dokon = j.distribyutor, j.manzil_dokon
    sana = timezone.localtime(j.qabul_sana or j.yaratilgan)
    qatorlar, jami, jami_qqs, stavka = hisob_faktura_qatorlari(j)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=f"Hisob-faktura #{j.id}")
    el = [Paragraph(f"HISOB-FAKTURA № {j.id}", sarlavha),
          Paragraph(f"Sana: {sana:%d.%m.%Y} · Jo'natma: {j.barkod or j.id}"
                    + (f" · Buyurtma #{j.buyurtma_id}" if j.buyurtma_id else ''),
                    ParagraphStyle('m', parent=oddiy, alignment=1)),
          Spacer(1, 6 * mm)]

    def tomon(nom, kompaniya, inn, manzil):
        return Paragraph(f"<b>{nom}:</b> {kompaniya}<br/>STIR (INN): {inn or '—'}<br/>Manzil: {manzil or '—'}", oddiy)
    el.append(Table([[tomon('Sotuvchi', d.mchj_nomi or d.kompaniya_nomi, d.soliq_raqami, d.manzil),
                      tomon('Xaridor', dokon.dokon_nomi if dokon else (j.manzil_txt or '—'),
                            dokon.soliq_raqami if dokon else '', dokon.manzil if dokon else j.manzil_txt)]],
                    colWidths=[135 * mm, 135 * mm]))
    el.append(Spacer(1, 5 * mm))

    bosh = ['№', 'Mahsulot nomi', 'IKPU', 'Birlik', 'Soni', 'Narx', 'Summa',
            f'shundan QQS {stavka.normalize()}%' if stavka else 'QQS']
    jadval = [bosh] + [[q['n'], Paragraph(q['nomi'], oddiy), q['ikpu'], q['birlik'], f"{q['soni']:f}", _pul(q['narx']),
                        _pul(q['summa']), _pul(q['qqs']) if stavka else 'QQSsiz'] for q in qatorlar]
    jadval.append(['', 'JAMI', '', '', '', '', _pul(jami), _pul(jami_qqs) if stavka else ''])
    t = Table(jadval, colWidths=[10 * mm, 88 * mm, 36 * mm, 18 * mm, 20 * mm, 32 * mm, 36 * mm, 32 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, -1), shrift), ('FONTNAME', (0, 0), (-1, 0), qalin), ('FONTNAME', (0, -1), (-1, -1), qalin),
        ('FONTSIZE', (0, 0), (-1, -1), 9), ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f2f2f2')), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (4, 1), (-1, -1), 'RIGHT'),
    ]))
    el += [t, Spacer(1, 4 * mm),
           Paragraph(f"Jami to'lovga: <b>{_pul(jami)} so'm</b>" + (f", shu jumladan QQS: {_pul(jami_qqs)} so'm" if stavka else
                                                                    " (QQSsiz)")
                     + (f" · To'lov: {j.get_tolov_usuli_display()}" if j.tolov_usuli else ''), oddiy),
           Spacer(1, 12 * mm),
           Table([[Paragraph("Topshirdi (sotuvchi): ____________________", oddiy),
                   Paragraph("Qabul qildi (xaridor): ____________________", oddiy)]], colWidths=[135 * mm, 135 * mm]),
           Spacer(1, 6 * mm),
           Paragraph("Savdoyim tizimida yaratilgan. Elektron hisob-faktura (Didox / Faktura.uz) kiritish uchun asos.",
                     ParagraphStyle('f', parent=oddiy, fontSize=7, textColor=colors.grey))]
    doc.build(el)
    return buf.getvalue()

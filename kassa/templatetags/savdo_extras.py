"""Savdo tizimi uchun shablon filtrlari."""
from decimal import Decimal, InvalidOperation
from django import template

register = template.Library()


@register.filter
def son(value):
    """Miqdorni chiroyli ko'rsatadi: butun→'15', kasrli→'5.5' / '0.75'
    (ortiqcha nollar kesiladi, o'nlik nuqta bilan). None/xato → o'zi qaytadi."""
    if value is None or value == '':
        return value
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return value
    if d == d.to_integral_value():
        d = d.quantize(Decimal('1'))
    else:
        d = d.normalize()
    return format(d, 'f')


@register.filter
def pul(value):
    """Pul summasini bo'sh joyli formatda: 2749500 -> '2 749 500'.
    Kasr qismini tashlaydi (butun so'm). None/xato -> '0'."""
    try:
        n = int(round(float(value or 0)))
    except (ValueError, TypeError):
        return '0'
    return f"{n:,}".replace(",", " ")


@register.filter
def get_item(d, kalit):
    """Lug'atdan kalit bo'yicha qiymat: {{ d|get_item:'0-7' }}."""
    try:
        return d.get(kalit)
    except AttributeError:
        return None


@register.filter
def maska(value):
    """Maxfiy qiymatdan faqat oxirgi 4 belgisi: 'aps_namuna_kalit_AB12' -> '••••AB12' (qisqa bo'lsa — faqat nuqtalar).
    Kalit, kassa kodi va h.k. sahifaga hech qachon to'liq chiqarilmaydi."""
    value = str(value or '')
    if not value:
        return ''
    return '••••' + (value[-4:] if len(value) >= 12 else '')


@register.simple_tag
def statik(yol):
    """Statik fayl URL'i + mazmun xeshi: {% statik 'css/asos.css' %} -> /static/css/asos.css?v=3f9a1c2b7e.
    Fayl o'zgarsa URL ham o'zgaradi — brauzer keshidagi eski CSS/JS qolib ketmaydi, qo'lda versiya kerak emas."""
    from django.templatetags.static import static
    v = _statik_xesh(yol)
    return f"{static(yol)}?v={v}" if v else static(yol)


def _statik_xesh(yol, _kesh={}):
    """Jarayon davomida bir marta hisoblanadi (deploy'dan keyin gunicorn qayta ishga tushadi)."""
    if yol not in _kesh:
        import hashlib
        from django.contrib.staticfiles import finders
        p = finders.find(yol)
        try:
            with open(p, 'rb') as f:
                _kesh[yol] = hashlib.md5(f.read()).hexdigest()[:10]
        except (TypeError, OSError):
            _kesh[yol] = ''
    return _kesh[yol]

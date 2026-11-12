# -*- coding: utf-8 -*-
"""So'rov kiritmalarini xavfsiz o'qish: noto'g'ri tur (ro'yxat, son, null, obyekt) 500 emas, bo'sh qiymat beradi.

    data = json_lugat(request)            # JSON obyekt bo'lmasa -> {}
    nomi = matn(data, 'nomi', 200)        # matn bo'lmasa -> ''
    mid = butun_id(data.get('id'))        # son bo'lmasa -> -1 (hech qaysi yozuvga mos kelmaydi)
"""
import json


def lugat(qiymat):
    """dict (QueryDict ham) bo'lsa o'zi, aks holda {}."""
    return qiymat if isinstance(qiymat, dict) else {}


def json_lugat(request):
    """So'rov tanasidagi JSON obyekt. Buzuq JSON / ro'yxat / satr / null -> {}."""
    try:
        d = json.loads(request.body or b'{}')
    except (ValueError, TypeError, UnicodeDecodeError):
        return {}
    return d if isinstance(d, dict) else {}


def matn(d, kalit, uzunlik=None, standart=''):
    """d[kalit] matn bo'lsa — tozalangan (va kesilgan) satr; son bo'lsa — uning matni; boshqasi -> standart."""
    v = lugat(d).get(kalit, standart)
    if isinstance(v, bool) or v is None:
        return standart
    if isinstance(v, (int, float)):
        v = str(v)
    if not isinstance(v, str):
        return standart
    v = v.strip()
    return v[:uzunlik] if uzunlik else v


def butun_id(v):
    """Identifikator -> musbat int; 'abc', [], 1.5, manfiy yoki juda katta son -> -1."""
    if isinstance(v, bool):
        return -1
    if isinstance(v, int):
        return v if 0 < v < 2 ** 63 else -1
    s = v.strip() if isinstance(v, str) else ''
    return int(s) if s.isascii() and s.isdigit() and len(s) < 19 else -1

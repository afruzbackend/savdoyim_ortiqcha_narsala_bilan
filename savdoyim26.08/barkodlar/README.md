# Barkod bazasi

Skaner qilinganda (mahsulot qo'shish, kirim, jo'natma) tovar **nomi, hajmi va rasmi** shu bazadan chiqadi.

## Fayl

`barkodlar.csv` — Excel'da oching, tahrirlang, **CSV (UTF-8, `;` ajratgich)** qilib saqlang.

| barkod | nomi | hajm | birlik | kategoriya | rasm |
|---|---|---|---|---|---|
| 4780022620139 | Pepsi | 0.5 L | dona | ichimliklar | 4780022620139.jpg |

- `birlik`: dona, kg, gramm, litr, metr, quti, blok, qop
- `kategoriya`: ichimliklar, non, sut, gosht, un_yorma, shirinlik, ... (sayt kategoriyalari)
- `rasm`: `rasmlar/` papkasidagi fayl nomi (jpg/png/webp). Eng oson: rasmni **barkod nomi bilan** saqlang.

## Buyruqlar

```bash
python manage.py barkodlar --yukla            # fayl -> baza (yangilar qo'shiladi, bo'sh maydonlar to'ldiriladi)
python manage.py barkodlar --yukla --ustidan  # fayldagi qiymatlar bazadagini almashtiradi
python manage.py barkodlar --saqla            # baza -> fayl (rasmlar ham shu papkaga ko'chiriladi)
```

Faylda O'zbekistonda sotiladigan tovarlarning global kodlari turadi: mahalliy (478...) va import (460..., 487..., 869... va h.k.). Nazorat raqami xato, do'kon ichki/tarozi (2...) va qora ro'yxatdagi kodlar `--yukla`/`--tozala` da o'tkazib yuboriladi.

Saytda (faqat admin): **Barkod bazasi** sahifasi — skanerlab qo'shish/tahrirlash, rasm yuklash (telefonda suratga olish),
Excel/CSV import va yuklab olish. Deployda `barkodlar --yukla` avtomatik ishlaydi.

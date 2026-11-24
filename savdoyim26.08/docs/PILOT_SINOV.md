# Pilot sinov ro'yxati — real foydalanuvchi bilan

Maqsad: bitta distribyutor, bitta haydovchi va 2–3 do'kon bilan to'liq zanjirni boshidan oxirigacha o'tkazish.
Har qadamda **kutilgan natija** bilan solishtiring; mos kelmasa — "Muammo" ustuniga yozing (screenshot + vaqt).

Tayyorgarlik:
- Har ishtirokchi o'z telefonida kiradi (haydovchi — GPS ruxsati bilan, ekran yoqiq).
- Do'kon egasi kassa uchun USB skaner yoki telefon kamerasini tayyorlaydi.
- Distribyutor katalogida kamida 3 ta tovar: dona, blok (masalan 6 talik) va kg.

## 1. Buyurtma (do'kon → distribyutor)

| # | Kim | Harakat | Kutilgan natija | Muammo |
|---|-----|---------|-----------------|--------|
| 1.1 | Do'kon | Buyurtmalar → distribyutor katalogi → blok tovarni "+" bilan 2 ta qo'shish | "+" har bosilganda 1 taga oshadi, oyna ochilmaydi | |
| 1.2 | Do'kon | Buyurtmani yuborish | Tepada "yuborildi" xabari; sahifa almashsa ham ko'rinadi | |
| 1.3 | Distribyutor | Buyurtmalar → yangi buyurtmani qabul qilish | Do'konga "Qabul qilindi" bildirishnomasi | |
| 1.4 | Distribyutor | Buyurtma qatorida "Jo'natma yaratish" | Jo'natma sahifasi shu buyurtma bilan ochiladi | |

## 2. Jo'natma (distribyutor → haydovchi)

| # | Kim | Harakat | Kutilgan natija | Muammo |
|---|-----|---------|-----------------|--------|
| 2.1 | Distribyutor | Tovarlarni barkod skaner bilan tekshirish | Blok blokda, kg kg da qoladi; miqdor maydonida "0" yo'q | |
| 2.2 | Distribyutor | Haydovchi va to'lov turini tanlash (naqd / bank o'tkazmasi / nasiya) | Do'konga "jo'natma yubordi: summa · to'lov turi" xabari | |
| 2.3 | Distribyutor | Buyurtmalar ro'yxati | Buyurtmada "Jo'natma #N · holat"; qo'lda "Yetkazildi" tugmasi yo'q | |
| 2.4 | Haydovchi | Jo'natmani olish → "Yo'lga chiqdim" | Distribyutor "Jonli kuzatuv"da mashina ko'rinadi | |
| 2.5 | Haydovchi | Do'kon oldida "Yetkazildi" | Do'kondan 300 m ichida — qabul qilinadi; uzoqda — ogohlantirish | |

## 3. Qabul qilish (do'kon)

| # | Kim | Harakat | Kutilgan natija | Muammo |
|---|-----|---------|-----------------|--------|
| 3.1 | Do'kon | Jo'natma qabul → haydovchi QR kodini kamera bilan skanerlash | Tarkib chiqadi: tovar, jo'natilgan miqdor, "Keldi" maydoni | |
| 3.2 | Do'kon | Yoki jo'natma barkodini skaner bilan o'qitish (Enter) | Xuddi shu natija, alohida "Ko'rish" bosish shart emas | |
| 3.3 | Do'kon | Bitta tovarni kamroq yozib qabul qilish (qisman) | Qarzga faqat kelgan qism yoziladi | |
| 3.4 | Do'kon | "Qabul qilish" | Blok donaga aylanib omborga qo'shiladi (2 blok × 6 = +12 dona); buyurtma "Yetkazildi" | |
| 3.5 | Distribyutor | Bildirishnomalar | "Do'kon jo'natma #N ni qabul qildi: summa · to'lov turi" | |

## 4. Nasiya va to'lov

| # | Kim | Harakat | Kutilgan natija | Muammo |
|---|-----|---------|-----------------|--------|
| 4.1 | Do'kon | Distribyutorlar hisobi | "Jami qarzim" = qabul qilingan nasiya summasi | |
| 4.2 | Distribyutor | Do'konlar hisobi → do'kon → Akt-sverka | Jo'natma qatori, qarz yoshi (0–7 kun) | |
| 4.3 | Distribyutor | Qisman to'lov yozish (naqd) | Qarz kamayadi; do'konga "to'lov qabul qilindi" xabari; akt-sverkada qator | |
| 4.4 | Distribyutor | Nasiya limiti va muddat qo'yish, "buzilsa to'xtatish" | Limitdan oshsa yangi jo'natma to'xtaydi | |
| 4.5 | Haydovchi | Naqd jo'natmada pulni olish | "Haydovchilar kassasi"da topshirilmagan naqd ko'rinadi | |

## 5. Kassa (do'kon ichida sotuv)

| # | Kim | Harakat | Kutilgan natija | Muammo |
|---|-----|---------|-----------------|--------|
| 5.1 | Kassir | Smenani ochish | Smena ochiq; kechagi smena yopilmagan bo'lsa — ogohlantirish | |
| 5.2 | Kassir | Barkodni ikki marta skanerlash | Chekda 1 qator, soni 2 | |
| 5.3 | Kassir | Nom bilan qidirish ("coca", "кола") | Mos tovar chiqadi; topilmasa "topilmadi" yozuvi | |
| 5.4 | Kassir | Tarozi tovari: PLU yoki tugma → vazn yozish | "0000" yozilsa ham 0 bo'lib qoladi; summa to'g'ri | |
| 5.5 | Kassir | Naqd, berilgan pul kiritish | Qaytim jonli hisoblanadi; chekda summalar "28 000" ko'rinishida | |
| 5.6 | Kassir | Qarzga sotish (ism + telefon) | Qarz daftarida mijoz va summa | |
| 5.7 | Kassir | Qarz daftar → qisman to'lash | Qoldiq kamayadi, tepada xabar | |
| 5.8 | Kassir | Internet o'chiq holda sotuv | Sotuv saqlanadi, internet qaytganda yuboriladi | |
| 5.9 | Kassir | Smenani yopish, naqdni sanash | Farq (kamomad/ortiqcha) ko'rsatiladi | |

## 6. Kun oxiri

- Distribyutor: Analitika → pilot KPI (DSO, yetkazish aniqligi, haydovchidagi naqd) mantiqli raqamlar ko'rsatadimi.
- Do'kon: Hisobotlar → kunlik savdo kassa balansiga mosmi.
- Har ishtirokchidan 3 savol: nima chalkash bo'ldi? nima sekin? qog'ozda nima qilishga majbur bo'ldingiz?

## Ichki sinov natijasi (2026-11-04, sinov akkauntlari)

Zanjir to'liq o'tdi: buyurtma #7 → jo'natma #12 (2 blok, nasiya) → haydovchi yetkazdi (34 m) → do'kon qabul qildi
(+12 dona) → qarz 132 000 → 50 000 to'lov → qolgan 82 000 → kassada 2 dona sotuv (chek #20) va qarzga sotuv
(chek #21) → qarz daftarda qisman to'lov.

Yo'lda tuzatilgan xatolar: distribyutor jo'natmasiz "Yetkazildi" qila olardi (ombor va qarz chetlab o'tilardi);
qabul sahifasida skaner Enter'i ishlamasdi; tahrir formasida skaner Enter'i formani muddatidan oldin yuborardi;
kassa qidiruvida dona tovar "Tarozi mahsulotlari" ostida chiqardi; chek va kassa balansida summa formati;
eski ochiq smena haqida ogohlantirish yo'q edi.

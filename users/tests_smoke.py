"""Smoke-test: har bir rol (va mehmon) nomidan saytning BARCHA GET manzillarini ochadi.

Ushlaydi:
  * 500 xato (shablon/kod xatosi) — sabab (traceback oxiri) bilan
  * HTML'da takrorlangan id (JS getElementById birinchisini oladi — yashirin xato)
  * GET so'rovda bazaga yozish (CSRF'siz holat o'zgarishi — xavfsizlik)
  * bitta sahifada juda ko'p SQL so'rov (N+1 — sekinlik)

    python manage.py test users.tests_smoke
    SMOKE_HISOBOT=1 python manage.py test users.tests_smoke   # har sahifa: so'rovlar soni va vaqt
"""
import os
import re
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

import requests
from django.core.management import call_command
from django.core.signals import got_request_exception
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import URLResolver, get_resolver

ROLLAR = ['test.admin', 'test.dokon', 'test.kassir', 'test.distribyutor', 'test.zavod', 'test.haydovchi',
          'test.mijoz', None]          # None — mehmon (tizimga kirmagan)
OTKAZ = ('logout',)                    # sessiyani tugatadi — keyingi sahifalar mehmon bo'lib qoladi
SOROV_CHEGARA = 60                     # bitta sahifada bundan ko'p SQL — N+1 deb hisoblanadi
# GET'da bazaga yozish normal bo'lgan jadvallar: sessiya, "o'qildi" belgisi va birinchi ochilganda BIR MARTA
# yaratiladigan (idempotent get_or_create) yozuvlar: savat, kassa, sozlamalar, ikki kishi orasidagi chat xonasi
YOZISH_RUXSAT = ('django_session', 'users_bildirishnoma', 'chat_chatxabar', '"buyurtma_savat"', '"kassa_kassa"',
                 '"kassa_avtohisobotsozlama"', '"soliq_soliqsozlama"', '"yetkazib_beruvchi_onlayntolovsozlama"',
                 '"chat_chatxona"', '"chat_chatxona_ishtirokchilar"')


def _manzillar():
    """(naqsh, nom) — admin, media va DRF format-suffix'siz."""
    def yur(ps, old=''):
        for p in ps:
            if isinstance(p, URLResolver):
                yield from yur(p.url_patterns, old + str(p.pattern))
            else:
                yield old + str(p.pattern), p.name
    from django.conf import settings
    for naqsh, nom in yur(get_resolver().url_patterns):
        if (naqsh.startswith(settings.ADMIN_URL) or 'media/' in naqsh or 'drf_format_suffix' in naqsh
                or '(?P<format>' in naqsh or nom in OTKAZ):
            continue
        yield naqsh, nom


class _IdYiguvchi(HTMLParser):
    def __init__(self):
        super().__init__()
        self.idlar = []
        self._template = 0

    def handle_starttag(self, tag, attrs):
        if tag == 'template':
            self._template += 1
        if self._template:
            return
        for k, v in attrs:
            if k == 'id' and v:
                self.idlar.append(v)

    def handle_endtag(self, tag):
        if tag == 'template' and self._template:
            self._template -= 1


def _takror_idlar(html):
    p = _IdYiguvchi()
    try:
        p.feed(html)
    except Exception:          # buzuq HTML'ni parser kechirmasa ham test yiqilmasin — faqat id tekshiruvi
        return []
    korilgan, takror = set(), set()
    for i in p.idlar:
        if '{{' in i or '${' in i:
            continue
        (takror if i in korilgan else korilgan).add(i)
    return sorted(takror)


class SmokeTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch('users.management.commands.test_akkauntlar.FAYL', Path(d) / 'a.txt'):
            call_command('test_akkauntlar', majburan=True, stdout=open(os.devnull, 'w'))
        cls.namuna = cls._namuna_obyektlar()

    @classmethod
    def _namuna_obyektlar(cls):
        """Parametrli manzillar uchun (jonatma_id, qarzdor_id, ...) haqiqiy obyektlar."""
        from buyurtma.models import Buyurtma, MijozBuyurtma
        from chat.models import ChatXona
        from kassa.models import KassaOnlaynTolov, QarzDaftar, Qarzdor, SavdoChek
        from mahsulot.models import Inventarizatsiya, Mahsulot, MahsulotSharh
        from taminot.models import ZavodBuyurtma
        from users.models import CustomUser
        from yetkazib_beruvchi.models import Jonatma, YetkazuvchiSorov
        u = {x.username: x for x in CustomUser.objects.filter(username__startswith='test.')}
        dokon = u['test.dokon'].dokon_profil
        dist = u['test.distribyutor'].distribyutor_profil
        hayd = u['test.haydovchi'].yetkazuvchi_profil
        m = Mahsulot.objects.filter(dokon=dokon).first()
        xona = ChatXona.objects.create()
        xona.ishtirokchilar.add(u['test.dokon'], u['test.distribyutor'])
        qarzdor = Qarzdor.objects.create(dokon=dokon, ism='Smoke Mijoz')
        QarzDaftar.objects.create(dokon=dokon, mijoz_ism='Smoke Mijoz', summa=10000)
        return {
            'jonatma_id': Jonatma.objects.create(distribyutor=dist, yetkazuvchi=hayd, manzil_dokon=dokon,
                                                 barkod='SMOKE000001', jami_summa=1000).id,
            'buyurtma_id': Buyurtma.objects.create(dokon=dokon, distribyutor=dist).id,
            'mijoz_buyurtma_id': MijozBuyurtma.objects.create(mijoz=u['test.mijoz'], dokon=dokon).id,
            'qarzdor_id': qarzdor.id,
            'qarz_id': QarzDaftar.objects.filter(dokon=dokon).first().id,
            'token': SavdoChek.objects.create(dokon=dokon).token,
            'inv_id': Inventarizatsiya.objects.create(dokon=dokon).id,
            'xona_id': xona.id,
            'mahsulot_id': m.id,
            'sharh_id': MahsulotSharh.objects.create(mahsulot=m, foydalanuvchi=u['test.mijoz'], yulduz=5).id,
            'sorov_id': YetkazuvchiSorov.objects.filter(distribyutor=dist).values_list('id', flat=True).first()
                        or YetkazuvchiSorov.objects.create(yetkazuvchi=hayd, distribyutor=dist).id,
            'dokon_id': dokon.id,
            'qr_id': KassaOnlaynTolov.objects.create(dokon=dokon, summa=5000, holat='bekor').id,
            'distribyutor_id': dist.id,
            'zavod_id': u['test.zavod'].zavod_profil.id,
            'zavod_buyurtma_id': ZavodBuyurtma.objects.create(distribyutor=dist, zavod=u['test.zavod'].zavod_profil).id,
            'user_id': u['test.dokon'].id,
            'foydalanuvchi_id': u['test.haydovchi'].id,
            'bosqich': 'prepare', 'fmt': 'pdf', 'barkod': '4780000000011', 'pk': m.id,
        }

    def _url(self, naqsh, nom):
        """'checkout/kassa/qarzdor/<int:qarzdor_id>/' -> '/checkout/kassa/qarzdor/5/'"""
        def qiymat(mt):
            p = mt.group(1)
            if p == 'buyurtma_id':
                p = {'mijoz_buyurtma_holat': 'mijoz_buyurtma_id', 'qayta_buyurtma': 'mijoz_buyurtma_id',
                     'api-mijoz-buyurtma-bekor': 'mijoz_buyurtma_id', 'zavod_holat': 'zavod_buyurtma_id',
                     'taminot_zavod_qabul': 'zavod_buyurtma_id', 'taminot_zavod_bekor': 'zavod_buyurtma_id',
                     }.get(nom, p)
            return str(self.namuna[p])
        yol = re.sub(r'<(?:\w+:)?(\w+)>', qiymat, naqsh)
        yol = yol.replace('^', '').replace('$', '')
        return '/' + yol

    def _aylan(self, rollar):
        """Har rol nomidan har manzilni ochadi. -> (natijalar, xatolar, takror, yozish)
        natijalar: {(rol, url): (sql_soni, ms, status)}"""
        from users.models import CustomUser
        natija, xatolar, takror, yozish = {}, [], [], []
        joriy = {}

        def ushla(sender, request=None, **kw):
            import sys
            import traceback
            joriy['xato'] = ''.join(traceback.format_exception(*sys.exc_info())[-3:]).strip()[-600:]
        got_request_exception.connect(ushla, weak=False)
        tarmoq = mock.patch.object(requests.Session, 'request',
                                   side_effect=requests.ConnectionError('smoke: tarmoq yopiq'))
        urlopen = mock.patch('urllib.request.urlopen', side_effect=OSError('smoke: tarmoq yopiq'))
        manzillar = list(_manzillar())
        try:
            with tarmoq, urlopen:
                for username in rollar:
                    self.client.logout()
                    if username:
                        self.client.force_login(CustomUser.objects.get(username=username))
                    self.client.raise_request_exception = False
                    for naqsh, nom in manzillar:
                        url = self._url(naqsh, nom)
                        joriy.clear()
                        t = time.perf_counter()
                        with CaptureQueriesContext(connection) as q:
                            r = self.client.get(url, HTTP_ACCEPT='text/html')
                        ms = (time.perf_counter() - t) * 1000
                        kim = username or 'mehmon'
                        natija[(kim, url)] = (len(q), round(ms), r.status_code)
                        if r.status_code >= 500:
                            xatolar.append(f"{r.status_code} {kim} {url}\n      {joriy.get('xato', '')}")
                            continue
                        yozuvlar = [s['sql'][:90] for s in q.captured_queries
                                    if re.match(r'\s*(INSERT|UPDATE|DELETE)', s['sql'], re.I)
                                    and not any(t_ in s['sql'] for t_ in YOZISH_RUXSAT)]
                        if yozuvlar:
                            yozish.append(f"{kim} GET {url}: {yozuvlar[0]}")
                        if r.status_code == 200 and 'html' in r.get('Content-Type', ''):
                            t_ = _takror_idlar(r.content.decode('utf-8', 'replace'))
                            if t_:
                                takror.append(f"{url}: {', '.join(t_[:8])}")
                        # sessiya tugagan bo'lsa (masalan hisob o'chirildi) — qayta kiramiz
                        if username and '_auth_user_id' not in self.client.session:
                            self.client.force_login(CustomUser.objects.get(username=username))
        finally:
            got_request_exception.disconnect(ushla)
        return natija, xatolar, takror, yozish

    def test_hamma_sahifalar_hamma_rollar(self):
        natija, xatolar, takror, yozish = self._aylan(ROLLAR)
        ogir = [f"{n} so'rov · {kim} {url}" for (kim, url), (n, _, _) in natija.items() if n > SOROV_CHEGARA]
        if os.environ.get('SMOKE_HISOBOT'):
            print(f"\n{len(natija)} so'rov. Eng og'ir 25 sahifa (sql, ms, kod, rol, url):")
            for (kim, url), (n, ms, kod) in sorted(natija.items(), key=lambda x: -x[1][0])[:25]:
                print('  ', n, ms, kod, kim, url)
        xabar = []
        for sarlavha, ro in (('500 XATO', xatolar), ('TAKRORLANGAN HTML ID', sorted(set(takror))),
                             ('GET SO\'ROVDA BAZAGA YOZISH', yozish), ('JUDA KO\'P SQL', ogir)):
            if ro:
                xabar.append(f"\n=== {sarlavha} ({len(ro)}) ===\n  " + '\n  '.join(ro))
        self.assertFalse(xabar, ''.join(xabar))

    def _kop_malumot(self, n=25):
        """Har asosiy ro'yxatga n tadan yozuv (N+1 faqat ko'p qatorda ko'rinadi)."""
        from decimal import Decimal
        from buyurtma.models import Buyurtma, BuyurtmaMahsulot, MijozBuyurtma, MijozBuyurtmaItem
        from kassa.models import QarzDaftar, Qarzdor, SavdoChek, SavdoChekMahsulot
        from mahsulot.models import Inventarizatsiya, InventarizatsiyaItem, Kategoriya, Mahsulot
        from taminot.models import ZavodBuyurtma
        from users.models import Bildirishnoma, CustomUser
        from yetkazib_beruvchi.models import DistribyutorTolov, Jonatma, JonatmaMahsulot
        u = {x.username: x for x in CustomUser.objects.filter(username__startswith='test.')}
        dokon = u['test.dokon'].dokon_profil
        dist = u['test.distribyutor'].distribyutor_profil
        hayd = u['test.haydovchi'].yetkazuvchi_profil
        zavod = u['test.zavod'].zavod_profil
        kat = Kategoriya.objects.first()
        inv = Inventarizatsiya.objects.filter(dokon=dokon).first()
        for i in range(n):
            m = Mahsulot.objects.create(nomi=f'N1 tovar {i}', dokon=dokon, narx=Decimal('1000') + i, soni=5,
                                        kategoriya=kat, barkod=f'99{i:011d}')
            Mahsulot.objects.create(nomi=f'N1 katalog {i}', distribyutor=dist, narx=Decimal('5000'), soni=50,
                                    kategoriya=kat)
            chek = SavdoChek.objects.create(dokon=dokon, sotuvchi=u['test.kassir'], jami=Decimal('2000'))
            SavdoChekMahsulot.objects.create(chek=chek, mahsulot=m, mahsulot_nomi=m.nomi, soni=2, narx=Decimal('1000'))
            Qarzdor.objects.create(dokon=dokon, ism=f'N1 qarzdor {i}', telefon=f'90{i:07d}')
            QarzDaftar.objects.create(dokon=dokon, mijoz_ism=f'N1 qarzdor {i}', summa=Decimal('5000'))
            b = Buyurtma.objects.create(dokon=dokon, distribyutor=dist, jami=Decimal('5000'))
            BuyurtmaMahsulot.objects.create(buyurtma=b, mahsulot_nomi='N1', soni=1, narx=Decimal('5000'))
            mb = MijozBuyurtma.objects.create(mijoz=u['test.mijoz'], dokon=dokon)
            MijozBuyurtmaItem.objects.create(buyurtma=mb, mahsulot=m, mahsulot_nomi=m.nomi, soni=1, narx=m.narx)
            j = Jonatma.objects.create(distribyutor=dist, yetkazuvchi=hayd, manzil_dokon=dokon, barkod=f'N1J{i:08d}',
                                       jami_summa=Decimal('5000'), holat='yetkazildi', dokon_qabul=True,
                                       buyurtma=b)
            JonatmaMahsulot.objects.create(jonatma=j, mahsulot_nomi='N1', soni=1, narx=Decimal('5000'))
            DistribyutorTolov.objects.create(distribyutor=dist, dokon=dokon, summa=Decimal('1000'), kiritdi=hayd.foydalanuvchi,
                                             jonatma=j)
            ZavodBuyurtma.objects.create(distribyutor=dist, zavod=zavod)
            if inv:
                InventarizatsiyaItem.objects.create(inventarizatsiya=inv, mahsulot=m, mahsulot_nomi=m.nomi)
            for k in ('test.dokon', 'test.distribyutor', 'test.mijoz'):
                Bildirishnoma.objects.create(foydalanuvchi=u[k], matn=f'N1 xabar {i}')

    def test_n_plus_1_yoq(self):
        """Sahifadagi SQL so'rovlar soni ro'yxat uzunligiga bog'liq bo'lmasligi kerak (N+1 bo'lmasin).
        Avval kam ma'lumot bilan o'lchaymiz, keyin har ro'yxatga 25 qator qo'shib — farq katta bo'lsa N+1."""
        rollar = ['test.dokon', 'test.kassir', 'test.distribyutor', 'test.zavod', 'test.haydovchi', 'test.mijoz', None]
        oldin, _, _, _ = self._aylan(rollar)
        self._kop_malumot(25)
        keyin, xatolar, _, _ = self._aylan(rollar)
        osgan = []
        for k, (n2, ms2, kod) in keyin.items():
            n1 = oldin.get(k, (n2, 0, 0))[0]
            if kod == 200 and n2 - n1 > 10:
                osgan.append((n2 - n1, f"{n1} -> {n2} so'rov · {k[0]} {k[1]}"))
        if os.environ.get('SMOKE_HISOBOT'):
            print("\nKo'p ma'lumot bilan eng og'ir 20 sahifa (sql, ms, rol, url):")
            for (kim, url), (n, ms, kod) in sorted(keyin.items(), key=lambda x: -x[1][0])[:20]:
                print('  ', n, ms, kim, url)
        xabar = ''
        if xatolar:
            xabar += "\n=== KO'P MA'LUMOT BILAN 500 XATO ===\n  " + '\n  '.join(xatolar)
        if osgan:
            xabar += "\n=== N+1: SO'ROVLAR MA'LUMOT BILAN O'SADI ===\n  " + '\n  '.join(x for _, x in sorted(osgan, reverse=True))
        self.assertFalse(xabar, xabar)

from django.urls import path
from users.views import yetkazuvchi_dashboard as haydovchi_paneli   # yagona panel (users)
from . import views

urlpatterns = [
    # ── Yetkazuvchi ──────────────────────────────────────────────
    path('', haydovchi_paneli, name='yetkazuvchi_dashboard'),
    path('jonatmalar/', views.yetkazuvchi_jonatmalar, name='yetkazuvchi_jonatmalar'),
    path('qabul/<int:jonatma_id>/', views.jonatma_qabul, name='jonatma_qabul'),
    path('holat/<int:jonatma_id>/', views.jonatma_holat, name='jonatma_holat'),
    path('qr/<int:jonatma_id>/', views.jonatma_qr, name='jonatma_qr'),
    path('barkod-qabul/', views.barkod_qabul, name='barkod_qabul'),
    path('joylashuv/', views.joylashuv_yubor, name='joylashuv_yubor'),
    path('joylashuv/navbat/', views.joylashuv_navbat, name='joylashuv_navbat'),
    path('kuzatuv/', views.kuzatuv_sahifa, name='kuzatuv'),
    path('kuzatuv/json/', views.kuzatuv_json, name='kuzatuv_json'),
    path('tolov/<int:jonatma_id>/', views.haydovchi_tolov, name='haydovchi_tolov'),
    path('sorov/', views.distribyutor_sorov_yuborish, name='distribyutor_sorov_yuborish'),

    # ── Distribyutor (yetkazuvchi boshqaruvi) ───────────────────────────
    path('yetkazuvchilar/', views.distribyutor_yetkazuvchilar, name='distribyutor_yetkazuvchilar'),
    path('sorov/<int:sorov_id>/javob/', views.distribyutor_sorov_javob, name='distribyutor_sorov_javob'),
    path('analitika/', views.distribyutor_analitika, name='distribyutor_analitika'),
    path('jonatish/', views.distribyutor_jonatma_yaratish, name='distribyutor_jonatma_yaratish'),
    path('jonatish/yuborish/', views.distribyutor_jonatma_yuborish, name='distribyutor_jonatma_yuborish'),
    path('jonatma/<int:jonatma_id>/tolov/', views.distribyutor_jonatma_tolov, name='distribyutor_jonatma_tolov'),
    path('jonatma/<int:jonatma_id>/hisob-faktura/', views.jonatma_hisob_faktura, name='jonatma_hisob_faktura'),
    # ── Do'konlar bilan hisob-kitob (nasiya, akt-sverka) ──
    path('hisob/', views.distribyutor_hisob, name='distribyutor_hisob'),
    path('hisob/<int:dokon_id>/', views.distribyutor_hisob_dokon, name='distribyutor_hisob_dokon'),
    path('hisob/<int:dokon_id>/tolov/', views.distribyutor_tolov_qosh, name='distribyutor_tolov_qosh'),
    path('hisob/<int:dokon_id>/shart/', views.distribyutor_nasiya_shart, name='distribyutor_nasiya_shart'),
    path('haydovchi-kassa/', views.haydovchi_kassa, name='haydovchi_kassa'),
    # ── Onlayn to'lov (Payme / Click) ──
    path('onlayn/', views.distribyutor_onlayn_sozlama, name='distribyutor_onlayn_sozlama'),
    path('onlayn/payme/<int:distribyutor_id>/', views.payme_endpoint, name='payme_endpoint'),
    path('onlayn/click/<int:distribyutor_id>/<str:bosqich>/', views.click_endpoint, name='click_endpoint'),
    path('onlayn/tezcheck/<int:distribyutor_id>/', views.tezcheck_webhook, name='tezcheck_webhook'),
    path('onlayn/tolash/<int:distribyutor_id>/', views.dokon_onlayn_tolash, name='dokon_onlayn_tolash'),
    path('haydovchi-kassa/<int:foydalanuvchi_id>/topshirdi/', views.haydovchi_topshirdi, name='haydovchi_topshirdi'),
    # Eslatma: /jonatmalar/ yuqorida (yetkazuvchi_jonatmalar) rol bo'yicha
    # ishlaydi — distribyutor ham, yetkazuvchi ham o'z jo'natmalarini shu URL'dan ko'radi.
]
from django.urls import path

from . import views

urlpatterns = [
    # ── Distribyutor: zavoddan buyurtma va kirim ──
    path('zavodlar/', views.zavodlar, name='taminot_zavodlar'),
    path('zavod/<int:zavod_id>/katalog/', views.zavod_katalog_json, name='taminot_zavod_katalog'),
    path('zavod-buyurtma/', views.zavod_buyurtma_yubor, name='taminot_zavod_buyurtma'),
    path('zavod-buyurtmalarim/', views.zavod_buyurtmalarim, name='zavod_buyurtmalarim'),
    path('zavod-buyurtma/<int:buyurtma_id>/qabul/', views.zavod_buyurtma_qabul, name='taminot_zavod_qabul'),
    path('zavod-buyurtma/<int:buyurtma_id>/bekor/', views.zavod_buyurtma_bekor, name='taminot_zavod_bekor'),
    path('kirim/', views.kirimlar, name='taminot_kirimlar'),
    path('kirim/yangi/', views.kirim_yangi, name='taminot_kirim_yangi'),
]

zavod_urlpatterns = [
    path('', views.zavod_dashboard, name='zavod_dashboard'),
    path('buyurtmalar/', views.zavod_buyurtmalar, name='zavod_buyurtmalar'),
    path('buyurtma/<int:buyurtma_id>/holat/', views.zavod_holat, name='zavod_holat'),
]

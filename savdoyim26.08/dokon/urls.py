from django.urls import path
from . import views
from . import boshlash

urlpatterns = [
    path('api/dokonlar/', views.dokonlar_api, name='dokonlar_api'),
    path('boshlash/', boshlash.boshlash, name='dokon_boshlash'),
    path('boshlash/tg-holat/', boshlash.boshlash_tg_holat, name='dokon_boshlash_tg_holat'),
]
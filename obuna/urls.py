from django.urls import path

from . import views

urlpatterns = [
    path('', views.obuna_sahifa, name='obuna'),
    path('boshlash/', views.obuna_boshlash, name='obuna_boshlash'),
    path('tolash/', views.obuna_tolash, name='obuna_tolash'),
    path('karta/yubor/', views.karta_yubor, name='obuna_karta_yubor'),
    path('karta/tasdiq/', views.karta_tasdiq, name='obuna_karta_tasdiq'),
    path('karta/yangi/', views.karta_yangi, name='obuna_karta_yangi'),
    path('avto/', views.avto_sozla, name='obuna_avto'),
    path('promokod/', views.promokod_kirit, name='obuna_promokod'),
    path('tezcheck/webhook/', views.obuna_webhook, name='obuna_webhook'),
]

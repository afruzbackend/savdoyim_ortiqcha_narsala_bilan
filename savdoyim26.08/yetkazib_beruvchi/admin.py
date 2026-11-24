from django.contrib import admin
from .models import Jonatma, JonatmaMahsulot, YetkazuvchiSorov, DistribyutorTolov


class JonatmaMahsulotInline(admin.TabularInline):
    model = JonatmaMahsulot
    extra = 0


@admin.register(Jonatma)
class JonatmaAdmin(admin.ModelAdmin):
    list_display = ['id', 'distribyutor', 'yetkazuvchi', 'holat', 'jami_summa', 'barkod', 'yaratilgan']
    list_filter = ['holat', 'distribyutor']
    search_fields = ['barkod', 'distribyutor__kompaniya_nomi']
    inlines = [JonatmaMahsulotInline]


@admin.register(JonatmaMahsulot)
class JonatmaMahsulotAdmin(admin.ModelAdmin):
    list_display = ['jonatma', 'mahsulot_nomi', 'soni', 'narx']


@admin.register(YetkazuvchiSorov)
class YetkazuvchiSorovAdmin(admin.ModelAdmin):
    list_display = ['yetkazuvchi', 'distribyutor', 'holat', 'yaratilgan']
    list_filter = ['holat', 'distribyutor']


@admin.register(DistribyutorTolov)
class DistribyutorTolovAdmin(admin.ModelAdmin):
    list_display = ['id', 'distribyutor', 'dokon', 'summa', 'tolov_turi', 'jonatma', 'kiritdi', 'yaratilgan']
    list_filter = ['tolov_turi', 'distribyutor']
    search_fields = ['dokon__dokon_nomi', 'distribyutor__kompaniya_nomi', 'izoh']
    raw_id_fields = ['jonatma', 'kiritdi']

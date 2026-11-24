from django.contrib import admin

from .models import Kirim, KirimQator, ZavodBuyurtma, ZavodBuyurtmaQator


class ZavodBuyurtmaQatorInline(admin.TabularInline):
    model = ZavodBuyurtmaQator
    extra = 0


@admin.register(ZavodBuyurtma)
class ZavodBuyurtmaAdmin(admin.ModelAdmin):
    list_display = ['id', 'distribyutor', 'zavod', 'holat', 'jami', 'yaratilgan']
    list_filter = ['holat', 'zavod']
    inlines = [ZavodBuyurtmaQatorInline]


class KirimQatorInline(admin.TabularInline):
    model = KirimQator
    extra = 0


@admin.register(Kirim)
class KirimAdmin(admin.ModelAdmin):
    list_display = ['id', 'distribyutor', 'manba', 'hujjat_raqami', 'jami', 'yaratilgan']
    list_filter = ['distribyutor']
    inlines = [KirimQatorInline]

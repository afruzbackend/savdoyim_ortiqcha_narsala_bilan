from django.contrib import admin

from .models import Obuna, ObunaTolov, Tarif, Promokod


@admin.register(Tarif)
class TarifAdmin(admin.ModelAdmin):
    list_display = ('nomi', 'narx', 'max_sotuvchi', 'max_mahsulot', 'eksport', 'avto_hisobot', 'onlayn_qr', 'ai',
                    'vitrina_ustun', 'faol', 'tartib')
    list_editable = ('narx', 'faol', 'tartib')
    prepopulated_fields = {'kod': ('nomi',)}


@admin.register(Obuna)
class ObunaAdmin(admin.ModelAdmin):
    """Naqd to'lov yoki sovg'a muddat uchun — `tugash` ni qo'lda uzaytirish mumkin.
    Karta tokeni ko'rsatilmaydi (shifrlangan, faqat Payme orqali yechish uchun)."""
    list_display = ('dokon', 'tarif', 'tugash', 'holat', 'karta_raqam', 'avto_yechish')
    list_filter = ('tarif', 'sinov', 'avto_yechish')
    search_fields = ('dokon__dokon_nomi', 'dokon__foydalanuvchi__username')
    raw_id_fields = ('dokon',)
    exclude = ('karta_token',)
    readonly_fields = ('karta_raqam', 'karta_muddat', 'rozilik', 'boshlandi', 'oxirgi_urinish')

    @admin.display(description='Holat')
    def holat(self, obj):
        if obj.boshlandi is None:
            return 'tanlanmagan'
        if not obj.faol:
            return '⛔ tugagan'
        return f"{'sinov' if obj.sinov else 'faol'} · {obj.qolgan_kun} kun"


@admin.register(ObunaTolov)
class ObunaTolovAdmin(admin.ModelAdmin):
    list_display = ('id', 'dokon', 'tarif', 'oylar', 'summa', 'usul', 'avto', 'holat', 'kanal', 'yaratilgan')
    list_filter = ('holat', 'usul', 'tarif')
    search_fields = ('dokon__dokon_nomi', 'tashqi_id')
    raw_id_fields = ('dokon', 'yaratdi')
    readonly_fields = ('tashqi_id', 'tolov_url', 'xato', 'yaratilgan', 'tolangan')


@admin.register(Promokod)
class PromokodAdmin(admin.ModelAdmin):
    list_display = ('kod', 'oylar', 'faol', 'ishlatildi', 'ishlatgan_dokon', 'ishlatilgan_vaqt', 'amal_muddati')
    list_filter = ('oylar', 'faol', 'ishlatildi')
    search_fields = ('kod', 'ishlatgan_dokon__dokon_nomi', 'izoh')
    readonly_fields = ('ishlatildi', 'ishlatgan_dokon', 'ishlatilgan_vaqt', 'yaratilgan')


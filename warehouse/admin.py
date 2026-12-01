from django.contrib import admin

from .models import Location, Movement, Pallet, Shuttle


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("code", "kind")


@admin.register(Pallet)
class PalletAdmin(admin.ModelAdmin):
    list_display = ("pallet_number", "barcode", "product_name", "quantity", "location", "loaded_at")
    search_fields = ("pallet_number", "barcode", "product_name")


@admin.register(Movement)
class MovementAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "pallet_number", "location", "performed_by_username")
    list_filter = ("action",)

    def has_change_permission(self, request, obj=None):
        return False  # append-only log


@admin.register(Shuttle)
class ShuttleAdmin(admin.ModelAdmin):
    list_display = ("identifier", "status", "battery_percent", "last_operation_at")

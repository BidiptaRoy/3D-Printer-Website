from django.contrib import admin

from .models import CustomRequest, FigurineSize


@admin.register(FigurineSize)
class FigurineSizeAdmin(admin.ModelAdmin):
    list_display = ["__str__", "price", "is_active"]
    list_editable = ["price", "is_active"]


@admin.register(CustomRequest)
class CustomRequestAdmin(admin.ModelAdmin):
    """For looking requests up. They're worked on in the production dashboard."""

    list_display = ["__str__", "status", "deposit_paid", "balance_paid", "created_at"]
    list_filter = ["status"]
    search_fields = ["order__reference", "order__name", "order__email"]

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False

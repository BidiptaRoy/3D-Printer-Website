from django.contrib import admin

from .models import QuoteRequest


@admin.register(QuoteRequest)
class QuoteRequestAdmin(admin.ModelAdmin):
    list_display = ["name", "item_type", "quantity", "event_date", "status", "created_at"]
    list_filter = ["status", "item_type"]
    search_fields = ["name", "email"]
    readonly_fields = ["name_list", "created_at"]
    exclude = ["names"]

    def has_add_permission(self, request) -> bool:
        return False

    @admin.display(description="names")
    def name_list(self, quote) -> str:
        return "\n".join(quote.names) or "None"

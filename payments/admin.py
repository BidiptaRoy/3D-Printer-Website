from django.contrib import admin

from .models import Payment, ProcessedWebhookEvent


class ReadOnlyAdmin(admin.ModelAdmin):
    """Payment data is written by verified webhooks only; staff can look but not touch."""

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ["order", "kind", "amount", "refunded", "status", "created_at"]
    list_filter = ["kind", "status"]
    search_fields = ["order__reference", "checkout_id", "payment_id"]


@admin.register(ProcessedWebhookEvent)
class ProcessedWebhookEventAdmin(ReadOnlyAdmin):
    list_display = ["event_id", "event_type", "provider", "received_at"]
    list_filter = ["event_type"]
    search_fields = ["event_id"]

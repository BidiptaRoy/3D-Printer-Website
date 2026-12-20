from django.contrib import admin, messages

from .emails import resend
from .models import EmailLog


@admin.register(EmailLog)
class EmailLogAdmin(admin.ModelAdmin):
    """Read-only, apart from resending."""

    list_display = ["created_at", "to", "template", "status", "attempts", "error"]
    list_filter = ["status", "template"]
    search_fields = ["to", "subject"]
    actions = ["resend_selected"]

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    @admin.action(description="Resend the selected unsent emails", permissions=["view"])
    def resend_selected(self, request, queryset):
        unsent = list(queryset.unsent())
        sent = sum(resend(log) for log in unsent)
        level = messages.SUCCESS if sent == len(unsent) else messages.WARNING
        self.message_user(request, f"{sent} of {len(unsent)} unsent emails went out.", level)

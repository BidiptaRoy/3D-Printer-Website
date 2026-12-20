from django.contrib import admin

from .models import Order, OrderItem, StateTaxRate


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    fields = readonly_fields = ["title", "unit_price", "quantity", "line_total"]

    def has_add_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    """For looking orders up, and for correcting contact details and addresses. Amounts and
    statuses change only through payments and the production dashboard."""

    list_display = ["reference", "kind", "status", "name", "total", "created_at"]
    list_filter = ["kind", "status"]
    search_fields = ["reference", "name", "email", "tracking_number"]
    inlines = [OrderItemInline]
    editable = [
        "name",
        "email",
        "phone",
        "address1",
        "address2",
        "city",
        "state",
        "zip_code",
        "attention",
    ]

    def get_readonly_fields(self, request, obj=None):
        fields = [f.name for f in Order._meta.fields if f.name not in ("id", "token")]
        return [name for name in fields if name not in self.editable]

    def has_add_permission(self, request) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(StateTaxRate)
class StateTaxRateAdmin(admin.ModelAdmin):
    list_display = ["state", "percent", "taxes_shipping", "is_active"]
    list_editable = ["percent", "taxes_shipping", "is_active"]

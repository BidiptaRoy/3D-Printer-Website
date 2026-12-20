"""Starting sales tax rates. Edit them in the admin under State tax rates."""

from decimal import Decimal

from django.db import migrations

# (state, percent, taxes shipping)
RATES = [
    ("MA", Decimal("6.25"), False),
    # New York City's rate. New York's real rate depends on the address (about 7% to 8.875%),
    # which one rate per state can't express.
    ("NY", Decimal("8.875"), True),
]


def seed(apps, schema_editor):
    StateTaxRate = apps.get_model("orders", "StateTaxRate")
    for state, percent, taxes_shipping in RATES:
        StateTaxRate.objects.get_or_create(
            state=state, defaults={"percent": percent, "taxes_shipping": taxes_shipping}
        )


class Migration(migrations.Migration):
    dependencies = [("orders", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]

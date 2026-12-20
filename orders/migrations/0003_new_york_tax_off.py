"""Turns New York's sales tax off: the store is registered to collect it only in Massachusetts.

The rate stays in the admin under State tax rates. Tick "collect" there once you're registered.
"""

from django.db import migrations


def turn_off(apps, schema_editor):
    StateTaxRate = apps.get_model("orders", "StateTaxRate")
    StateTaxRate.objects.filter(state="NY").update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [("orders", "0002_seed_tax_rates")]
    # Going back doesn't turn it on again: that would start collecting tax without a permit.
    operations = [migrations.RunPython(turn_off, migrations.RunPython.noop)]

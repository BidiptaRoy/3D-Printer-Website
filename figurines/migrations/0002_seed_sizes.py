"""The three sizes, with placeholder prices. Edit them in the admin under Figurine sizes."""

from decimal import Decimal

from django.db import migrations

SIZES = {5: Decimal("39.00"), 8: Decimal("59.00"), 12: Decimal("89.00")}


def seed(apps, schema_editor):
    FigurineSize = apps.get_model("figurines", "FigurineSize")
    for height, price in SIZES.items():
        FigurineSize.objects.get_or_create(height_cm=height, defaults={"price": price})


class Migration(migrations.Migration):
    dependencies = [("figurines", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]

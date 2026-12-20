from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError

from catalog.models import Product, ShippingClass

MODEL = Path(__file__).resolve().parent.parent.parent / "demo" / "figure.glb"

# name, shipping class, description, [(size, color, price)], [(add-on, price)], has a 3D preview
PRODUCTS = [
    (
        "Demo figure",
        ShippingClass.FIGURINE,
        "A sample product with a 3D preview. *Delete it before launch.*",
        [("Small", "Coral", "18"), ("Large", "Coral", "32")],
        [("Gift box", "4")],
        True,
    ),
    (
        "Demo keychain",
        ShippingClass.SMALL,
        "A sample product with colors. *Delete it before launch.*",
        [("", "Black", "9"), ("", "White", "9")],
        [],
        False,
    ),
]


class Command(BaseCommand):
    help = "Add sample products to an empty shop, to look around in development."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("This is for development only.")
        if Product.objects.exists():
            raise CommandError("The shop already has products; nothing was added.")
        for name, shipping, description, variants, add_ons, has_model in PRODUCTS:
            product = Product(
                name=name,
                slug=name.lower().replace(" ", "-"),
                description=description,
                shipping_class=shipping,
                featured=True,
            )
            if has_model:
                with MODEL.open("rb") as file:
                    product.model_glb.save("products/3d/demo.glb", File(file), save=False)
            product.save()
            for size, color, price in variants:
                product.variants.create(size=size, color=color, price=Decimal(price))
            for add_on, price in add_ons:
                product.add_ons.create(name=add_on, price=Decimal(price))
        self.stdout.write(self.style.SUCCESS(f"Added {len(PRODUCTS)} sample products."))

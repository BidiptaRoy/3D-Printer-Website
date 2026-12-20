"""The shopping cart, kept in the session as IDs and quantities only. Prices are looked up every
time it's shown, and once more when the order is placed."""

from dataclasses import dataclass
from decimal import Decimal

from catalog.models import AddOn, Variant

SESSION_KEY = "cart"
MAX_QUANTITY = 20
MAX_LINES = 30


@dataclass(frozen=True)
class CartLine:
    key: str
    variant: Variant
    add_ons: list[AddOn]
    quantity: int

    @property
    def unit_price(self) -> Decimal:
        return self.variant.price + sum((a.price for a in self.add_ons), Decimal("0"))

    @property
    def total(self) -> Decimal:
        return self.unit_price * self.quantity


def line_key(variant_id: int, add_on_ids) -> str:
    """The same product with other add-ons is another line."""
    return "-".join(str(number) for number in [variant_id, *sorted(add_on_ids)])


class Cart:
    def __init__(self, session):
        self.session = session
        self.items: dict[str, int] = session.get(SESSION_KEY, {})  # line key → quantity

    def _save(self) -> None:
        self.session[SESSION_KEY] = self.items

    def __len__(self) -> int:
        return sum(self.items.values())

    def add(self, variant: Variant, add_ons, quantity: int) -> None:
        key = line_key(variant.pk, [add_on.pk for add_on in add_ons])
        if key in self.items or len(self.items) < MAX_LINES:
            self.set_quantity(key, self.items.get(key, 0) + quantity)

    def set_quantity(self, key: str, quantity: int) -> None:
        if quantity > 0:
            self.items[key] = min(quantity, MAX_QUANTITY)
        else:
            self.items.pop(key, None)
        self._save()

    def clear(self) -> None:
        self.items = {}
        self._save()

    def lines(self) -> list[CartLine]:
        """What's in the cart at today's prices. A line whose variant or add-on is no longer sold
        is taken out."""
        wanted = {key: [int(part) for part in key.split("-")] for key in self.items}
        variants = Variant.objects.filter(is_active=True, product__is_active=True)
        variants = variants.select_related("product").in_bulk({ids[0] for ids in wanted.values()})
        add_ons = AddOn.objects.filter(is_active=True).in_bulk(
            {pk for ids in wanted.values() for pk in ids[1:]}
        )
        lines = []
        for key, (variant_id, *add_on_ids) in wanted.items():
            if variant_id in variants and all(pk in add_ons for pk in add_on_ids):
                chosen = [add_ons[pk] for pk in add_on_ids]
                lines.append(CartLine(key, variants[variant_id], chosen, self.items[key]))
            else:
                self.set_quantity(key, 0)
        return lines

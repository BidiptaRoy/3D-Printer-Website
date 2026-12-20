"""Sales tax. The store uses the calculator named in settings.TAX_CALCULATOR."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol

from django.conf import settings

from core.models import StoreSettings

from .models import StateTaxRate
from .shipping.base import Destination

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Tax:
    amount: Decimal
    label: str = ""  # "MA sales tax (6.25%)"


NO_TAX = Tax(Decimal("0.00"))


class TaxCalculator(Protocol):
    def calculate(self, *, subtotal: Decimal, shipping: Decimal, to: Destination) -> Tax: ...


class StateRateTax:
    """One rate per state (State tax rates in the admin), with a switch in Store settings."""

    def calculate(self, *, subtotal: Decimal, shipping: Decimal, to: Destination) -> Tax:
        if not StoreSettings.load().tax_enabled:
            return NO_TAX
        rate = StateTaxRate.objects.filter(state=to.state, is_active=True).first()
        if rate is None or rate.percent == 0:
            return NO_TAX
        taxable = subtotal + shipping if rate.taxes_shipping else subtotal
        amount = (taxable * rate.percent / 100).quantize(CENT, ROUND_HALF_UP)
        return Tax(amount, f"{to.state} sales tax ({rate.percent.normalize():f}%)")


class StripeTax:
    """Not built. It would ask Stripe's Tax Calculations API for the exact rate at the address,
    and record the transaction when the order is paid (Stripe needs that for its tax reports)."""

    def calculate(self, *, subtotal: Decimal, shipping: Decimal, to: Destination) -> Tax:
        raise NotImplementedError("Stripe Tax isn't set up. Use TAX_CALCULATOR = 'state_rates'.")


CALCULATORS = {"state_rates": StateRateTax, "stripe": StripeTax}


def get_tax_calculator() -> TaxCalculator:
    return CALCULATORS[settings.TAX_CALCULATOR]()

from django import forms
from django.core.validators import RegexValidator

from core.spam import HoneypotMixin, TurnstileMixin

from .cart import MAX_QUANTITY
from .models import Order

AUTOCOMPLETE = {
    "name": "name",
    "email": "email",
    "phone": "tel",
    "address1": "address-line1",
    "address2": "address-line2",
    "city": "address-level2",
    "state": "address-level1",
    "zip_code": "postal-code",
}


class CustomerForm(TurnstileMixin, HoneypotMixin, forms.ModelForm):
    """Who an order is for and where it goes, with the spam checks."""

    zip_code = forms.CharField(
        label="ZIP code",
        max_length=10,
        validators=[RegexValidator(r"^\d{5}(-\d{4})?$", "Enter a 5-digit ZIP code.")],
        widget=forms.TextInput(attrs={"inputmode": "numeric"}),
    )

    class Meta:
        model = Order
        fields = list(AUTOCOMPLETE)
        widgets = {"phone": forms.TextInput(attrs={"inputmode": "tel"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, token in AUTOCOMPLETE.items():
            self.fields[name].widget.attrs["autocomplete"] = token
        for name in ("phone", "address2"):
            self.fields[name].label += " (optional)"

    @property
    def customer(self) -> dict:
        return {name: self.cleaned_data[name] for name in AUTOCOMPLETE}


class VariantChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, variant) -> str:
        return f"{variant.options or 'Standard'}, ${variant.price}"


class AddOnChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, add_on) -> str:
        return f"{add_on.name}, +${add_on.price}"


class AddToCartForm(forms.Form):
    variant = VariantChoiceField(queryset=None, label="Option", empty_label=None)
    add_ons = AddOnChoiceField(
        queryset=None, label="Extras", required=False, widget=forms.CheckboxSelectMultiple
    )
    quantity = forms.IntegerField(min_value=1, max_value=MAX_QUANTITY, initial=1)

    def __init__(self, *args, product, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].queryset = product.variants.filter(is_active=True)
        add_ons = product.add_ons.filter(is_active=True)
        self.fields["add_ons"].queryset = add_ons
        if not add_ons:
            del self.fields["add_ons"]

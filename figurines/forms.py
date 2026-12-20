from django import forms

from core.models import StoreSettings
from core.spam import HoneypotMixin
from orders.forms import CustomerForm
from uploads.forms import UploadField

from .models import CustomRequest, FigurineSize
from .services import FigurineDetails

MAX_PHOTOS = 3


class SizeChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, size) -> str:
        return f"{size}, ${size.price}"


class CustomFigurineForm(CustomerForm):
    photos = UploadField(
        "photo",
        max_files=MAX_PHOTOS,
        label="Photos",
        help_text="One to three clear photos: jpg, png or webp, up to 10 MB each. "
        "A front view and a side view work best.",
        error_messages={"required": "Please add at least one photo."},
    )
    size = SizeChoiceField(queryset=None, empty_label=None, widget=forms.RadioSelect)
    with_base = forms.BooleanField(required=False)
    engraving_text = forms.CharField(
        label="Engraving on the base",
        max_length=CustomRequest._meta.get_field("engraving_text").max_length,
        required=False,
        help_text="Up to 60 characters. Only for the wooden base.",
    )
    notes = forms.CharField(
        label="Anything we should know? (optional)",
        max_length=2000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["size"].queryset = FigurineSize.objects.filter(is_active=True)
        price = StoreSettings.load().engraved_base_price
        self.fields["with_base"].label = f"Add a laser-engraved wooden base, +${price}"

    def clean(self):
        # Before super(): the spam check there runs only when there are no errors yet.
        with_base, text = self.cleaned_data["with_base"], self.cleaned_data.get("engraving_text")
        if with_base and text == "":
            self.add_error("engraving_text", "What should we engrave on the base?")
        elif text and not with_base:
            self.add_error("engraving_text", "Tick the wooden base to have this engraved.")
        return super().clean()

    def save_photos(self) -> FigurineDetails:
        """Keep the uploaded photos and return the order's details."""
        data = self.cleaned_data
        return FigurineDetails(
            size=data["size"],
            photo_keys=[photo.keep() for photo in data["photos"]],
            with_base=data["with_base"],
            engraving_text=data["engraving_text"],
            notes=data["notes"],
        )


class ChangesForm(HoneypotMixin, forms.Form):
    """Only reachable with the order's secret link, so it has no Turnstile."""

    comment = forms.CharField(
        label="What should we change?", max_length=2000, widget=forms.Textarea(attrs={"rows": 4})
    )

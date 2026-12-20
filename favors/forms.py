from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.spam import HoneypotMixin, TurnstileMixin

from .models import QuoteRequest
from .names import read_names


class QuoteRequestForm(TurnstileMixin, HoneypotMixin, forms.ModelForm):
    names_file = forms.FileField(
        label="List of names (optional)",
        required=False,
        help_text="A CSV file with one name on each row, if every favor gets its own name.",
        widget=forms.FileInput(attrs={"accept": ".csv,text/csv"}),
    )

    class Meta:
        model = QuoteRequest
        fields = [
            "event_date",
            "item_type",
            "quantity",
            "names_file",
            "details",
            "name",
            "email",
            "phone",
        ]
        widgets = {
            "event_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "quantity": forms.NumberInput(attrs={"inputmode": "numeric"}),
            "details": forms.Textarea(attrs={"rows": 4}),
            "name": forms.TextInput(attrs={"autocomplete": "name"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "phone": forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"}),
        }
        labels = {
            "name": "Your name",
            "phone": "Phone (optional)",
            "details": "Tell us about it: theme, colors, size, budget (optional)",
        }

    def clean_event_date(self):
        date = self.cleaned_data["event_date"]
        if date <= timezone.localdate():
            raise ValidationError("Choose a date in the future.")
        return date

    def clean_names_file(self):
        file = self.cleaned_data["names_file"]
        self.instance.names = read_names(file) if file else []
        return file

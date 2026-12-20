from django import forms

from orders.shipping.carriers import Carrier
from uploads.forms import UploadField

from .models import PrintJob
from .services import NEXT, next_statuses


class MoveOrderForm(forms.Form):
    """`order` decides which statuses are offered."""

    status = forms.ChoiceField()
    carrier = forms.ChoiceField(choices=Carrier.choices, required=False)
    tracking_number = forms.CharField(max_length=60, required=False)

    def __init__(self, *args, order, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = next_statuses(order)


class MoveJobForm(forms.Form):
    status = forms.ChoiceField()

    def __init__(self, *args, job, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [
            (status.value, status.label) for status in PrintJob.Status if status in NEXT[job.status]
        ]


class FigurineFilesForm(forms.Form):
    model_file = UploadField("print-file", label="Print file", required=False)
    preview_glb = UploadField(
        "preview",
        label="3D preview for the customer",
        required=False,
        help_text="glb, up to 50 MB. Export it without Draco compression, or it won't show.",
    )


class PrintFileForm(forms.Form):
    stl_file = UploadField("print-file", label="Print file")


class JobDetailsForm(forms.ModelForm):
    class Meta:
        model = PrintJob
        fields = ["printer_name", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

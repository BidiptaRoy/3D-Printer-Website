"""A form field for files the browser has already sent to storage (static/js/upload.js).

The form posts tokens, not files. The field's cleaned value is a PendingUpload (or a list of them
when `max_files` is more than one); call `.keep()` on it when saving.
"""

from django import forms
from django.core.exceptions import ValidationError

from .kinds import KINDS, MB
from .services import check_upload


class UploadWidget(forms.Widget):
    template_name = "uploads/widget.html"

    class Media:
        js = ["js/upload.js"]
        css = {"all": ["css/upload.css"]}

    def __init__(self, kind, max_files, attrs=None):
        super().__init__(attrs)
        self.kind = kind
        self.max_files = max_files

    def format_value(self, value):
        return value

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context["widget"] |= {
            "kind": self.kind,
            "max_files": self.max_files,
            # After a validation error elsewhere in the form, the files are still there.
            "tokens": [token for token in value or [] if token],
        }
        return context

    def value_from_datadict(self, data, files, name):
        return data.getlist(name) if hasattr(data, "getlist") else data.get(name, [])

    def value_omitted_from_data(self, data, files, name):
        return name not in data

    def use_required_attribute(self, initial):
        return False  # the file input is empty again once its file has been sent


class UploadField(forms.Field):
    default_error_messages = {"required": "Please add a file."}

    def __init__(self, kind: str, *, max_files: int = 1, **kwargs):
        self.kind = KINDS[kind]
        self.max_files = max_files
        kwargs.setdefault("widget", UploadWidget(self.kind, max_files))
        kwargs.setdefault(
            "help_text", f"{self.kind.extensions}, up to {self.kind.max_bytes // MB} MB"
        )
        super().__init__(**kwargs)

    def clean(self, value):
        tokens = list(dict.fromkeys(token for token in value or [] if token))
        if not tokens:
            if self.required:
                raise ValidationError(self.error_messages["required"], code="required")
            return None if self.max_files == 1 else []
        if len(tokens) > self.max_files:
            raise ValidationError(f"Add at most {self.max_files}.", code="too_many")
        uploads = [check_upload(token, self.kind) for token in tokens]
        return uploads[0] if self.max_files == 1 else uploads

    def has_changed(self, initial, data):
        return bool(data and any(data))

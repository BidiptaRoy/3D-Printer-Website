from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError

from uploads.forms import UploadField

from .models import AddOn, Product, ProductImage, Variant


class UploadingModelForm(forms.ModelForm):
    """Adds direct uploads to a model form. `uploads` maps an UploadField on the form to the model
    field its file is saved on."""

    uploads: dict[str, str] = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for form_field, model_field in self.uploads.items():
            if current := getattr(self.instance, model_field):
                name = current.name.rsplit("/", 1)[-1]
                self.fields[form_field].help_text += f". Now: {name}. A new file replaces it."

    def save(self, commit=True):
        for form_field, model_field in self.uploads.items():
            if upload := self.cleaned_data.get(form_field):
                setattr(self.instance, model_field, upload.keep())
        return super().save(commit)


class ProductForm(UploadingModelForm):
    uploads = {"preview_upload": "model_glb"}
    preview_upload = UploadField("product-model", label="3D preview", required=False)
    remove_preview = forms.BooleanField(label="Remove the 3D preview", required=False)

    class Meta:
        model = Product
        fields = [
            "name",
            "slug",
            "description",
            "shipping_class",
            "is_active",
            "featured",
            "position",
        ]

    def save(self, commit=True):
        if self.cleaned_data.get("remove_preview"):
            self.instance.model_glb = ""
        return super().save(commit)


class ProductImageForm(UploadingModelForm):
    uploads = {"photo_upload": "image"}
    photo_upload = UploadField("product-photo", label="Photo", required=False)

    class Meta:
        model = ProductImage
        fields = ["alt", "position"]

    def clean(self):
        cleaned = super().clean()
        if not self.instance.image and not cleaned.get("photo_upload") and not self.errors:
            raise ValidationError("Add a photo, or delete this row.")
        return cleaned


class VariantForm(UploadingModelForm):
    uploads = {"print_upload": "print_file"}
    print_upload = UploadField("print-file", label="Print file", required=False)

    class Meta:
        model = Variant
        fields = ["size", "color", "price", "is_active", "position"]


class VariantInline(admin.TabularInline):
    model = Variant
    form = VariantForm
    extra = 0
    min_num = 1


class AddOnInline(admin.TabularInline):
    model = AddOn
    extra = 0


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    form = ProductImageForm
    extra = 0


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductForm
    list_display = ["name", "shipping_class", "is_active", "featured", "position"]
    list_editable = ["is_active", "featured", "position"]
    list_filter = ["is_active", "featured", "shipping_class"]
    search_fields = ["name"]
    prepopulated_fields = {"slug": ["name"]}
    inlines = [VariantInline, AddOnInline, ProductImageInline]

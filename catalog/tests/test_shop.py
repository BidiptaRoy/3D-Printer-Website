import base64
import hashlib
import re
from decimal import Decimal

import pytest
from django.conf import settings as django_settings
from django.core.management import CommandError, call_command
from django.db import IntegrityError
from django.urls import reverse

from catalog.models import Product, ProductImage, Variant
from core.csp import MODEL_VIEWER_STYLE
from uploads.kinds import KINDS
from uploads.services import start_upload

pytestmark = pytest.mark.django_db

SHOP = reverse("catalog:list")
GLB = b"glTF\x02\x00\x00\x00" + b"\x00" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
STL = b"solid demo" + b" " * 100


def uploaded(client, kind: str, filename: str, body: bytes) -> str:
    """Upload through the local stand-in for R2 and return the form token."""
    upload, token = start_upload(KINDS[kind], filename, len(body))
    client.put(upload.url, body, content_type=upload.headers["Content-Type"])
    return token


# ---------- What customers see ----------


def test_the_shop_lists_products_with_their_lowest_price(client, product):
    product.variants.create(size="Large", price=Decimal("32.00"))

    content = client.get(SHOP).content.decode()

    assert product.name in content
    assert "From $18.00" in content


def test_hidden_products_and_variants_are_not_shown(client, product):
    product.variants.create(size="Secret", price=Decimal("1.00"), is_active=False)

    assert "From $18.00" in client.get(SHOP).content.decode()
    assert "Secret" not in client.get(product.get_absolute_url()).content.decode()

    product.variants.update(is_active=False)  # nothing left to buy
    assert product.name not in client.get(SHOP).content.decode()
    assert client.get(product.get_absolute_url()).status_code == 404

    product.variants.update(is_active=True)
    Product.objects.update(is_active=False)
    assert client.get(product.get_absolute_url()).status_code == 404


def test_the_3d_preview_loads_only_when_there_is_one(client, product):
    without = client.get(product.get_absolute_url()).content.decode()
    product.model_glb = "products/3d/x.glb"
    product.save()
    with_model = client.get(product.get_absolute_url()).content.decode()

    assert "model-viewer" not in without
    assert re.search(r'<model-viewer[^>]+src="/media/products/3d/x.glb"', with_model)
    assert "vendor/model-viewer/model-viewer.min.js" in with_model


def test_only_pages_with_a_viewer_get_its_extra_permissions(client, product):
    shop = client.get(SHOP)["Content-Security-Policy"]
    detail = client.get(product.get_absolute_url())["Content-Security-Policy"]

    assert "blob:" not in shop and "wasm" not in shop
    assert "blob:" in detail and "'wasm-unsafe-eval'" in detail
    assert MODEL_VIEWER_STYLE in detail
    assert "'unsafe-inline'" not in detail and "'unsafe-eval'" not in detail


def test_the_allowed_style_is_the_vendored_viewers_own():
    path = django_settings.BASE_DIR / "static/vendor/model-viewer/model-viewer.min.js"
    (style,) = re.findall(r"<style>(.*?)</style>", path.read_text(encoding="utf-8"), re.DOTALL)
    digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()

    assert f"'sha256-{digest}'" == MODEL_VIEWER_STYLE


def test_featured_products_are_on_the_home_page(client, product):
    assert product.name not in client.get("/").content.decode()

    Product.objects.update(featured=True)

    assert product.name in client.get("/").content.decode()


def test_the_list_takes_the_same_number_of_queries_however_many_products(
    client, product, django_assert_num_queries
):
    for number in range(5):
        other = Product.objects.create(name=f"P{number}", slug=f"p{number}")
        other.variants.create(price=5)

    with django_assert_num_queries(2):
        client.get(SHOP)


def test_the_same_size_and_color_cannot_be_added_twice(product):
    variant = product.variants.get()

    with pytest.raises(IntegrityError):
        Variant.objects.create(
            product=product, size=variant.size, color=variant.color, price=Decimal("1")
        )


# ---------- Adding products ----------


def product_form(**extra) -> dict:
    data = {
        "name": "Dragon",
        "slug": "dragon",
        "description": "",
        "shipping_class": "figurine",
        "is_active": "on",
        "position": "0",
        "variants-0-price": "25.00",
        "variants-0-is_active": "on",
        "variants-0-position": "0",
        "images-0-position": "0",
        "_save": "Save",
    }
    for prefix, total in (("variants", 1), ("add_ons", 0), ("images", 1)):
        data |= {f"{prefix}-TOTAL_FORMS": total, f"{prefix}-INITIAL_FORMS": 0}
    return data | extra


def test_staff_add_a_product_with_direct_uploads(admin_client):
    response = admin_client.post(
        reverse("admin:catalog_product_add"),
        product_form(
            preview_upload=uploaded(admin_client, "product-model", "dragon.glb", GLB),
            **{
                "variants-0-print_upload": uploaded(admin_client, "print-file", "d.stl", STL),
                "images-0-photo_upload": uploaded(admin_client, "product-photo", "d.png", PNG),
            },
        ),
    )

    assert response.status_code == 302, response.context["errors"]
    product = Product.objects.get()
    variant = product.variants.get()
    assert product.model_glb.name.startswith("products/3d/")
    assert product.images.get().image.name.startswith("products/")
    assert product.images.get().image.url.startswith("/media/products/")
    assert variant.print_file.name.startswith("print-files/")
    assert variant.print_file.url.startswith("/uploads/local/get/")  # private: signed link only
    assert variant.print_file.read() == STL


def test_editing_a_product_keeps_its_files_unless_replaced(admin_client, product):
    product.model_glb = "products/3d/old.glb"
    product.save()
    variant = product.variants.get()
    url = reverse("admin:catalog_product_change", args=[product.pk])
    data = product_form(
        **{
            "variants-INITIAL_FORMS": 1,
            "variants-0-id": variant.pk,
            "variants-0-product": product.pk,
            "images-TOTAL_FORMS": 0,
        }
    )

    assert "old.glb" in admin_client.get(url).content.decode()
    assert admin_client.post(url, data).status_code == 302
    product.refresh_from_db()
    assert product.name == "Dragon"
    assert product.model_glb.name == "products/3d/old.glb"

    admin_client.post(url, {**data, "remove_preview": "on"})
    product.refresh_from_db()
    assert not product.model_glb


def test_a_photo_row_needs_a_photo(admin_client):
    response = admin_client.post(
        reverse("admin:catalog_product_add"), product_form(**{"images-0-alt": "Front"})
    )

    assert "Add a photo" in response.content.decode()
    assert not ProductImage.objects.exists()


# ---------- Sample products ----------


def test_sample_products_are_for_development_only(client, settings):
    with pytest.raises(CommandError):
        call_command("seed_demo")

    settings.DEBUG = True
    call_command("seed_demo")

    assert "Demo figure" in client.get(SHOP).content.decode()
    with pytest.raises(CommandError):
        call_command("seed_demo")  # never adds to a shop that has products

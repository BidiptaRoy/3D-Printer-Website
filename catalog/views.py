from django.shortcuts import get_object_or_404, render

from core.csp import allow_model_viewer
from core.markdown import render_markdown

from .models import Product


def product_list(request):
    return render(
        request, "catalog/product_list.html", {"products": Product.objects.for_sale().with_cards()}
    )


@allow_model_viewer
def product_detail(request, slug: str):
    product = get_object_or_404(
        Product.objects.for_sale().prefetch_related("images", "variants", "add_ons"), slug=slug
    )
    context = {
        "product": product,
        "description": render_markdown(product.description),
        "variants": product.variants.filter(is_active=True),
        "add_ons": product.add_ons.filter(is_active=True),
    }
    return render(request, "catalog/product_detail.html", context)

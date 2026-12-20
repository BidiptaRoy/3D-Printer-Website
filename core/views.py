from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render

from catalog.models import Product
from core.markdown import render_markdown
from core.models import Page, StoreSettings


def home(request):
    featured = Product.objects.for_sale().filter(featured=True).with_cards()
    return render(
        request, "core/home.html", {"store": StoreSettings.load(), "featured": featured[:6]}
    )


def page(request, slug: str):
    page = get_object_or_404(Page, slug=slug)
    return render(request, "core/page.html", {"page": page, "body": render_markdown(page.body)})


def robots_txt(request):
    # Staff and order addresses aren't listed here: that would tell everyone the staff path.
    rule = "Disallow:" if settings.SITE_INDEXABLE else "Disallow: /"
    return HttpResponse(f"User-agent: *\n{rule}\n", content_type="text/plain")

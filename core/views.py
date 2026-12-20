from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render

from core.markdown import render_markdown
from core.models import Page, StoreSettings


def home(request):
    return render(request, "core/home.html", {"store": StoreSettings.load()})


def page(request, slug: str):
    page = get_object_or_404(Page, slug=slug)
    return render(request, "core/page.html", {"page": page, "body": render_markdown(page.body)})


def robots_txt(request):
    # Staff and order addresses aren't listed here: that would tell everyone the staff path.
    rule = "Disallow:" if settings.SITE_INDEXABLE else "Disallow: /"
    return HttpResponse(f"User-agent: *\n{rule}\n", content_type="text/plain")

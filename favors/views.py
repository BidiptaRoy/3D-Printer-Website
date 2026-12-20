from django.conf import settings
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET

from core.ratelimit import rate_limit
from notifications.emails import notify_owner

from .forms import QuoteRequestForm


@rate_limit("quote", limit=10, period=3600)
def new_quote(request):
    form = QuoteRequestForm(request.POST or None, request.FILES or None, request=request)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            quote = form.save()
            staff_url = reverse("admin:favors_quoterequest_change", args=[quote.pk])
            notify_owner(
                "owner_new_quote", {"quote": quote, "staff_url": settings.SITE_URL + staff_url}
            )
        return redirect("favors:thanks")
    return render(request, "favors/new.html", {"form": form})


@require_GET
def thanks(request):
    return render(request, "favors/thanks.html")

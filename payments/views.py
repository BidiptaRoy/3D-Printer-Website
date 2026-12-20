from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from payments.providers import get_provider


@csrf_exempt  # called by Stripe, not a browser; authenticated by the signature instead
@require_POST
def stripe_webhook(request):
    return get_provider().handle_webhook(request)

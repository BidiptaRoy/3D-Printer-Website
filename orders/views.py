import logging

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from catalog.models import Product
from core.csp import allow_model_viewer
from core.ratelimit import rate_limit
from payments.providers import PaymentError, get_provider

from .cart import Cart
from .forms import AddToCartForm, CustomerForm
from .models import Order, PaymentKind
from .services import NewItem, create_order

logger = logging.getLogger(__name__)

# The order this browser is paying for, so its cart is emptied once that has worked.
PAYING_KEY = "paying_order"
# How often the thank-you page reloads itself while the payment's webhook is on its way.
MAX_REFRESHES = 6


@require_GET
def cart(request):
    cart = Cart(request.session)
    lines = cart.lines()
    return render(
        request, "orders/cart.html", {"lines": lines, "subtotal": sum(line.total for line in lines)}
    )


@require_POST
def cart_add(request, slug: str):
    product = get_object_or_404(Product.objects.for_sale(), slug=slug)
    form = AddToCartForm(request.POST, product=product)
    if not form.is_valid():
        messages.error(request, "Please choose an option and a quantity.")
        return redirect(product)
    Cart(request.session).add(
        form.cleaned_data["variant"],
        form.cleaned_data.get("add_ons", []),
        form.cleaned_data["quantity"],
    )
    messages.success(request, f"{product.name} is in your cart.")
    return redirect("orders:cart")


@require_POST
def cart_update(request):
    cart = Cart(request.session)
    key, quantity = request.POST.get("key", ""), request.POST.get("quantity", "")
    if key in cart.items and quantity.isascii() and quantity.isdigit():
        cart.set_quantity(key, int(quantity))
    return redirect("orders:cart")


@never_cache
@rate_limit("checkout", limit=20, period=3600)
def checkout(request):
    cart = Cart(request.session)
    lines = cart.lines()
    if not lines:
        return redirect("orders:cart")
    form = CustomerForm(request.POST or None, request=request)
    if request.method == "POST" and form.is_valid():
        order = create_order(
            kind=Order.Kind.CATALOG,
            customer=form.customer,
            items=[NewItem.from_cart(line) for line in lines],
        )
        return send_to_payment(request, order)
    context = {"form": form, "lines": lines, "subtotal": sum(line.total for line in lines)}
    return render(request, "orders/checkout.html", context)


def send_to_payment(request, order: Order):
    """Redirect to Stripe for whatever `order` needs paid next. If Stripe can't be reached the
    order is kept, and its page has a button to try again."""
    request.session[PAYING_KEY] = order.pk
    try:
        return redirect(get_provider().start_checkout(order, order.payment_due))
    except PaymentError:
        messages.error(
            request,
            "Your order is saved, but the payment page didn't open. Please try again in a minute.",
        )
        return redirect(order)


@never_cache
@allow_model_viewer
@require_GET
def status(request, token: str):
    """The customer's page for one order. The secret token in its address is the only key."""
    order = get_object_or_404(Order.objects.prefetch_related("items"), token=token)
    # Stripe sends the customer back with ?paid=1, usually a moment before its webhook arrives.
    # This never marks anything paid; it only decides what the page says.
    paid = request.GET.get("paid", "")
    refreshes = int(paid) if paid.isascii() and paid.isdigit() else 0
    due = order.payment_due
    if request.session.get(PAYING_KEY) == order.pk and (refreshes or not due):
        if order.kind == Order.Kind.CATALOG:
            Cart(request.session).clear()
        del request.session[PAYING_KEY]
    confirming = bool(due and refreshes)
    context = {
        "order": order,
        "due": None if confirming else due,
        "confirming": confirming,
        "next_refresh": refreshes + 1 if confirming and refreshes < MAX_REFRESHES else None,
        "steps": progress(order),
    }
    if order.kind == Order.Kind.CUSTOM:
        from figurines.views import status_context  # figurines builds on this module

        context |= {"balance": order.amount_for(PaymentKind.BALANCE)}
        context |= status_context(order.custom_request)
        return render(request, "figurines/status.html", context)
    return render(request, "orders/status.html", context)


def progress(order: Order) -> list[dict]:
    """The steps of a catalog order, for the list at the top of its page."""
    steps = [Order.Status.RECEIVED, Order.Status.PRINTING, Order.Status.SHIPPED]
    reached = steps.index(order.status) if order.status in steps else -1
    return [
        {"label": step.label, "done": number <= reached, "current": number == reached}
        for number, step in enumerate(steps)
    ]


@require_POST
@rate_limit("pay", limit=30, period=3600)
def pay(request, token: str):
    order = get_object_or_404(Order, token=token)
    if order.payment_due is None:
        return redirect(order)
    return send_to_payment(request, order)

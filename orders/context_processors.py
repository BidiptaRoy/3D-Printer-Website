from .cart import SESSION_KEY


def cart(request) -> dict:
    """The number next to "Cart" in the header. Read from the session, without prices."""
    session = getattr(request, "session", {})  # an error page can come before the session does
    return {"cart_count": sum(session.get(SESSION_KEY, {}).values())}

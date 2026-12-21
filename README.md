# 3D Printer Website

A Django store for 3D-printed custom figurines and personalized goods: a catalog with Stripe
Checkout, custom figurine orders with a deposit and a 3D preview to approve, quotes for event
favors, and a staff dashboard for production.

The plan, every environment variable, the account setup and the launch checklist are in
[docs/LAUNCH_GUIDE.md](docs/LAUNCH_GUIDE.md).

## Run it locally

You need [uv](https://docs.astral.sh/uv/). No accounts or `.env` file are needed.

```
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py seed_demo       # optional: two sample products
uv run python manage.py runserver
```

The store is at <http://127.0.0.1:8000/> and the staff pages at <http://127.0.0.1:8000/staff-dev/>.

Staff pages need a password and a code from an authenticator app, locally too. At the first login, leave the code blank: a
setup page shows a QR code to scan and then 10 backup codes. Losing the phone is covered in section 5.2 of the launch guide.

To try real Stripe test payments, put `STRIPE_SECRET_KEY` (an `sk_test_…` key) in `.env`, run
`stripe listen --forward-to 127.0.0.1:8000/payments/webhooks/stripe/` with the
[Stripe CLI](https://docs.stripe.com/stripe-cli), and put the `whsec_…` secret it prints in
`STRIPE_WEBHOOK_SECRET`.

## Before every pull request

```
uv run ruff format . && uv run ruff check .
uv run python manage.py makemigrations --check --dry-run
uv run pytest -n 4
```

Tests use SQLite locally and Postgres in CI. They never call Stripe, Cloudflare, Resend or R2.

## Ground rules

- Secrets come from environment variables. A new one goes in `.env.example`, `render.yaml` and the launch guide
  (a test checks).
- A view for staff goes through `admin.site.admin_view` (or checks `admin.site.has_permission(request)`). `user.is_staff` alone
  is true for someone who only knows the password.
- The server computes every price. Nothing sent by the browser is trusted.
- Only a verified Stripe webhook marks something paid.
- Every public form that saves something has Turnstile, a honeypot and a rate limit. The buttons on an order's page
  have no Turnstile: they're protected by its secret link.
- Nothing but a person can start a print or mark a print job Printing ([print agent API](docs/PRINT_AGENT_API.md)).
- No inline scripts or styles: the Content-Security-Policy blocks them.

## Change the brand

Set `BRAND_NAME`. For the look, edit the variables at the top of `static/css/main.css`.

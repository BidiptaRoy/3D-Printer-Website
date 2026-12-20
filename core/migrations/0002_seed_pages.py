"""Placeholder text for the policy pages. Edit it in the admin under Pages."""

from django.db import migrations

DRAFT = "*Placeholder text. Replace it before launch.*\n\n"

PAGES = {
    "faq": (
        "FAQ",
        "## How does a custom figurine work?\n\n"
        "Upload one to three photos, choose a size, and pay a 50% deposit. We model it in 3D and "
        "send you a link to look at it from every side. Once you approve it, you pay the balance "
        "and we print it.\n\n"
        "## What photos work best?\n\n"
        "Clear, well-lit photos that show the whole person or pet. A front view and a side view "
        "are ideal.\n\n"
        "## Can I ask for changes?\n\n"
        "Yes, up to two rounds of changes before you approve the preview.\n\n"
        "## How long does it take?\n\n"
        "TODO: your usual turnaround.\n",
    ),
    "shipping": (
        "Shipping",
        "We ship within the United States at a flat rate, and shipping is free on larger orders. "
        "You see the cost before you pay.\n\n"
        "You'll get an email with a tracking link when your order ships.\n\n"
        "TODO: processing times, and what happens if a package is lost or damaged.\n",
    ),
    "returns": (
        "Returns",
        "## Custom figurines\n\n"
        "Custom figurines are made only for you, so they are **non-refundable once you approve "
        "the 3D preview**.\n\n"
        "TODO: what happens to the deposit if a customer cancels before approving.\n\n"
        "## Everything else\n\n"
        "TODO: the return window and who pays for return shipping.\n\n"
        "## Damaged or wrong items\n\n"
        "Contact us with a photo and we'll make it right.\n",
    ),
    "privacy": (
        "Privacy",
        "## What we collect\n\n"
        "Your name, email, shipping address and phone number if you give it, and the photos you "
        "upload for a custom order.\n\n"
        "## Your photos\n\n"
        "Photos are stored privately and used only to make your order.\n\n"
        "TODO: how long you keep photos and how to ask for their deletion.\n\n"
        "## Who helps us run the store\n\n"
        "Stripe (payments), Resend (email), Cloudflare (file storage, spam checks, anonymous "
        "visitor counts), Render and Neon (hosting), and Sentry (error reports). We never see or "
        "store your card number.\n",
    ),
    "terms": (
        "Terms",
        "## Photos you send us\n\n"
        "Only send photos you have the right to use, and that the people in them are happy for "
        "you to use.\n\n"
        "## Payment\n\n"
        "Custom orders need a 50% deposit. The balance is due after you approve the preview and "
        "before we print.\n\n"
        "TODO: liability, intellectual property, governing law.\n",
    ),
}


def seed(apps, schema_editor):
    Page = apps.get_model("core", "Page")
    for slug, (title, body) in PAGES.items():
        Page.objects.get_or_create(slug=slug, defaults={"title": title, "body": DRAFT + body})


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]

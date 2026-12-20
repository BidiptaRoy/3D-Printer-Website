import datetime

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from conftest import TURNSTILE_PASS
from core.turnstile import TOKEN_FIELD
from favors.models import QuoteRequest
from favors.names import MAX_BYTES, MAX_NAMES, read_names

NEW, THANKS = reverse("favors:new"), reverse("favors:thanks")


def form(**changes) -> dict:
    return {
        "event_date": (timezone.localdate() + datetime.timedelta(days=60)).isoformat(),
        "item_type": "keychains",
        "quantity": "80",
        "details": "Gold and white.",
        "name": "Sam Lee",
        "email": "sam@example.com",
        TOKEN_FIELD: TURNSTILE_PASS,
        **changes,
    }


def csv(content: str | bytes) -> SimpleUploadedFile:
    content = content.encode() if isinstance(content, str) else content
    return SimpleUploadedFile("names.csv", content, content_type="text/csv")


@pytest.mark.django_db
def test_a_request_is_saved_and_emailed_to_the_owner_only(
    client, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(NEW, form(names_file=csv("Name\nAna\nBo\n")))

    assert response.url == THANKS
    assert client.get(THANKS).status_code == 200
    quote = QuoteRequest.objects.get()
    assert (quote.status, quote.quantity, quote.names) == ("new", 80, ["Ana", "Bo"])
    [message] = mail.outbox
    assert message.to == ["owner@example.com"]
    assert "80 keychains" in message.subject
    assert "sam@example.com" in message.body
    assert "Names attached: 2" in message.body


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"event_date": "2020-01-01"}, "event_date"),
        ({"event_date": ""}, "event_date"),
        ({"quantity": "0"}, "quantity"),
        ({"quantity": "10001"}, "quantity"),
        ({"item_type": "houses"}, "item_type"),
        ({"email": "nope"}, "email"),
        ({"names_file": csv("\n\n")}, "names_file"),
        ({TOKEN_FIELD: "wrong"}, "__all__"),
        ({"hp_reference": "I am a bot"}, "__all__"),
    ],
)
def test_bad_details_and_bots_save_nothing(client, changes, field):
    response = client.post(NEW, form(**changes))

    assert field in response.context["form"].errors
    assert not QuoteRequest.objects.exists()


@pytest.mark.django_db
def test_requests_are_rate_limited(client):
    statuses = [client.post(NEW, {}).status_code for _ in range(11)]

    assert statuses == [200] * 10 + [429]


@pytest.mark.django_db
def test_staff_see_the_names(admin_client):
    quote = QuoteRequest.objects.create(
        name="Sam",
        email="sam@example.com",
        event_date="2030-01-01",
        item_type="other",
        quantity=5,
        names=["Ana", "<b>Bo</b>"],
    )

    url = reverse("admin:favors_quoterequest_change", args=[quote.pk])
    content = admin_client.get(url).content.decode()

    assert "Ana" in content
    assert "&lt;b&gt;Bo&lt;/b&gt;" in content


@pytest.mark.parametrize(
    ("content", "names"),
    [
        ("Ana\nBo\n\n  Cy  \n", ["Ana", "Bo", "Cy"]),
        ("First name,Last name,Table\nAna,Silva,4\nBo,,2\n", ["Ana Silva", "Bo"]),
        ("Table,Guest Name\n4,Ana\n2\n", ["Ana"]),  # a short row has no name
        ("Ana,Silva\nBo,Li\n", ["Ana Silva", "Bo Li"]),
        ('"Silva, Ana"\n', ["Silva, Ana"]),
        ("\ufeffName\r\nZoë\r\n", ["Zoë"]),  # Excel's "CSV UTF-8"
        ("Name\nZoë\n".encode("cp1252"), ["Zoë"]),  # Excel's plain "CSV"
    ],
)
def test_reading_names(content, names):
    assert read_names(csv(content)) == names


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("", "any names"),
        ("Name\n", "any names"),
        (b"PK\x03\x04\x00\x00", "isn't a CSV"),  # a renamed Excel workbook
        ("x" * 101, "one name on each row"),
        ("Ana\n" * (MAX_NAMES + 1), "more than"),
        ("x" * (MAX_BYTES + 1), "over 200 KB"),
    ],
)
def test_files_that_arent_a_list_of_names_are_refused(content, message):
    with pytest.raises(ValidationError, match=message):
        read_names(csv(content))

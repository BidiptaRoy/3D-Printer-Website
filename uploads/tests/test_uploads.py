"""Direct uploads, against R2Storage with a fake R2 behind a real boto3 client (so the presigned
URLs are real), and against the local stand-in used in development."""

import io
import struct
import time
from urllib.parse import parse_qs, urlsplit

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError
from django.core.exceptions import ValidationError
from django.core.files.storage import storages
from django.test import Client
from django.urls import reverse

from uploads.forms import UploadField
from uploads.kinds import KINDS, looks_right
from uploads.services import check_upload, start_upload
from uploads.storage import R2Storage
from uploads.views import PUBLIC_UPLOADS_PER_HOUR

PRESIGN = reverse("uploads:presign")
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 300
GLB = b"glTF" + struct.pack("<II", 2, 312) + b"\x00" * 300
PHOTO = KINDS["photo"]


class FakeR2:
    """Just enough of R2, in memory. URLs are signed by a real client, offline."""

    def __init__(self):
        self.objects = {}
        self.real = boto3.client(
            "s3",
            endpoint_url="https://accountid.r2.cloudflarestorage.com",
            aws_access_key_id="key",
            aws_secret_access_key="secret",
            region_name="auto",
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        self.generate_presigned_url = self.real.generate_presigned_url

    def browser_put(self, url, headers, body):
        """What R2 does with a presigned PUT: the signed size and type must match."""
        parts = urlsplit(url)
        signed = parse_qs(parts.query)["X-Amz-SignedHeaders"][0].split(";")
        assert {"content-length", "content-type"} <= set(signed)
        _, bucket, key = parts.path.split("/", 2)
        self.objects[bucket, key] = {"Body": body, "ContentType": headers["Content-Type"]}

    def _get(self, bucket, key, operation):
        if (bucket, key) not in self.objects:
            raise ClientError(
                {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, operation
            )
        return self.objects[bucket, key]

    def head_object(self, Bucket, Key):
        return {"ContentLength": len(self._get(Bucket, Key, "HeadObject")["Body"])}

    def get_object(self, Bucket, Key, Range):
        start, end = Range.removeprefix("bytes=").split("-")
        body = self._get(Bucket, Key, "GetObject")["Body"][int(start) : int(end) + 1]
        return {"Body": io.BytesIO(body)}

    def copy_object(self, Bucket, Key, CopySource, MetadataDirective, **metadata):
        source = self._get(CopySource["Bucket"], CopySource["Key"], "CopyObject")
        self.objects[Bucket, Key] = {"Body": source["Body"], **metadata}


@pytest.fixture
def r2(settings, monkeypatch):
    fake = FakeR2()
    monkeypatch.setattr(R2Storage, "client", fake)
    common = {"access_key": "key", "secret_key": "secret"}
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {
            "BACKEND": "uploads.storage.R2Storage",
            "OPTIONS": {
                **common,
                "bucket_name": "pub",
                "object_parameters": {"CacheControl": "public, max-age=31536000, immutable"},
            },
        },
        "private": {
            "BACKEND": "uploads.storage.R2Storage",
            "OPTIONS": {**common, "bucket_name": "priv"},
        },
    }
    return fake


def ask(client, kind="photo", filename="me.jpg", size=304):
    return client.post(PRESIGN, {"kind": kind, "filename": filename, "size": size})


def sent(r2, kind=PHOTO, filename="me.jpg", body=JPEG) -> str:
    """Upload `body` the way a browser does, and return the token."""
    upload, token = start_upload(kind, filename, len(body))
    r2.browser_put(upload.url, upload.headers, body)
    return token


# ---------- Asking for a URL ----------


@pytest.mark.django_db
def test_a_customer_can_upload_a_photo_straight_to_the_private_bucket(client, r2):
    answer = ask(client).json()

    url = urlsplit(answer["url"])
    assert url.netloc == "accountid.r2.cloudflarestorage.com"
    assert url.path.startswith("/priv/incoming/")
    assert url.path.endswith(".jpg")
    assert "me" not in url.path  # the customer's file name isn't kept
    assert answer["headers"] == {"Content-Type": "image/jpeg"}
    assert r2.objects == {}  # nothing went through this server


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"filename": "me.gif"}, "file types: jpg, png, webp"),
        ({"filename": "me.svg"}, "file types"),
        ({"filename": "model.stl"}, "file types"),
        ({"filename": ""}, "file types"),
        ({"size": 10 * 1024 * 1024 + 1}, "over 10 MB"),
        ({"size": 0}, "empty"),
        ({"size": "big"}, "size"),
        ({"size": "-1"}, "size"),
    ],
)
def test_wrong_types_and_sizes_are_refused(client, r2, overrides, message):
    response = ask(client, **overrides)

    assert response.status_code == 400
    assert message in response.json()["error"]


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["print-file", "preview", "product-photo", "product-model"])
def test_customers_cannot_use_staff_uploads(client, r2, kind):
    assert ask(client, kind=kind).status_code == 403


@pytest.mark.django_db
def test_unknown_kinds_are_refused(admin_client, r2):
    assert ask(admin_client, kind="nope").status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("kind", "filename", "bucket"),
    [
        ("print-file", "a.STL", "priv"),
        ("print-file", "a.3mf", "priv"),
        ("preview", "a.glb", "priv"),
        ("product-model", "a.glb", "pub"),
    ],
)
def test_staff_can_upload_models_up_to_50_mb(admin_client, r2, kind, filename, bucket):
    limit = 50 * 1024 * 1024

    allowed = ask(admin_client, kind=kind, filename=filename, size=limit)

    assert urlsplit(allowed.json()["url"]).path.startswith(f"/{bucket}/incoming/")
    assert ask(admin_client, kind=kind, filename=filename, size=limit + 1).status_code == 400


@pytest.mark.django_db
def test_customers_are_rate_limited_and_staff_are_not(client, admin_user, r2):
    codes = [ask(client).status_code for _ in range(PUBLIC_UPLOADS_PER_HOUR + 1)]

    assert codes == [200] * PUBLIC_UPLOADS_PER_HOUR + [429]
    client.force_login(admin_user)
    assert ask(client).status_code == 200


@pytest.mark.django_db
def test_presigning_needs_the_csrf_token():
    assert ask(Client(enforce_csrf_checks=True)).status_code == 403


# ---------- Checking and keeping the file ----------


def test_a_finished_upload_is_copied_to_a_permanent_private_key(r2):
    key = check_upload(sent(r2), PHOTO).keep()

    assert key.startswith("customer-photos/") and key.endswith(".jpg")
    assert r2.objects["priv", key] == {"Body": JPEG, "ContentType": "image/jpeg"}


def test_public_product_files_get_a_long_cache_lifetime(r2):
    kind = KINDS["product-model"]

    key = check_upload(sent(r2, kind, "model.glb", GLB), kind).keep()

    assert r2.objects["pub", key]["CacheControl"] == "public, max-age=31536000, immutable"
    assert r2.objects["pub", key]["ContentType"] == "model/gltf-binary"


def test_changing_the_incoming_file_later_doesnt_change_the_kept_one(r2):
    # The presigned URL still works for a few minutes after the form was accepted.
    upload, token = start_upload(PHOTO, "me.jpg", len(JPEG))
    r2.browser_put(upload.url, upload.headers, JPEG)
    key = check_upload(token, PHOTO).keep()

    r2.browser_put(upload.url, upload.headers, b"something else")

    assert r2.objects["priv", key]["Body"] == JPEG


def refusal(token, kind=PHOTO) -> str:
    with pytest.raises(ValidationError) as caught:
        check_upload(token, kind)
    return caught.value.messages[0]


def test_an_upload_that_never_arrived_is_refused(r2):
    _, token = start_upload(PHOTO, "me.jpg", len(JPEG))

    assert "didn't finish" in refusal(token)


def test_a_file_of_another_size_is_refused(r2):
    upload, token = start_upload(PHOTO, "me.jpg", len(JPEG))
    r2.browser_put(upload.url, upload.headers, JPEG * 2)

    assert "cut short" in refusal(token)


def test_a_file_that_isnt_what_its_name_says_is_refused(r2):
    page = b"<html><script>alert(1)</script></html>" + b" " * 300

    assert "isn't a valid jpg" in refusal(sent(r2, body=page))


def test_made_up_changed_and_old_tokens_are_refused(r2, monkeypatch):
    token = sent(r2)
    assert "expired" in refusal("customer-photos/someone-elses.jpg")
    assert "expired" in refusal(token[:-1] + ("A" if token[-1] != "A" else "B"))

    now = time.time()
    monkeypatch.setattr("time.time", lambda: now + 21 * 60 * 60)
    assert "expired" in refusal(token)


def test_a_token_for_one_kind_cannot_be_used_for_another(r2):
    assert "can't be used here" in refusal(sent(r2), KINDS["product-photo"])


@pytest.mark.parametrize(
    ("extension", "start", "size", "ok"),
    [
        (".png", b"\x89PNG\r\n\x1a\n", 100, True),
        (".webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ", 100, True),
        (".webp", b"RIFF\x00\x00\x00\x00WAVEfmt ", 100, False),
        (".glb", GLB, 312, True),
        (".glb", b'{"asset": {"version": "2.0"}}', 312, False),
        (".3mf", b"PK\x03\x04", 100, True),
        (".stl", b"solid cube\n facet normal", 900, True),
        (".stl", b"\x00" * 80 + struct.pack("<I", 12), 84 + 50 * 12, True),
        (".stl", b"\x00" * 80 + struct.pack("<I", 12), 5000, False),
        (".exe", b"MZ", 100, False),
    ],
)
def test_file_signatures(extension, start, size, ok):
    assert looks_right(extension, start, size) is ok


# ---------- The form field ----------


def test_the_field_returns_checked_uploads(r2):
    field = UploadField("photo", max_files=3)
    token = sent(r2)

    uploads = field.clean([token, sent(r2), token])  # the same one twice counts once

    assert len(uploads) == 2
    assert all(upload.key.startswith("incoming/") for upload in uploads)


def test_the_field_limits_how_many_and_can_be_optional(r2):
    with pytest.raises(ValidationError, match="at most 3"):
        UploadField("photo", max_files=3).clean(["a", "b", "c", "d"])
    with pytest.raises(ValidationError, match="add a file"):
        UploadField("photo", max_files=3).clean([])
    assert UploadField("photo", max_files=3, required=False).clean([]) == []
    assert UploadField("preview", required=False).clean([""]) is None


def test_the_widget_keeps_finished_uploads_when_the_form_comes_back():
    html = UploadField("photo", max_files=3).widget.render("photos", ["token-1"], {"id": "x"})

    assert 'name="photos" value="token-1"' in html
    assert 'data-max-bytes="10485760"' in html
    # The admin renumbers the names of a row it adds; upload.js takes the field's name from here.
    assert '<input type="file" name="photos"' in html


# ---------- The local stand-in for R2 ----------


@pytest.mark.django_db
def test_the_same_flow_works_locally_without_an_account(client):
    answer = ask(client).json()

    refused = client.put(answer["url"], JPEG, content_type="text/html")
    accepted = client.put(answer["url"], JPEG, content_type=answer["headers"]["Content-Type"])
    key = check_upload(answer["token"], PHOTO).keep()

    assert (refused.status_code, accepted.status_code) == (403, 200)
    shown = client.get(storages["private"].url(key))
    assert b"".join(shown.streaming_content) == JPEG
    saved = client.get(storages["private"].download_url(key, "photo.jpg"))
    assert saved["Content-Disposition"] == 'attachment; filename="photo.jpg"'


@pytest.mark.django_db
def test_local_private_files_need_a_signed_link(client):
    assert client.get("/uploads/local/get/customer-photos/").status_code == 404

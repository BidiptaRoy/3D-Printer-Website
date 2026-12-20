"""Uploads that go from the browser straight to storage.

1. `start_upload()` checks the name and size, and returns a presigned URL and a signed token.
2. The browser PUTs the file to that URL. It lands under `incoming/`.
3. The form posts the token. `check_upload()` verifies the token and looks at the stored file.
4. `PendingUpload.keep()` copies the file to its permanent key, which is what the database stores.

Keeping a copy matters twice: a bucket rule can delete everything left under `incoming/`, and the
presigned URL, which still works for a few minutes, can't replace a file that was already checked.
"""

import uuid
from dataclasses import dataclass
from pathlib import PurePosixPath

from django.core import signing
from django.core.exceptions import ValidationError
from django.core.files.storage import storages

from .kinds import MB, UploadKind, looks_right
from .storage import PresignedUpload

INCOMING = "incoming"
SALT = "uploads.token"
# Shorter than the bucket's one-day rule for `incoming/`.
TOKEN_MAX_AGE = 20 * 60 * 60


@dataclass(frozen=True)
class PendingUpload:
    """A checked file that's still under `incoming/`."""

    kind: UploadKind
    key: str

    def keep(self) -> str:
        """Copy the file to its permanent place and return the key to save on a FileField."""
        extension = PurePosixPath(self.key).suffix
        kept = f"{self.kind.folder}/{uuid.uuid4().hex}{extension}"
        storages[self.kind.storage].copy(self.key, kept, self.kind.types[extension])
        return kept


def start_upload(kind: UploadKind, filename: str, size: int) -> tuple[PresignedUpload, str]:
    """(where to send the file, the token to post with the form). Raises ValidationError."""
    content_type = kind.content_type(filename)
    if content_type is None:
        raise ValidationError(f"Use one of these file types: {kind.extensions}.")
    if size <= 0:
        raise ValidationError("This file is empty.")
    if size > kind.max_bytes:
        raise ValidationError(f"This file is over {kind.max_bytes // MB} MB.")
    # Only the extension of the original file name is kept.
    key = f"{INCOMING}/{uuid.uuid4().hex}{PurePosixPath(filename).suffix.lower()}"
    upload = storages[kind.storage].presign_upload(key, content_type, size)
    return upload, signing.dumps({"kind": kind.name, "key": key, "size": size}, salt=SALT)


def check_upload(token: str, kind: UploadKind) -> PendingUpload:
    """The uploaded file behind `token`, once it's really there and is what it claims to be."""
    try:
        claims = signing.loads(token, salt=SALT, max_age=TOKEN_MAX_AGE)
    except signing.BadSignature as error:  # also an expired one
        raise ValidationError("An upload has expired. Please add the file again.") from error
    if claims["kind"] != kind.name:
        raise ValidationError("That file can't be used here. Please add it again.")

    key, storage = claims["key"], storages[kind.storage]
    stored = storage.stat(key)
    if stored is None:
        raise ValidationError("An upload didn't finish. Please add the file again.")
    if stored.size != claims["size"]:  # the signed URL enforces this too
        raise ValidationError("An upload was cut short. Please add the file again.")
    extension = PurePosixPath(key).suffix
    if not looks_right(extension, storage.read_start(key, 256), stored.size):
        raise ValidationError(f"A file isn't a valid {extension.lstrip('.')} file.")
    return PendingUpload(kind, key)

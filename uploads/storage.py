"""File storage that browsers can upload to directly.

`R2Storage` is Cloudflare R2 (production). `LocalStorage` keeps files on disk and stands in for it
in development and tests, so the same upload code runs without an account. Both add to Django's
storage API the few things direct uploads need.
"""

from dataclasses import dataclass, field
from pathlib import Path

from botocore.exceptions import ClientError
from django.core import signing
from django.core.files.storage import FileSystemStorage, storages
from django.urls import reverse
from django.utils.functional import LazyObject
from storages.backends.s3 import S3Storage

UPLOAD_SECONDS = 15 * 60  # how long a browser has to start its upload
LOCAL_SALT = "uploads.local"


class PrivateFiles(LazyObject):
    """STORAGES["private"], looked up on first use like Django's own `default_storage`."""

    def _setup(self):
        self._wrapped = storages["private"]


private_files = PrivateFiles()


def private_storage():
    """Customer photos and model files. Give it to a FileField uncalled, `storage=private_storage`,
    so migrations don't depend on the environment."""
    return private_files


@dataclass(frozen=True)
class PresignedUpload:
    """What a client needs to send a file: PUT the bytes to `url` with exactly these headers."""

    url: str
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class StoredFile:
    size: int


class R2Storage(S3Storage):
    @property
    def client(self):
        return self.connection.meta.client

    def presign_upload(self, key: str, content_type: str, size: int) -> PresignedUpload:
        """The type and the exact size are part of the signature, so R2 refuses anything else."""
        url = self.client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.bucket_name,
                "Key": key,
                "ContentType": content_type,
                "ContentLength": size,
            },
            ExpiresIn=UPLOAD_SECONDS,
        )
        return PresignedUpload(url, {"Content-Type": content_type})

    def stat(self, key: str) -> StoredFile | None:
        try:
            found = self.client.head_object(Bucket=self.bucket_name, Key=key)
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                return None
            raise
        return StoredFile(found["ContentLength"])

    def read_start(self, key: str, length: int) -> bytes:
        """The first bytes only: the file itself never passes through this server."""
        found = self.client.get_object(
            Bucket=self.bucket_name, Key=key, Range=f"bytes=0-{length - 1}"
        )
        return found["Body"].read()

    def copy(self, key: str, new_key: str, content_type: str) -> None:
        """Copied inside R2."""
        self.client.copy_object(
            Bucket=self.bucket_name,
            Key=new_key,
            CopySource={"Bucket": self.bucket_name, "Key": key},
            MetadataDirective="REPLACE",
            ContentType=content_type,
            **self.object_parameters,
        )

    def download_url(self, key: str, filename: str) -> str:
        """A short-lived link that saves the file as `filename` instead of opening it."""
        disposition = f'attachment; filename="{filename}"'
        return self.url(key, parameters={"ResponseContentDisposition": disposition})


class LocalStorage(FileSystemStorage):
    """Development only: files on disk, with uploads and private links served by uploads/views.py.

    `alias` is the storage's name in STORAGES.
    """

    def __init__(self, alias: str, **options):
        super().__init__(**options)
        self.alias = alias

    def _signed(self, view: str, **what) -> str:
        token = signing.dumps({"alias": self.alias, **what}, salt=LOCAL_SALT)
        return reverse(f"uploads:{view}", args=[token])

    def presign_upload(self, key: str, content_type: str, size: int) -> PresignedUpload:
        url = self._signed("local_put", key=key, type=content_type, size=size)
        return PresignedUpload(url, {"Content-Type": content_type})

    def stat(self, key: str) -> StoredFile | None:
        return StoredFile(self.size(key)) if self.exists(key) else None

    def read_start(self, key: str, length: int) -> bytes:
        with self.open(key) as file:
            return file.read(length)

    def write(self, key: str, body: bytes) -> None:
        path = Path(self.path(key))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)

    def copy(self, key: str, new_key: str, content_type: str) -> None:
        self.write(new_key, Path(self.path(key)).read_bytes())

    def url(self, name: str | None) -> str:
        if self.alias == "default":
            return super().url(name)
        return self._signed("local_get", key=name)

    def download_url(self, key: str, filename: str) -> str:
        return self._signed("local_get", key=key, filename=filename)

import io
from urllib.parse import parse_qs, urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from uploads.kinds import KINDS
from uploads.services import start_upload


def send_file(client, kind: str, filename: str, body: bytes) -> str:
    """Upload a file the way the browser does. Returns the token the form posts."""
    upload, token = start_upload(KINDS[kind], filename, len(body))
    response = client.put(upload.url, body, content_type=upload.headers["Content-Type"])
    assert response.status_code == 200
    return token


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

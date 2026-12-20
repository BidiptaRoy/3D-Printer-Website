from uploads.kinds import KINDS
from uploads.services import start_upload


def send_file(client, kind: str, filename: str, body: bytes) -> str:
    """Upload a file the way the browser does. Returns the token the form posts."""
    upload, token = start_upload(KINDS[kind], filename, len(body))
    response = client.put(upload.url, body, content_type=upload.headers["Content-Type"])
    assert response.status_code == 200
    return token

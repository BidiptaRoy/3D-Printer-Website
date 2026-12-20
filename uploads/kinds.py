"""What can be uploaded: which file types, how big, where it's kept, and who may upload it."""

from dataclasses import dataclass
from pathlib import PurePosixPath

MB = 1024 * 1024

PHOTOS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
PRINT_FILES = {".stl": "model/stl", ".3mf": "model/3mf"}
PREVIEWS = {".glb": "model/gltf-binary"}
SLICED = {".gcode": "text/x.gcode"}


@dataclass(frozen=True)
class UploadKind:
    name: str
    # STORAGES alias: "default" is the public bucket, "private" the private one.
    storage: str
    folder: str
    types: dict[str, str]  # extension → content type
    max_bytes: int
    staff_only: bool = True

    def content_type(self, filename: str) -> str | None:
        """The type to store the file as, or None if it isn't allowed. Decided by the extension:
        browsers have no agreed type for .stl, .3mf or .glb."""
        return self.types.get(PurePosixPath(filename).suffix.lower())

    @property
    def extensions(self) -> str:
        return ", ".join(sorted(ext.lstrip(".") for ext in self.types if ext != ".jpeg"))

    @property
    def accept(self) -> str:
        """For <input accept>. The image types make an iPhone send a JPEG instead of a HEIC."""
        images = {t for t in self.types.values() if t.startswith("image/")}
        return ",".join([*self.types, *sorted(images)])


KINDS = {
    kind.name: kind
    for kind in (
        UploadKind("photo", "private", "customer-photos", PHOTOS, 10 * MB, staff_only=False),
        UploadKind("print-file", "private", "print-files", PRINT_FILES, 50 * MB),
        UploadKind("preview", "private", "previews", PREVIEWS, 50 * MB),
        UploadKind("gcode", "private", "gcode", SLICED, 200 * MB),  # from the print agent
        UploadKind("product-photo", "default", "products", PHOTOS, 10 * MB),
        UploadKind("product-model", "default", "products/3d", PREVIEWS, 50 * MB),
    )
}


def looks_right(extension: str, start: bytes, size: int) -> bool:
    """Does the file begin like its extension says? `start` is at least its first 84 bytes."""
    if extension in (".jpg", ".jpeg"):
        return start.startswith(b"\xff\xd8\xff")
    if extension == ".png":
        return start.startswith(b"\x89PNG\r\n\x1a\n")
    if extension == ".webp":
        return start.startswith(b"RIFF") and start[8:12] == b"WEBP"
    if extension == ".glb":
        return start.startswith(b"glTF") and int.from_bytes(start[4:8], "little") == 2
    if extension == ".3mf":  # a zip
        return start.startswith(b"PK\x03\x04")
    if extension == ".gcode":  # plain text
        return b"\0" not in start
    if extension == ".stl":
        # Text STLs start with "solid". Binary ones have no signature, but their size follows
        # from the triangle count at byte 80.
        triangles = int.from_bytes(start[80:84], "little")
        return start.lstrip().startswith(b"solid") or size == 84 + 50 * triangles
    return False

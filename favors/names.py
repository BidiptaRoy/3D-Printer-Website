"""Reads the list of names a customer can attach. It's small, so it goes through the server and is
kept in the database, not in storage."""

import csv
import io

from django.core.exceptions import ValidationError

MAX_BYTES = 200 * 1024
MAX_NAMES = 2000
MAX_LENGTH = 100


def read_names(file) -> list[str]:
    """One name per row. With a header such as "First name, Last name, Table", only the name
    columns are used; without one, the whole row is the name."""
    if file.size > MAX_BYTES:
        raise ValidationError(f"This file is over {MAX_BYTES // 1024} KB.")
    rows = [
        cells
        for row in csv.reader(io.StringIO(_text(file.read())))
        if any(cells := [cell.strip() for cell in row])
    ]
    columns = [i for i, cell in enumerate(rows[0]) if "name" in cell.lower()] if rows else []
    if columns:
        rows = [[row[i] for i in columns if i < len(row)] for row in rows[1:]]

    names = [name for row in rows if (name := " ".join(cell for cell in row if cell))]
    if not names:
        raise ValidationError("We couldn't find any names in this file.")
    if len(names) > MAX_NAMES:
        raise ValidationError(f"This file has more than {MAX_NAMES} names.")
    if any(len(name) > MAX_LENGTH for name in names):
        raise ValidationError("This doesn't look like a list of names: put one name on each row.")
    return names


def _text(content: bytes) -> str:
    """Excel saves CSVs as UTF-8 or as Windows-1252, depending on the menu item."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\0" not in text:
            return text
    raise ValidationError("This isn't a CSV file. In Excel, use Save As and choose CSV.")

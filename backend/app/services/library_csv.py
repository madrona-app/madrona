"""CSV cells the Library app writes and reads.

A spreadsheet opening a CSV file takes a cell starting =, +, -, @, a tab or
a carriage return for a formula, so text from a record or a patron could run
as one on a librarian's machine. Such a cell is written with a ' before it,
which spreadsheets show as text, and that ' is taken off when the file is
read back (services/library_patron_load.py).

Reading a loaded file (patrons, copies, loans): ``read_text`` (UTF-8, a
byte-order mark or not, within a size), ``delimiter`` (commas, semicolons
or tabs, as the header row has most of), ``header_key`` (a column's name
whatever its case, spaces, underscores, hyphens and points), ``day``
(YYYY-MM-DD) and ``moment`` (a day with a time of day or without).
``read_sheet`` does all of it for a load whose columns are plain cells
(copies, loans).
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, time
from typing import Any

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
# Spreadsheets read a CSV file as UTF-8 only when it starts with this.
BOM = "\ufeff"


def escape(value: str) -> str:
    """``value`` as a cell no spreadsheet takes for a formula."""
    if value and value[0] in FORMULA_STARTS:
        return "'" + value
    return value


def unescape(cell: str) -> str:
    """A cell as typed: trimmed, and without the ' written before a formula."""
    cell = cell.strip()
    if len(cell) > 1 and cell[0] == "'" and cell[1] in FORMULA_STARTS:
        return cell[1:]
    return cell


class FileRefused(ValueError):
    """A file that can't be read as such a CSV at all."""


def read_text(data: bytes, max_bytes: int) -> str:
    if len(data) > max_bytes:
        raise FileRefused(f"The file is larger than {max_bytes // (1024 * 1024)} MB: load it in parts.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FileRefused(
            "The file isn't UTF-8 text. Save it from the spreadsheet as “CSV UTF-8” and load it again."
        ) from None


def read_rows(reader: Any, refused: type[Exception] | None = None) -> Iterator[list[str]]:
    """``reader``'s rows (a ``csv.reader``). A line the csv module can't read
    is refused as ``refused`` (``FileRefused`` by default), saying where,
    rather than escaping as ``csv.Error``. The commonest cause is a quotation
    mark never closed, which runs the rest of the file into one cell."""
    refused = refused or FileRefused
    while True:
        line = reader.line_num + 1  # where the next row starts
        try:
            cells = next(reader)
        except StopIteration:
            return
        except csv.Error as exc:
            if "field larger than field limit" in str(exc):
                raise refused(
                    f"From line {line}, a cell runs on for more than {csv.field_size_limit():,} characters: "
                    "a quotation mark there is probably never closed."
                ) from None
            raise refused(f"Line {line} can't be read as CSV: {exc}.") from None
        yield cells


def delimiter(first_line: str) -> str:
    counts = {d: first_line.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ","


def header_key(header: str) -> str:
    return re.sub(r"[\s_\-.]+", "", header.strip().lower())


_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def day(value: str) -> date | None:
    """A YYYY-MM-DD date, or None."""
    if not _DAY.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


_MOMENT = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?$")


def moment(value: str) -> tuple[date, time | None] | None:
    """A YYYY-MM-DD date, and the time of day when one follows it (HH:MM or
    HH:MM:SS, after a space or a T, as spreadsheets and other systems write
    them), or None."""
    found = _MOMENT.match(value)
    if not found:
        return None
    on = day(found.group(1))
    if on is None:
        return None
    if found.group(2) is None:
        return on, None
    hour, minute, second = int(found.group(2)), int(found.group(3)), int(found.group(4) or 0)
    if hour > 23 or minute > 59 or second > 59:
        return None
    return on, time(hour, minute, second)


@dataclass
class Sheet:
    """A loaded file read: the fields its header names, the columns it has
    that none are, and its rows, each with the line it starts on and its
    cells by field (as typed: ``unescape``)."""

    fields: set[str] = field(default_factory=set)
    ignored: list[str] = field(default_factory=list)
    rows: list[tuple[int, dict[str, str]]] = field(default_factory=list)
    # Lines that can't be read as a row, and why.
    problems: list[tuple[int, str]] = field(default_factory=list)


def read_sheet(data: bytes, *, max_bytes: int, max_rows: int, known: dict[str, str], labels: dict[str, str],
               noun: str) -> Sheet:
    """``data`` read as a CSV file whose first line names the columns:
    ``known`` maps each name it reads (``header_key``) to a field, and
    ``labels`` names the fields. Empty rows are skipped; more than
    ``max_rows`` rows of ``noun`` are refused."""
    text = read_text(data, max_bytes)
    lines = text.splitlines()
    if not lines or not lines[0].strip():
        raise FileRefused("The file is empty: its first line should name the columns.")
    reader = csv.reader(io.StringIO(text), delimiter=delimiter(lines[0]))
    rows = read_rows(reader)
    header = next(rows)
    sheet = Sheet()
    columns: dict[int, str] = {}
    for index, name in enumerate(header):
        key = header_key(name)
        if not key:
            continue
        known_as = known.get(key)
        if known_as is None:
            sheet.ignored.append(name.strip())
        elif known_as in sheet.fields:
            raise FileRefused(f"Two columns are the {labels[known_as].lower()}: keep one and load it again.")
        else:
            columns[index] = known_as
            sheet.fields.add(known_as)
    ended = reader.line_num
    for cells in rows:
        # Where the row starts: a quoted cell may run over several lines.
        line, ended = ended + 1, reader.line_num
        if not any(c.strip() for c in cells):
            continue
        if len(sheet.rows) + len(sheet.problems) >= max_rows:
            raise FileRefused(f"The file has more than {max_rows:,} {noun}: load it in parts.")
        if len(cells) > len(header) and any(c.strip() for c in cells[len(header):]):
            sheet.problems.append((line, "This line has more cells than the first line has columns."))
            continue
        sheet.rows.append((line, {name: unescape(cells[i]) for i, name in columns.items() if i < len(cells)}))
    return sheet

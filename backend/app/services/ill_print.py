"""What interlibrary loan prints, as PDFs: the list of what to find on the
shelves (``pick_list``), straps that go round what is sent (``straps``), and
address labels for parcels (``labels``).

A strap says whose a thing is and who it is for, with its request's number as
a barcode ("ILL123"); the list of requests opens the one that is scanned.
Straps are cut from a sheet three along. They name the reader only when their
own library prints them to keep things on its shelf.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date

from app.models import IllLibrary
from app.services import library_labels
from app.services.library_call_numbers import shelf_key
from app.services.library_labels import MM, PAGES, Layout, LabelsRefused

KINDS = ("list", "straps", "labels")
MAX_REQUESTS = 300
STRAPS = 3

# Sheets of labels big enough for an address: in inches on Letter, mm on A4.
SHEETS = {
    layout.key: layout for layout in (
        Layout("avery-5163", "Avery 5163 and alike: 10 a sheet, 2 by 4 in (Letter)", "letter",
               2, 5, 101.6, 50.8, 12.7, 3.96875, 106.3625, 50.8),
        Layout("avery-5164", "Avery 5164 and alike: 6 a sheet, 3⅓ by 4 in (Letter)", "letter",
               2, 3, 101.6, 84.667, 12.7, 3.96875, 106.3625, 84.667),
        library_labels.LAYOUTS["avery-5160"],
        Layout("avery-l7163", "Avery L7163 and alike: 14 a sheet, 99.1 by 38.1 mm (A4)", "a4",
               2, 7, 99.1, 38.1, 15.15, 4.65, 101.6, 38.1),
        Layout("avery-l7165", "Avery L7165 and alike: 8 a sheet, 99.1 by 67.7 mm (A4)", "a4",
               2, 4, 99.1, 67.7, 13.1, 4.65, 101.6, 67.7),
    )
}


@dataclass(frozen=True)
class Place:
    """Where a library is."""
    name: str
    code: str
    street: str | None = None
    town: str | None = None
    courier_stop: str | None = None
    note: str | None = None

    @property
    def lines(self) -> list[str]:
        return [x for x in (self.street, self.town) if x]

    @property
    def courier(self) -> str | None:
        return f"Courier stop {self.courier_stop}" if self.courier_stop else None


def place_of(library: IllLibrary) -> Place:
    town = ", ".join(x for x in (library.city, library.state) if x)
    return Place(library.name, library.code, library.street, " ".join(x for x in (town, library.postal_code) if x),
                 library.courier_stop, library.delivery_note)


@dataclass(frozen=True)
class Slip:
    """What there is to say of a request."""
    number: int
    title: str
    borrower: Place
    lender: Place
    author: str | None = None
    format: str | None = None
    call_number: str | None = None
    location: str | None = None
    due_on: date | None = None
    respond_by: date | None = None
    # From the library that asked.
    note: str | None = None
    # It is going back.
    back: bool = False
    # Whose it is to collect, if that is to be said.
    reader: str | None = None

    @property
    def code(self) -> str:
        return f"ILL{self.number}"

    @property
    def to(self) -> Place:
        return self.lender if self.back else self.borrower

    @property
    def sender(self) -> Place:
        return self.borrower if self.back else self.lender


def _day(value: date) -> str:
    return f"{value:%b} {value.day}, {value.year}"


def _canvas(buffer: io.BytesIO, size: tuple[float, float], title: str):
    from reportlab.pdfgen.canvas import Canvas

    canvas = Canvas(buffer, pagesize=size, pageCompression=1)
    canvas.setTitle(title)
    return canvas


def _write(canvas, text: str | None, x: float, y: float, width: float, *, size: float = 9, bold: bool = False,
           most: int = 1) -> float:
    """``text`` from ``y`` down, in at most so many lines; where the next goes."""
    from reportlab.lib.utils import simpleSplit

    if not text:
        return y
    font = "Helvetica-Bold" if bold else "Helvetica"
    lines = simpleSplit(text, font, size, width)
    if len(lines) > most:
        lines = [*lines[:most - 1], " ".join(lines[most - 1:])]
    canvas.setFont(font, size)
    for line in lines:
        y -= size * 1.2
        canvas.drawString(x, y, library_labels._fit(canvas, line, font, size, width))
    return y


def _bars(canvas, text: str, x: float, y: float, width: float, height: float) -> None:
    """``text`` as a barcode, as wide as it goes, with a scanner's clear space
    at each end."""
    from reportlab.graphics.barcode import code128

    modules = code128.Code128(text, barWidth=1, quiet=0).width
    bar = min(width / (modules + 2 * library_labels.QUIET), library_labels.MAX_BAR * MM)
    code128.Code128(text, barWidth=bar, barHeight=height, quiet=0).drawOn(canvas, x + library_labels.QUIET * bar, y)


# ---------------------------------------------------------------------------
# Straps
# ---------------------------------------------------------------------------

def _address(canvas, label: str, at: Place, x: float, y: float, width: float, size: float) -> float:
    y = _write(canvas, label, x, y, width, size=8)
    y = _write(canvas, at.name, x, y, width, size=size, bold=True, most=2)
    y = _write(canvas, at.courier, x, y - 2, width, size=size - 2, bold=True)
    for line in at.lines:
        y = _write(canvas, line, x, y, width, size=9)
    return _write(canvas, at.note, x, y, width, size=8, most=2)


def _strap(canvas, slip: Slip, x: float, y: float, w: float, h: float) -> None:
    pad, top = 18, y + h - 14
    first, second, third = w * 0.24, w * 0.36, w * 0.40
    _write(canvas, "Interlibrary loan", x + pad, top, first - pad, size=10)
    _write(canvas, slip.code, x + pad, top - 12, first - pad, size=22, bold=True)
    _bars(canvas, slip.code, x + pad, y + 22, first - pad, h - 100)

    left, width = x + first + pad, second - 2 * pad
    below = _write(canvas, slip.title, left, top, width, size=13, bold=True, most=3)
    below = _write(canvas, slip.author, left, below - 2, width, size=10)
    below = _write(canvas, " · ".join(p for p in (slip.format, slip.call_number) if p), left, below, width, size=9)
    if slip.due_on:
        below = _write(canvas, f"Due back {_day(slip.due_on)}", left, below - 6, width, size=14, bold=True)
    _write(canvas, f"For {slip.reader}" if slip.reader else None, left, below - 4, width, size=12, bold=True)

    left, width = x + first + second, third - pad
    below = _address(canvas, "FOR", slip.borrower, left, top, width, 14)
    _address(canvas, "RETURN TO", slip.lender, left, min(below - 8, y + h * 0.52), width, 11)


def straps(slips: list[Slip], paper: str) -> bytes:
    buffer = io.BytesIO()
    short, long = (n * MM for n in PAGES[paper])
    canvas = _canvas(buffer, (long, short), "Interlibrary loan straps")
    h = short / STRAPS
    for i, slip in enumerate(slips):
        if i and i % STRAPS == 0:
            canvas.showPage()
        y = short - (i % STRAPS + 1) * h
        if i % STRAPS < STRAPS - 1:
            canvas.setLineWidth(0.5)
            canvas.setDash(4, 4)
            canvas.line(0, y, long, y)
            canvas.setDash()
        _strap(canvas, slip, 0, y, long, h)
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Address labels
# ---------------------------------------------------------------------------

def labels(slips: list[Slip], sheet: Layout, start_at: int) -> bytes:
    """A label for each library something is going to: several going to the
    same one go in one parcel."""
    if not 1 <= start_at <= sheet.per_sheet:
        raise LabelsRefused(f"Start at a label from 1 to {sheet.per_sheet}, the labels on a sheet")
    parcels: dict[tuple[Place, Place], list[Slip]] = {}
    for slip in slips:
        parcels.setdefault((slip.to, slip.sender), []).append(slip)
    buffer = io.BytesIO()
    canvas = _canvas(buffer, tuple(n * MM for n in PAGES[sheet.page]), "Address labels")
    w, h, pad = sheet.width * MM, sheet.height * MM, 8
    size = 14 if h > 120 else 11 if h > 90 else 9
    for i, ((to, sender), inside) in enumerate(parcels.items()):
        position = start_at - 1 + i
        if i and position % sheet.per_sheet == 0:
            canvas.showPage()
        x, y = sheet.origin(position)
        below = _write(canvas, to.name, x + pad, y + h - 4, w - 2 * pad, size=size, bold=True, most=2 if h > 90 else 1)
        for line in to.lines:
            below = _write(canvas, line, x + pad, below, w - 2 * pad, size=size - 1)
        below = _write(canvas, to.courier, x + pad, below, w - 2 * pad, size=size - 1, bold=True)
        numbers = ", ".join(s.code for s in inside)
        line = f"From {sender.name} · {numbers}"
        if below - y > 18:
            _write(canvas, line, x + pad, y + 18, w - 2 * pad, size=7)
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# What to find
# ---------------------------------------------------------------------------

_ROW, _MARGIN = 58, 36


def pick_list(slips: list[Slip], paper: str, today: date) -> bytes:
    """What each library is to find, in the order it is shelved."""
    buffer = io.BytesIO()
    width, height = (n * MM for n in PAGES[paper])
    canvas = _canvas(buffer, (width, height), "Interlibrary loans to find")
    by_library: dict[Place, list[Slip]] = {}
    for slip in slips:
        by_library.setdefault(slip.lender, []).append(slip)
    inner = width - 2 * _MARGIN
    shelf, what, whom = inner * 0.22, inner * 0.36, inner * 0.22
    rows = int((height - 2 * _MARGIN - 40) // _ROW)
    for library in sorted(by_library, key=lambda p: p.name.lower()):
        mine = sorted(by_library[library], key=lambda s: ((s.location or "").lower(), shelf_key(s.call_number), s.title.lower()))
        pages = -(-len(mine) // rows)
        for page in range(pages):
            top = height - _MARGIN
            _write(canvas, f"To find at {library.name}", _MARGIN, top, inner * 0.7, size=15, bold=True)
            canvas.setFont("Helvetica", 9)
            canvas.drawRightString(width - _MARGIN, top - 16, f"{_day(today)} · page {page + 1} of {pages}")
            for i, slip in enumerate(mine[page * rows:(page + 1) * rows]):
                y = top - 34 - i * _ROW
                canvas.setLineWidth(0.5)
                canvas.line(_MARGIN, y, width - _MARGIN, y)
                canvas.rect(_MARGIN, y - 18, 11, 11)
                x = _MARGIN + 18
                below = _write(canvas, slip.call_number or "No call number", x, y - 3, shelf - 24, size=11, bold=True, most=2)
                _write(canvas, slip.location, x, below, shelf - 24)
                x = _MARGIN + shelf
                below = _write(canvas, slip.title, x, y - 3, what - 8, size=10, bold=True, most=2)
                below = _write(canvas, " · ".join(p for p in (slip.author, slip.format) if p), x, below, what - 8)
                _write(canvas, slip.note, x, below, what - 8, size=8)
                x = _MARGIN + shelf + what
                below = _write(canvas, f"For {slip.borrower.name}", x, y - 3, whom - 8, most=2)
                if slip.respond_by:
                    _write(canvas, f"Answer by {_day(slip.respond_by)}", x, below, whom - 8, bold=True)
                x += whom
                _bars(canvas, slip.code, x, y - 36, width - _MARGIN - x, 28)
                _write(canvas, slip.code, x + 6, y - 37, width - _MARGIN - x, size=9, bold=True)
            canvas.showPage()
    canvas.save()
    return buffer.getvalue()

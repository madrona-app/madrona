"""Spine and barcode labels for copies, on sheets of labels, as a PDF.

A spine label carries the call number broken into lines as spines are
lettered (``spine_lines``): Library of Congress class letters, class
number, each cutter, the year (QA / 76.73 / .P98 / L88 / 2019); Dewey
number then cutter (641.5973 / SMI); a local prefix on its own line
(REF / 973.2 / A). Then, if asked, the location's code above it and the
volume, year and copy below. A barcode label carries the barcode, drawn
(Code 128, Code 39 or Codabar) and written, with the library's name, the
call number and the title.

Labels go on a sheet (``Layout``): one of the common ones (``LAYOUTS``), or
one measured by hand. Printing can start part way down a sheet already
used (``start_at``), and each copy can have more than one label.

Which copies: those named by barcode, in the order given, or those added
in a period (the library's days), at a location and those inside it, in
shelf order (services/library_call_numbers.py).
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from sqlalchemy import Date, cast, func
from sqlalchemy.orm import Session, selectinload

from app.models import BibHolding, BibItem, ShelvingLocation
from app.services import library_holdings, library_time
from app.services.library_call_numbers import shelf_key

MM = 72 / 25.4
PAGES = {"letter": (215.9, 279.4), "a4": (210.0, 297.0)}
SYMBOLOGIES = ("code128", "code39", "codabar")
KINDS = ("spine", "barcode")
MAX_LABELS = 3000
MAX_BARCODES = 2000


class LabelsRefused(Exception):
    """Labels that can't be made as asked, and why."""


# ---------------------------------------------------------------------------
# Sheets
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Layout:
    """A sheet of labels, in millimetres from the sheet's top left corner:
    ``columns`` by ``rows`` labels of ``width`` by ``height``, the first at
    ``left``, ``top``, each next one ``pitch_x`` across and ``pitch_y`` down."""
    key: str
    name: str
    page: str
    columns: int
    rows: int
    width: float
    height: float
    top: float
    left: float
    pitch_x: float
    pitch_y: float

    @property
    def per_sheet(self) -> int:
        return self.columns * self.rows

    def origin(self, position: int) -> tuple[float, float]:
        """The bottom left corner, in points from the page's bottom left, of
        the label at ``position`` (0 = top left, across then down)."""
        row, column = divmod(position % self.per_sheet, self.columns)
        page_height = PAGES[self.page][1]
        x = self.left + column * self.pitch_x
        y = page_height - (self.top + row * self.pitch_y + self.height)
        return x * MM, y * MM

    def check(self) -> None:
        if self.page not in PAGES:
            raise LabelsRefused("The sheet is Letter or A4.")
        if not (1 <= self.columns <= 20 and 1 <= self.rows <= 50):
            raise LabelsRefused("A sheet has 1 to 20 columns and 1 to 50 rows of labels.")
        if min(self.width, self.height) < 5:
            raise LabelsRefused("A label is at least 5 mm each way.")
        if min(self.top, self.left) < 0:
            raise LabelsRefused("The margins can't be less than nothing.")
        if (self.columns > 1 and self.pitch_x < self.width) or (self.rows > 1 and self.pitch_y < self.height):
            raise LabelsRefused("Labels can't overlap: from one to the next is at least a label's size.")
        page_width, page_height = PAGES[self.page]
        # Half a millimetre of slack for sheets measured to the nearest.
        if self.left + (self.columns - 1) * self.pitch_x + self.width > page_width + 0.5:
            raise LabelsRefused("The labels run off the side of the sheet.")
        if self.top + (self.rows - 1) * self.pitch_y + self.height > page_height + 0.5:
            raise LabelsRefused("The labels run off the bottom of the sheet.")


LAYOUTS = {
    layout.key: layout for layout in (
        Layout("avery-5160", "Avery 5160 and alike: 30 a sheet, 1 by 2⅝ in (Letter)", "letter",
               3, 10, 66.675, 25.4, 12.7, 4.7625, 69.85, 25.4),
        Layout("avery-5161", "Avery 5161 and alike: 20 a sheet, 1 by 4 in (Letter)", "letter",
               2, 10, 101.6, 25.4, 12.7, 3.96875, 106.3625, 25.4),
        Layout("avery-5167", "Avery 5167 and alike: 80 a sheet, ½ by 1¾ in (Letter)", "letter",
               4, 20, 44.45, 12.7, 12.7, 7.62, 52.07, 12.7),
        Layout("avery-l7160", "Avery L7160 and alike: 21 a sheet, 63.5 by 38.1 mm (A4)", "a4",
               3, 7, 63.5, 38.1, 15.15, 7.21, 66.04, 38.1),
        Layout("avery-l7651", "Avery L7651 and alike: 65 a sheet, 38.1 by 21.2 mm (A4)", "a4",
               5, 13, 38.1, 21.2, 10.7, 4.75, 40.6, 21.2),
    )
}


# ---------------------------------------------------------------------------
# What a label says
# ---------------------------------------------------------------------------

_CLASS = re.compile(r"^([A-Z]{1,3})(\d+(?:\.\d+)?)(.*)$")
_CUTTER = re.compile(r"\.?[A-Z][^.A-Z]*")


def spine_lines(call_number: str | None) -> list[str]:
    """``call_number`` broken into lines as a spine is lettered."""
    out: list[str] = []
    numbered = False
    for token in (call_number or "").split():
        upper = token.upper()
        match = _CLASS.match(upper) if not numbered else None
        if match and token == upper:
            out += [match.group(1), match.group(2), *_CUTTER.findall(match.group(3))]
            numbered = True
        elif numbered and re.fullmatch(r"\.?[A-Z]+\d+(?:\.?[A-Z]+\d*)*", upper) and token == upper:
            out += _CUTTER.findall(upper)
        else:
            out.append(token)
            numbered = numbered or any(c.isdigit() for c in token)
    return out


@dataclass
class Label:
    item_id: UUID
    barcode: str | None
    title: str
    call_number: str | None
    spine: list[str] = field(default_factory=list)


def label_for(item: BibItem, *, include_copy: bool, location_codes: dict | None) -> Label:
    holding = item.holding
    call_number = library_holdings.effective_call_number(item, holding)
    lines = []
    if location_codes is not None:
        code = location_codes.get(library_holdings.permanent_location_id(item, holding))
        if code:
            lines.append(code)
    lines += spine_lines(call_number)
    if include_copy:
        lines += [x for x in (item.enumeration, item.chronology) if x]
        if item.copy_number:
            lines.append(f"c.{item.copy_number}")
    return Label(item_id=item.item_id, barcode=item.barcode, title=holding.record.title,
                 call_number=call_number, spine=lines)


# ---------------------------------------------------------------------------
# Which copies
# ---------------------------------------------------------------------------

def _with_record(query):
    return query.options(selectinload(BibItem.holding).selectinload(BibHolding.record))


def by_barcodes(db: Session, org_id: UUID, barcodes: list[str]) -> list[BibItem]:
    """The copies with these barcodes, in the order given."""
    codes = [b.strip() for b in barcodes if b and b.strip()]
    if not codes:
        raise LabelsRefused("Scan or enter at least one barcode.")
    if len(codes) > MAX_BARCODES:
        raise LabelsRefused(f"At most {MAX_BARCODES} barcodes at a time.")
    found = {
        item.barcode: item for item in _with_record(
            db.query(BibItem).filter(BibItem.organization_id == org_id, BibItem.barcode.in_(set(codes)))
        )
    }
    unknown = [c for c in dict.fromkeys(codes) if c not in found]
    if unknown:
        shown = ", ".join(unknown[:10]) + (f" and {len(unknown) - 10} more" if len(unknown) > 10 else "")
        raise LabelsRefused(f"No copy has {'this barcode' if len(unknown) == 1 else 'these barcodes'}: {shown}.")
    return [found[c] for c in codes]


def added(db: Session, org_id: UUID, start: date, end: date, location_id: UUID | None) -> list[BibItem]:
    """Copies added from ``start`` to ``end`` (the library's days), not
    withdrawn, at a location and those inside it if given; in shelf order."""
    if start > end:
        raise LabelsRefused("Choose a first day on or before the last day.")
    if (end - start).days > 366:
        raise LabelsRefused("Choose at most a year of copies added.")
    zone_name = library_time.zone_name(db, org_id)
    day = cast(func.timezone(zone_name, BibItem.created_at), Date)
    query = db.query(BibItem).join(BibHolding, BibHolding.holding_id == BibItem.holding_id).filter(
        BibItem.organization_id == org_id, BibItem.withdrawn.is_(False), day >= start, day <= end,
    )
    if location_id is not None:
        exists = db.query(ShelvingLocation.location_id).filter(
            ShelvingLocation.organization_id == org_id, ShelvingLocation.location_id == location_id,
        ).first()
        if exists is None:
            raise LabelsRefused("That shelving location isn't this library's.")
        within = library_holdings.within(db, org_id, {location_id})
        query = query.filter(func.coalesce(BibItem.location_id, BibHolding.location_id).in_(within))
    items = _with_record(query).limit(MAX_LABELS + 1).all()
    if len(items) > MAX_LABELS:
        raise LabelsRefused(f"More than {MAX_LABELS} copies were added then: choose fewer days or a location.")
    items.sort(key=lambda i: (shelf_key(library_holdings.effective_call_number(i, i.holding)),
                              i.holding.record.title.lower(), i.barcode or ""))
    return items


def location_codes(db: Session, org_id: UUID) -> dict:
    return dict(db.query(ShelvingLocation.location_id, ShelvingLocation.code).filter(
        ShelvingLocation.organization_id == org_id,
    ).all())


# ---------------------------------------------------------------------------
# The PDF
# ---------------------------------------------------------------------------

_PAD = 1.5 * MM
QUIET = 10
MAX_BAR = 0.5


def _barcode(value: str, symbology: str):
    from reportlab.graphics.barcode import code39, code128, common

    if symbology == "codabar":
        if not re.fullmatch(r"[0-9\-$:/.+]+|[A-Da-d][0-9\-$:/.+]+[A-Da-d]", value):
            raise LabelsRefused(f"Codabar takes digits and - $ : / . + only, so it can't draw {value}.")
        return common.Codabar(value, barWidth=1, quiet=0)
    if symbology == "code39":
        if not re.fullmatch(r"[0-9A-Z\-. $/+%]+", value):
            raise LabelsRefused(f"Code 39 takes capital letters, digits and - . $ / + % only, so it can't draw {value}.")
        return code39.Standard39(value, barWidth=1, quiet=0, checksum=0)
    return code128.Code128(value, barWidth=1, quiet=0)


def check_barcodes(labels: list[Label], symbology: str) -> None:
    """Refuse, before drawing, barcodes the symbology can't draw, and copies
    without one."""
    missing = [lab.title for lab in labels if not lab.barcode]
    if missing:
        raise LabelsRefused(f"{len(missing)} {'copy has' if len(missing) == 1 else 'copies have'} no barcode "
                            f"to print (the first: {missing[0]}).")
    for lab in labels:
        _barcode(lab.barcode or "", symbology)


def _fit(canvas, text: str, font: str, size: float, width: float) -> str:
    """``text`` cut, with an ellipsis, to ``width`` at ``size``."""
    if canvas.stringWidth(text, font, size) <= width:
        return text
    while text and canvas.stringWidth(text + "…", font, size) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _draw_spine(canvas, label: Label, x: float, y: float, w: float, h: float) -> None:
    font = "Courier-Bold"
    lines = label.spine or ["—"]
    longest = max(len(line) for line in lines)
    # Courier is 0.6 em a character; a line is 1.15 em.
    size = min(12.0, (w - 2 * _PAD) / (0.6 * max(longest, 1)), (h - 2 * _PAD) / (1.15 * len(lines)))
    size = max(size, 4.0)
    leading = size * 1.15
    top = y + h - _PAD - size
    left = x + _PAD
    for i, line in enumerate(lines):
        canvas.setFont(font, size)
        canvas.drawString(left, top - i * leading, _fit(canvas, line, font, size, w - 2 * _PAD))


def _draw_barcode(canvas, label: Label, x: float, y: float, w: float, h: float, symbology: str, library: str) -> None:
    inner_w = w - 2 * _PAD
    small = max(min(7.0, h / 9), 4.0)
    canvas.setFont("Helvetica", small)
    canvas.drawString(x + _PAD, y + h - _PAD - small, _fit(canvas, library, "Helvetica", small, inner_w))
    bottom_text = " ".join(x for x in (label.call_number, label.title) if x)
    canvas.drawString(x + _PAD, y + _PAD, _fit(canvas, bottom_text, "Helvetica", small, inner_w))
    readable = max(min(9.0, h / 7), 4.5)
    bar_bottom = y + _PAD + small * 1.3 + readable * 1.2
    bar_top = y + h - _PAD - small * 1.4
    drawing = _barcode(label.barcode or "", symbology)
    modules = drawing.width  # at a bar width of 1 point
    # Bars at most half a millimetre wide, with ten bars' width clear on each
    # side (the quiet zone scanners need).
    bar_width = min(inner_w / (modules + 2 * QUIET), MAX_BAR * MM)
    drawing = type(drawing)(label.barcode or "", barWidth=bar_width, barHeight=max(bar_top - bar_bottom, 4.0),
                            quiet=0, **({"checksum": 0} if symbology == "code39" else {}))
    drawing.drawOn(canvas, x + (w - drawing.width) / 2, bar_bottom)
    canvas.setFont("Courier-Bold", readable)
    canvas.drawCentredString(x + w / 2, y + _PAD + small * 1.3, label.barcode or "")


def render(
    labels: list[Label], layout: Layout, *, kind: str, start_at: int, per_copy: int, symbology: str, library: str,
    outline: bool,
) -> bytes:
    """The labels as a PDF: each ``per_copy`` times, from position
    ``start_at`` (1 = the top left label) of the first sheet."""
    from reportlab.pdfgen.canvas import Canvas

    layout.check()
    if not 1 <= start_at <= layout.per_sheet:
        raise LabelsRefused(f"Start at a label from 1 to {layout.per_sheet}, the labels on a sheet.")
    if not 1 <= per_copy <= 10:
        raise LabelsRefused("Print 1 to 10 labels a copy.")
    if kind not in KINDS:
        raise LabelsRefused("Print spine labels or barcode labels.")
    if kind == "barcode":
        if symbology not in SYMBOLOGIES:
            raise LabelsRefused("Draw barcodes as Code 128, Code 39 or Codabar.")
        check_barcodes(labels, symbology)
    every = [lab for lab in labels for _ in range(per_copy)]
    if not every:
        raise LabelsRefused("There are no copies to print labels for.")
    if len(every) > MAX_LABELS:
        raise LabelsRefused(f"At most {MAX_LABELS} labels at a time.")
    buffer = io.BytesIO()
    page_w, page_h = PAGES[layout.page]
    canvas = Canvas(buffer, pagesize=(page_w * MM, page_h * MM), pageCompression=1)
    canvas.setTitle(f"{'Spine' if kind == 'spine' else 'Barcode'} labels")
    canvas.setAuthor(library)
    w, h = layout.width * MM, layout.height * MM
    position = start_at - 1
    for i, label in enumerate(every):
        if position and position % layout.per_sheet == 0 and i:
            canvas.showPage()
        x, y = layout.origin(position)
        if outline:
            canvas.setLineWidth(0.25)
            canvas.setStrokeGray(0.6)
            canvas.rect(x, y, w, h)
        canvas.setFillGray(0)
        if kind == "spine":
            _draw_spine(canvas, label, x, y, w, h)
        else:
            _draw_barcode(canvas, label, x, y, w, h, symbology, library)
        position += 1
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def sheets(count: int, layout: Layout, start_at: int) -> int:
    """How many sheets ``count`` labels take from ``start_at``."""
    return -(-(start_at - 1 + count) // layout.per_sheet) if count else 0

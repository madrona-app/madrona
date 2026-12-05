"""Notices printed as letters, for patrons with no email address.

A notice that can't be emailed is kept as ``no_address``
(services/library_notices.py), for the library to tell the patron another
way. This prints them: one letter for each patron and kind found together
(a notice's ``batch_id``), saying what the email would have said
(``library_notices.compose``), on Letter or A4 paper, with the patron's
name and postal address placed for a window envelope (a US #10 envelope's
window on Letter, a DIN 5008 window on A4) and the library's letterhead
(its name and address from the organization's letterhead settings,
OrganizationBranding) above.

``waiting`` lists the letters not printed yet whose notices are still true
(a copy brought back since needs no overdue letter). ``render`` makes the
PDF, a letter starting on its own page; ``mark_printed`` records when and by
whom, so a letter isn't printed twice by mistake, though it can be again.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session, selectinload

from app.models import LibraryLoan, LibraryNotice, LibraryPatron, LibrarySettings, Organization
from app.services import library_notice_texts, library_notices, library_time

MM = 72 / 25.4
INCH = 72.0
PAGES = ("letter", "a4")

#: Where the patron's address goes, in points from the page's top left:
#: (left, top, width, height). A tri-folded Letter page in a US #10 window
#: envelope; an A4 page in a DIN 5008 (form B) window envelope.
WINDOWS = {
    "letter": (0.875 * INCH, 2.125 * INCH, 3.75 * INCH, 1.125 * INCH),
    "a4": (20 * MM, 45 * MM, 85 * MM, 45 * MM),
}
PAGE_SIZES = {"letter": (8.5 * INCH, 11 * INCH), "a4": (210 * MM, 297 * MM)}
MAX_LETTERS = 500


class LettersRefused(Exception):
    """Letters that can't be printed as asked, and why."""


@dataclass
class Letter:
    batch_id: UUID
    kind: str
    patron: LibraryPatron | None
    notices: list[LibraryNotice] = field(default_factory=list)
    subject: str = ""
    body: str = ""

    @property
    def name(self) -> str:
        p = self.patron
        return " ".join(x for x in (p.given_names, p.family_name) if x) if p is not None else ""

    @property
    def address(self) -> list[str]:
        return [line.strip() for line in (self.patron.address or "").splitlines() if line.strip()] if self.patron else []


def _notices(db: Session, org_id: UUID, *, printed: bool):
    query = db.query(LibraryNotice).filter(
        LibraryNotice.organization_id == org_id, LibraryNotice.status == "no_address",
        LibraryNotice.printed_at.isnot(None) if printed else LibraryNotice.printed_at.is_(None),
    )
    return query.options(
        selectinload(LibraryNotice.patron),
        selectinload(LibraryNotice.loan).selectinload(LibraryLoan.item),
        selectinload(LibraryNotice.hold),
    )


def _grouped(notices: list[LibraryNotice]) -> list[Letter]:
    by_batch: dict[UUID, Letter] = {}
    for n in notices:
        letter = by_batch.get(n.batch_id)
        if letter is None:
            letter = by_batch[n.batch_id] = Letter(n.batch_id, n.kind, n.patron)
        letter.notices.append(n)
    letters = list(by_batch.values())
    letters.sort(key=lambda lt: ((lt.patron.family_name or "").lower() if lt.patron else "",
                                 (lt.patron.given_names or "").lower() if lt.patron else "", lt.kind))
    return letters


def waiting(db: Session, org_id: UUID) -> list[Letter]:
    """Letters not printed yet, of notices still true, by patron."""
    return _grouped([n for n in _notices(db, org_id, printed=False) if library_notices.still_true(n)])


def printed(db: Session, org_id: UUID, limit: int = 100) -> list[tuple[Letter, datetime]]:
    """The letters printed most lately, newest first, with when."""
    rows = _notices(db, org_id, printed=True).order_by(LibraryNotice.printed_at.desc()).limit(limit * 5).all()
    letters = _grouped(rows)
    when = {n.batch_id: n.printed_at for n in rows}
    out = [(lt, when[lt.batch_id]) for lt in letters]
    out.sort(key=lambda pair: pair[1], reverse=True)
    return out[:limit]


def chosen(db: Session, org_id: UUID, batch_ids: list[UUID]) -> list[Letter]:
    """These letters, printed or not, still of notices that couldn't be emailed."""
    rows = (
        db.query(LibraryNotice)
        .filter(LibraryNotice.organization_id == org_id, LibraryNotice.status == "no_address",
                LibraryNotice.batch_id.in_(batch_ids))
        .options(selectinload(LibraryNotice.patron), selectinload(LibraryNotice.loan).selectinload(LibraryLoan.item),
                 selectinload(LibraryNotice.hold))
        .all()
    )
    found = {n.batch_id for n in rows}
    if set(batch_ids) - found:
        raise LettersRefused("Some of these letters aren't this library's to print.")
    return _grouped(rows)


def compose(db: Session, org: Organization, letters: list[Letter], now: datetime) -> None:
    """Fill in each letter's subject and words, as its email would say them."""
    settings = db.query(LibrarySettings).filter(LibrarySettings.organization_id == org.organization_id).first()
    url, can_renew = library_notices.account_url(db, org)
    footer = settings.notices_footer if settings else None
    for letter in letters:
        more = library_notices.details(db, org.organization_id, letter.kind, letter.notices, now)
        letter.subject, _html, letter.body = library_notices.compose(
            org.name, letter.kind, letter.notices, letter.patron, footer=footer, account_url=url,
            can_renew=can_renew, details=more,
            texts=library_notice_texts.words(db, org.organization_id, library_notice_texts.key_for(letter.notices)),
        )


def mark_printed(letters: list[Letter], *, user_id: UUID | None, now: datetime) -> int:
    count = 0
    for letter in letters:
        for n in letter.notices:
            n.printed_at = now
            n.printed_by_id = user_id
            count += 1
    return count


# ---------------------------------------------------------------------------
# The PDF
# ---------------------------------------------------------------------------

def letterhead(db: Session, org: Organization) -> list[str]:
    """The library's name and address for the top of a letter: its
    letterhead settings (OrganizationBranding), else its name."""
    from app.models import OrganizationBranding

    b = db.query(OrganizationBranding).filter(OrganizationBranding.organization_id == org.organization_id).first()
    if b is None:
        return [org.name]
    lines = [b.letterhead_name or org.name]
    lines += [x for x in (b.letterhead_address_line1, b.letterhead_address_line2, b.letterhead_city_state_zip,
                          b.letterhead_country) if x]
    contact = " · ".join(x for x in (b.letterhead_phone, b.letterhead_email) if x)
    if contact:
        lines.append(contact)
    return lines


def render(org: Organization, letters: list[Letter], *, page: str, today_text: str, head: list[str]) -> bytes:
    """The letters as one PDF, each starting on its own page."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import (
        BaseDocTemplate, Flowable, Frame, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer,
    )
    from xml.sax.saxutils import escape

    if page not in PAGES:
        raise LettersRefused("Print on Letter or A4 paper.")
    if not letters:
        raise LettersRefused("There are no letters to print.")
    if len(letters) > MAX_LETTERS:
        raise LettersRefused(f"Print at most {MAX_LETTERS} letters at a time.")
    width, height = PAGE_SIZES[page]
    win_left, win_top, win_width, win_height = WINDOWS[page]
    margin = 1 * INCH if page == "letter" else 25 * MM
    right = 0.75 * INCH if page == "letter" else 20 * MM
    body_top = win_top + win_height + (0.6 * INCH if page == "letter" else 12 * MM)
    head = head or [org.name]

    class _Begin(Flowable):
        """Marks where a letter begins, so its first page gets its address."""

        def __init__(self, letter: Letter):
            super().__init__()
            self.letter = letter
            self.width = self.height = 0

        def draw(self):
            self.canv._letter = self.letter
            self.canv._first = True

    def first_page(canvas, doc):
        letter = getattr(canvas, "_letter", None)
        if letter is None or not getattr(canvas, "_first", False):
            return
        canvas._first = False
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 10)
        y = height - 0.6 * INCH
        canvas.drawString(margin, y, head[0])
        canvas.setFont("Helvetica", 8.5)
        for line in head[1:]:
            y -= 11
            canvas.drawString(margin, y, line)
        canvas.setFont("Helvetica", 10)
        canvas.drawRightString(width - right, height - win_top, today_text)
        lines = [letter.name or "To the patron"] + (letter.address or ["No postal address on file: give at the desk"])
        y = height - win_top - 12
        for line in lines[:6]:
            canvas.drawString(win_left, y, line[:60])
            y -= 13
        canvas.restoreState()

    def later_page(canvas, doc):
        letter = getattr(canvas, "_letter", None)
        if letter is None:
            return
        canvas.saveState()
        canvas.setFont("Helvetica", 8.5)
        canvas.drawString(margin, height - 0.6 * INCH, f"{head[0]} · {letter.name or 'To the patron'} · continued")
        canvas.restoreState()

    first_frame = Frame(margin, 0.9 * INCH, width - margin - right, height - body_top - 0.9 * INCH, id="first",
                        showBoundary=0)
    later_frame = Frame(margin, 0.9 * INCH, width - margin - right, height - 1.0 * INCH - 0.9 * INCH, id="later",
                        showBoundary=0)
    buffer = io.BytesIO()
    doc = BaseDocTemplate(buffer, pagesize=(width, height), title="Notices", author=org.name)
    doc.addPageTemplates([
        PageTemplate(id="first", frames=[first_frame], onPageEnd=first_page),
        PageTemplate(id="later", frames=[later_frame], onPageEnd=later_page),
    ])
    subject_style = ParagraphStyle("subject", fontName="Helvetica-Bold", fontSize=12, leading=16, spaceAfter=10)
    text_style = ParagraphStyle("text", fontName="Helvetica", fontSize=11, leading=15, spaceAfter=8)
    item_style = ParagraphStyle("item", parent=text_style, leftIndent=14, bulletIndent=2, spaceAfter=4)
    story = []
    for i, letter in enumerate(letters):
        if i:
            story += [NextPageTemplate("first"), PageBreak()]
        story += [_Begin(letter), NextPageTemplate("later"), Paragraph(escape(letter.subject), subject_style)]
        paragraph: list[str] = []
        for raw in letter.body.splitlines():
            line = raw.rstrip()
            if line.startswith("- "):
                if paragraph:
                    story.append(Paragraph(escape(" ".join(paragraph)), text_style))
                    paragraph = []
                story.append(Paragraph(escape(line[2:]), item_style, bulletText="•"))
            elif line.startswith("  ") and story and line.strip():
                story.append(Paragraph(escape(line.strip()), item_style))
            elif line.strip():
                paragraph.append(line.strip())
            elif paragraph:
                story.append(Paragraph(escape(" ".join(paragraph)), text_style))
                paragraph = []
        if paragraph:
            story.append(Paragraph(escape(" ".join(paragraph)), text_style))
        story.append(Spacer(1, 4))
    doc.build(story)
    return buffer.getvalue()


def today_text(db: Session, org_id: UUID) -> str:
    day = library_time.today(db, org_id)
    return f"{day.strftime('%B')} {day.day}, {day.year}"


def summary(letters: list[Letter]) -> list[dict]:
    out = []
    for letter in letters:
        out.append({
            "batch_id": str(letter.batch_id),
            "kind": letter.kind,
            "kind_label": library_notices.KIND_LABELS[letter.kind],
            "patron_id": str(letter.patron.patron_id) if letter.patron else None,
            "patron": letter.name or None,
            "card_number": letter.patron.card_number if letter.patron else None,
            "has_address": bool(letter.address),
            "items": len(letter.notices),
        })
    return out

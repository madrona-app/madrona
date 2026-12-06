"""Loading past loans from a file: the circulation history a library brings
when it moves here, so its statistics and reports reach back before the move.

After its records, patrons, copies and open loans (services/library_copy_load.py,
services/library_loan_load.py), a library may bring the loans that had
already ended in its old system: a spreadsheet with a header row naming the
columns, then a row for each loan. ``plan`` reads such a file and says what
loading it would do; ``load`` does it.

Past loans come in already anonymized. A loan that has ended stops naming
its patron here (services/library_privacy.py); one that ended before the
move is never given a patron at all. What a past loan keeps is what the
statistics count: the copy, when it was lent, due and returned, how often it
was renewed, the patron's category, and the borrower key. The patron's card
number, if the file has it, is used only to work out those two (the
category of the patron with that card here, and their borrower key, so the
statistics count them once with their later loans) and is not kept.

The file. CSV text in UTF-8, its cells separated by commas, semicolons or
tabs, at most ``MAX_BYTES`` and ``MAX_ROWS`` loans, previewed at once. A
load takes at most ``MAX_LOAD`` rows, so a larger file is previewed whole
and loaded in parts (the page does this); a part loaded again adds nothing.

Columns. Named in the header row, in any order and whatever their case, by
Madrona's names (``FIELDS``) or those of a Koha old-issues export and other
common ones (``ALIASES``). Columns neither knows are ignored, and the plan
says which.

Each row is one loan that has ended:

- **Barcode** (needed): the copy, matched whatever its case. A copy not
  here (withdrawn before the move, and not brought) is skipped, and the
  plan counts and lists those rows: its loans can't be counted by where
  or what the copy is. Barcodes that differ only in case can't be told
  apart, and the row is a problem.
- **Lent on** and **Returned on** (needed): YYYY-MM-DD, with a time or not
  (a day alone is its first minute), in the library's time zone; returned
  on or after it was lent, and not after now.
- **Due** (optional): a day alone is due at 23:59, as loans made here are;
  none: due when it came back (counted as back on time).
- **Card number** (optional): see above. A card no patron here has still
  loads, as a borrower of its own, and the plan warns.
- **Category** (optional): the patron category the loan counts under,
  by its name or code here; without one, the category of the patron with
  the card number, if any. A category not here is a problem: make it, or
  change the file.
- **Renewals** (optional): how many times it was renewed.

Copies are left as they are: their status and when they were last seen
are today's, not the old system's. A loan of the same copy lent at the same
moment as one here already is skipped, so loading the same file again adds
nothing. The same loan twice
in the file is a problem. If any row is wrong, nothing is loaded: the plan
lists the problems by line, to put right and load again.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, insert
from sqlalchemy.orm import Session, selectinload

from app.models import BibHolding, BibItem, LibraryLoan, LibraryPatron, LibraryPatronCategory
from app.services import library_csv, library_privacy, library_time
from app.services.library_csv import FileRefused as LoadRefused

__all__ = ["ALIASES", "FIELDS", "LoadRefused", "MAX_BYTES", "MAX_LOAD", "MAX_ROWS", "Plan", "load", "plan"]

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 200_000
# Past loans aren't audited one by one, so a part can be larger than the
# copies' and open loans'.
MAX_LOAD = 20_000
# How many problems, warnings and loans a plan lists.
MAX_LISTED = 200
_CHUNK = 5000

FIELDS: tuple[tuple[str, str], ...] = (
    ("barcode", "Barcode"),
    ("loaned_at", "Lent on"),
    ("returned_at", "Returned on"),
    ("due_at", "Due"),
    ("card_number", "Card number"),
    ("category", "Category"),
    ("renewals", "Renewals"),
)
LABELS = dict(FIELDS)

# A Koha old-issues export's columns, and other common names, for the same fields.
ALIASES = {
    "itembarcode": "barcode",
    "issuedate": "loaned_at", "checkoutdate": "loaned_at", "loandate": "loaned_at", "lent": "loaned_at",
    "dateissued": "loaned_at", "lenton": "loaned_at",
    "returndate": "returned_at", "returned": "returned_at", "checkindate": "returned_at",
    "datereturned": "returned_at", "returnedon": "returned_at",
    "datedue": "due_at", "duedate": "due_at",
    "cardnumber": "card_number", "card": "card_number", "patroncard": "card_number",
    "categorycode": "category", "patroncategory": "category", "borrowercategory": "category",
    "patrontype": "category",
    "renewalscount": "renewals", "timesrenewed": "renewals",
}
_KNOWN = {
    **{library_csv.header_key(name): name for name, _ in FIELDS},
    **{library_csv.header_key(label): name for name, label in FIELDS},
    **ALIASES,
}


@dataclass
class Row:
    line: int
    barcode: str
    action: str = "create"  # "skip": here already; "unknown": no copy here
    item: BibItem | None = None
    loaned_at: datetime | None = None
    due_at: datetime | None = None
    returned_at: datetime | None = None
    renewals: int = 0
    category: LibraryPatronCategory | None = None
    patron_id: UUID | None = None


@dataclass
class Plan:
    rows: list[Row] = field(default_factory=list)
    read: int = 0
    problems: list[tuple[int, str]] = field(default_factory=list)
    warnings: list[tuple[int, str]] = field(default_factory=list)
    ignored_columns: list[str] = field(default_factory=list)
    zone: ZoneInfo | None = None

    def count(self, action: str) -> int:
        return sum(1 for r in self.rows if r.action == action)

    def out(self) -> dict:
        made = [r for r in self.rows if r.action == "create"]
        zone = self.zone or ZoneInfo("UTC")
        by_year = Counter(r.loaned_at.astimezone(zone).year for r in made)
        by_category = Counter(r.category.name if r.category is not None else None for r in made)
        return {
            "rows": self.read,
            "create": len(made),
            "skip": self.count("skip"),
            "unknown": self.count("unknown"),
            "with_borrower": sum(1 for r in made if r.patron_id is not None),
            "ignored_columns": self.ignored_columns,
            "problems": [
                {"line": line, "message": message}
                for line, message in sorted(self.problems, key=lambda p: p[0])[:MAX_LISTED]
            ],
            "problems_total": len(self.problems),
            "warnings": [{"line": line, "message": message} for line, message in self.warnings[:MAX_LISTED]],
            "warnings_total": len(self.warnings),
            "by_year": [{"year": year, "loans": n} for year, n in sorted(by_year.items())],
            "by_category": sorted(
                ({"category": name, "loans": n} for name, n in by_category.items()),
                key=lambda x: (x["category"] is None, x["category"] or ""),
            ),
            "loans": [
                {
                    "line": r.line, "barcode": r.barcode, "title": r.item.holding.record.title,
                    "loaned_at": r.loaned_at, "returned_at": r.returned_at,
                    "category": r.category.name if r.category is not None else None,
                }
                for r in made[:MAX_LISTED]
            ],
        }


def _when(value: str, zone: ZoneInfo, *, end_of_day: bool = False) -> datetime | None:
    found = library_csv.moment(value)
    if found is None:
        return None
    on, at = found
    return datetime.combine(on, at or (time(23, 59) if end_of_day else time(0)), tzinfo=zone)


def _items(db: Session, org_id: UUID, barcodes: list[str]) -> dict[str, list[BibItem]]:
    found: dict[str, list[BibItem]] = {}
    for start in range(0, len(barcodes), _CHUNK):
        for item in (
            db.query(BibItem)
            .options(selectinload(BibItem.holding).selectinload(BibHolding.record))
            .filter(BibItem.organization_id == org_id, func.lower(BibItem.barcode).in_(barcodes[start:start + _CHUNK]))
        ):
            found.setdefault(item.barcode.lower(), []).append(item)
    return found


def _here(db: Session, org_id: UUID, item_ids: list[UUID]) -> set[tuple[UUID, datetime]]:
    """(copy, moment lent) of the loans here already, of these copies."""
    found: set[tuple[UUID, datetime]] = set()
    for start in range(0, len(item_ids), _CHUNK):
        for item_id, loaned_at in db.query(LibraryLoan.item_id, LibraryLoan.loaned_at).filter(
            LibraryLoan.organization_id == org_id, LibraryLoan.item_id.in_(item_ids[start:start + _CHUNK]),
        ):
            found.add((item_id, loaned_at))
    return found


def _categories(db: Session, org_id: UUID) -> dict[str, LibraryPatronCategory]:
    """The library's patron categories by name and by code, whatever the case."""
    out: dict[str, LibraryPatronCategory] = {}
    for c in db.query(LibraryPatronCategory).filter(LibraryPatronCategory.organization_id == org_id):
        if c.code:
            out.setdefault(c.code.strip().lower(), c)
        out[c.name.strip().lower()] = c
    return out


def plan(db: Session, org_id: UUID, data: bytes) -> Plan:
    """What loading ``data`` would do, row by row, and what is wrong with it."""
    sheet = library_csv.read_sheet(data, max_bytes=MAX_BYTES, max_rows=MAX_ROWS, known=_KNOWN, labels=LABELS,
                                   noun="loans")
    missing = [LABELS[name] for name in ("barcode", "loaned_at", "returned_at") if name not in sheet.fields]
    if missing:
        raise LoadRefused(
            f"No column is the {' or the '.join(m.lower() for m in missing)}. Name the columns in the first line: "
            "Barcode, Lent on and Returned on, and if the file has them Due, Card number, Category and Renewals."
        )
    now = library_time.now()
    zone = library_time.zone(db, org_id)
    out = Plan(read=len(sheet.rows) + len(sheet.problems), ignored_columns=sheet.ignored,
               problems=list(sheet.problems), zone=zone)
    patrons = {
        card.lower(): (patron_id, category_id)
        for card, patron_id, category_id in db.query(
            LibraryPatron.card_number, LibraryPatron.patron_id, LibraryPatron.category_id,
        ).filter(LibraryPatron.organization_id == org_id, LibraryPatron.card_number.isnot(None))
    } if "card_number" in sheet.fields else {}
    categories = _categories(db, org_id)
    by_id = {c.patron_category_id: c for c in categories.values()}
    items = _items(db, org_id, sorted({(cells.get("barcode") or "").lower() for _, cells in sheet.rows} - {""}))
    here = _here(db, org_id, [item.item_id for copies in items.values() for item in copies])
    seen: dict[tuple[UUID, datetime], int] = {}

    for line, raw in sheet.rows:
        problems: list[str] = []
        barcode = raw.get("barcode") or ""
        row = Row(line=line, barcode=barcode)
        if not barcode:
            problems.append("No barcode: every loan needs the copy's.")
        else:
            copies = items.get(barcode.lower(), [])
            if len(copies) > 1:
                problems.append(
                    f"Copies here have barcodes that differ from {barcode} only in case "
                    f"({', '.join(sorted(c.barcode for c in copies))}), so which one is meant can't be told: "
                    "give one of them another barcode first."
                )
            elif copies:
                row.item = copies[0]

        for name, end_of_day in (("loaned_at", False), ("returned_at", False), ("due_at", True)):
            value = raw.get(name) or ""
            if not value:
                if name != "due_at":
                    problems.append(f"No {LABELS[name].lower()} date.")
                continue
            when = _when(value, zone, end_of_day=end_of_day)
            if when is None:
                problems.append(f"{LABELS[name]} “{value}” isn't a date written YYYY-MM-DD.")
            else:
                setattr(row, name, when)
        if row.returned_at is not None and row.returned_at > now:
            problems.append("It was returned on a day still to come: load loans still out as open loans.")
        if row.loaned_at is not None and row.returned_at is not None and row.returned_at < row.loaned_at:
            problems.append("It was returned before it was lent.")
        if row.loaned_at is not None and row.due_at is not None and row.due_at <= row.loaned_at:
            problems.append("It would be due before it was lent.")
        renewals = raw.get("renewals") or "0"
        if re.fullmatch(r"\d{1,4}", renewals):
            row.renewals = int(renewals)
        else:
            problems.append(f"Renewals “{renewals}” isn't a number of times.")

        card = raw.get("card_number") or ""
        patron = patrons.get(card.lower()) if card else None
        category_name = raw.get("category") or ""
        if category_name:
            row.category = categories.get(category_name.strip().lower())
            if row.category is None:
                problems.append(f"No patron category here is named or coded “{category_name}”: make it, or change the file.")
        elif patron is not None and patron[1] is not None:
            row.category = by_id.get(patron[1])

        if row.item is not None and row.loaned_at is not None:
            key = (row.item.item_id, row.loaned_at)
            if key in seen:
                problems.append(f"Line {seen[key]} is the same loan: copy {barcode} lent at the same moment.")
            else:
                seen[key] = line
        if problems:
            out.problems.extend((line, p) for p in problems)
            continue
        if row.item is None:
            row.action = "unknown"
            out.warnings.append((line, f"No copy here has barcode {barcode}, so this loan is skipped."))
            out.rows.append(row)
            continue
        if (row.item.item_id, row.loaned_at) in here:
            row.action = "skip"
            out.rows.append(row)
            continue
        if card and patron is None:
            out.warnings.append((line, f"No patron here has card number {card}: it counts as a borrower of its own."))
        row.patron_id = patron[0] if patron is not None else None
        if row.due_at is None:
            row.due_at = row.returned_at if row.returned_at > row.loaned_at else row.loaned_at + timedelta(minutes=1)
        out.rows.append(row)
    return out


def load(db: Session, org_id: UUID, plan_: Plan, user_id: UUID | None) -> dict[str, int]:
    """Add the past loans as ``plan_`` says; the caller commits. Only a plan
    with no problems loads."""
    if plan_.problems:
        raise LoadRefused("Some rows are wrong, so nothing was loaded: put them right and load the file again.")
    if plan_.read > MAX_LOAD:
        raise LoadRefused(
            f"A load takes at most {MAX_LOAD:,} rows: preview the whole file, then load it in parts of "
            f"{MAX_LOAD:,} rows. A part loaded again adds nothing."
        )
    now = library_time.now()
    made = [r for r in plan_.rows if r.action == "create"]
    for start in range(0, len(made), _CHUNK):
        db.execute(insert(LibraryLoan), [
            {
                "loan_id": uuid.uuid4(), "organization_id": org_id, "patron_id": None, "item_id": r.item.item_id,
                "loaned_at": r.loaned_at, "due_at": r.due_at, "returned_at": r.returned_at, "renewals": r.renewals,
                "lent_via": "desk", "returned_via": "desk",
                "patron_category_id": r.category.patron_category_id if r.category is not None else None,
                # Made from the patron now, and the patron not kept: the
                # statistics count them once with their later loans.
                "borrower_key": library_privacy.borrower_key(org_id, r.patron_id) if r.patron_id is not None else None,
                "anonymized_at": now,
            }
            for r in made[start:start + _CHUNK]
        ])
    db.flush()
    return {"create": len(made), "skip": plan_.count("skip"), "unknown": plan_.count("unknown")}

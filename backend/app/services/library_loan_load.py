"""Loading open loans from a file: what is out when a library moves here.

After its patrons (services/library_patron_load.py) and copies
(services/library_copy_load.py), a library moving from another system
brings the loans still open there: a spreadsheet with a header row naming
the columns, then a row for each loan. ``plan`` reads such a file and says
what loading it would do; ``load`` does it.

The file. CSV text in UTF-8, its cells separated by commas, semicolons or
tabs, at most ``MAX_BYTES`` and ``MAX_ROWS`` loans, previewed at once. A
load lends at most ``MAX_LOAD`` rows' copies, so a larger file is previewed
whole and then loaded in parts (the page does this); a part loaded again
lends nothing.

Columns. Named in the header row, in any order and whatever their case, by
Madrona's names (``FIELDS``) or those of a Koha checkouts export and other
common ones (``ALIASES``). Columns neither knows are ignored, and the plan
says which.

Each row is one loan: the patron's card number and the copy's barcode
(each matched whatever its case; where two copies' barcodes differ only in
case, which one is meant can't be told, and the row is a problem), when it
was lent and when it is due
(YYYY-MM-DD, with a time or not: a due date with no time is due at 23:59
that day, the library's time, as loans made here are), and optionally how
often it was renewed and when last.

- The copy must be on the shelf here, and becomes checked out. A copy
  already on loan here to the same patron is left alone, so loading the same
  file again lends nothing twice; one on loan to someone else, or whose
  status says it can't be out (missing, lost), is a problem.
- The loan takes the policy the circulation rules give for that copy and
  patron, as a loan made at the desk does. Where the rules don't lend the
  copy to them (no rule covers it, the copy is withdrawn or for use in the
  library, the policy lends nothing), the loan still loads, without a
  policy, and the plan warns why: such a loan isn't fined or declared lost
  automatically.
- The patron's registration, blocks, charges and loan limits are not
  checked: these loans exist already.

A loan overdue already is loaded as it is, and the plan counts them:
notices, fines and declaring long-overdue loans lost treat it as any loan.

If any row is wrong, nothing is loaded: the plan lists the problems by
line, to put right and load again.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.models import BibHolding, BibItem, LibraryLoan, LibraryLoanPolicy, LibraryPatron
from app.services import library_csv, library_holdings, library_items, library_patrons, library_time
from app.services import library_circulation_rules as rules
from app.services.library_csv import FileRefused as LoadRefused

__all__ = ["ALIASES", "FIELDS", "LoadRefused", "MAX_BYTES", "MAX_LOAD", "MAX_ROWS", "NO_POLICY", "Plan", "load", "plan"]

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50_000
MAX_LOAD = 5_000
# How many problems, warnings and loans a plan lists.
MAX_LISTED = 200
_CHUNK = 5000

FIELDS: tuple[tuple[str, str], ...] = (
    ("card_number", "Card number"),
    ("barcode", "Barcode"),
    ("loaned_at", "Lent on"),
    ("due_at", "Due"),
    ("renewals", "Renewals"),
    ("last_renewed_at", "Last renewed"),
)
LABELS = dict(FIELDS)

# A Koha checkouts export's columns, and other common names, for the same fields.
ALIASES = {
    "cardnumber": "card_number", "card": "card_number", "patroncard": "card_number",
    "itembarcode": "barcode",
    "issuedate": "loaned_at", "checkoutdate": "loaned_at", "loandate": "loaned_at", "lent": "loaned_at",
    "checkedout": "loaned_at", "dateissued": "loaned_at", "lenton": "loaned_at",
    "datedue": "due_at", "duedate": "due_at", "due": "due_at",
    "renewalscount": "renewals", "timesrenewed": "renewals",
    "lastreneweddate": "last_renewed_at", "lastrenewed": "last_renewed_at",
}
_KNOWN = {
    **{library_csv.header_key(name): name for name, _ in FIELDS},
    **{library_csv.header_key(label): name for name, label in FIELDS},
    **ALIASES,
}

# After why the copy isn't lent to the patron (library_circulation_rules.resolve).
NO_POLICY = "The loan loads without a policy, so it isn't fined or declared lost automatically."


@dataclass
class Row:
    line: int
    card_number: str
    barcode: str
    action: str = "create"  # or "skip": already on loan here to this patron
    patron: LibraryPatron | None = None
    item: BibItem | None = None
    loaned_at: datetime | None = None
    due_at: datetime | None = None
    renewals: int = 0
    last_renewed_at: datetime | None = None
    policy: LibraryLoanPolicy | None = None


@dataclass
class Plan:
    rows: list[Row] = field(default_factory=list)
    read: int = 0
    problems: list[tuple[int, str]] = field(default_factory=list)
    warnings: list[tuple[int, str]] = field(default_factory=list)
    ignored_columns: list[str] = field(default_factory=list)
    now: datetime | None = None

    def count(self, action: str) -> int:
        return sum(1 for r in self.rows if r.action == action)

    def out(self) -> dict:
        made = [r for r in self.rows if r.action == "create"]
        by_policy = Counter(r.policy.name if r.policy is not None else None for r in made)
        return {
            "rows": self.read,
            "create": len(made),
            "skip": self.count("skip"),
            "overdue": sum(1 for r in made if self.now is not None and r.due_at < self.now),
            "without_policy": by_policy[None],
            "ignored_columns": self.ignored_columns,
            "problems": [
                {"line": line, "message": message}
                for line, message in sorted(self.problems, key=lambda p: p[0])[:MAX_LISTED]
            ],
            "problems_total": len(self.problems),
            "warnings": [{"line": line, "message": message} for line, message in self.warnings[:MAX_LISTED]],
            "warnings_total": len(self.warnings),
            "by_policy": sorted(
                ({"policy": name, "loans": n} for name, n in by_policy.items()),
                key=lambda x: (x["policy"] is None, x["policy"] or ""),
            ),
            "loans": [
                {
                    "line": r.line,
                    "card_number": r.card_number,
                    "patron": library_patrons.display_name(r.patron),
                    "barcode": r.barcode,
                    "title": r.item.holding.record.title,
                    "loaned_at": r.loaned_at,
                    "due_at": r.due_at,
                    "policy": r.policy.name if r.policy is not None else None,
                }
                for r in made[:MAX_LISTED]
            ],
        }


def _when(value: str, zone: ZoneInfo, *, end_of_day: bool) -> datetime | None:
    """A date with or without a time, in the library's time zone; a date
    alone is its first minute, or with ``end_of_day`` 23:59, as loans are due."""
    found = library_csv.moment(value)
    if found is None:
        return None
    on, at = found
    return datetime.combine(on, at or (time(23, 59) if end_of_day else time(0)), tzinfo=zone)


def _items(db: Session, org_id: UUID, barcodes: list[str]) -> dict[str, list[BibItem]]:
    """The copies with each barcode, whatever its case: more than one where
    copies' barcodes differ only in case, which the database allows."""
    found: dict[str, list[BibItem]] = {}
    for start in range(0, len(barcodes), _CHUNK):
        for item in (
            db.query(BibItem)
            .options(selectinload(BibItem.holding).selectinload(BibHolding.record),
                     selectinload(BibItem.loan_type), selectinload(BibItem.temporary_loan_type))
            .filter(BibItem.organization_id == org_id,
                    func.lower(BibItem.barcode).in_(barcodes[start:start + _CHUNK]))
        ):
            found.setdefault(item.barcode.lower(), []).append(item)
    return found


def _open_loans(db: Session, org_id: UUID, item_ids: list[UUID]) -> dict[UUID, LibraryLoan]:
    found: dict[UUID, LibraryLoan] = {}
    for start in range(0, len(item_ids), _CHUNK):
        for loan in db.query(LibraryLoan).filter(
            LibraryLoan.organization_id == org_id,
            LibraryLoan.item_id.in_(item_ids[start:start + _CHUNK]),
            LibraryLoan.returned_at.is_(None),
        ):
            found[loan.item_id] = loan
    return found


class _Policies:
    """The policy for each copy and patron, as the circulation rules give it,
    looked up once for each kind of copy and patron."""

    def __init__(self, db: Session, org_id: UUID):
        self.db, self.org_id = db, org_id
        self.found: dict[tuple, tuple[LibraryLoanPolicy | None, str | None]] = {}

    def of(self, item: BibItem, patron: LibraryPatron) -> tuple[LibraryLoanPolicy | None, str | None]:
        """The policy, or None and why the rules don't lend the copy to them."""
        loan_type = library_items.effective_loan_type(item)
        key = (
            library_holdings.effective_location_id(item, item.holding),
            patron.category_id,
            loan_type.loan_type_id if loan_type is not None else None,
            item.material_type_id,
            item.withdrawn, item.not_for_loan, item.restricted,
        )
        if key not in self.found:
            resolution = rules.resolve(self.db, self.org_id, item, patron)
            self.found[key] = (resolution.policy, None) if resolution.loanable else (None, resolution.reason)
        return self.found[key]


def plan(db: Session, org_id: UUID, data: bytes) -> Plan:
    """What loading ``data`` would do, row by row, and what is wrong with it."""
    sheet = library_csv.read_sheet(data, max_bytes=MAX_BYTES, max_rows=MAX_ROWS, known=_KNOWN, labels=LABELS,
                                   noun="loans")
    missing = [LABELS[name] for name in ("card_number", "barcode", "loaned_at", "due_at") if name not in sheet.fields]
    if missing:
        raise LoadRefused(
            f"No column is the {' or the '.join(m.lower() for m in missing)}. Name the columns in the first line: "
            "Card number, Barcode, Lent on and Due."
        )
    now = library_time.now()
    out = Plan(read=len(sheet.rows) + len(sheet.problems), ignored_columns=sheet.ignored,
               problems=list(sheet.problems), now=now)
    zone = library_time.zone(db, org_id)
    patrons = {
        p.card_number.lower(): p
        for p in db.query(LibraryPatron).filter(
            LibraryPatron.organization_id == org_id, LibraryPatron.card_number.isnot(None),
        )
    }
    items = _items(db, org_id, sorted({(cells.get("barcode") or "").lower() for _, cells in sheet.rows} - {""}))
    open_loans = _open_loans(db, org_id, [item.item_id for copies in items.values() for item in copies])
    policies = _Policies(db, org_id)
    seen: dict[str, int] = {}

    for line, raw in sheet.rows:
        problems: list[str] = []
        card, barcode = raw.get("card_number") or "", raw.get("barcode") or ""
        row = Row(line=line, card_number=card, barcode=barcode)
        if not card:
            problems.append("No card number: every loan needs the patron's.")
        else:
            row.patron = patrons.get(card.lower())
            if row.patron is None:
                problems.append(f"No patron here has card number {card}.")
        if not barcode:
            problems.append("No barcode: every loan needs the copy's.")
        elif barcode.lower() in seen:
            problems.append(f"Barcode {barcode} is on line {seen[barcode.lower()]} too: a copy is lent once.")
        else:
            seen[barcode.lower()] = line
            copies = items.get(barcode.lower(), [])
            if not copies:
                problems.append(f"No copy here has barcode {barcode}: load the copies first.")
            elif len(copies) > 1:
                problems.append(
                    f"Copies here have barcodes that differ from {barcode} only in case "
                    f"({', '.join(sorted(c.barcode for c in copies))}), so which one is meant can't be told: "
                    "give one of them another barcode first."
                )
            else:
                row.item = copies[0]

        for name, end_of_day in (("loaned_at", False), ("due_at", True), ("last_renewed_at", False)):
            value = raw.get(name) or ""
            if not value:
                if name != "last_renewed_at":
                    problems.append(f"No {LABELS[name].lower()} date.")
                continue
            when = _when(value, zone, end_of_day=end_of_day)
            if when is None:
                problems.append(f"{LABELS[name]} “{value}” isn't a date written YYYY-MM-DD.")
            else:
                setattr(row, name, when)
        if row.loaned_at is not None and row.loaned_at > now:
            problems.append("It was lent on a day still to come.")
        if row.loaned_at is not None and row.due_at is not None and row.due_at <= row.loaned_at:
            problems.append("It would be due before it was lent.")
        if row.last_renewed_at is not None and (
            row.last_renewed_at > now or (row.loaned_at is not None and row.last_renewed_at < row.loaned_at)
        ):
            problems.append("It was last renewed before it was lent, or on a day still to come.")
        renewals = raw.get("renewals") or "0"
        if re.fullmatch(r"\d{1,4}", renewals):
            row.renewals = int(renewals)
        else:
            problems.append(f"Renewals “{renewals}” isn't a number of times.")

        if row.item is not None and row.patron is not None and not problems:
            held = open_loans.get(row.item.item_id)
            if held is not None:
                if held.patron_id == row.patron.patron_id:
                    row.action = "skip"
                    out.rows.append(row)
                    continue
                problems.append(f"Copy {barcode} is on loan here to someone else already.")
            elif row.item.status != "available":
                label = library_items.STATUS_LABELS.get(row.item.status, row.item.status)
                problems.append(f"Copy {barcode} is “{label}” here, so it can't be on loan: put that right first.")
        if problems:
            out.problems.extend((line, p) for p in problems)
            continue
        row.policy, why = policies.of(row.item, row.patron)
        if row.policy is None:
            out.warnings.append((line, f"{why} {NO_POLICY}"))
        out.rows.append(row)
    return out


def load(db: Session, org_id: UUID, plan_: Plan, user_id: UUID | None) -> dict[str, int]:
    """Lend the copies as ``plan_`` says; the caller commits. Only a plan with
    no problems loads."""
    if plan_.problems:
        raise LoadRefused("Some rows are wrong, so nothing was loaded: put them right and load the file again.")
    if plan_.read > MAX_LOAD:
        raise LoadRefused(
            f"A load lends the copies of at most {MAX_LOAD:,} rows: preview the whole file, then load it in parts of "
            f"{MAX_LOAD:,} rows. A part loaded again lends nothing."
        )
    now = library_time.now()
    for row in plan_.rows:
        if row.action != "create":
            continue
        patron, item = row.patron, row.item
        db.add(LibraryLoan(
            organization_id=org_id,
            patron_id=patron.patron_id,
            item_id=item.item_id,
            loan_policy_id=row.policy.loan_policy_id if row.policy is not None else None,
            loaned_at=row.loaned_at,
            due_at=row.due_at,
            renewals=row.renewals,
            last_renewed_at=row.last_renewed_at,
            # Kept for the statistics after the loan stops naming the patron
            # (services/library_privacy.py), as at the desk.
            patron_category_id=patron.category_id,
        ))
        item.status = "checked_out"
        if item.last_seen_at is None or item.last_seen_at < row.loaned_at:
            item.last_seen_at = row.loaned_at
        item.updated_by_id = user_id
        item.updated_at = now
    db.flush()
    return {"create": plan_.count("create"), "skip": plan_.count("skip")}

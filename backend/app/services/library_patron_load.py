"""Loading patrons from a file, and writing them to one.

A library moving from another system, or a school loading its students
each term, has its patrons in a spreadsheet: a header row naming the
columns, then a row for each patron. ``plan`` reads such a file and says
what loading it would do; ``load`` does it; ``write`` gives the library's
patrons as such a file.

The file. CSV text in UTF-8 (as spreadsheets save "CSV UTF-8"), its cells
separated by commas, semicolons or tabs, at most ``MAX_BYTES`` and
``MAX_ROWS`` patrons.

Columns. Named in the header row, in any order and whatever their case,
by Madrona's names (``FIELDS``, those ``write`` uses) or those of Koha's
patron import (``ALIASES``). Koha's address parts (streetnumber and
streettype around address, then address2, city, state, zipcode, country)
are put together into the address, and its mobile number is the phone
where there is no phone. Columns neither knows are ignored, and the plan
says which. The category is a patron category's code or name.

Matching. Every row needs a card number: a patron is matched by it,
whatever its case, so loading the same file again changes nothing. A card
number on two rows is refused.

- A card number no patron has: a patron registered, as staff register one.
  A family name is needed. The registration starts on the day given, else
  today, and unless an end date is given ends as the category says.
- One a patron has: with ``existing`` ``update`` (the default) the cells
  filled in change the patron, and empty cells leave it as it is; with
  ``skip`` the patron is left alone. A new email address signs the patron
  out of the public catalog, as at the desk.

Checks. Each row is checked as the patron form checks it: lengths, the
email address, dates (YYYY-MM-DD) and a registration that doesn't end
before it starts, the category. If any row is wrong, nothing is loaded:
the plan lists the problems by line, to put right and load again.

A cell a spreadsheet would take for a formula (starting =, +, -, @, a tab
or a carriage return) is written with a ' before it, and that ' is taken
off when the file is read back.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.fastapi_app.schemas.library import EMAIL_PATTERN
from app.models import LibraryPatron, LibraryPatronCategory
from app.services import library_patron_sessions, library_patrons, library_time

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 20_000
# How many problems, and how many patrons' changes, a plan lists.
MAX_LISTED = 200

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FORMULA = ("=", "+", "-", "@", "\t", "\r")

# Madrona's columns, in the order ``write`` gives them: field, header label,
# longest value (None: a date, or the category).
FIELDS: tuple[tuple[str, str, int | None], ...] = (
    ("card_number", "Card number", 64),
    ("family_name", "Family name", 200),
    ("given_names", "Given names", 200),
    ("email", "Email", 320),
    ("phone", "Phone", 50),
    ("address", "Address", 2000),
    ("affiliation", "Affiliation", 300),
    ("research_topic", "Research topic", 4000),
    ("category", "Category", None),
    ("registered_on", "Registered on", None),
    ("expires_on", "Expires on", None),
    ("identity_checked_on", "Identity checked on", None),
    ("rules_accepted_on", "Rules accepted on", None),
    ("notes", "Notes", 10000),
)
LABELS = {name: label for name, label, _ in FIELDS}
_LONGEST = {name: longest for name, _, longest in FIELDS if longest is not None}
_DATES = ("registered_on", "expires_on", "identity_checked_on", "rules_accepted_on")

# Koha's patron import columns, and other common names, for the same fields.
ALIASES = {
    "cardnumber": "card_number", "card": "card_number", "barcode": "card_number",
    "surname": "family_name", "lastname": "family_name",
    "firstname": "given_names", "givenname": "given_names", "forename": "given_names",
    "emailaddress": "email",
    "telephone": "phone",
    "categorycode": "category", "patroncategory": "category",
    "dateenrolled": "registered_on", "registered": "registered_on",
    "dateexpiry": "expires_on", "expires": "expires_on", "expiry": "expires_on",
    "borrowernotes": "notes",
}
# Koha's address parts besides "address", put together into the address.
ADDRESS_PARTS = ("streetnumber", "streettype", "address2", "city", "state", "zipcode", "country")
# Koha's mobile number: the phone, where there is no phone.
_MOBILE = "mobile"


class LoadRefused(ValueError):
    """The file can't be read at all: not text, no header, no card numbers."""


def _key(header: str) -> str:
    return re.sub(r"[\s_\-.]+", "", header.strip().lower())


_KNOWN = {**{_key(name): name for name, _, _ in FIELDS}, **{_key(label): name for name, label, _ in FIELDS}, **ALIASES}


def _unescape(cell: str) -> str:
    """A cell as typed: trimmed, and without the ' written before a formula."""
    cell = cell.strip()
    if len(cell) > 1 and cell[0] == "'" and cell[1] in _FORMULA:
        return cell[1:]
    return cell


def _escape(value: str) -> str:
    if value and value[0] in _FORMULA:
        return "'" + value
    return value


@dataclass
class Row:
    line: int
    card_number: str
    values: dict = field(default_factory=dict)
    patron: LibraryPatron | None = None
    # create, update, unchanged or skip.
    action: str = "create"
    # The labels of the fields an update changes.
    changes: list[str] = field(default_factory=list)


@dataclass
class Plan:
    # The rows that can be loaded; ``read``, every patron's row in the file.
    rows: list[Row] = field(default_factory=list)
    read: int = 0
    problems: list[tuple[int, str]] = field(default_factory=list)
    ignored_columns: list[str] = field(default_factory=list)

    def count(self, action: str) -> int:
        return sum(1 for r in self.rows if r.action == action)

    def out(self) -> dict:
        changed = [r for r in self.rows if r.action in ("create", "update")]
        return {
            "rows": self.read,
            "create": self.count("create"),
            "update": self.count("update"),
            "unchanged": self.count("unchanged"),
            "skip": self.count("skip"),
            "ignored_columns": self.ignored_columns,
            "problems": [{"line": line, "message": message} for line, message in self.problems[:MAX_LISTED]],
            "problems_total": len(self.problems),
            "changes": [
                {
                    "line": r.line,
                    "card_number": r.card_number,
                    "action": r.action,
                    "name": _name(r),
                    "fields": r.changes,
                }
                for r in changed[:MAX_LISTED]
            ],
        }


def _name(row: Row) -> str:
    family = row.values.get("family_name") or (row.patron.family_name if row.patron else "")
    given = row.values.get("given_names") or (row.patron.given_names if row.patron else None)
    return f"{family}, {given}" if given else family


def _text(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise LoadRefused(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB: load it in parts.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise LoadRefused(
            "The file isn't UTF-8 text. Save it from the spreadsheet as “CSV UTF-8” and load it again."
        ) from None


def _delimiter(first_line: str) -> str:
    counts = {d: first_line.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ","


def _categories(db: Session, org_id: UUID) -> dict[str, LibraryPatronCategory]:
    found: dict[str, LibraryPatronCategory] = {}
    rows = db.query(LibraryPatronCategory).filter(LibraryPatronCategory.organization_id == org_id).all()
    # Names first, so a code that is another category's name doesn't hide it.
    for category in rows:
        found.setdefault(category.name.lower(), category)
    for category in rows:
        if category.code:
            found.setdefault(category.code.lower(), category)
    return found


def _day(value: str) -> date | None:
    if not _DAY.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def plan(db: Session, org_id: UUID, data: bytes, *, existing: str = "update") -> Plan:
    """What loading ``data`` would do, row by row, and what is wrong with it."""
    text = _text(data)
    lines = text.splitlines()
    if not lines or not lines[0].strip():
        raise LoadRefused("The file is empty: its first line should name the columns.")
    reader = csv.reader(io.StringIO(text), delimiter=_delimiter(lines[0]))
    header = next(reader)

    out = Plan()
    columns: dict[int, str] = {}
    parts: dict[int, str] = {}
    for index, name in enumerate(header):
        key = _key(name)
        if not key:
            continue
        if key in ADDRESS_PARTS or key == _MOBILE:
            parts[index] = key
            continue
        known = _KNOWN.get(key)
        if known is None:
            out.ignored_columns.append(name.strip())
        elif known in columns.values():
            raise LoadRefused(f"Two columns are the {LABELS[known].lower()}: keep one and load it again.")
        else:
            columns[index] = known
    if "card_number" not in columns.values():
        raise LoadRefused(
            "No column is the card number. Name the columns in the first line: Card number, Family name, "
            "Given names, Email and so on."
        )

    categories = _categories(db, org_id)
    patrons = {
        p.card_number.lower(): p
        for p in db.query(LibraryPatron).filter(
            LibraryPatron.organization_id == org_id, LibraryPatron.card_number.isnot(None),
        )
    }
    today = library_time.today(db, org_id)
    seen: dict[str, int] = {}

    ended = reader.line_num
    for cells in reader:
        # Where the row starts: a quoted cell may run over several lines.
        line, ended = ended + 1, reader.line_num
        if not any(c.strip() for c in cells):
            continue
        out.read += 1
        if out.read > MAX_ROWS:
            raise LoadRefused(f"The file has more than {MAX_ROWS:,} patrons: load it in parts.")
        if len(cells) > len(header) and any(c.strip() for c in cells[len(header):]):
            out.problems.append((line, "This line has more cells than the first line has columns."))
            continue

        problems: list[str] = []
        raw = {name: _unescape(cells[i]) for i, name in columns.items() if i < len(cells)}
        extra = {key: _unescape(cells[i]) for i, key in parts.items() if i < len(cells)}
        if extra.get(_MOBILE) and not raw.get("phone"):
            raw["phone"] = extra[_MOBILE]
        if any(extra.get(key) for key in ADDRESS_PARTS):
            street = " ".join(p for p in (extra.get("streetnumber"), raw.get("address"), extra.get("streettype")) if p)
            place = " ".join(p for p in (extra.get("state"), extra.get("zipcode")) if p)
            town = ", ".join(p for p in (extra.get("city"), place) if p)
            lines_of = [street, extra.get("address2"), town, extra.get("country")]
            raw["address"] = "\n".join(p for p in lines_of if p)

        card = raw.get("card_number") or ""
        if not card:
            out.problems.append((line, "No card number: every patron loaded needs one."))
            continue
        if card.lower() in seen:
            out.problems.append((line, f"Card number {card} is on line {seen[card.lower()]} too."))
            continue
        seen[card.lower()] = line
        row = Row(line=line, card_number=card, patron=patrons.get(card.lower()))
        if row.patron is not None and existing == "skip":
            # Left alone, so what its cells say doesn't matter.
            row.action = "skip"
            out.rows.append(row)
            continue

        values: dict = row.values
        for name, value in raw.items():
            if not value:
                continue
            if name in _DATES:
                day = _day(value)
                if day is None:
                    problems.append(f"{LABELS[name]} “{value}” isn't a date written YYYY-MM-DD.")
                else:
                    values[name] = day
            elif name == "category":
                category = categories.get(value.lower())
                if category is None:
                    problems.append(f"No patron category is called “{value}”.")
                else:
                    values["category"] = category
            else:
                longest = _LONGEST[name]
                if len(value) > longest:
                    problems.append(f"{LABELS[name]} is longer than {longest:,} characters.")
                elif name == "email" and not EMAIL_PATTERN.match(value):
                    problems.append(f"Email “{value}” isn't an email address such as name@example.org.")
                else:
                    values[name] = value

        if row.patron is None:
            if "family_name" not in values and not raw.get("family_name"):
                problems.append("A new patron needs a family name.")
            registered = values.get("registered_on") or today
            expires = values.get("expires_on")
            if expires is None and values.get("category") is not None and values["category"].registration_months:
                expires = library_patrons.add_months(registered, values["category"].registration_months)
        else:
            registered = values.get("registered_on") or row.patron.registered_on
            expires = values.get("expires_on", row.patron.expires_on)
        if expires is not None and registered is not None and expires < registered:
            problems.append("The registration would end before it starts.")
        if problems:
            out.problems.extend((line, p) for p in problems)
            continue
        if row.patron is not None:
            row.changes = [LABELS[name] for name in _changed(row.patron, values)]
            row.action = "update" if row.changes else "unchanged"
        out.rows.append(row)
    return out


def _changed(patron: LibraryPatron, values: dict) -> list[str]:
    changed = []
    for name, _, _ in FIELDS:
        if name not in values:
            continue
        if name == "category":
            if patron.category_id != values["category"].patron_category_id:
                changed.append(name)
        elif name == "card_number":
            # Matched whatever its case: a change of case is a change.
            if patron.card_number != values[name]:
                changed.append(name)
        elif getattr(patron, name) != values[name]:
            changed.append(name)
    return changed


def load(db: Session, org_id: UUID, plan_: Plan, user_id: UUID | None) -> dict[str, int]:
    """Register and change patrons as ``plan_`` says; the caller commits.
    Only a plan with no problems loads."""
    if plan_.problems:
        raise LoadRefused("Some rows are wrong, so nothing was loaded: put them right and load the file again.")
    now = datetime.now(timezone.utc)
    today = library_time.today(db, org_id)
    for row in plan_.rows:
        values = dict(row.values)
        category = values.pop("category", None)
        if row.action == "create":
            values.setdefault("registered_on", today)
            if "expires_on" not in values and category is not None and category.registration_months:
                values["expires_on"] = library_patrons.add_months(values["registered_on"], category.registration_months)
            db.add(LibraryPatron(
                organization_id=org_id,
                category_id=category.patron_category_id if category is not None else None,
                created_by_id=user_id,
                updated_by_id=user_id,
                **values,
            ))
        elif row.action == "update":
            patron = row.patron
            if "email" in values and (values["email"] or "").lower() != (patron.email or "").lower():
                library_patron_sessions.end_sessions(patron)
            if category is not None:
                patron.category_id = category.patron_category_id
            for name, value in values.items():
                setattr(patron, name, value)
            patron.updated_by_id = user_id
            patron.updated_at = now
    db.flush()
    return {action: plan_.count(action) for action in ("create", "update", "unchanged", "skip")}


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _cell(patron: LibraryPatron, name: str) -> str:
    if name == "category":
        category = patron.category
        return _escape(category.code or category.name) if category is not None else ""
    value = getattr(patron, name)
    if value is None:
        return ""
    if isinstance(value, date):
        return value.isoformat()
    return _escape(str(value))


def write(patrons) -> str:
    """``patrons`` as a file ``plan`` reads back: CSV, a header row of
    Madrona's column names, a row each."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([label for _, label, _ in FIELDS])
    for patron in patrons:
        writer.writerow([_cell(patron, name) for name, _, _ in FIELDS])
    return buffer.getvalue()


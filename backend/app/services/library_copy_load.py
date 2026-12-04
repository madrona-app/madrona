"""Loading copies from a file: a library's collection, moved from another system.

A library moving here brings its records as MARC (services/marc_import.py)
and its copies as a spreadsheet of the old system's items: a header row
naming the columns, then a row for each copy. ``plan`` reads such a file
and says what loading it would do; ``load`` does it.

The file. CSV text in UTF-8, its cells separated by commas, semicolons or
tabs, at most ``MAX_BYTES`` and ``MAX_ROWS`` copies: a collection's whole
export previews at once. A load adds at most ``MAX_LOAD`` rows' copies, a
part that loads well within a request with each copy's history written, so
a larger file is previewed whole and then loaded in parts (the page does
this); a part loaded again adds nothing.

Columns. Named in the header row, in any order and whatever their case, by
Madrona's names (``FIELDS``) or those of a Koha items export and other
common ones (``ALIASES``). Columns neither knows are ignored, and the plan
says which.

Which record. Each copy belongs to a record already in the library, found by
the first of these the row has that finds one:

- **Record**: this library's own record id;
- **Record number**: the old system's number for the record. A record
  loaded from MARC keeps the fields it came with, so this is the number in
  its 001, else in a 999 $c (where Koha writes its biblionumber), else in a
  035 (the number after the "(code)");
- **ISBN** (10 or 13 digits, either form), **LCCN**, **OCLC number**.

An identifier more than one record has can't say which, and is a problem;
an identifier no record has goes on to the next. A row no record matches is
a problem.

Where. The location is a shelving location's code, name or path ("Main
Library, Reference"). Where several have that code or name, the branch
(Koha's homebranch) says which: the one inside it. A copy goes into its
record's holding at that location, or a new one there with the copy's call
number; a copy with no location goes into the record's first holding, or a
new one. A copy keeps a call number of its own only when it differs from
its holding's.

What. Material and loan types by code or name. The status: on the shelf
(the default), in processing, missing or lost; a copy on loan loads as on
the shelf, and the loans file then lends it (services/library_loan_load.py).
The flags (withdrawn, damaged, not for loan, restricted) take yes or no, 1
or 0, or any number as Koha writes them, nonzero for yes; Koha's itemlost
makes the copy lost unless a status says otherwise. A replacement cost of 0
is none. The dates added and last seen are YYYY-MM-DD, with a time or not.

Matching copies. Every row needs a barcode, matched whatever its case: a
barcode a copy here already has is left alone, so loading the same file
again adds nothing. A barcode on two rows is refused.

If any row is wrong, nothing is loaded: the plan lists the problems by
line, to put right and load again. The plan also counts the copies by
location and status, to set beside the old system's own counts.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session
from sqlalchemy.types import String

from app.models import (
    BIB_ITEM_FLAGS,
    BIB_ITEM_STAFF_STATUSES,
    BibHolding,
    BibItem,
    BibRecord,
    LibraryLoanType,
    LibraryMaterialType,
    ShelvingLocation,
)
from app.services import library_csv, library_items, library_locations, library_time
from app.services.copy_catalog import CopyCatalogError, isbn_forms, normalize_lccn
from app.services.library_csv import FileRefused as LoadRefused

__all__ = ["ALIASES", "FIELDS", "LoadRefused", "MAX_BYTES", "MAX_LOAD", "MAX_ROWS", "Plan", "load", "plan"]

# The MARC import's limit too, and within what the web server passes on.
MAX_BYTES = 30 * 1024 * 1024
MAX_ROWS = 150_000
MAX_LOAD = 5_000
# How many problems, and how many copies, a plan lists.
MAX_LISTED = 200

# Madrona's columns: field, header label, longest value (None: not text).
FIELDS: tuple[tuple[str, str, int | None], ...] = (
    ("barcode", "Barcode", 100),
    ("record_id", "Record", None),
    ("record_number", "Record number", None),
    ("isbn", "ISBN", None),
    ("lccn", "LCCN", None),
    ("oclc_number", "OCLC number", None),
    ("location", "Location", None),
    ("branch", "Branch", None),
    ("call_number", "Call number", 100),
    ("copy_number", "Copy number", 50),
    ("enumeration", "Enumeration", 255),
    ("chronology", "Chronology", 255),
    ("material_type", "Material type", None),
    ("loan_type", "Loan type", None),
    ("status", "Status", None),
    ("withdrawn", "Withdrawn", None),
    ("damaged", "Damaged", None),
    ("not_for_loan", "Not for loan", None),
    ("restricted", "Restricted", None),
    ("lost", "Lost", None),
    ("replacement_cost", "Replacement cost", None),
    ("added_on", "Added on", None),
    ("last_seen_on", "Last seen on", None),
    ("condition_note", "Condition", 10000),
)
LABELS = {name: label for name, label, _ in FIELDS}
_LONGEST = {name: longest for name, _, longest in FIELDS if longest is not None}

# A Koha items export's columns, and other common names, for the same fields.
ALIASES = {
    "itembarcode": "barcode",
    "recordid": "record_id",
    "biblionumber": "record_number", "bibnumber": "record_number", "controlnumber": "record_number",
    "bibid": "record_number", "titlenumber": "record_number",
    "oclc": "oclc_number",
    "shelvinglocation": "location", "homelocation": "location", "permanentlocation": "location",
    "homebranch": "branch", "library": "branch",
    "itemcallnumber": "call_number", "callno": "call_number",
    "copynumber": "copy_number", "copy": "copy_number",
    "enumchron": "enumeration", "volume": "enumeration",
    "itype": "material_type", "itemtype": "material_type",
    "notforloan": "not_for_loan",
    "itemlost": "lost",
    "replacementprice": "replacement_cost",
    "dateaccessioned": "added_on", "dateadded": "added_on",
    "datelastseen": "last_seen_on", "lastseen": "last_seen_on",
}
_KNOWN = {
    **{library_csv.header_key(name): name for name, _, _ in FIELDS},
    **{library_csv.header_key(label): name for name, label, _ in FIELDS},
    **ALIASES,
}
# How a record is found, in order; "record_number" is found in three places.
MATCH_KEYS = ("record_id", "record_number", "isbn", "lccn", "oclc_number")
_YES = {"1", "yes", "y", "true", "t", "x"}
_NO = {"0", "no", "n", "false", "f"}
_STATUS_KEYS = {
    **{key: key for key in BIB_ITEM_STAFF_STATUSES},
    **{library_items.STATUS_LABELS[key].lower(): key for key in BIB_ITEM_STAFF_STATUSES},
    "in processing": "in_processing", "on the shelf": "available", "on shelf": "available",
}
_COST = re.compile(r"^[$£€]?\s*(\d+(?:\.\d{1,2})?)$")
_ISBN_TOKEN = re.compile(r"[^0-9X]")
_OCLC_PREFIX = re.compile(r"^(?:\(ocolc\))?\s*(?:ocm|ocn|on)?", re.IGNORECASE)


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def _isbn(value: str | None) -> str | None:
    """The first ISBN in a cell ("0316769487 (pbk.)"), as digits."""
    token = (value or "").strip().split()[0] if (value or "").strip() else ""
    cleaned = _ISBN_TOKEN.sub("", token.upper())
    return cleaned if len(cleaned) in (10, 13) else None


def _lccn(value: str | None) -> str | None:
    try:
        return normalize_lccn(value) if value and value.strip() else None
    except CopyCatalogError:
        return None


def _oclc(value: str | None) -> str | None:
    number = _OCLC_PREFIX.sub("", (value or "").strip()).lstrip("0")
    return number or None


def _yes(value: str) -> bool | None:
    """yes/no, 1/0, true/false, or a number (nonzero: yes); None if none."""
    v = value.strip().lower()
    if v in _YES:
        return True
    if v in _NO:
        return False
    if re.fullmatch(r"-?\d+", v):
        return int(v) != 0
    return None


@dataclass
class Row:
    line: int
    barcode: str
    action: str = "create"  # or "skip": a copy here has the barcode
    record_id: UUID | None = None
    matched_by: str | None = None
    location_id: UUID | None = None
    # The holding the copy goes into; None: a new one, made by ``load``.
    holding_id: UUID | None = None
    values: dict = field(default_factory=dict)


@dataclass
class Plan:
    rows: list[Row] = field(default_factory=list)
    read: int = 0
    problems: list[tuple[int, str]] = field(default_factory=list)
    ignored_columns: list[str] = field(default_factory=list)
    new_holdings: int = 0
    # The holdings to make, for each record and location, with the call
    # number of the first copy going into each.
    holding_calls: dict[tuple[UUID, UUID | None], str | None] = field(default_factory=dict)
    titles: dict[UUID, str] = field(default_factory=dict)
    places: dict[UUID, str] = field(default_factory=dict)

    def count(self, action: str) -> int:
        return sum(1 for r in self.rows if r.action == action)

    def out(self) -> dict:
        made = [r for r in self.rows if r.action == "create"]
        by_location = Counter(r.location_id for r in made)
        by_status = Counter(r.values.get("status", "available") for r in made)
        matched = Counter(r.matched_by for r in made)
        return {
            "rows": self.read,
            "create": len(made),
            "skip": self.count("skip"),
            "new_holdings": self.new_holdings,
            "ignored_columns": self.ignored_columns,
            "problems": [
                {"line": line, "message": message}
                for line, message in sorted(self.problems, key=lambda p: p[0])[:MAX_LISTED]
            ],
            "problems_total": len(self.problems),
            "matched_by": [{"key": key, "label": LABELS[key], "copies": matched[key]} for key in MATCH_KEYS if matched[key]],
            "by_location": sorted(
                ({"location": self.places.get(loc) if loc else None, "copies": n} for loc, n in by_location.items()),
                key=lambda x: (x["location"] is None, x["location"] or ""),
            ),
            "by_status": [
                {"status": key, "label": library_items.STATUS_LABELS[key], "copies": by_status[key]}
                for key in BIB_ITEM_STAFF_STATUSES if by_status[key]
            ],
            "withdrawn": sum(1 for r in made if r.values.get("withdrawn")),
            "copies": [
                {
                    "line": r.line,
                    "barcode": r.barcode,
                    "title": self.titles.get(r.record_id, ""),
                    "location": self.places.get(r.location_id) if r.location_id else None,
                    "matched_by": LABELS[r.matched_by],
                }
                for r in made[:MAX_LISTED]
            ],
        }


class _Records:
    """The library's records, found by each identifier a row may give."""

    def __init__(self, db: Session, org_id: UUID, numbers: set[str]):
        self.titles: dict[UUID, str] = {}
        self.by: dict[str, dict[str, set[UUID]]] = {key: {} for key in MATCH_KEYS}
        for record_id, title, isbn, lccn, oclc in db.query(
            BibRecord.bib_record_id, BibRecord.title, BibRecord.isbn, BibRecord.lccn, BibRecord.oclc_number,
        ).filter(BibRecord.organization_id == org_id):
            self.titles[record_id] = title
            self.by["record_id"].setdefault(str(record_id), set()).add(record_id)
            for form in isbn_forms(_isbn(isbn)):
                self.by["isbn"].setdefault(form, set()).add(record_id)
            if (key := _lccn(lccn)) is not None:
                self.by["lccn"].setdefault(key, set()).add(record_id)
            if (key := _oclc(oclc)) is not None:
                self.by["oclc_number"].setdefault(key, set()).add(record_id)
        # The old system's numbers, read from the MARC each record came with:
        # 001 first, then 999 $c, then 035; a number found in an earlier
        # place is found there only.
        self.numbers: dict[str, tuple[int, set[UUID]]] = {}
        if numbers:
            found = db.execute(
                text(
                    """
                    SELECT r.bib_record_id, n.place, btrim(n.value) AS value
                    FROM library.bib_records r
                    CROSS JOIN LATERAL (
                        SELECT 1, v #>> '{}' FROM jsonb_path_query(r.marc_json, 'lax $.fields[*]."001"') v
                        UNION ALL
                        SELECT 2, v #>> '{}' FROM jsonb_path_query(r.marc_json, 'lax $.fields[*]."999".subfields[*].c') v
                        UNION ALL
                        SELECT 3, regexp_replace(v #>> '{}', '^\\([^)]*\\)', '')
                        FROM jsonb_path_query(r.marc_json, 'lax $.fields[*]."035".subfields[*].a') v
                    ) AS n(place, value)
                    WHERE r.organization_id = :org AND r.marc_json IS NOT NULL AND btrim(n.value) = ANY(:numbers)
                    """
                ).bindparams(bindparam("numbers", type_=ARRAY(String))),
                {"org": org_id, "numbers": sorted(numbers)},
            )
            for record_id, place, value in found:
                best = self.numbers.get(value)
                if best is None or place < best[0]:
                    self.numbers[value] = (place, {record_id})
                elif place == best[0]:
                    best[1].add(record_id)

    def find(self, key: str, value: str) -> set[UUID]:
        if key == "record_number":
            return self.numbers.get(value, (0, set()))[1]
        if key == "isbn":
            forms = isbn_forms(_isbn(value))
            return set().union(*(self.by["isbn"].get(f, set()) for f in forms)) if forms else set()
        if key == "lccn":
            value = _lccn(value) or ""
        elif key == "oclc_number":
            value = _oclc(value) or ""
        elif key == "record_id":
            value = value.lower()
        return self.by[key].get(value, set())


class _Places:
    """The library's shelving locations, by code, name and path."""

    def __init__(self, db: Session, org_id: UUID):
        paths = library_locations.location_paths(db, org_id)
        self.path = {loc_id: where.path for loc_id, where in paths.items()}
        self.parent: dict[UUID, UUID | None] = {}
        self.by: dict[str, set[UUID]] = {}
        for loc_id, parent_id, code, name in db.query(
            ShelvingLocation.location_id, ShelvingLocation.parent_id, ShelvingLocation.code, ShelvingLocation.name,
        ).filter(ShelvingLocation.organization_id == org_id):
            self.parent[loc_id] = parent_id
            for key in (code, name, self.path.get(loc_id)):
                if key:
                    self.by.setdefault(_norm(key), set()).add(loc_id)

    def _within(self, loc_id: UUID, branches: set[UUID]) -> bool:
        seen: set[UUID] = set()
        current: UUID | None = loc_id
        while current is not None and current not in seen:
            if current in branches:
                return True
            seen.add(current)
            current = self.parent.get(current)
        return False

    def find(self, location: str, branch: str) -> tuple[UUID | None, str | None]:
        """The location, and a problem when there is none or no telling which."""
        named, what = (location, LABELS["location"]) if location else (branch, LABELS["branch"])
        found = self.by.get(_norm(named), set())
        if not found:
            return None, f"No shelving location is called “{named}” ({what.lower()})."
        if location and branch and len(found) > 1:
            inside = {loc for loc in found if self._within(loc, self.by.get(_norm(branch), set()))}
            if len(inside) == 1:
                return next(iter(inside)), None
        if len(found) > 1:
            example = sorted(self.path[loc] for loc in found)[0]
            return None, (
                f"{len(found)} shelving locations are called “{named}”: name one by its path, as “{example}”, "
                "or give the branch it is in."
            )
        return next(iter(found)), None


def _types(db: Session, org_id: UUID, model, key) -> dict[str, UUID]:
    found: dict[str, UUID] = {}
    rows = db.query(model).filter(model.organization_id == org_id).all()
    # Names first, so a code that is another type's name doesn't hide it.
    for row in rows:
        found.setdefault(row.name.lower(), getattr(row, key))
    for row in rows:
        if row.code:
            found.setdefault(row.code.lower(), getattr(row, key))
    return found


def _when(value: str, zone: ZoneInfo) -> datetime | None:
    found = library_csv.moment(value)
    if found is None:
        return None
    on, at = found
    return datetime.combine(on, at or time(0), tzinfo=zone)


def plan(db: Session, org_id: UUID, data: bytes) -> Plan:
    """What loading ``data`` would do, row by row, and what is wrong with it."""
    sheet = library_csv.read_sheet(data, max_bytes=MAX_BYTES, max_rows=MAX_ROWS, known=_KNOWN, labels=LABELS,
                                   noun="copies")
    if "barcode" not in sheet.fields:
        raise LoadRefused("No column is the barcode. Name the columns in the first line: Barcode, Record number, "
                          "ISBN, Location and so on.")
    if not sheet.fields & set(MATCH_KEYS):
        raise LoadRefused("No column says which record each copy belongs to: give the record number, the ISBN, "
                          "the LCCN or the OCLC number.")

    out = Plan(read=len(sheet.rows) + len(sheet.problems), ignored_columns=sheet.ignored,
               problems=list(sheet.problems))
    numbers = {cells["record_number"] for _, cells in sheet.rows if cells.get("record_number")}
    records = _Records(db, org_id, numbers)
    places = _Places(db, org_id)
    out.titles, out.places = records.titles, places.path
    material_types = _types(db, org_id, LibraryMaterialType, "material_type_id")
    loan_types = _types(db, org_id, LibraryLoanType, "loan_type_id")
    barcodes = {
        b.lower() for (b,) in db.query(BibItem.barcode).filter(
            BibItem.organization_id == org_id, BibItem.barcode.isnot(None),
        )
    }
    # Each record's holdings, oldest first.
    holdings: dict[UUID, list[tuple[UUID, UUID | None, str | None]]] = {}
    for holding_id, record_id, location_id, call_number in (
        db.query(BibHolding.holding_id, BibHolding.bib_record_id, BibHolding.location_id, BibHolding.call_number)
        .filter(BibHolding.organization_id == org_id)
        .order_by(BibHolding.created_at, BibHolding.holding_id)
    ):
        holdings.setdefault(record_id, []).append((holding_id, location_id, call_number))
    zone = library_time.zone(db, org_id)
    new_holdings: dict[tuple[UUID, UUID | None], str | None] = {}
    seen: dict[str, int] = {}

    for line, raw in sheet.rows:
        barcode = raw.get("barcode") or ""
        if not barcode:
            out.problems.append((line, "No barcode: every copy loaded needs one."))
            continue
        if len(barcode) > _LONGEST["barcode"]:
            out.problems.append((line, f"Barcode is longer than {_LONGEST['barcode']} characters."))
            continue
        if barcode.lower() in seen:
            out.problems.append((line, f"Barcode {barcode} is on line {seen[barcode.lower()]} too."))
            continue
        seen[barcode.lower()] = line
        row = Row(line=line, barcode=barcode)
        if barcode.lower() in barcodes:
            # Left alone, so what its cells say doesn't matter.
            row.action = "skip"
            out.rows.append(row)
            continue

        problems: list[str] = []
        given = [(key, raw[key]) for key in MATCH_KEYS if raw.get(key)]
        for key, value in given:
            found = records.find(key, value)
            if len(found) > 1:
                problems.append(f"{len(found)} records have {LABELS[key]} {value}: give one that only one record has.")
                break
            if found:
                row.record_id, row.matched_by = next(iter(found)), key
                break
        else:
            if given:
                said = ", ".join(f"{LABELS[k]} {v}" for k, v in given)
                problems.append(f"No record in the library has {said}.")
            else:
                problems.append("Nothing says which record this copy belongs to.")

        location, branch = raw.get("location") or "", raw.get("branch") or ""
        if location or branch:
            row.location_id, problem = places.find(location, branch)
            if problem:
                problems.append(problem)

        values = row.values
        for name, value in raw.items():
            if not value or name in MATCH_KEYS or name in ("barcode", "location", "branch"):
                continue
            if name in ("material_type", "loan_type"):
                known = (material_types if name == "material_type" else loan_types).get(value.lower())
                if known is None:
                    problems.append(f"No {LABELS[name].lower()} is called “{value}”.")
                else:
                    values[f"{name}_id"] = known
            elif name == "status":
                status = _STATUS_KEYS.get(value.lower())
                if status is None:
                    problems.append(
                        f"Status “{value}” isn't one a copy loads with: available, in processing, missing or lost. "
                        "A copy on loan loads as available, and the loans file lends it."
                    )
                else:
                    values["status"] = status
            elif name in (*BIB_ITEM_FLAGS, "lost"):
                yes = _yes(value)
                if yes is None:
                    problems.append(f"{LABELS[name]} “{value}” isn't yes or no.")
                elif yes:
                    values[name] = True
            elif name == "replacement_cost":
                # Thousands written with commas, not a decimal comma.
                found_cost = _COST.match(re.sub(r",(?=\d{3}\b)", "", value))
                try:
                    cost = Decimal(found_cost.group(1)) if found_cost else None
                except InvalidOperation:
                    cost = None
                if cost is None or cost >= Decimal("100000000"):
                    problems.append(f"Replacement cost “{value}” isn't an amount such as 24.95.")
                elif cost > 0:
                    values["replacement_cost"] = cost
            elif name in ("added_on", "last_seen_on"):
                when = _when(value, zone)
                if when is None:
                    problems.append(f"{LABELS[name]} “{value}” isn't a date written YYYY-MM-DD.")
                else:
                    values["created_at" if name == "added_on" else "last_seen_at"] = when
            else:
                longest = _LONGEST[name]
                if len(value) > longest:
                    problems.append(f"{LABELS[name]} is longer than {longest:,} characters.")
                else:
                    values[name] = value
        if values.pop("lost", False) and "status" not in values:
            values["status"] = "lost"
        if problems:
            out.problems.extend((line, p) for p in problems)
            continue

        # The holding: the record's at that location, or its first when no
        # location is given; else a new one, one for each record and place.
        held = holdings.get(row.record_id, [])
        if row.location_id is None and held:
            chosen = held[0]
        else:
            chosen = next((h for h in held if h[1] == row.location_id), None)
        if chosen is not None:
            row.holding_id = chosen[0]
            holding_call = chosen[2]
        else:
            key = (row.record_id, row.location_id)
            new_holdings.setdefault(key, values.get("call_number"))
            holding_call = new_holdings[key]
        if values.get("call_number") == holding_call:
            values.pop("call_number", None)
        out.rows.append(row)

    out.new_holdings = len(new_holdings)
    out.holding_calls = new_holdings
    return out


def load(db: Session, org_id: UUID, plan_: Plan, user_id: UUID | None) -> dict[str, int]:
    """Add the copies, and the holdings they need, as ``plan_`` says; the
    caller commits. Only a plan with no problems loads."""
    if plan_.problems:
        raise LoadRefused("Some rows are wrong, so nothing was loaded: put them right and load the file again.")
    if plan_.read > MAX_LOAD:
        raise LoadRefused(
            f"A load adds the copies of at most {MAX_LOAD:,} rows: preview the whole file, then load it in parts of "
            f"{MAX_LOAD:,} rows. A part loaded again adds nothing."
        )
    made: dict[tuple[UUID, UUID | None], UUID] = {}
    for row in plan_.rows:
        if row.action != "create":
            continue
        holding_id = row.holding_id
        if holding_id is None:
            key = (row.record_id, row.location_id)
            if key not in made:
                made[key] = uuid.uuid4()
                db.add(BibHolding(
                    holding_id=made[key], organization_id=org_id, bib_record_id=row.record_id,
                    location_id=row.location_id, call_number=plan_.holding_calls.get(key),
                    created_by_id=user_id, updated_by_id=user_id,
                ))
            holding_id = made[key]
        db.add(BibItem(
            organization_id=org_id, holding_id=holding_id, barcode=row.barcode,
            created_by_id=user_id, updated_by_id=user_id, **row.values,
        ))
    db.flush()
    return {"create": plan_.count("create"), "skip": plan_.count("skip"), "new_holdings": len(made)}

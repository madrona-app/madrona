"""Interlibrary loan: the directory of libraries as a spreadsheet (CSV).

``write`` gives every library a row: its entry, which libraries it asks first
and which it never asks, and who works for it. ``load`` reads such a file:

  * A row is for the library that has its code. A code no library has adds
    one. Nothing is removed: a library the file leaves out stays as it is.
  * Only the columns the file has are changed. An empty cell empties what can
    be empty, and leaves what can't (EMPTY_LEAVES) as it is.
  * All of it or none: if anything is wrong in any row, nothing is changed.
  * People are put on a library's staff by their email address. One who isn't
    in the organization yet is named, and left out.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.fastapi_app.schemas.ill import IllLibraryUpdate
from app.models import ConnectorInstance, IllLenderPreference, IllLibrary, IllLibraryStaff, OrganizationMembership, User
from app.models.ill import ILL_LIBRARY_KINDS, ILL_WEEKDAYS
from app.services import ill_libraries, ill_outside, ill_requests, ill_routing, library_csv
from app.services.ill_search import FORMATS
from app.services.library_csv import FileRefused

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 2000

# Each column, with what it is called; in the order they are written.
LABELS = {
    "code": "Code", "name": "Name", "kind": "Kind", "is_active": "In the group", "outside": "Outside the group",
    "lends": "Lends", "borrows": "Borrows", "contact_name": "Contact", "email": "Email", "phone": "Phone",
    "website": "Website", "street": "Street", "city": "City", "state": "State", "postal_code": "Postal code",
    "courier_stop": "Courier stop", "delivery_note": "Delivery note", "mon": "Monday", "tue": "Tuesday",
    "wed": "Wednesday", "thu": "Thursday", "fri": "Friday", "sat": "Saturday", "sun": "Sunday",
    "lending_policy": "Lending policy", "loan_days": "Loan days", "max_renewals": "Renewals",
    "renewal_days": "Renewal days", "lend_at_once": "Requests at once", "formats_not_lent": "Not lent",
    "preferred": "Asks first", "blocked": "Never asks", "notify": "Emailed", "reader_requests": "Reader requests",
    "email_readers": "Readers emailed", "reader_limit": "Reader limit", "connector_instance_id": "Catalog",
    "branch_codes": "Codes on copies", "system_id": "Reached through", "symbol": "Symbol", "staff": "Staff",
    "managers": "Managers", "admin_note": "Note",
}
# What else they may be called.
_ALSO = {
    "code": ("Library code",), "name": ("Library", "Library name"), "kind": ("Type", "Library type"),
    "contact_name": ("Contact name", "Contact person"), "email": ("Email address", "E-mail"), "phone": ("Telephone",),
    "website": ("Web site", "URL"), "street": ("Address", "Street address"), "city": ("Town", "Town or city"),
    "postal_code": ("Zip", "Zip code", "Postcode"), "courier_stop": ("Courier", "Route"),
    "preferred": ("Preferred", "Preferred lenders"), "blocked": ("Blocked", "Blocked lenders"),
    "connector_instance_id": ("Connection",), "branch_codes": ("Branch codes",),
}
_KNOWN = {library_csv.header_key(name): column
          for column, label in LABELS.items() for name in (label, *_ALSO.get(column, ()))}

# An empty cell leaves these as they are.
EMPTY_LEAVES = frozenset({"name", "kind", "is_active", "outside", "lends", "borrows", "notify"})
# Not fields of the library's own.
_LINKED = frozenset({"preferred", "blocked", "staff", "managers"})
_NEW = {"kind": "public", "lends": True, "borrows": True, "is_active": True, "outside": False, "notify": "each",
        "branch_codes": [], "hours": {}, "formats_not_lent": []}


class _Wrong(ValueError):
    """What is wrong with a cell."""


def _yes_or_no(cell: str) -> bool:
    said = cell.lower()
    if said in ("yes", "y", "true", "1"):
        return True
    if said in ("no", "n", "false", "0"):
        return False
    raise _Wrong(f"“{cell}” should be Yes or No")


def _number(cell: str) -> int:
    if not re.fullmatch(r"[0-9]{1,4}", cell):
        raise _Wrong(f"“{cell}” should be a whole number")
    return int(cell)


def _one_of(*values: str) -> Callable[[str], str]:
    def read(cell: str) -> str:
        if cell.lower() not in values:
            raise _Wrong(f"“{cell}” should be {', '.join(values[:-1])} or {values[-1]}")
        return cell.lower()

    return read


def _several(cell: str) -> list[str]:
    return list(dict.fromkeys(x for x in (x.strip() for x in re.split(r"[;,\r\n]", cell)) if x))


_FORMAT_NAMES = {**{k: k for k in FORMATS}, **{label.lower(): k for k, label in FORMATS.items()}}


def _formats(cell: str) -> list[str]:
    said = _several(cell)
    strange = [x for x in said if x.lower() not in _FORMAT_NAMES]
    if strange:
        raise _Wrong(f"“{strange[0]}” isn't a format. They are: {', '.join(FORMATS.values())}")
    return [_FORMAT_NAMES[x.lower()] for x in said]


_READ: dict[str, Callable[[str], Any]] = {
    **dict.fromkeys(("is_active", "outside", "lends", "borrows", "email_readers"), _yes_or_no),
    **dict.fromkeys(("loan_days", "max_renewals", "renewal_days", "lend_at_once", "reader_limit"), _number),
    "kind": _one_of(*ILL_LIBRARY_KINDS), "notify": _one_of("each", "daily", "never"),
    "reader_requests": _one_of("off", "review", "direct"), "formats_not_lent": _formats, "branch_codes": _several,
}


@dataclass
class _Entry:
    """A library, with what is kept apart from it."""
    library: IllLibrary
    preferred: list[IllLibrary] = field(default_factory=list)
    blocked: list[IllLibrary] = field(default_factory=list)
    # Who works for it, and whether they manage it.
    staff: dict[uuid.UUID, bool] = field(default_factory=dict)
    # The line it is on, if the file has it; and what is wrong there.
    line: int | None = None
    problems: list[str] = field(default_factory=list)
    before: dict[str, str] | None = None


class _Directory:
    """The directory, as it is and as a file would have it."""

    def __init__(self, db: Session, org_id: uuid.UUID):
        self.db, self.org_id = db, org_id
        libraries = db.query(IllLibrary).filter(IllLibrary.organization_id == org_id).order_by(
            func.lower(IllLibrary.name)).all()
        self.entries = [_Entry(x) for x in libraries]
        by_id = {e.library.library_id: e for e in self.entries}
        for p in db.query(IllLenderPreference).filter(IllLenderPreference.organization_id == org_id).order_by(
                IllLenderPreference.rank):
            own, lender = by_id[p.library_id], by_id[p.lender_id].library
            (own.preferred if p.preference == "preferred" else own.blocked).append(lender)
        self.people: dict[uuid.UUID, str] = {}
        for member, email in db.query(IllLibraryStaff, User.email).join(
                User, User.user_id == IllLibraryStaff.user_id).filter(IllLibraryStaff.organization_id == org_id):
            by_id[member.library_id].staff[member.user_id] = member.is_manager
            self.people[member.user_id] = email
        self.catalogs = {c.connector_instance_id: c.name for c in ill_libraries.connections(db, org_id)}
        self.systems = {c.connector_instance_id: c.name for c in ill_outside.connections(db, org_id).with_entities(
            ConnectorInstance.connector_instance_id, ConnectorInstance.name)}
        for entry in self.entries:
            entry.before = self.cells(entry)

    def cells(self, entry: _Entry) -> dict[str, str]:
        """A library's row."""
        library = entry.library

        def emails(managers: bool) -> str:
            return "; ".join(sorted(self.people[u].lower() for u, is_manager in entry.staff.items() if is_manager == managers))

        said = {
            **{name: getattr(library, name) for name in LABELS if name not in _LINKED and name not in ILL_WEEKDAYS},
            **{day: (library.hours or {}).get(day) for day in ILL_WEEKDAYS},
            "formats_not_lent": [FORMATS[f] for f in library.formats_not_lent or [] if f in FORMATS],
            "connector_instance_id": self.catalogs.get(library.connector_instance_id),
            "system_id": self.systems.get(library.system_id),
            "preferred": [x.code for x in entry.preferred],
            "blocked": sorted((x.code for x in entry.blocked), key=str.lower),
            "staff": emails(False), "managers": emails(True),
        }
        return {name: _cell(said[name]) for name in LABELS}


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return "; ".join(str(x) for x in value)
    return str(value)


def write(db: Session, org_id: uuid.UUID) -> str:
    buffer = io.StringIO()
    out = csv.writer(buffer, lineterminator="\r\n")
    out.writerow(LABELS.values())
    for entry in _Directory(db, org_id).entries:
        out.writerow(library_csv.escape(cell) for cell in (entry.before or {}).values())
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Reading one
# ---------------------------------------------------------------------------

def load(db: Session, org_id: uuid.UUID, data: bytes, user_id: uuid.UUID | None, *, dry_run: bool) -> dict:
    """What loading a file does, done unless it is a ``dry_run`` or something
    is wrong: then whoever called undoes it (rolls back). FileRefused if it
    can't be read at all."""
    sheet = library_csv.read_sheet(data, max_bytes=MAX_BYTES, max_rows=MAX_ROWS, known=_KNOWN, labels=LABELS,
                                   noun="libraries")
    if "code" not in sheet.fields:
        raise FileRefused("The file has no Code column, which says which library each row is.")
    # One at a time.
    ill_requests.settings_of(db, org_id, lock=True)
    with db.no_autoflush:
        loading = _Loading(_Directory(db, org_id), user_id)
        loading.problems += [{"line": line, "code": None, "message": message} for line, message in sheet.problems]
        rows = []
        for line, cells in sheet.rows:
            # Spreadsheets end lines within a cell their own ways.
            cells = {name: cell.replace("\r\n", "\n").replace("\r", "\n") for name, cell in cells.items()}
            entry = loading.entry(line, cells)
            if entry is not None:
                rows.append((entry, cells))
        for entry, cells in rows:
            loading.linked(entry, cells)
        loading.check_unique()
    out = loading.out(dry_run, sheet.ignored)
    if not dry_run and not out["problems"]:
        loading.save()
    return out


class _Loading:
    def __init__(self, directory: _Directory, user_id: uuid.UUID | None):
        self.directory, self.db, self.org_id, self.user_id = directory, directory.db, directory.org_id, user_id
        self.by_code = {e.library.code.lower(): e for e in directory.entries}
        self.problems: list[dict] = []
        self.strangers: list[str] = []
        self._members: dict[str, User] | None = None

    # -- A library's own ---------------------------------------------------

    def entry(self, line: int, cells: dict[str, str]) -> _Entry | None:
        """The library a row is for, changed as it says; None if that can't
        be told."""
        code = cells.get("code", "")
        if not code:
            self._wrong(line, None, "There's no code, which says which library this is")
            return None
        entry = self.by_code.get(code.lower())
        if entry is not None and entry.line is not None:
            self._wrong(line, code, f"Line {entry.line} is for this library too")
            return None
        if entry is None:
            entry = _Entry(IllLibrary(organization_id=self.org_id, created_by_id=self.user_id, updated_by_id=self.user_id,
                                      code=code, **deepcopy(_NEW)))
            self.by_code[code.lower()] = entry
            self.directory.entries.append(entry)
        entry.line = line
        fields = self._fields(entry, cells)
        if entry.before is None and not entry.library.name and not fields.get("name"):
            entry.problems.append("It's a new library: give its name")
        try:
            # The code of one that is here stays as it's written there.
            said = IllLibraryUpdate.model_validate({**fields, **({"code": code} if entry.before is None else {})})
            ill_libraries.change(self.db, self.org_id, entry.library, said.model_dump(exclude_unset=True))
        except ValidationError as error:
            for e in error.errors():
                name = str(e["loc"][0]) if e["loc"] else ""
                label = "Hours" if name == "hours" else LABELS.get(name, name)
                entry.problems.append(f"{label}: {e['msg'].removeprefix('Value error, ')}")
        except ill_libraries.Refused as error:
            entry.problems.append(error.message)
        return entry

    def _fields(self, entry: _Entry, cells: dict[str, str]) -> dict[str, Any]:
        library, fields = entry.library, {}
        for name, cell in cells.items():
            if name == "code" or name in _LINKED or name in ILL_WEEKDAYS:
                continue
            if not cell:
                if name not in EMPTY_LEAVES:
                    fields[name] = None
                continue
            try:
                if name == "connector_instance_id":
                    fields[name] = _named(cell, self.directory.catalogs, library.connector_instance_id)
                elif name == "system_id":
                    fields[name] = _named(cell, self.directory.systems, library.system_id)
                else:
                    fields[name] = _READ[name](cell) if name in _READ else cell
            except _Wrong as wrong:
                entry.problems.append(f"{LABELS[name]}: {wrong}")
        if any(day in cells for day in ILL_WEEKDAYS):
            fields["hours"] = {d: h for d, h in {**(library.hours or {}), **{
                day: cells[day] for day in ILL_WEEKDAYS if day in cells}}.items() if h}
        return fields

    # -- What it has to do with others -------------------------------------

    def linked(self, entry: _Entry, cells: dict[str, str]) -> None:
        """Whom it asks, and who works for it: once every library is known."""
        for name in ("preferred", "blocked"):
            if name in cells:
                setattr(entry, name, [x for x in (self._library(entry, name, said) for said in _several(cells[name])) if x is not None])
        both = [x.code for x in entry.preferred if x in entry.blocked]
        if both:
            entry.problems.append(f"{both[0]} can't be both asked first and never asked")
        if entry.library in (*entry.preferred, *entry.blocked):
            entry.problems.append("A library doesn't borrow from itself")
        if "staff" in cells or "managers" in cells:
            now = {managers: [u for u, m in entry.staff.items() if m == managers] for managers in (False, True)}
            staff = self._people(entry, cells["staff"]) if "staff" in cells else now[False]
            managers = self._people(entry, cells["managers"]) if "managers" in cells else now[True]
            entry.staff = {**dict.fromkeys(staff, False), **dict.fromkeys(managers, True)}

    def _library(self, entry: _Entry, name: str, said: str) -> IllLibrary | None:
        found = self.by_code.get(said.lower())
        if found is None:
            found = next((e for e in self.directory.entries if (e.library.name or "").lower() == said.lower()), None)
        if found is None:
            entry.problems.append(f"{LABELS[name]}: no library has the code “{said}”")
            return None
        return found.library

    def _people(self, entry: _Entry, cell: str) -> list[uuid.UUID]:
        if self._members is None:
            self._members = {u.email.lower(): u for u in self.db.query(User).join(
                OrganizationMembership, OrganizationMembership.user_id == User.user_id).filter(
                OrganizationMembership.organization_id == self.org_id, OrganizationMembership.status == "active",
                User.status == "active")}
        here = {self.directory.people[u].lower(): u for u in entry.staff}
        out = []
        for email in (x.lower() for x in _several(cell.replace(" ", ";"))):
            member = self._members.get(email)
            if email in here:
                out.append(here[email])
            elif member is not None:
                self.directory.people[member.user_id] = member.email
                out.append(member.user_id)
            elif email not in self.strangers:
                self.strangers.append(email)
        return out

    # -- All of them -------------------------------------------------------

    def check_unique(self) -> None:
        for name in ("name", "symbol"):
            seen: dict[str, _Entry] = {}
            # Those the file doesn't have first: it's the file that is wrong.
            for entry in sorted(self.directory.entries, key=lambda e: e.line or 0):
                said = (getattr(entry.library, name) or "").lower()
                first = seen.setdefault(said, entry)
                if said and first is not entry:
                    entry.problems.append(f"{LABELS[name]}: {first.library.code} has that too")

    def _wrong(self, line: int, code: str | None, message: str) -> None:
        self.problems.append({"line": line, "code": code, "message": message})

    def out(self, dry_run: bool, ignored: Iterable[str]) -> dict:
        rows, same = [], 0
        for entry in sorted((e for e in self.directory.entries if e.line is not None), key=lambda e: e.line or 0):
            for message in dict.fromkeys(entry.problems):
                self._wrong(entry.line, entry.library.code, message)
            row = {"line": entry.line, "code": entry.library.code, "name": entry.library.name or "", "changes": []}
            if entry.before is None:
                rows.append({**row, "what": "add"})
                continue
            after = self.directory.cells(entry)
            row["changes"] = [{"column": LABELS[name], "before": entry.before[name], "after": after[name]}
                              for name in LABELS if after[name] != entry.before[name]]
            if row["changes"]:
                rows.append({**row, "what": "change"})
            else:
                same += 1
        add = sum(1 for r in rows if r["what"] == "add")
        return {
            "dry_run": dry_run, "add": add, "change": len(rows) - add, "same": same, "rows": rows,
            "problems": sorted(self.problems, key=lambda p: p["line"]), "ignored": list(ignored),
            "strangers": sorted(self.strangers),
        }

    def save(self) -> None:
        changed = [e for e in self.directory.entries if e.line is not None
                   and (e.before is None or self.directory.cells(e) != e.before)]
        self.db.add_all(e.library for e in changed)
        for e in changed:
            e.library.updated_by_id, e.library.updated_at = self.user_id, func.now()
        # So that new ones have their ids.
        self.db.flush()
        for e in changed:
            ill_libraries.set_staff(e.library, e.staff)
            ill_routing.set_preferences(self.db, self.org_id, e.library.library_id,
                                        [x.library_id for x in e.preferred], [x.library_id for x in e.blocked])
        self.db.flush()


def _named(cell: str, names: dict[uuid.UUID, str], now: uuid.UUID | None) -> uuid.UUID:
    """The connection that is called something: that a library has now, if
    others are called the same."""
    if now is not None and names.get(now, "").lower() == cell.lower():
        return now
    found = [i for i, name in names.items() if name.lower() == cell.lower()]
    if not found:
        raise _Wrong(f"no connection is called “{cell}”")
    if len(found) > 1:
        raise _Wrong(f"more than one connection is called “{cell}”. Choose it in the library's entry")
    return found[0]

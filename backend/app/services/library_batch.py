"""Changing many copies at once: their location, status, types and flags,
or adding a note to each.

Staff choose the copies (``select``): by barcode, in the order given, or
those at a shelving location and those inside it, between two call numbers,
of a material type, with a status. Then the changes (``Changes``): only
the fields given change, each as a copy's own edit would change it
(services/library_items.py), under the same rules: what a request, loan or
hold holds keeps its status and stays in the collection, and a copy
declared lost stays lost until it is checked in
(services/library_copy_changes.py).

``preview`` says, copy by copy, what would change and what can't; ``apply``
makes the changes to those it can, in one transaction, each copy's change
recorded in its history as an edit of it would be (services/entity_audit.py).
A copy the changes leave as it was is counted, not touched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.models import (
    BIB_COPY_NOTE_PRIVATE_BY_DEFAULT,
    BIB_COPY_NOTE_TYPES,
    BIB_ITEM_FLAGS,
    BibCopyNote,
    BibHolding,
    BibItem,
    LibraryLoanType,
    LibraryMaterialType,
    ShelvingLocation,
)
from app.services import library_copy_changes, library_holdings, library_items
from app.services.library_call_numbers import in_range, shelf_key
from app.services.library_locations import location_paths

MAX_COPIES = 5000

# What a batch may change, and what each is called.
FIELDS = {
    "location_id": "Location",
    "temporary_location_id": "Temporary location",
    "material_type_id": "Material type",
    "loan_type_id": "Loan type",
    "temporary_loan_type_id": "Temporary loan type",
    "status": "Status",
    **{flag: library_items.FLAG_LABELS[flag] for flag in BIB_ITEM_FLAGS},
}


class BatchRefused(Exception):
    """A batch that can't be done as asked, and why."""


@dataclass
class Changes:
    """The fields to change (absent: as they are). ``flags`` maps a flag to
    whether it is set, and ``reasons`` a flag set to its reason; ``note``
    is added to each copy."""
    values: dict = field(default_factory=dict)
    flags: dict = field(default_factory=dict)
    reasons: dict = field(default_factory=dict)
    note: dict | None = None

    def item_changes(self) -> dict:
        out = dict(self.values)
        for flag, on in self.flags.items():
            out[flag] = on
            if on and self.reasons.get(flag):
                out[f"{flag}_reason"] = self.reasons[flag]
        return out

    def empty(self) -> bool:
        return not (self.values or self.flags or self.note)


def check_changes(db: Session, org_id: UUID, changes: Changes) -> None:
    """Refuse locations and types that aren't this library's, a status set
    by circulation, and a note that says nothing."""
    if changes.empty():
        raise BatchRefused("Choose what to change.")
    for key in ("location_id", "temporary_location_id"):
        value = changes.values.get(key)
        if value is not None and not db.query(ShelvingLocation.location_id).filter(
            ShelvingLocation.organization_id == org_id, ShelvingLocation.location_id == value,
        ).first():
            raise BatchRefused("That shelving location isn't this library's.")
    for key, model, column in (
        ("material_type_id", LibraryMaterialType, LibraryMaterialType.material_type_id),
        ("loan_type_id", LibraryLoanType, LibraryLoanType.loan_type_id),
        ("temporary_loan_type_id", LibraryLoanType, LibraryLoanType.loan_type_id),
    ):
        value = changes.values.get(key)
        if value is not None and not db.query(column).filter(column == value, model.organization_id == org_id).first():
            raise BatchRefused(f"That {FIELDS[key].lower()} isn't this library's.")
    if "status" in changes.values:
        status = changes.values["status"]
        problem = library_items.status_problem(status) if status else "Choose a status."
        if problem:
            raise BatchRefused(problem)
    if changes.note is not None:
        if changes.note.get("note_type") not in BIB_COPY_NOTE_TYPES:
            raise BatchRefused("A copy note is about the copy's acquisition, provenance, identification, binding, "
                               "or an action taken.")
        if not (changes.note.get("text") or "").strip():
            raise BatchRefused("Write the note.")


# ---------------------------------------------------------------------------
# Which copies
# ---------------------------------------------------------------------------

def _loaded(query):
    return query.options(selectinload(BibItem.holding).selectinload(BibHolding.record))


def select(
    db: Session,
    org_id: UUID,
    *,
    barcodes: list[str] | None = None,
    location_id: UUID | None = None,
    call_number_from: str | None = None,
    call_number_to: str | None = None,
    material_type_id: UUID | None = None,
    status: str | None = None,
) -> list[BibItem]:
    """The copies chosen: by barcode, in the order given; or at a location
    (and those inside it, where each is now), between call numbers, of a
    material type, with a status, in shelf order."""
    if barcodes is not None:
        codes = list(dict.fromkeys(b.strip() for b in barcodes if b and b.strip()))
        if not codes:
            raise BatchRefused("Scan or enter at least one barcode.")
        if len(codes) > MAX_COPIES:
            raise BatchRefused(f"At most {MAX_COPIES} copies at a time.")
        found = {i.barcode: i for i in _loaded(db.query(BibItem).filter(
            BibItem.organization_id == org_id, BibItem.barcode.in_(codes),
        ))}
        unknown = [c for c in codes if c not in found]
        if unknown:
            shown = ", ".join(unknown[:10]) + (f" and {len(unknown) - 10} more" if len(unknown) > 10 else "")
            raise BatchRefused(f"No copy has {'this barcode' if len(unknown) == 1 else 'these barcodes'}: {shown}.")
        return [found[c] for c in codes]
    if location_id is None and material_type_id is None and status is None:
        raise BatchRefused("Choose the copies: by barcode, or by location, material type or status.")
    query = db.query(BibItem).join(BibHolding, BibHolding.holding_id == BibItem.holding_id).filter(
        BibItem.organization_id == org_id,
    )
    if location_id is not None:
        if not db.query(ShelvingLocation.location_id).filter(
            ShelvingLocation.organization_id == org_id, ShelvingLocation.location_id == location_id,
        ).first():
            raise BatchRefused("That shelving location isn't this library's.")
        within = library_holdings.within(db, org_id, {location_id})
        here = func.coalesce(BibItem.temporary_location_id, BibItem.location_id, BibHolding.location_id)
        query = query.filter(here.in_(within))
    if material_type_id is not None:
        query = query.filter(BibItem.material_type_id == material_type_id)
    if status is not None:
        query = query.filter(BibItem.status == status)
    items = _loaded(query).all()
    low, high = shelf_key(call_number_from) or None, shelf_key(call_number_to) or None
    if low and high and low > high:
        raise BatchRefused(f"{call_number_from} files after {call_number_to}: put the first call number first.")
    if low or high:
        items = [i for i in items if in_range(shelf_key(library_holdings.effective_call_number(i, i.holding)), low, high)]
    if len(items) > MAX_COPIES:
        raise BatchRefused(f"More than {MAX_COPIES} copies are chosen: narrow it down.")
    items.sort(key=lambda i: (shelf_key(library_holdings.effective_call_number(i, i.holding)),
                              i.holding.record.title.lower(), i.barcode or ""))
    return items


# ---------------------------------------------------------------------------
# What would change
# ---------------------------------------------------------------------------

@dataclass
class Outcome:
    item: BibItem
    # Field: (as it is, as it would be), each as staff read it.
    changes: dict[str, tuple[str, str]] = field(default_factory=dict)
    refused: str | None = None
    note_added: bool = False

    @property
    def changed(self) -> bool:
        return self.refused is None and bool(self.changes or self.note_added)


class _Names:
    """What ids are called: location paths, type names, status labels."""

    def __init__(self, db: Session, org_id: UUID):
        self.paths = location_paths(db, org_id)
        self.types = dict(db.query(LibraryMaterialType.material_type_id, LibraryMaterialType.name).filter(
            LibraryMaterialType.organization_id == org_id).all())
        self.types |= dict(db.query(LibraryLoanType.loan_type_id, LibraryLoanType.name).filter(
            LibraryLoanType.organization_id == org_id).all())

    def say(self, key: str, value, item: BibItem | None = None) -> str:
        if key == "location_id" and value is None and item is not None:
            held = item.holding.location_id
            return f"As its holding ({self.paths[held].path})" if held in self.paths else "As its holding"
        if value is None:
            return "None"
        if key in ("location_id", "temporary_location_id"):
            return self.paths[value].path if value in self.paths else str(value)
        if key.endswith("type_id"):
            return self.types.get(value, str(value))
        if key == "status":
            return library_items.STATUS_LABELS.get(value, value)
        if key in BIB_ITEM_FLAGS:
            return "Yes" if value else "No"
        return str(value)


def _outcome(db: Session, org_id: UUID, item: BibItem, changes: Changes, names: _Names, today: date) -> Outcome:
    out = Outcome(item)
    wanted = changes.item_changes()
    problem = library_copy_changes.held_problem(db, org_id, item, wanted)
    if problem:
        out.refused = problem
        return out
    before = {key: getattr(item, key) for key in FIELDS}
    reasons_before = {flag: getattr(item, f"{flag}_reason") for flag in BIB_ITEM_FLAGS}
    # Tried on a copy of the copy's fields, so a refusal leaves it as it was.
    trial = BibItem(**{key: getattr(item, key) for key in (*FIELDS, *(f"{f}_on" for f in BIB_ITEM_FLAGS),
                                                           *(f"{f}_reason" for f in BIB_ITEM_FLAGS))})
    try:
        library_items.apply_changes(trial, wanted, today=today)
    except library_items.ItemChangeRefused as exc:
        out.refused = str(exc)
        return out
    for key, label in FIELDS.items():
        after = getattr(trial, key)
        if after != before[key]:
            out.changes[label] = (names.say(key, before[key], item), names.say(key, after, item))
    for flag in BIB_ITEM_FLAGS:
        if getattr(trial, flag) and getattr(trial, f"{flag}_reason") != reasons_before[flag]:
            label = f"{library_items.FLAG_LABELS[flag]}: reason"
            out.changes[label] = (reasons_before[flag] or "None", getattr(trial, f"{flag}_reason") or "None")
    out.note_added = changes.note is not None
    return out


def preview(db: Session, org_id: UUID, items: list[BibItem], changes: Changes, *, today: date) -> list[Outcome]:
    names = _Names(db, org_id)
    return [_outcome(db, org_id, item, changes, names, today) for item in items]


def apply(
    db: Session, org_id: UUID, items: list[BibItem], changes: Changes, *, user_id: UUID | None, now: datetime,
    today: date,
) -> list[Outcome]:
    """Make the changes to every copy they can be made to; the outcomes."""
    outcomes = preview(db, org_id, items, changes, today=today)
    wanted = changes.item_changes()
    for outcome in outcomes:
        if not outcome.changed:
            continue
        item = outcome.item
        if outcome.changes:
            library_items.apply_changes(item, wanted, today=today)
            item.updated_at = now
            item.updated_by_id = user_id
        if changes.note is not None:
            note_type = changes.note["note_type"]
            private = changes.note.get("is_private")
            db.add(BibCopyNote(
                organization_id=org_id, bib_record_id=item.holding.bib_record_id, item_id=item.item_id,
                note_type=note_type, text=changes.note["text"].strip(),
                is_private=note_type in BIB_COPY_NOTE_PRIVATE_BY_DEFAULT if private is None else bool(private),
                created_by_id=user_id, updated_by_id=user_id,
            ))
    return outcomes

"""Inventories (stocktaking): scanning what is on the shelves of a location,
and finding what should be there and isn't.

An inventory covers a shelving location and every location inside it, and,
when given, the call numbers from one to another in shelf order
(services/library_call_numbers.py). A copy belongs to it when it is there
now (its temporary location, else where it is shelved:
services/library_holdings.py) and its call number is in the range.

Scanning a barcode (``scan``) finds the copy and says what it is doing:

- ``shelf``: available, as a copy on the shelf should be;
- ``on_loan``: on loan, so it was never checked in: take it to the desk;
- ``status``: its status puts it elsewhere (paged, in use, on the hold
  shelf, in transit, in processing);
- ``found``: it was missing; it is made available again;
- ``lost``: declared lost: take it to the desk, where taking it back
  settles its charges (services/library_lost.py);
- ``withdrawn``: withdrawn from the collection;
- ``unknown``: no copy has the barcode;
- ``again``: scanned already in this inventory.

A copy scanned that doesn't belong here is ``misplaced``, with where it
does. A copy on the shelf whose call number files before the one scanned on
the shelf just before it is ``out_of_order``. A copy scanned has been seen
(``last_seen_at``).

What wasn't seen (``not_seen``): copies that belong here, available and not
withdrawn, neither scanned in this inventory nor handled since it began
(lent, taken back and so on: ``last_seen_at``). While the inventory is
open, staff may mark them missing (``mark_missing``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from app.models import BibHolding, BibItem, LibraryInventory, LibraryInventoryScan, ShelvingLocation
from app.services import library_holdings
from app.services.library_call_numbers import Key, in_range, shelf_key
from app.services.library_items import STATUS_LABELS
from app.services.library_locations import location_paths

MAX_BARCODES = 1000
MAX_MARK = 5000

OUTCOME_LABELS = {
    "shelf": "On the shelf",
    "on_loan": "On loan: take it to the desk to check it in",
    "status": "Not expected on the shelf",
    "found": "Was missing: available again",
    "lost": "Declared lost: take it to the desk",
    "withdrawn": "Withdrawn",
    "unknown": "No copy has this barcode",
    "again": "Scanned already",
}


class InventoryRefused(Exception):
    """Something staff asked of an inventory that can't be done, and why."""


@dataclass
class Scope:
    location_ids: set[UUID]
    low: Key | None
    high: Key | None

    def holds(self, item: BibItem, holding: BibHolding) -> bool:
        if library_holdings.effective_location_id(item, holding) not in self.location_ids:
            return False
        return in_range(shelf_key(library_holdings.effective_call_number(item, holding)), self.low, self.high)


def scope(db: Session, inventory: LibraryInventory) -> Scope:
    return Scope(
        location_ids=library_holdings.within(db, inventory.organization_id, {inventory.location_id}),
        low=shelf_key(inventory.call_number_from) or None,
        high=shelf_key(inventory.call_number_to) or None,
    )


def copy_label(item: BibItem) -> str:
    return ", ".join(x for x in (item.enumeration, item.chronology,
                                 item.copy_number and f"copy {item.copy_number}") if x)


# ---------------------------------------------------------------------------
# Starting and closing
# ---------------------------------------------------------------------------

def start(
    db: Session,
    org_id: UUID,
    *,
    name: str,
    location_id: UUID,
    call_number_from: str | None,
    call_number_to: str | None,
    notes: str | None,
    user_id: UUID | None,
    now: datetime,
) -> LibraryInventory:
    located = db.query(ShelvingLocation.location_id).filter(
        ShelvingLocation.organization_id == org_id, ShelvingLocation.location_id == location_id,
    ).first()
    if located is None:
        raise InventoryRefused("That shelving location isn't this library's.")
    low, high = shelf_key(call_number_from), shelf_key(call_number_to)
    if (call_number_from and not low) or (call_number_to and not high):
        raise InventoryRefused("A call number needs letters or numbers.")
    if low and high and low > high:
        raise InventoryRefused(f"{call_number_from} files after {call_number_to}: put the first call number first.")
    inventory = LibraryInventory(
        organization_id=org_id, name=name, location_id=location_id,
        call_number_from=call_number_from, call_number_to=call_number_to, notes=notes,
        status="open", started_at=now, started_by_id=user_id,
    )
    db.add(inventory)
    return inventory


def _open(inventory: LibraryInventory) -> None:
    if inventory.status != "open":
        raise InventoryRefused("This inventory is closed.")


def close(inventory: LibraryInventory, *, user_id: UUID | None, now: datetime) -> None:
    _open(inventory)
    inventory.status = "closed"
    inventory.closed_at = now
    inventory.closed_by_id = user_id


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------

def _where(paths: dict, item: BibItem, holding: BibHolding) -> str:
    location = library_holdings.effective_location_id(item, holding)
    where = paths[location].path if location in paths else "No location"
    call_number = library_holdings.effective_call_number(item, holding)
    return (f"{where} ({call_number})" if call_number else where)[:500]


def _last_on_shelf(db: Session, inventory: LibraryInventory) -> Key | None:
    """The call number of the copy last scanned on the shelf, in place."""
    scan = db.query(LibraryInventoryScan).filter(
        LibraryInventoryScan.inventory_id == inventory.inventory_id,
        LibraryInventoryScan.outcome.in_(("shelf", "found")),
        LibraryInventoryScan.misplaced.is_(False),
        LibraryInventoryScan.out_of_order.is_(False),
        LibraryInventoryScan.item_id.isnot(None),
    ).order_by(LibraryInventoryScan.scanned_at.desc(), LibraryInventoryScan.scan_id.desc()).first()
    if scan is None or scan.item is None:
        return None
    return shelf_key(library_holdings.effective_call_number(scan.item, scan.item.holding))


def scan(
    db: Session, org_id: UUID, inventory: LibraryInventory, barcodes: list[str], *, user_id: UUID | None,
    now: datetime,
) -> list[LibraryInventoryScan]:
    """Scan ``barcodes``, in the order they were read; their scans."""
    _open(inventory)
    codes = [b.strip() for b in barcodes if b and b.strip()]
    if not codes:
        raise InventoryRefused("Scan a barcode.")
    if len(codes) > MAX_BARCODES:
        raise InventoryRefused(f"Send at most {MAX_BARCODES} barcodes at a time.")
    if any(len(c) > 100 for c in codes):
        raise InventoryRefused("A barcode is at most 100 characters.")
    # One inventory's scans go one after another: "scanned already" and shelf
    # order depend on the scans before.
    db.query(LibraryInventory.inventory_id).filter(
        LibraryInventory.inventory_id == inventory.inventory_id,
    ).with_for_update().one()
    items = {
        item.barcode: item
        for item in db.query(BibItem).filter(BibItem.organization_id == org_id, BibItem.barcode.in_(set(codes)))
        .options(selectinload(BibItem.holding)).with_for_update(of=BibItem)
    }
    seen = {
        row[0] for row in db.query(LibraryInventoryScan.item_id).filter(
            LibraryInventoryScan.inventory_id == inventory.inventory_id, LibraryInventoryScan.item_id.isnot(None),
        )
    }
    where = scope(db, inventory)
    paths = location_paths(db, org_id)
    previous = _last_on_shelf(db, inventory)
    out = []
    for at, code in enumerate(codes):
        item = items.get(code)
        scanned = LibraryInventoryScan(
            organization_id=org_id, inventory_id=inventory.inventory_id, barcode=code,
            # Scans sent together keep the order they were read in.
            scanned_at=now + timedelta(microseconds=at),
            scanned_by_id=user_id,
        )
        out.append(scanned)
        if item is None:
            scanned.outcome = "unknown"
            db.add(scanned)
            continue
        scanned.item_id = item.item_id
        scanned.item_status = item.status
        if item.item_id in seen:
            scanned.outcome = "again"
            db.add(scanned)
            continue
        seen.add(item.item_id)
        holding = item.holding
        if item.withdrawn:
            scanned.outcome = "withdrawn"
        elif item.status == "available":
            scanned.outcome = "shelf"
        elif item.status == "missing":
            scanned.outcome = "found"
            item.status = "available"
            item.status_changed_at = now
            item.updated_at = now
            item.updated_by_id = user_id
        elif item.status == "lost":
            scanned.outcome = "lost"
        elif item.status == "checked_out":
            scanned.outcome = "on_loan"
        else:
            scanned.outcome = "status"
        if not where.holds(item, holding):
            scanned.misplaced = True
            scanned.belongs_at = _where(paths, item, holding)
        elif scanned.outcome in ("shelf", "found"):
            key = shelf_key(library_holdings.effective_call_number(item, holding))
            if previous is not None and key < previous:
                scanned.out_of_order = True
            else:
                previous = key
        item.last_seen_at = now
        db.add(scanned)
    return out


# ---------------------------------------------------------------------------
# What wasn't seen
# ---------------------------------------------------------------------------

def _unseen(db: Session, org_id: UUID, inventory: LibraryInventory, where: Scope):
    """Copies at the inventory's locations, on the shelf by their status,
    neither scanned nor handled since it began (call numbers not checked)."""
    scanned = db.query(LibraryInventoryScan.item_id).filter(
        LibraryInventoryScan.inventory_id == inventory.inventory_id, LibraryInventoryScan.item_id.isnot(None),
    )
    here = func.coalesce(BibItem.temporary_location_id, BibItem.location_id, BibHolding.location_id)
    return db.query(BibItem).join(BibHolding, BibHolding.holding_id == BibItem.holding_id).filter(
        BibItem.organization_id == org_id,
        BibItem.status == "available",
        BibItem.withdrawn.is_(False),
        here.in_(where.location_ids),
        BibItem.item_id.notin_(scanned),
        or_(BibItem.last_seen_at.is_(None), BibItem.last_seen_at < inventory.started_at),
    )


def not_seen_count(db: Session, org_id: UUID, inventory: LibraryInventory) -> int:
    where = scope(db, inventory)
    if where.low is None and where.high is None:
        return _unseen(db, org_id, inventory, where).count()
    return len(not_seen(db, org_id, inventory))


def not_seen(db: Session, org_id: UUID, inventory: LibraryInventory) -> list[BibItem]:
    """Copies that belong here and are on the shelf by their status, neither
    scanned nor handled since the inventory began; in shelf order."""
    where = scope(db, inventory)
    items = (
        _unseen(db, org_id, inventory, where)
        .options(selectinload(BibItem.holding).selectinload(BibHolding.record))
        .all()
    )
    kept = [i for i in items if where.holds(i, i.holding)]
    kept.sort(key=lambda i: (shelf_key(library_holdings.effective_call_number(i, i.holding)),
                             i.holding.record.title.lower(), i.barcode or ""))
    return kept


def mark_missing(
    db: Session, org_id: UUID, inventory: LibraryInventory, item_ids: list[UUID], *, user_id: UUID | None,
    now: datetime,
) -> tuple[int, int]:
    """Mark these copies missing, those of them still not seen; how many
    were, and how many had been seen meanwhile (or were never this
    inventory's to mark)."""
    _open(inventory)
    wanted = set(item_ids)
    if not wanted:
        raise InventoryRefused("Choose the copies to mark missing.")
    if len(wanted) > MAX_MARK:
        raise InventoryRefused(f"Mark at most {MAX_MARK} copies at a time.")
    db.query(LibraryInventory.inventory_id).filter(
        LibraryInventory.inventory_id == inventory.inventory_id,
    ).with_for_update().one()
    marked = 0
    for item in not_seen(db, org_id, inventory):
        if item.item_id not in wanted:
            continue
        item.status = "missing"
        item.status_changed_at = now
        item.updated_at = now
        item.updated_by_id = user_id
        marked += 1
    inventory.marked_missing += marked
    return marked, len(wanted) - marked


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

def counts(db: Session, inventory: LibraryInventory) -> dict:
    rows = db.query(LibraryInventoryScan.outcome, func.count()).filter(
        LibraryInventoryScan.inventory_id == inventory.inventory_id,
    ).group_by(LibraryInventoryScan.outcome).all()
    by_outcome = {outcome: 0 for outcome in OUTCOME_LABELS} | dict(rows)
    flags = db.query(
        func.count().filter(LibraryInventoryScan.misplaced.is_(True)),
        func.count().filter(LibraryInventoryScan.out_of_order.is_(True)),
    ).filter(LibraryInventoryScan.inventory_id == inventory.inventory_id).one()
    return {
        "scanned": sum(by_outcome.values()),
        "copies": sum(n for outcome, n in by_outcome.items() if outcome not in ("unknown", "again")),
        "by_outcome": by_outcome,
        "misplaced": flags[0],
        "out_of_order": flags[1],
    }


def item_row(item: BibItem | None, paths: dict) -> dict:
    if item is None:
        return {"item_id": None, "title": None, "call_number": None, "copy_label": None, "location": None,
                "status": None}
    holding = item.holding
    location = library_holdings.effective_location_id(item, holding)
    return {
        "item_id": item.item_id,
        "title": holding.record.title,
        "call_number": library_holdings.effective_call_number(item, holding),
        "copy_label": copy_label(item) or None,
        "location": paths[location].path if location in paths else None,
        "status": STATUS_LABELS.get(item.status, item.status),
    }


def scan_row(scanned: LibraryInventoryScan, paths: dict) -> dict:
    return {
        "scan_id": scanned.scan_id,
        "barcode": scanned.barcode,
        "outcome": scanned.outcome,
        "outcome_label": OUTCOME_LABELS[scanned.outcome],
        "item_status": STATUS_LABELS.get(scanned.item_status, scanned.item_status) if scanned.item_status else None,
        "misplaced": scanned.misplaced,
        "belongs_at": scanned.belongs_at,
        "out_of_order": scanned.out_of_order,
        "scanned_at": scanned.scanned_at,
        **item_row(scanned.item, paths),
    }


# The lists of results, in the order they are shown.
LISTS = {
    "not_seen": "Not seen",
    "misplaced": "Shelved elsewhere",
    "out_of_order": "Out of shelf order",
    "on_loan": "On loan",
    "status": "Not expected on the shelf",
    "found": "Was missing, now found",
    "lost": "Declared lost",
    "withdrawn": "Withdrawn",
    "unknown": "Unknown barcodes",
}


def results(db: Session, org_id: UUID, inventory: LibraryInventory) -> dict[str, list[dict]]:
    """Every list: what wasn't seen, then what the scans found that needs
    seeing to."""
    paths = location_paths(db, org_id)
    scans = (
        db.query(LibraryInventoryScan)
        .filter(LibraryInventoryScan.inventory_id == inventory.inventory_id,
                LibraryInventoryScan.outcome != "again")
        .options(selectinload(LibraryInventoryScan.item).selectinload(BibItem.holding)
                 .selectinload(BibHolding.record))
        .order_by(LibraryInventoryScan.scanned_at, LibraryInventoryScan.scan_id)
        .all()
    )
    out: dict[str, list[dict]] = {key: [] for key in LISTS}
    out["not_seen"] = [
        {**item_row(item, paths), "barcode": item.barcode} for item in not_seen(db, org_id, inventory)
    ]
    for scanned in scans:
        row = scan_row(scanned, paths)
        if scanned.misplaced:
            out["misplaced"].append(row)
        if scanned.out_of_order:
            out["out_of_order"].append(row)
        if scanned.outcome in ("on_loan", "status", "found", "lost", "withdrawn", "unknown"):
            out[scanned.outcome].append(row)
    return out

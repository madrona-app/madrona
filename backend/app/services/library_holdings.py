"""Where a library's copies are: a copy's effective location and call number,
the locations a record is found under, and the holdings as MARC writes them.

A copy is where its holding is unless it says otherwise, as in FOLIO, where
a holding's location "can be overridden at the item level":

- shelved at: the copy's own location, else its holding's
  (``permanent_location_id``);
- where it is now: its temporary location, else where it is shelved
  (``effective_location_id``);
- call number: its own, else its holding's (``effective_call_number``).
  The public record page then falls back to the record's classification,
  as it does for a holding without a call number; staff see the record's on
  the record, where field access rules may hide it.

A record is found under a location, by the location filter and its counts,
staff and public alike, when a holding is shelved there or a copy is shelved
or kept for now there, and under every location that one is inside. So
filtering by a reading room finds a copy that belongs there but is on
display, and filtering by the display finds it too. The public catalog
counts only the holdings it shows and the copies that are not withdrawn.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import exists, false, or_
from sqlalchemy.orm import Session

from app.models import BibHolding, BibItem, BibRecord, ShelvingLocation


def permanent_location_id(item: BibItem, holding: BibHolding) -> UUID | None:
    """Where the copy is shelved: its own location, else its holding's."""
    return item.location_id or holding.location_id


def effective_location_id(item: BibItem, holding: BibHolding) -> UUID | None:
    """Where the copy is now: its temporary location, else where it is shelved."""
    return item.temporary_location_id or permanent_location_id(item, holding)


def effective_call_number(item: BibItem, holding: BibHolding) -> str | None:
    """The copy's call number: its own, else its holding's."""
    return item.call_number or holding.call_number


def record_location_ids(record: BibRecord, *, public: bool) -> set[UUID]:
    """Every location a holding of the record is shelved at, or one of its
    copies is shelved or kept at for now (the public: what it is shown)."""
    out: set[UUID] = set()
    for h in record.holdings:
        if public and h.suppressed:
            continue
        if h.location_id:
            out.add(h.location_id)
        for i in h.items:
            if public and i.withdrawn:
                continue
            out |= {loc for loc in (i.location_id, i.temporary_location_id) if loc}
    return out


def within(db: Session, org_id: UUID, location_ids: set[UUID]) -> set[UUID]:
    """These locations and every location inside them, at any depth."""
    children: dict = {}
    for loc, parent in db.query(ShelvingLocation.location_id, ShelvingLocation.parent_id).filter(
        ShelvingLocation.organization_id == org_id,
    ):
        children.setdefault(parent, []).append(loc)
    every: set[UUID] = set()
    stack = list(location_ids)
    while stack:
        loc = stack.pop()
        if loc not in every:
            every.add(loc)
            stack.extend(children.get(loc, []))
    return every


def under_paths(db: Session, org_id: UUID, paths: list[str]) -> set[UUID]:
    """The locations named by these paths ("Main Library, Reading Room"),
    and every location inside them: what a location filter covers."""
    from app.services.library_locations import location_paths

    named = {loc for loc, where in location_paths(db, org_id).items() if where.path in paths}
    return within(db, org_id, named)


def at_locations(org_id: UUID, location_ids: set[UUID], *, public: bool):
    """SQL condition on BibRecord: a holding of the record is shelved at one
    of these locations, or a copy is shelved or kept there for now."""
    if not location_ids:
        return false()
    holding = [BibHolding.bib_record_id == BibRecord.bib_record_id, BibHolding.organization_id == org_id]
    item = [BibItem.holding_id == BibHolding.holding_id]
    if public:
        holding.append(BibHolding.suppressed == false())
        item.append(BibItem.withdrawn == false())
    ids = list(location_ids)
    return or_(
        exists().where(*holding, BibHolding.location_id.in_(ids)),
        exists().where(
            *holding, *item, or_(BibItem.location_id.in_(ids), BibItem.temporary_location_id.in_(ids)),
        ),
    )


def marc_holdings(record: BibRecord, paths: dict, *, public: bool) -> list:
    """The record's holdings as MARC writes them (852 with its copies' 876).

    MARC gives a location one 852, so copies shelved apart from their holding
    (their own location or call number) get an 852 of their own, after their
    holding's. Each 876 follows its 852; that order is all MARC has to say
    which location a copy is at, and the import reads it so
    (marc_crosswalk._holdings). 852s with copies come first, so whenever a
    record has several, an 876 comes between them and the order shows.

    The public (OAI-PMH) gets what the public catalog shows: no hidden
    holdings, withdrawn copies, barcodes, staff notes or temporary locations,
    which, like a copy's status, say where a copy is for now.
    """
    from app.services import marc_crosswalk as mc

    def where(location_id):
        found = paths.get(location_id) if location_id else None
        return (found.code, found.path) if found is not None else (None, None)

    with_copies, without = [], []
    for h in record.holdings:
        if public and h.suppressed:
            continue
        own = mc.HoldingData(*where(h.location_id), h.call_number, h.public_note, None if public else h.staff_note)
        apart: dict = {}
        for i in h.items:
            if public and i.withdrawn:
                continue
            temporary = None
            if not public and i.temporary_location_id:
                code, path = where(i.temporary_location_id)
                temporary = code or path
            data = mc.ItemData(
                None if public else i.barcode, i.copy_number, i.enumeration, temporary_location=temporary,
            )
            key = (permanent_location_id(i, h), i.call_number or h.call_number)
            if key == (h.location_id, h.call_number):
                own.items.append(data)
                continue
            if key not in apart:
                apart[key] = mc.HoldingData(*where(key[0]), key[1], None, None)
            apart[key].items.append(data)
        for data in (own, *apart.values()):
            (with_copies if data.items else without).append(data)
    return with_copies + without

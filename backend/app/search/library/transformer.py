"""Library records as search documents.

One document per record, built from the database: the record's columns, its
names and subjects, and its holdings and items folded in (locations, call
numbers, barcodes, availability) and the notes about the library's copy. A
copy shelved apart from its holding, or kept elsewhere for now, adds its own
location and call number.
Fields that only staff may search (``barcodes``, ``staff_text``, which also
holds private copy notes) and the public counterparts of holdings data
(``public_locations``, ``public_call_numbers``, ``public_available_count``,
which leave out holdings hidden from the public catalog) are separate fields,
so the public query can never reach what it must not. ``copy_notes`` holds
only the notes the public catalog shows (services/library_copy_notes).
"""

from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from sqlalchemy.orm import Session, selectinload

from app.models import (
    BibHolding,
    BibRecord,
    BibRecordMedia,
    BibRecordName,
    BibRecordSubject,
    ShelvingLocation,
)
from app.services.library_locations import location_paths


def _iso(value):
    return value.isoformat() if value is not None else None


def _identifiers(record: BibRecord) -> list[str]:
    from app.services.copy_catalog import isbn_forms, normalize_lccn, CopyCatalogError
    from app.services.marc_crosswalk import _isbn

    out: set[str] = set()
    isbn = _isbn(record.isbn)
    if isbn:
        out |= isbn_forms(isbn)
    if record.issn:
        out.add(record.issn.strip())
        out.add(record.issn.replace("-", "").strip())
    if record.lccn:
        try:
            out.add(normalize_lccn(record.lccn))
        except CopyCatalogError:
            out.add(record.lccn.strip())
    if record.oclc_number:
        out.add(record.oclc_number.strip())
    return sorted(v for v in out if v)


def _ancestor_paths(db: Session, org_id: UUID) -> dict[UUID, list[str]]:
    """For each location, its own path and every ancestor's, so filtering by
    a building also finds what is shelved in its rooms."""
    paths = location_paths(db, org_id)
    parents = dict(
        db.query(ShelvingLocation.location_id, ShelvingLocation.parent_id)
        .filter(ShelvingLocation.organization_id == org_id).all()
    )
    out: dict[UUID, list[str]] = {}
    for loc_id in paths:
        chain, seen, current = [], set(), loc_id
        while current is not None and current not in seen and current in paths:
            seen.add(current)
            chain.append(paths[current].path)
            current = parents.get(current)
        out[loc_id] = chain
    return out


def build_documents(db: Session, record_ids: list[UUID]) -> list[dict]:
    """Search documents for the given records (those that still exist)."""
    if not record_ids:
        return []
    records = (
        db.query(BibRecord)
        .filter(BibRecord.bib_record_id.in_(record_ids))
        .options(
            selectinload(BibRecord.holdings).selectinload(BibHolding.items),
            selectinload(BibRecord.name_links).selectinload(BibRecordName.name),
            selectinload(BibRecord.subject_links).selectinload(BibRecordSubject.subject),
            selectinload(BibRecord.copy_notes),
        )
        .all()
    )
    covers = {
        rid for (rid,) in db.query(BibRecordMedia.bib_record_id)
        .filter(BibRecordMedia.bib_record_id.in_([r.bib_record_id for r in records])).distinct()
    } if records else set()
    by_org: dict[UUID, list[BibRecord]] = defaultdict(list)
    for r in records:
        by_org[r.organization_id].append(r)

    docs = []
    for org_id, org_records in by_org.items():
        ancestors = _ancestor_paths(db, org_id)
        for r in org_records:
            docs.append(_document(r, ancestors, r.bib_record_id in covers))
    return docs


def _document(r: BibRecord, ancestors: dict[UUID, list[str]], has_cover: bool) -> dict:
    from app.services.library_copy_notes import public_notes
    from app.services.library_holdings import record_location_ids

    # A record is under every location a holding or copy is shelved or kept
    # at, and every location those are inside (services/library_holdings.py).
    locations = {p for loc in record_location_ids(r, public=False) for p in ancestors.get(loc, [])}
    public_locations = {p for loc in record_location_ids(r, public=True) for p in ancestors.get(loc, [])}
    call_numbers: set[str] = {r.call_number} if r.call_number else set()
    public_call_numbers = set(call_numbers)
    barcodes: set[str] = set()
    staff_text: list[str] = []
    item_count = available = public_available = 0
    for h in r.holdings:
        if h.call_number:
            call_numbers.add(h.call_number)
        if not h.suppressed and h.call_number:
            public_call_numbers.add(h.call_number)
        staff_text += [t for t in (h.staff_note, h.shelving_notes) if t]
        for i in h.items:
            item_count += 1
            if i.call_number:
                call_numbers.add(i.call_number)
                if not h.suppressed and not i.withdrawn:
                    public_call_numbers.add(i.call_number)
            if i.barcode:
                barcodes.add(i.barcode)
            if i.condition_note:
                staff_text.append(i.condition_note)
            if i.is_available:
                available += 1
                if not h.suppressed:
                    public_available += 1
    shown = public_notes(r)
    shown_ids = {n.copy_note_id for n in shown}
    staff_text += [n.text for n in r.copy_notes if n.copy_note_id not in shown_ids]
    names = [link.name.heading for link in sorted(r.name_links, key=lambda x: x.display_order) if link.name is not None]
    subjects = [
        link.subject.heading for link in sorted(r.subject_links, key=lambda x: x.display_order)
        if link.subject is not None
    ]
    return {
        "bib_record_id": str(r.bib_record_id),
        "organization_id": str(r.organization_id),
        "record_type": r.record_type,
        "title": r.title,
        "subtitle": r.subtitle,
        "statement_of_responsibility": r.statement_of_responsibility,
        "edition": r.edition,
        "place": r.place,
        "publisher": r.publisher,
        "date_display": r.date_display,
        # A record with one year is that year at both ends, so a range filter
        # finds it whichever end the range tests.
        "date_earliest": r.date_earliest if r.date_earliest is not None else r.date_latest,
        "date_latest": r.date_latest if r.date_latest is not None else r.date_earliest,
        "extent": r.extent,
        "series_statement": r.series_statement,
        "language": r.language,
        "identifiers": _identifiers(r),
        "call_numbers": sorted(call_numbers),
        "public_call_numbers": sorted(public_call_numbers),
        "format_notes": r.format_notes,
        "notes": r.notes,
        "copy_notes": "\n".join(n.text for n in shown) or None,
        "names": names,
        "subjects": subjects,
        "locations": sorted(locations),
        "public_locations": sorted(public_locations),
        "barcodes": sorted(barcodes),
        "staff_text": "\n".join(staff_text) or None,
        "holding_count": len(r.holdings),
        "item_count": item_count,
        "available_count": available,
        "public_available_count": public_available,
        "suppressed": bool(r.suppressed),
        "has_cover": has_cover,
        "created_at": _iso(r.created_at),
        "updated_at": _iso(r.updated_at),
    }

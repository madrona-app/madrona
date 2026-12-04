"""Fast add: a brief record made at the loan desk for a copy with none.

A copy turns up at the desk with a barcode no copy has: a donation, a
book processed but never catalogued, an interlibrary loan. Rather than
send the reader away, staff give it a title (and, if they like, an
author, a call number, a location and types), and lend it. ``fast_add``
makes the record, its holding and the copy; the record is hidden from the
public catalog and marked ``needs_cataloging`` until a cataloguer finishes
it and clears the flag (routers/library.py, a record's own edit).
``to_catalog`` lists what is waiting.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session, selectinload

from app.models import BIB_RECORD_TYPES, BibHolding, BibItem, BibRecord, LibraryLoanType, LibraryMaterialType, ShelvingLocation

MAX_LISTED = 500


class FastAddRefused(Exception):
    """A brief record that can't be made as asked, and why."""


def _owned(db: Session, org_id: UUID, model, column, value, what: str) -> None:
    if value is not None and not db.query(column).filter(column == value, model.organization_id == org_id).first():
        raise FastAddRefused(f"That {what} isn't this library's.")


def fast_add(
    db: Session,
    org_id: UUID,
    *,
    barcode: str,
    title: str,
    author: str | None = None,
    call_number: str | None = None,
    record_type: str = "book",
    location_id: UUID | None = None,
    material_type_id: UUID | None = None,
    loan_type_id: UUID | None = None,
    user_id: UUID | None,
) -> BibItem:
    """Make the record, its holding and the copy; doesn't commit."""
    barcode, title = (barcode or "").strip(), (title or "").strip()
    if not barcode:
        raise FastAddRefused("Scan the copy's barcode.")
    if not title:
        raise FastAddRefused("Give the title, as on the title page or cover.")
    if record_type not in BIB_RECORD_TYPES:
        raise FastAddRefused("Choose what kind of item it is.")
    if db.query(BibItem.item_id).filter(BibItem.organization_id == org_id, BibItem.barcode == barcode).first():
        raise FastAddRefused(f"A copy already has the barcode {barcode}.")
    _owned(db, org_id, ShelvingLocation, ShelvingLocation.location_id, location_id, "shelving location")
    _owned(db, org_id, LibraryMaterialType, LibraryMaterialType.material_type_id, material_type_id, "material type")
    _owned(db, org_id, LibraryLoanType, LibraryLoanType.loan_type_id, loan_type_id, "loan type")
    record = BibRecord(
        organization_id=org_id, record_type=record_type, title=title, statement_of_responsibility=author or None,
        suppressed=True, needs_cataloging=True, created_by_id=user_id, updated_by_id=user_id,
    )
    db.add(record)
    db.flush()
    holding = BibHolding(
        organization_id=org_id, bib_record_id=record.bib_record_id, location_id=location_id,
        call_number=call_number or None, created_by_id=user_id, updated_by_id=user_id,
    )
    db.add(holding)
    db.flush()
    item = BibItem(
        organization_id=org_id, holding_id=holding.holding_id, barcode=barcode, material_type_id=material_type_id,
        loan_type_id=loan_type_id, created_by_id=user_id, updated_by_id=user_id,
    )
    db.add(item)
    db.flush()
    return item


def to_catalog(db: Session, org_id: UUID) -> tuple[list[BibRecord], int]:
    """Brief records waiting to be catalogued, oldest first, and how many."""
    query = db.query(BibRecord).filter(BibRecord.organization_id == org_id, BibRecord.needs_cataloging.is_(True))
    total = query.count()
    records = (
        query.options(selectinload(BibRecord.holdings).selectinload(BibHolding.items))
        .order_by(BibRecord.created_at, BibRecord.bib_record_id).limit(MAX_LISTED).all()
    )
    return records, total

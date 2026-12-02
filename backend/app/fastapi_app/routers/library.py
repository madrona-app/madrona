"""Library catalog (FastAPI): bibliographic records, holdings and items.

Records describe published works; holdings say what is held at a shelving
location; items are the physical pieces with barcodes. Names and subjects
link to the library's own authority files (routers/library_authorities.py),
and records and items carry media through their own join tables, the way
every app attaches media. Nothing here reads or writes Collections.

Library is its own app (key ``library``), separate from Collections. Every
route requires the organization to have the app enabled
(``require_app_permission``) and one of the library permissions:

  view    -> library.view
  create  -> library.create (new record)
  edit    -> library.edit (change a record, its holdings, items, links)
  delete  -> library.delete (delete a record and everything under it)

Field-level write restrictions use the entity name ``bib_record`` in the
field access service, under the ``library`` application.

Routes (all under /api/organizations/{org_id}/library/records):
  GET    ""                                   list / search
  POST   ""                                   create
  GET    /{record_id}                         record with holdings, items, links
  PATCH  /{record_id}                         partial update
  DELETE /{record_id}
  POST   /{record_id}/holdings
  PATCH  /{record_id}/holdings/{holding_id}
  DELETE /{record_id}/holdings/{holding_id}
  POST   /{record_id}/holdings/{holding_id}/items
  PATCH  /{record_id}/holdings/{holding_id}/items/{item_id}   (status and flags: services/library_items.py;
                                                              locations: services/library_holdings.py)
  DELETE /{record_id}/holdings/{holding_id}/items/{item_id}
  (a copy an open reading-room request holds keeps the status the request gives
  it, and it, its holding and its record cannot be deleted or the copy withdrawn
  until the request is closed: services/library_requests.py)
  POST   /{record_id}/subjects
  DELETE /{record_id}/subjects/{link_id}
  POST   /{record_id}/names
  DELETE /{record_id}/names/{link_id}
  (notes about the library's copy: routers/library_copy_notes.py)
  GET    /{record_id}/media                   (and on an item: .../items/{item_id}/media)
  POST   /{record_id}/media
  PATCH  /{record_id}/media/{media_id}
  DELETE /{record_id}/media/{media_id}
  PUT    /{record_id}/media/{media_id}/primary
"""

from __future__ import annotations

import logging

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import exists, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.fastapi_app.integrity_errors import integrity_http_error
from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import (
    BibMediaLink,
    BibMediaListResponse,
    BibMediaUpdate,
    BibHoldingCreate,
    BibHoldingOut,
    BibHoldingUpdate,
    BibItemCreate,
    BibItemOut,
    BibItemUpdate,
    BibNameAdd,
    BibNameOut,
    BibRecordCreate,
    BibRecordListResponse,
    BibRecordOut,
    BibRecordUpdate,
    BibSubjectAdd,
    BibSubjectOut,
    RecordType,
)
from app.fastapi_app.schemas.common import MessageResponse
from app.models import (
    BIB_ITEM_FLAGS,
    BIB_ITEM_MEDIA_USAGE_TYPES,
    BIB_RECORD_MEDIA_USAGE_TYPES,
    BibHolding,
    BibItem,
    BibItemMedia,
    BibRecord,
    BibRecordMedia,
    BibRecordName,
    BibRecordSubject,
    LibraryName,
    LibrarySubject,
    Media,
    ShelvingLocation,
)
from app.permissions import Permission
from app.services import (
    library_fines,
    library_holds,
    library_items,
    library_loans,
    library_lost,
    library_requests,
    library_time,
)
from app.services.api_security import escape_ilike
from app.services.field_access_service import apply_field_access, get_write_restricted_fields
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

logger = logging.getLogger(__name__)

_BASE = "/api/organizations/{org_id}/library/records"
_APP = "library"
_ENTITY = "bib_record"


# ============================================================================
# Serializers
# ============================================================================

def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _location_fields(prefix: str, location_id, paths: dict) -> dict:
    where = paths.get(location_id) if location_id else None
    return {
        f"{prefix}_id": str(location_id) if location_id else None,
        f"{prefix}_name": where.path if where is not None else None,
        f"{prefix}_code": where.code if where is not None else None,
    }


def _type_fields(prefix: str, row, key: str) -> dict:
    return {
        f"{prefix}_id": str(getattr(row, key)) if row is not None else None,
        f"{prefix}_name": row.name if row is not None else None,
    }


def _serialize_item(item: BibItem, holding: BibHolding, paths: dict) -> dict:
    from app.services import library_holdings as shelving

    return {
        "item_id": str(item.item_id),
        "holding_id": str(item.holding_id),
        # The copy's own (None: its holding's), and where it is for now.
        **_location_fields("location", item.location_id, paths),
        **_location_fields("temporary_location", item.temporary_location_id, paths),
        "call_number": item.call_number,
        # What holds once the holding's values fill in (services/library_holdings.py).
        **_location_fields("effective_location", shelving.effective_location_id(item, holding), paths),
        "effective_call_number": shelving.effective_call_number(item, holding),
        **_type_fields("material_type", item.material_type, "material_type_id"),
        **_type_fields("loan_type", item.loan_type, "loan_type_id"),
        **_type_fields("temporary_loan_type", item.temporary_loan_type, "loan_type_id"),
        **_type_fields("effective_loan_type", library_items.effective_loan_type(item), "loan_type_id"),
        "barcode": item.barcode,
        "copy_number": item.copy_number,
        "enumeration": item.enumeration,
        "chronology": item.chronology,
        "status": item.status,
        "status_changed_at": _iso(item.status_changed_at),
        "condition_note": item.condition_note,
        "replacement_cost": str(library_fines.money(item.replacement_cost)) if item.replacement_cost is not None else None,
        **{
            key: (_iso(value) if key.endswith("_on") else value)
            for flag in BIB_ITEM_FLAGS
            for key in (flag, f"{flag}_on", f"{flag}_reason")
            for value in (getattr(item, key),)
        },
        "media_count": len(item.media_links),
        "created_at": _iso(item.created_at),
        "updated_at": _iso(item.updated_at),
    }


def _item_sort_key(item: BibItem):
    return (item.enumeration or "", item.copy_number or "", item.barcode or "", item.created_at or datetime.min)


def _serialize_holding(holding: BibHolding, paths: dict) -> dict:
    where = paths.get(holding.location_id) if holding.location_id else None
    return {
        "holding_id": str(holding.holding_id),
        "bib_record_id": str(holding.bib_record_id),
        "location_id": str(holding.location_id) if holding.location_id else None,
        "location_name": where.path if where is not None else None,
        "location_code": where.code if where is not None else None,
        "call_number": holding.call_number,
        "holdings_statement": holding.holdings_statement,
        "shelving_notes": holding.shelving_notes,
        "public_note": holding.public_note,
        "staff_note": holding.staff_note,
        "suppressed": bool(holding.suppressed),
        "items": [_serialize_item(i, holding, paths) for i in sorted(holding.items, key=_item_sort_key)],
        "created_at": _iso(holding.created_at),
        "updated_at": _iso(holding.updated_at),
    }


def _serialize_subject(link: BibRecordSubject) -> dict:
    subject = link.subject
    return {
        "link_id": str(link.link_id),
        "subject_id": str(link.subject_id),
        "heading": subject.heading if subject is not None else None,
        "subject_type": subject.subject_type if subject is not None else None,
        "vocabulary": subject.vocabulary if subject is not None else None,
        "authority_id": subject.authority_id if subject is not None else None,
        "display_order": link.display_order,
    }


def _serialize_name(link: BibRecordName) -> dict:
    name = link.name
    return {
        "link_id": str(link.link_id),
        "name_id": str(link.name_id),
        "heading": name.heading if name is not None else None,
        "name_type": name.name_type if name is not None else None,
        "dates": name.dates if name is not None else None,
        "role": link.role,
        "display_order": link.display_order,
    }


def serialize_copy_notes(record: BibRecord, paths: dict) -> list[dict]:
    from app.services import library_copy_notes as notes

    holdings = {h.holding_id: h for h in record.holdings}
    items = {i.item_id: (h, i) for h in record.holdings for i in h.items}
    return [
        {
            "copy_note_id": str(n.copy_note_id),
            "bib_record_id": str(n.bib_record_id),
            "holding_id": str(n.holding_id) if n.holding_id else None,
            "item_id": str(n.item_id) if n.item_id else None,
            "note_type": n.note_type,
            "text": n.text,
            "materials_specified": n.materials_specified,
            "is_private": bool(n.is_private),
            "applies_to": notes.applies_to(n, holdings, items, paths),
            "display_order": n.display_order,
            "created_at": _iso(n.created_at),
            "updated_at": _iso(n.updated_at),
        }
        for n in notes.ordered(record.copy_notes)
    ]


_RECORD_COLUMNS = (
    "record_type", "title", "subtitle", "statement_of_responsibility", "edition",
    "place", "publisher", "date_display", "date_earliest", "date_latest", "extent",
    "series_statement", "language", "isbn", "issn", "lccn", "oclc_number",
    "call_number", "format_notes", "notes", "suppressed",
)


def _serialize_record(
    record: BibRecord,
    *,
    detail: bool = False,
    paths: dict | None = None,
    holding_count: int | None = None,
    item_count: int | None = None,
) -> dict:
    result = {
        "bib_record_id": str(record.bib_record_id),
        "organization_id": str(record.organization_id),
        **{col: getattr(record, col) for col in _RECORD_COLUMNS},
        "created_at": _iso(record.created_at),
        "updated_at": _iso(record.updated_at),
    }
    if detail:
        holdings = sorted(
            record.holdings,
            key=lambda h: (h.call_number or "", h.created_at or datetime.min),
        )
        result["holdings"] = [_serialize_holding(h, paths or {}) for h in holdings]
        result["holding_count"] = len(holdings)
        result["item_count"] = sum(len(h.items) for h in holdings)
        result["subjects"] = [
            _serialize_subject(l)
            for l in sorted(record.subject_links, key=lambda l: (l.display_order, l.created_at or datetime.min))
        ]
        result["names"] = [
            _serialize_name(l)
            for l in sorted(record.name_links, key=lambda l: (l.display_order, l.created_at or datetime.min))
        ]
        result["copy_notes"] = serialize_copy_notes(record, paths or {})
    else:
        result["holding_count"] = holding_count or 0
        result["item_count"] = item_count or 0
    return result


def _with_field_access(data: dict, org_id: UUID, auth: AuthContext, db: Session) -> dict:
    return apply_field_access(
        data, _ENTITY, str(org_id), str(auth.user_id), session=db, role_override=auth.role_override, app_key=_APP,
    )


def _drop_write_restricted(values: dict, org_id: UUID, auth: AuthContext, db: Session) -> dict:
    restricted = get_write_restricted_fields(
        _ENTITY, str(org_id), str(auth.user_id), session=db, role_override=auth.role_override, app_key=_APP,
    )
    return {k: v for k, v in values.items() if k not in restricted}


# ============================================================================
# Lookups (scoped to the organization; another tenant's id is "not found")
# ============================================================================

def _item_loads(items):
    """What serializing a copy reads, loaded with it."""
    return [items.selectinload(getattr(BibItem, rel)) for rel in
            ("media_links", "material_type", "loan_type", "temporary_loan_type")]


def _get_record(db: Session, org_id: UUID, record_id: UUID, *, detail: bool = False) -> BibRecord:
    query = db.query(BibRecord)
    if detail:
        query = query.options(
            *_item_loads(selectinload(BibRecord.holdings).selectinload(BibHolding.items)),
            selectinload(BibRecord.subject_links).selectinload(BibRecordSubject.subject),
            selectinload(BibRecord.name_links).selectinload(BibRecordName.name),
            selectinload(BibRecord.copy_notes),
        )
    record = query.filter(
        BibRecord.bib_record_id == record_id,
        BibRecord.organization_id == org_id,
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="Bibliographic record not found")
    return record


def _get_holding(db: Session, org_id: UUID, record_id: UUID, holding_id: UUID) -> BibHolding:
    holding = db.query(BibHolding).filter(
        BibHolding.holding_id == holding_id,
        BibHolding.bib_record_id == record_id,
        BibHolding.organization_id == org_id,
    ).first()
    if not holding:
        raise HTTPException(status_code=404, detail="Holding not found")
    return holding


def _get_item(db: Session, org_id: UUID, holding_id: UUID, item_id: UUID) -> BibItem:
    item = db.query(BibItem).filter(
        BibItem.item_id == item_id,
        BibItem.holding_id == holding_id,
        BibItem.organization_id == org_id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


def _resolve_location(db: Session, org_id: UUID, values: dict) -> dict:
    """A holding's or copy's locations must be this organization's shelving locations."""
    out = dict(values)
    for key in ("location_id", "temporary_location_id"):
        if out.get(key):
            lid = parse_uuid_or_raise(out[key], key)
            found = db.query(ShelvingLocation.location_id).filter(
                ShelvingLocation.location_id == lid, ShelvingLocation.organization_id == org_id,
            ).first()
            if not found:
                raise HTTPException(status_code=400, detail="Shelving location not found")
            out[key] = lid
    return out


def _resolve_types(db: Session, org_id: UUID, values: dict) -> dict:
    """A copy's material and loan types must be this organization's."""
    from app.models import LibraryLoanType, LibraryMaterialType

    out = dict(values)
    for key, model, noun in (
        ("material_type_id", LibraryMaterialType, "Material type"),
        ("loan_type_id", LibraryLoanType, "Loan type"),
        ("temporary_loan_type_id", LibraryLoanType, "Loan type"),
    ):
        if out.get(key):
            type_id = parse_uuid_or_raise(out[key], key)
            column = model.material_type_id if model is LibraryMaterialType else model.loan_type_id
            found = db.query(column).filter(column == type_id, model.organization_id == org_id).first()
            if not found:
                raise HTTPException(status_code=400, detail=f"{noun} not found")
            out[key] = type_id
    return out


def _paths(db: Session, org_id: UUID) -> dict:
    from app.services.library_locations import location_paths

    return location_paths(db, org_id)


def _touch(record: BibRecord, auth: AuthContext) -> None:
    record.updated_by_id = auth.user_id
    record.updated_at = datetime.now(timezone.utc)


def _commit_or_conflict(db: Session, message: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, message) from None


_BARCODE_CONFLICT = "Another item in this organization already has that barcode"


# ============================================================================
# Records
# ============================================================================

def filtered_records(db: Session, org_id: UUID, q: str | None, record_type: str | None):
    """Records matching the list's search and type filter (the MARC export uses it too)."""
    query = db.query(BibRecord).filter(BibRecord.organization_id == org_id)
    if record_type:
        query = query.filter(BibRecord.record_type == record_type)
    if q and q.strip():
        term = f"%{escape_ilike(q.strip())}%"
        holding_call_number = exists().where(
            BibHolding.bib_record_id == BibRecord.bib_record_id,
            BibHolding.organization_id == org_id,
            BibHolding.call_number.ilike(term, escape="\\"),
        )
        item_call_number = exists().where(
            BibItem.holding_id == BibHolding.holding_id,
            BibHolding.bib_record_id == BibRecord.bib_record_id,
            BibItem.organization_id == org_id,
            BibItem.call_number.ilike(term, escape="\\"),
        )
        barcode = exists().where(
            BibItem.holding_id == BibHolding.holding_id,
            BibHolding.bib_record_id == BibRecord.bib_record_id,
            BibItem.organization_id == org_id,
            BibItem.barcode == q.strip(),
        )
        query = query.filter(or_(
            BibRecord.title.ilike(term, escape="\\"),
            BibRecord.subtitle.ilike(term, escape="\\"),
            BibRecord.statement_of_responsibility.ilike(term, escape="\\"),
            BibRecord.isbn.ilike(term, escape="\\"),
            BibRecord.issn.ilike(term, escape="\\"),
            BibRecord.call_number.ilike(term, escape="\\"),
            holding_call_number,
            item_call_number,
            barcode,
        ))
    return query


def _filter_values(values: list[str] | None) -> list[str]:
    return [v for v in (values or []) if v and v.strip()][:20]


def search_params(*, q=None, record_type=None, language=None, subject=None, name=None, location=None,
                  year_from=None, year_to=None, available=False, sort="relevance", limit=25, offset=0):
    """The list's search and filters, shared by the list and the MARC export."""
    from app.search.library.query_builder import LibrarySearchParams

    return LibrarySearchParams(
        q=(q or "").strip() or None, record_type=list(record_type or []), language=_filter_values(language),
        subject=_filter_values(subject), name=_filter_values(name), location=_filter_values(location),
        year_from=year_from, year_to=year_to, available=available, sort=sort, limit=limit, offset=offset,
    )


def database_matches(db: Session, org_id: UUID, params):
    """The records a search matches, found in the database (no search index)."""
    query = filtered_records(db, org_id, params.q, None)
    if params.record_type:
        query = query.filter(BibRecord.record_type.in_(params.record_type))
    return _database_filters(db, query, org_id, params)


def _database_filters(db: Session, query, org_id: UUID, params):
    """The list's filters in SQL, for when the search index is not available."""
    from app.models import LibraryName, LibrarySubject

    if params.language:
        query = query.filter(BibRecord.language.in_(params.language))
    if params.subject:
        query = query.filter(exists().where(
            BibRecordSubject.bib_record_id == BibRecord.bib_record_id,
            BibRecordSubject.subject_id == LibrarySubject.subject_id,
            LibrarySubject.heading.in_(params.subject),
        ))
    if params.name:
        query = query.filter(exists().where(
            BibRecordName.bib_record_id == BibRecord.bib_record_id,
            BibRecordName.name_id == LibraryName.name_id,
            LibraryName.heading.in_(params.name),
        ))
    if params.location:
        from app.services import library_holdings as shelving

        # A location also covers everything shelved under it, and a copy
        # counts where it is shelved and where it is for now.
        query = query.filter(shelving.at_locations(
            org_id, shelving.under_paths(db, org_id, params.location), public=False,
        ))
    if params.year_from is not None:
        query = query.filter(func.coalesce(BibRecord.date_latest, BibRecord.date_earliest) >= params.year_from)
    if params.year_to is not None:
        query = query.filter(func.coalesce(BibRecord.date_earliest, BibRecord.date_latest) <= params.year_to)
    if params.available:
        query = query.filter(exists().where(
            BibItem.holding_id == BibHolding.holding_id,
            BibHolding.bib_record_id == BibRecord.bib_record_id,
            BibItem.is_available,
        ))
    return query


@router.get(_BASE, response_model_exclude_unset=True, response_model=BibRecordListResponse, summary="List library records")
def list_bib_records(
    org_id: UUID,
    q: str | None = Query(None, max_length=500, description="Words in the title, names, subjects, notes and more; or an ISBN, LCCN, call number or barcode"),
    record_type: list[RecordType] | None = Query(None),
    language: list[str] | None = Query(None),
    subject: list[str] | None = Query(None),
    name: list[str] | None = Query(None),
    location: list[str] | None = Query(None, description="Shelving location path; includes what is shelved under it"),
    year_from: int | None = Query(None, ge=-9999, le=9999),
    year_to: int | None = Query(None, ge=-9999, le=9999),
    available: bool = Query(False, description="Only records with a copy available"),
    sort: str = Query("relevance", pattern="^(relevance|title|year_desc|year_asc|added)$"),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0, le=9_975),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    """List and search bibliographic records.

    Searched through the Library search index (with counts per type,
    language, subject, name and location for the current results); through
    the database, without counts, when the index is not available.
    """
    from app.search.library import service as library_search

    params = search_params(
        q=q, record_type=record_type, language=language, subject=subject, name=name, location=location,
        year_from=year_from, year_to=year_to, available=available, sort=sort, limit=limit, offset=offset,
    )
    facets = None
    try:
        found = library_search.search(params, org_id, "staff")
        by_id = {
            r.bib_record_id: r for r in db.query(BibRecord).filter(
                BibRecord.organization_id == org_id,
                BibRecord.bib_record_id.in_([UUID(i) for i in found["ids"]]),
            )
        }
        # The index orders; the database decides what exists (a record deleted
        # a moment ago may still be in the index).
        records = [by_id[UUID(i)] for i in found["ids"] if UUID(i) in by_id]
        total, facets = found["total"], found["facets"]
    except library_search.LibrarySearchUnavailable:
        query = database_matches(db, org_id, params)
        total = query.count()
        order = {
            "year_desc": [BibRecord.date_earliest.desc().nulls_last(), func.lower(BibRecord.title)],
            "year_asc": [BibRecord.date_earliest.asc().nulls_last(), func.lower(BibRecord.title)],
            "added": [BibRecord.created_at.desc()],
        }.get(sort, [func.lower(BibRecord.title), BibRecord.created_at])
        records = query.order_by(*order).offset(offset).limit(limit).all()

    holding_counts: dict = {}
    item_counts: dict = {}
    if records:
        ids = [r.bib_record_id for r in records]
        holding_counts = dict(
            db.query(BibHolding.bib_record_id, func.count())
            .filter(BibHolding.bib_record_id.in_(ids), BibHolding.organization_id == org_id)
            .group_by(BibHolding.bib_record_id).all()
        )
        item_counts = dict(
            db.query(BibHolding.bib_record_id, func.count(BibItem.item_id))
            .join(BibItem, BibItem.holding_id == BibHolding.holding_id)
            .filter(BibHolding.bib_record_id.in_(ids), BibHolding.organization_id == org_id)
            .group_by(BibHolding.bib_record_id).all()
        )

    return {
        "items": [
            _with_field_access(
                _serialize_record(
                    r,
                    holding_count=holding_counts.get(r.bib_record_id, 0),
                    item_count=item_counts.get(r.bib_record_id, 0),
                ),
                org_id, auth, db,
            )
            for r in records
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
        "facets": facets,
    }


@router.post("/api/organizations/{org_id}/library/search-index", response_model=dict, summary="Rebuild the Library search index")
def rebuild_library_search_index(
    org_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    """Re-index this organization's records from the database."""
    from app.search.library import service as library_search

    if not library_search.is_available():
        raise HTTPException(status_code=503, detail={"code": "search_unavailable", "message": "The search index is not available."})
    try:
        return library_search.reindex_organization(db, org_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Library reindex failed for %s: %s", org_id, exc)
        raise HTTPException(status_code=503, detail={"code": "search_unavailable", "message": "The search index did not accept the records."}) from None


@router.post(_BASE, status_code=201, response_model_exclude_unset=True, response_model=BibRecordOut, summary="Create library record")
def create_bib_record(
    org_id: UUID,
    body: BibRecordCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    """Create a bibliographic record. Fields the caller may not write are ignored."""
    values = _drop_write_restricted(body.model_dump(), org_id, auth, db)
    if not values.get("title"):
        # Title is required; a role that may not write it cannot create records.
        raise HTTPException(status_code=403, detail="You may not set the title of library records")
    record = BibRecord(
        organization_id=org_id,
        created_by_id=auth.user_id,
        updated_by_id=auth.user_id,
        **values,
    )
    db.add(record)
    db.commit()
    record = _get_record(db, org_id, record.bib_record_id, detail=True)
    return _with_field_access(_serialize_record(record, detail=True, paths=_paths(db, org_id)), org_id, auth, db)


@router.get(_BASE + "/{record_id}", response_model_exclude_unset=True, response_model=BibRecordOut, summary="Get library record")
def get_bib_record(
    org_id: UUID,
    record_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    """Get one record with its holdings, items, subjects and names."""
    record = _get_record(db, org_id, record_id, detail=True)
    return _with_field_access(_serialize_record(record, detail=True, paths=_paths(db, org_id)), org_id, auth, db)


@router.patch(_BASE + "/{record_id}", response_model_exclude_unset=True, response_model=BibRecordOut, summary="Update library record")
def update_bib_record(
    org_id: UUID,
    record_id: UUID,
    body: BibRecordUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    """Change the fields sent; leave the rest. Write-restricted fields are ignored."""
    record = _get_record(db, org_id, record_id)
    changes = _drop_write_restricted(body.model_dump(exclude_unset=True), org_id, auth, db)
    if "title" in changes and not changes["title"]:
        raise HTTPException(status_code=422, detail="Title is required")
    if "record_type" in changes and changes["record_type"] is None:
        raise HTTPException(status_code=422, detail="Record type is required")
    for key, value in changes.items():
        setattr(record, key, value)
    if (
        record.date_earliest is not None and record.date_latest is not None
        and record.date_latest < record.date_earliest
    ):
        raise HTTPException(status_code=422, detail="Latest year must be the same as or later than earliest year")
    _touch(record, auth)
    db.commit()
    record = _get_record(db, org_id, record_id, detail=True)
    return _with_field_access(_serialize_record(record, detail=True, paths=_paths(db, org_id)), org_id, auth, db)


@router.delete(_BASE + "/{record_id}", response_model=MessageResponse, summary="Delete library record")
def delete_bib_record(
    org_id: UUID,
    record_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_DELETE)),
    db: Session = Depends(get_db),
):
    """Delete a record with its holdings, items, links and media links (not the names, subjects or media files)."""
    record = _get_record(db, org_id, record_id)
    if library_requests.record_is_held(db, org_id, record_id):
        raise HTTPException(status_code=409, detail=_HELD_BELOW.format(what="record"))
    if library_loans.record_on_loan(db, org_id, record_id):
        raise HTTPException(status_code=409, detail=_LENT_BELOW.format(what="record"))
    if library_holds.record_is_wanted(db, org_id, record_id):
        raise HTTPException(status_code=409, detail=_WANTED_BELOW.format(what="record"))
    db.delete(record)
    db.commit()
    return {"message": "Library record deleted"}


# ============================================================================
# Holdings
# ============================================================================

def _holding_out(db: Session, org_id: UUID, record_id: UUID, holding_id: UUID) -> dict:
    holding = (
        db.query(BibHolding)
        .options(*_item_loads(selectinload(BibHolding.items)))
        .filter(BibHolding.holding_id == holding_id, BibHolding.organization_id == org_id)
        .one()
    )
    return _serialize_holding(holding, _paths(db, org_id))


@router.post(_BASE + "/{record_id}/holdings", status_code=201, response_model=BibHoldingOut, summary="Add holding")
def add_bib_holding(
    org_id: UUID,
    record_id: UUID,
    body: BibHoldingCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    record = _get_record(db, org_id, record_id)
    values = _resolve_location(db, org_id, body.model_dump())
    holding = BibHolding(
        organization_id=org_id,
        bib_record_id=record_id,
        created_by_id=auth.user_id,
        updated_by_id=auth.user_id,
        **values,
    )
    db.add(holding)
    _touch(record, auth)
    db.commit()
    return _holding_out(db, org_id, record_id, holding.holding_id)


@router.patch(_BASE + "/{record_id}/holdings/{holding_id}", response_model=BibHoldingOut, summary="Update holding")
def update_bib_holding(
    org_id: UUID,
    record_id: UUID,
    holding_id: UUID,
    body: BibHoldingUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    holding = _get_holding(db, org_id, record_id, holding_id)
    for key, value in _resolve_location(db, org_id, body.model_dump(exclude_unset=True)).items():
        setattr(holding, key, value)
    holding.updated_by_id = auth.user_id
    holding.updated_at = datetime.now(timezone.utc)
    db.commit()
    return _holding_out(db, org_id, record_id, holding_id)


@router.delete(_BASE + "/{record_id}/holdings/{holding_id}", response_model=MessageResponse, summary="Remove holding")
def delete_bib_holding(
    org_id: UUID,
    record_id: UUID,
    holding_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    """Remove a holding and its items."""
    holding = _get_holding(db, org_id, record_id, holding_id)
    if library_requests.holding_is_held(db, org_id, holding_id):
        raise HTTPException(status_code=409, detail=_HELD_BELOW.format(what="holding"))
    if library_loans.holding_on_loan(db, org_id, holding_id):
        raise HTTPException(status_code=409, detail=_LENT_BELOW.format(what="holding"))
    if library_holds.holding_is_wanted(db, org_id, holding_id):
        raise HTTPException(status_code=409, detail=_WANTED_BELOW.format(what="holding"))
    db.delete(holding)
    db.commit()
    return {"message": "Holding removed"}


# ============================================================================
# Items
# ============================================================================

_HELD = (
    "This copy is requested in the reading room, so its status follows the request; "
    "finish or cancel the request first"
)
_HELD_BELOW = "A copy of this {what} is requested in the reading room; finish or cancel the request first"
_LENT = "This copy is on loan, so its status is checked out; check it in first"
_LENT_BELOW = "A copy of this {what} is on loan; check it in first"
_WANTED = (
    "A hold is on this copy, or it is put aside for one, so its status follows the hold; "
    "cancel the hold first"
)
_WANTED_BELOW = "A hold is waiting on this {what}, or a copy of it is put aside for one; cancel the hold first"
_LOST = (
    "This copy was declared lost on a loan, so it stays lost until it turns up: "
    "check it in at the loan desk then, and the patron's charges are settled as the fine policy says"
)


def _check_not_held(db: Session, org_id: UUID, item: BibItem, changes: dict) -> None:
    """While an open request, loan or hold holds a copy, its status is
    theirs, and the copy stays in the collection: no status by hand, no
    withdrawing. A copy declared lost stays lost until it is checked in."""
    moves = "status" in changes and changes["status"] != item.status
    withdraws = changes.get("withdrawn") is True and not item.withdrawn
    if not (moves or withdraws):
        return
    # Wait for a request being placed on this copy at the same moment.
    db.query(BibItem.item_id).filter(BibItem.item_id == item.item_id).with_for_update().one()
    db.refresh(item)
    if library_requests.item_is_held(db, org_id, item.item_id):
        raise HTTPException(status_code=409, detail=_HELD)
    if library_loans.item_on_loan(db, org_id, item.item_id):
        raise HTTPException(status_code=409, detail=_LENT)
    if moves and library_lost.lost_loan_of(db, org_id, item.item_id) is not None:
        raise HTTPException(status_code=409, detail=_LOST)
    # A copy put aside for a hold is the hold's. One a hold waits for may
    # still be found missing, but not withdrawn under it.
    if library_holds.ready_hold_on(db, org_id, item.item_id) is not None or (
        withdraws and library_holds.item_is_wanted(db, org_id, item.item_id)
    ):
        raise HTTPException(status_code=409, detail=_WANTED)


def _apply_item_changes(item: BibItem, changes: dict, today) -> None:
    """``today`` is the library's date: a flag set now is dated by it."""
    try:
        library_items.apply_changes(item, changes, today=today)
    except library_items.ItemChangeRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _item_out(db: Session, org_id: UUID, item_id: UUID) -> dict:
    item = (
        db.query(BibItem)
        # The copy may be in the session already, with its types as they were.
        .populate_existing()
        .options(
            selectinload(BibItem.media_links), selectinload(BibItem.holding), selectinload(BibItem.material_type),
            selectinload(BibItem.loan_type), selectinload(BibItem.temporary_loan_type),
        )
        .filter(BibItem.item_id == item_id, BibItem.organization_id == org_id)
        .one()
    )
    return _serialize_item(item, item.holding, _paths(db, org_id))


@router.post(
    _BASE + "/{record_id}/holdings/{holding_id}/items",
    status_code=201, response_model=BibItemOut, summary="Add item",
)
def add_bib_item(
    org_id: UUID,
    record_id: UUID,
    holding_id: UUID,
    body: BibItemCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    _get_holding(db, org_id, record_id, holding_id)
    item = BibItem(
        organization_id=org_id,
        holding_id=holding_id,
        created_by_id=auth.user_id,
        updated_by_id=auth.user_id,
    )
    changes = _resolve_types(db, org_id, _resolve_location(db, org_id, body.model_dump(exclude_unset=True)))
    _apply_item_changes(item, changes | {"status": body.status}, library_time.today(db, org_id))
    db.add(item)
    _commit_or_conflict(db, _BARCODE_CONFLICT)
    return _item_out(db, org_id, item.item_id)


@router.patch(
    _BASE + "/{record_id}/holdings/{holding_id}/items/{item_id}",
    response_model=BibItemOut, summary="Update item",
)
def update_bib_item(
    org_id: UUID,
    record_id: UUID,
    holding_id: UUID,
    item_id: UUID,
    body: BibItemUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    _get_holding(db, org_id, record_id, holding_id)
    item = _get_item(db, org_id, holding_id, item_id)
    changes = body.model_dump(exclude_unset=True)
    _check_not_held(db, org_id, item, changes)
    _apply_item_changes(
        item, _resolve_types(db, org_id, _resolve_location(db, org_id, changes)), library_time.today(db, org_id),
    )
    item.updated_by_id = auth.user_id
    item.updated_at = datetime.now(timezone.utc)
    _commit_or_conflict(db, _BARCODE_CONFLICT)
    return _item_out(db, org_id, item_id)


@router.delete(
    _BASE + "/{record_id}/holdings/{holding_id}/items/{item_id}",
    response_model=MessageResponse, summary="Remove item",
)
def delete_bib_item(
    org_id: UUID,
    record_id: UUID,
    holding_id: UUID,
    item_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    _get_holding(db, org_id, record_id, holding_id)
    item = _get_item(db, org_id, holding_id, item_id)
    if library_requests.item_is_held(db, org_id, item_id):
        raise HTTPException(status_code=409, detail=_HELD)
    if library_loans.item_on_loan(db, org_id, item_id):
        raise HTTPException(status_code=409, detail=_LENT)
    if library_holds.item_is_wanted(db, org_id, item_id):
        raise HTTPException(status_code=409, detail=_WANTED)
    db.delete(item)
    db.commit()
    return {"message": "Item removed"}


# ============================================================================
# Subjects and names
# ============================================================================

@router.post(_BASE + "/{record_id}/subjects", status_code=201, response_model=BibSubjectOut, summary="Add subject")
def add_bib_subject(
    org_id: UUID,
    record_id: UUID,
    body: BibSubjectAdd,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    record = _get_record(db, org_id, record_id)
    sid = parse_uuid_or_raise(body.subject_id, "subject_id")
    subject = db.query(LibrarySubject).filter(
        LibrarySubject.subject_id == sid, LibrarySubject.organization_id == org_id,
    ).first()
    if not subject:
        raise HTTPException(status_code=404, detail="Subject not found")
    next_order = (db.query(func.max(BibRecordSubject.display_order)).filter(
        BibRecordSubject.bib_record_id == record_id,
    ).scalar() or 0) + 1
    link = BibRecordSubject(
        organization_id=org_id, bib_record_id=record_id, subject_id=sid,
        display_order=next_order, created_by_id=auth.user_id,
    )
    db.add(link)
    _touch(record, auth)
    _commit_or_conflict(db, "This subject is already on this record")
    db.refresh(link)
    return _serialize_subject(link)


@router.delete(_BASE + "/{record_id}/subjects/{link_id}", response_model=MessageResponse, summary="Remove subject")
def remove_bib_subject(
    org_id: UUID,
    record_id: UUID,
    link_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    link = db.query(BibRecordSubject).filter(
        BibRecordSubject.link_id == link_id,
        BibRecordSubject.bib_record_id == record_id,
        BibRecordSubject.organization_id == org_id,
    ).first()
    if not link:
        raise HTTPException(status_code=404, detail="Subject is not on this record")
    db.delete(link)
    db.commit()
    return {"message": "Subject removed"}


@router.post(_BASE + "/{record_id}/names", status_code=201, response_model=BibNameOut, summary="Add name")
def add_bib_name(
    org_id: UUID,
    record_id: UUID,
    body: BibNameAdd,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    record = _get_record(db, org_id, record_id)
    nid = parse_uuid_or_raise(body.name_id, "name_id")
    name = db.query(LibraryName).filter(
        LibraryName.name_id == nid, LibraryName.organization_id == org_id,
    ).first()
    if not name:
        raise HTTPException(status_code=404, detail="Name not found")
    next_order = (db.query(func.max(BibRecordName.display_order)).filter(
        BibRecordName.bib_record_id == record_id,
    ).scalar() or 0) + 1
    link = BibRecordName(
        organization_id=org_id, bib_record_id=record_id, name_id=nid,
        role=body.role, display_order=next_order, created_by_id=auth.user_id,
    )
    db.add(link)
    _touch(record, auth)
    _commit_or_conflict(db, "This name is already on this record in that role")
    db.refresh(link)
    return _serialize_name(link)


@router.delete(_BASE + "/{record_id}/names/{link_id}", response_model=MessageResponse, summary="Remove name")
def remove_bib_name(
    org_id: UUID,
    record_id: UUID,
    link_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    link = db.query(BibRecordName).filter(
        BibRecordName.link_id == link_id,
        BibRecordName.bib_record_id == record_id,
        BibRecordName.organization_id == org_id,
    ).first()
    if not link:
        raise HTTPException(status_code=404, detail="Name is not on this record")
    db.delete(link)
    db.commit()
    return {"message": "Name removed"}


# ============================================================================
# Media: one join table per entity (bib_record_media, bib_item_media), the
# same shape and routes as constituent_media. The linked file must belong to
# this organization: a media id is a UUID anyone could paste in.
# ============================================================================

def _media_url(media: Media) -> str | None:
    """Rendition for images; the file itself for everything else."""
    from app.serializers.media import _display_key_for_image
    from app.services.uploads import get_org_media_url

    if media.media_type == "image":
        key = _display_key_for_image(media, None) or media.thumbnail_s3_key
        return get_org_media_url(key) if key else None
    return get_org_media_url(media.s3_key) if media.s3_key else None


def _serialize_media_link(link) -> dict:
    from app.services.uploads import get_org_media_url

    media = link.media
    return {
        "media_id": str(link.media_id),
        "is_primary": link.is_primary,
        "sort_order": link.sort_order,
        "caption_override": link.caption_override,
        "usage_type": link.usage_type,
        "filename": media.filename,
        "media_type": media.media_type,
        "mime_type": media.mime_type,
        "title": media.title,
        "thumbnail_url": get_org_media_url(media.thumbnail_s3_key) if media.thumbnail_s3_key else None,
        "preview_url": get_org_media_url(media.preview_s3_key) if getattr(media, "preview_s3_key", None) else None,
        "url": _media_url(media),
    }


class _MediaTarget:
    """Which join table, and which parent row, a media route acts on."""

    def __init__(self, model, parent_col: str, parent_id: UUID, usage_types: tuple[str, ...], parent_touch=None):
        self.model = model
        self.parent_col = parent_col
        self.parent_id = parent_id
        self.usage_types = usage_types
        self.parent_touch = parent_touch

    def links(self, db: Session):
        return db.query(self.model).filter(getattr(self.model, self.parent_col) == self.parent_id)

    def link(self, db: Session, media_id: UUID):
        found = self.links(db).filter(self.model.media_id == media_id).first()
        if not found:
            raise HTTPException(status_code=404, detail="Media is not linked here")
        return found


def _record_target(db: Session, org_id: UUID, record_id: UUID, auth: AuthContext | None = None) -> _MediaTarget:
    record = _get_record(db, org_id, record_id)
    return _MediaTarget(
        BibRecordMedia, "bib_record_id", record_id, BIB_RECORD_MEDIA_USAGE_TYPES,
        parent_touch=(lambda: _touch(record, auth)) if auth is not None else None,
    )


def _item_target(db: Session, org_id: UUID, record_id: UUID, holding_id: UUID, item_id: UUID) -> _MediaTarget:
    _get_holding(db, org_id, record_id, holding_id)
    _get_item(db, org_id, holding_id, item_id)
    return _MediaTarget(BibItemMedia, "item_id", item_id, BIB_ITEM_MEDIA_USAGE_TYPES)


def _check_usage(target: _MediaTarget, usage_type: str | None) -> None:
    if usage_type is not None and usage_type not in target.usage_types:
        raise HTTPException(
            status_code=422,
            detail=f"Usage must be one of: {', '.join(target.usage_types)}",
        )


def _list_media(db: Session, target: _MediaTarget) -> dict:
    links = (
        target.links(db)
        .options(selectinload(target.model.media))
        .order_by(target.model.is_primary.desc(), target.model.sort_order, target.model.created_at)
        .all()
    )
    items = [_serialize_media_link(link) for link in links if link.media is not None]
    return {"media": items, "count": len(items)}


def _clear_primary(db: Session, target: _MediaTarget) -> None:
    # Row by row, so the record's history records the change.
    for row in target.links(db).filter(target.model.is_primary.is_(True)).all():
        row.is_primary = False


def _link_media(db: Session, org_id: UUID, target: _MediaTarget, body: BibMediaLink, auth: AuthContext) -> dict:
    _check_usage(target, body.usage_type)
    mid = parse_uuid_or_raise(body.media_id, "media_id")
    if not db.query(Media.media_id).filter(Media.media_id == mid, Media.organization_id == org_id).first():
        raise HTTPException(status_code=404, detail="Media not found")
    if target.links(db).filter(target.model.media_id == mid).first():
        raise HTTPException(status_code=409, detail="This media is already linked here")
    # The first file linked becomes the primary one.
    is_primary = body.is_primary or target.links(db).count() == 0
    if is_primary:
        _clear_primary(db, target)
    db.add(target.model(
        **{target.parent_col: target.parent_id},
        media_id=mid,
        is_primary=is_primary,
        sort_order=body.sort_order,
        caption_override=body.caption_override,
        usage_type=body.usage_type,
        created_by=auth.user_id,
    ))
    if target.parent_touch:
        target.parent_touch()
    _commit_or_conflict(db, "This media is already linked here")
    return {"message": "Media linked", "data": {"media_id": str(mid), "is_primary": is_primary}}


def _update_media(db: Session, target: _MediaTarget, media_id: UUID, body: BibMediaUpdate) -> dict:
    link = target.link(db, media_id)
    changes = body.model_dump(exclude_unset=True)
    if "usage_type" in changes:
        _check_usage(target, changes["usage_type"])
    if "sort_order" in changes and changes["sort_order"] is None:
        raise HTTPException(status_code=422, detail="Order is required")
    for key, value in changes.items():
        setattr(link, key, value)
    if target.parent_touch:
        target.parent_touch()
    db.commit()
    db.refresh(link)
    return _serialize_media_link(link)


def _unlink_media(db: Session, target: _MediaTarget, media_id: UUID) -> dict:
    link = target.link(db, media_id)
    was_primary = link.is_primary
    db.delete(link)
    db.flush()
    if was_primary:
        following = target.links(db).order_by(target.model.sort_order, target.model.created_at).first()
        if following:
            following.is_primary = True
    if target.parent_touch:
        target.parent_touch()
    db.commit()
    return {"message": "Media unlinked"}


def _set_primary(db: Session, target: _MediaTarget, media_id: UUID) -> dict:
    link = target.link(db, media_id)
    _clear_primary(db, target)
    link.is_primary = True
    if target.parent_touch:
        target.parent_touch()
    db.commit()
    return {"message": "Primary media updated", "media_id": str(media_id)}


_RECORD_MEDIA = _BASE + "/{record_id}/media"
_ITEM_MEDIA = _BASE + "/{record_id}/holdings/{holding_id}/items/{item_id}/media"


@router.get(_RECORD_MEDIA, response_model=BibMediaListResponse, summary="List record media")
def list_record_media(
    org_id: UUID, record_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    return _list_media(db, _record_target(db, org_id, record_id))


@router.post(_RECORD_MEDIA, status_code=201, response_model=dict, summary="Link media to record")
def link_record_media(
    org_id: UUID, record_id: UUID, body: BibMediaLink,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _link_media(db, org_id, _record_target(db, org_id, record_id, auth), body, auth)


@router.patch(_RECORD_MEDIA + "/{media_id}", response_model=dict, summary="Update record media link")
def update_record_media(
    org_id: UUID, record_id: UUID, media_id: UUID, body: BibMediaUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _update_media(db, _record_target(db, org_id, record_id, auth), media_id, body)


@router.delete(_RECORD_MEDIA + "/{media_id}", response_model=MessageResponse, summary="Unlink media from record")
def unlink_record_media(
    org_id: UUID, record_id: UUID, media_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _unlink_media(db, _record_target(db, org_id, record_id, auth), media_id)


@router.put(_RECORD_MEDIA + "/{media_id}/primary", response_model=dict, summary="Set primary record media")
def set_record_primary_media(
    org_id: UUID, record_id: UUID, media_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _set_primary(db, _record_target(db, org_id, record_id, auth), media_id)


@router.get(_ITEM_MEDIA, response_model=BibMediaListResponse, summary="List item media")
def list_item_media(
    org_id: UUID, record_id: UUID, holding_id: UUID, item_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    return _list_media(db, _item_target(db, org_id, record_id, holding_id, item_id))


@router.post(_ITEM_MEDIA, status_code=201, response_model=dict, summary="Link media to item")
def link_item_media(
    org_id: UUID, record_id: UUID, holding_id: UUID, item_id: UUID, body: BibMediaLink,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _link_media(db, org_id, _item_target(db, org_id, record_id, holding_id, item_id), body, auth)


@router.patch(_ITEM_MEDIA + "/{media_id}", response_model=dict, summary="Update item media link")
def update_item_media(
    org_id: UUID, record_id: UUID, holding_id: UUID, item_id: UUID, media_id: UUID, body: BibMediaUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _update_media(db, _item_target(db, org_id, record_id, holding_id, item_id), media_id, body)


@router.delete(_ITEM_MEDIA + "/{media_id}", response_model=MessageResponse, summary="Unlink media from item")
def unlink_item_media(
    org_id: UUID, record_id: UUID, holding_id: UUID, item_id: UUID, media_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _unlink_media(db, _item_target(db, org_id, record_id, holding_id, item_id), media_id)


@router.put(_ITEM_MEDIA + "/{media_id}/primary", response_model=dict, summary="Set primary item media")
def set_item_primary_media(
    org_id: UUID, record_id: UUID, holding_id: UUID, item_id: UUID, media_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _set_primary(db, _item_target(db, org_id, record_id, holding_id, item_id), media_id)

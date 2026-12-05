"""Library authority files and shelving locations (FastAPI).

Library keeps its own name and subject authorities, the way library catalogs
do: a name heading controlled by its Library of Congress Name Authority File
identifier, a subject heading by its thesaurus and identifier there. They are
not Collections' people or subject records, and nothing here touches those.
Shelving locations are the library's own too (branch > room > range).

Every route requires the Library app and a library permission:

  view   -> library.view
  create -> library.create
  edit   -> library.edit
  delete -> library.delete (refused while a record, holding or copy uses it)

Routes (all under /api/organizations/{org_id}/library):
  GET/POST            /names           GET/PATCH/DELETE /names/{name_id}
  GET/POST            /subjects        GET/PATCH/DELETE /subjects/{subject_id}
  GET/POST            /locations       GET/PATCH/DELETE /locations/{location_id}
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import cast, func, or_, select, union_all
from sqlalchemy.dialects.postgresql import TEXT
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import (
    LibraryNameCreate,
    LibraryNameListResponse,
    LibraryNameOut,
    LibraryNameUpdate,
    LibrarySubjectCreate,
    LibrarySubjectListResponse,
    LibrarySubjectOut,
    LibrarySubjectUpdate,
    NameType,
    ShelvingLocationCreate,
    ShelvingLocationListResponse,
    ShelvingLocationOut,
    ShelvingLocationUpdate,
    SubjectType,
    SubjectVocabulary,
)
from app.models import (
    BibHolding,
    BibItem,
    BibRecordName,
    BibRecordSubject,
    LibraryCirculationRule,
    LibraryInventory,
    LibraryName,
    LibrarySavedReport,
    LibrarySubject,
    ShelvingLocation,
)
from app.permissions import Permission
from app.services.api_security import escape_ilike
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library"
_APP = "library"


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _commit(db: Session, conflict: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, conflict) from None


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _listed(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


# ============================================================================
# Names
# ============================================================================

_NAME_CONFLICT = "Another name in this library already has that Library of Congress identifier"


def _serialize_name(name: LibraryName, record_count: int = 0) -> dict:
    return {
        "name_id": str(name.name_id),
        "name_type": name.name_type,
        "heading": name.heading,
        "dates": name.dates,
        "variant_forms": name.variant_forms,
        "lcnaf_id": name.lcnaf_id,
        "viaf_id": name.viaf_id,
        "notes": name.notes,
        "record_count": record_count,
        "created_at": _iso(name.created_at),
        "updated_at": _iso(name.updated_at),
    }


def _name_record_counts(db: Session, org_id: UUID, ids: list) -> dict:
    if not ids:
        return {}
    return dict(
        db.query(BibRecordName.name_id, func.count(func.distinct(BibRecordName.bib_record_id)))
        .filter(BibRecordName.organization_id == org_id, BibRecordName.name_id.in_(ids))
        .group_by(BibRecordName.name_id)
        .all()
    )


def _get_name(db: Session, org_id: UUID, name_id: UUID) -> LibraryName:
    name = db.query(LibraryName).filter(
        LibraryName.name_id == name_id, LibraryName.organization_id == org_id,
    ).first()
    if not name:
        raise HTTPException(status_code=404, detail="Name not found")
    return name


@router.get(_BASE + "/names", response_model=LibraryNameListResponse, summary="List library names")
def list_library_names(
    org_id: UUID,
    q: str | None = Query(None, description="Matches the heading, a variant form, or an LC or VIAF identifier"),
    name_type: NameType | None = Query(None),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    """Name headings, ordered by heading."""
    query = db.query(LibraryName).filter(LibraryName.organization_id == org_id)
    if name_type:
        query = query.filter(LibraryName.name_type == name_type)
    if q and q.strip():
        term = f"%{escape_ilike(q.strip())}%"
        query = query.filter(or_(
            LibraryName.heading.ilike(term, escape="\\"),
            cast(LibraryName.variant_forms, TEXT).ilike(term, escape="\\"),
            LibraryName.lcnaf_id == q.strip(),
            LibraryName.viaf_id == q.strip(),
        ))
    total = query.count()
    names = query.order_by(func.lower(LibraryName.heading), LibraryName.created_at).offset(offset).limit(limit).all()
    counts = _name_record_counts(db, org_id, [n.name_id for n in names])
    return {
        "items": [_serialize_name(n, counts.get(n.name_id, 0)) for n in names],
        "total": total, "limit": limit, "offset": offset,
    }


@router.post(_BASE + "/names", status_code=201, response_model=LibraryNameOut, summary="Create library name")
def create_library_name(
    org_id: UUID,
    body: LibraryNameCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    name = LibraryName(organization_id=org_id, created_by_id=auth.user_id, updated_by_id=auth.user_id,
                       **body.model_dump())
    db.add(name)
    _commit(db, _NAME_CONFLICT)
    db.refresh(name)
    return _serialize_name(name)


@router.get(_BASE + "/names/{name_id}", response_model=LibraryNameOut, summary="Get library name")
def get_library_name(
    org_id: UUID,
    name_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    name = _get_name(db, org_id, name_id)
    return _serialize_name(name, _name_record_counts(db, org_id, [name.name_id]).get(name.name_id, 0))


@router.patch(_BASE + "/names/{name_id}", response_model=LibraryNameOut, summary="Update library name")
def update_library_name(
    org_id: UUID,
    name_id: UUID,
    body: LibraryNameUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    name = _get_name(db, org_id, name_id)
    changes = body.model_dump(exclude_unset=True)
    for required in ("heading", "name_type"):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{required.replace('_', ' ').capitalize()} is required")
    for key, value in changes.items():
        setattr(name, key, value)
    name.updated_by_id = auth.user_id
    name.updated_at = _now()
    _commit(db, _NAME_CONFLICT)
    db.refresh(name)
    return _serialize_name(name, _name_record_counts(db, org_id, [name.name_id]).get(name.name_id, 0))


@router.delete(_BASE + "/names/{name_id}", response_model=MessageResponse, summary="Delete library name")
def delete_library_name(
    org_id: UUID,
    name_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_DELETE)),
    db: Session = Depends(get_db),
):
    """Delete a name heading. Refused while a record uses it: remove it from those first."""
    name = _get_name(db, org_id, name_id)
    used = _name_record_counts(db, org_id, [name.name_id]).get(name.name_id, 0)
    if used:
        raise HTTPException(
            status_code=409,
            detail=f"{name.heading} is on {_plural(used, 'record', 'records')}. Remove it from them first.",
        )
    db.delete(name)
    db.commit()
    return {"message": "Name deleted"}


# ============================================================================
# Subjects
# ============================================================================

_SUBJECT_CONFLICT = "Another subject in this library already has that identifier in that vocabulary"


def _serialize_subject(subject: LibrarySubject, record_count: int = 0) -> dict:
    return {
        "subject_id": str(subject.subject_id),
        "heading": subject.heading,
        "subject_type": subject.subject_type,
        "vocabulary": subject.vocabulary,
        "authority_id": subject.authority_id,
        "notes": subject.notes,
        "record_count": record_count,
        "created_at": _iso(subject.created_at),
        "updated_at": _iso(subject.updated_at),
    }


def _subject_record_counts(db: Session, org_id: UUID, ids: list) -> dict:
    if not ids:
        return {}
    return dict(
        db.query(BibRecordSubject.subject_id, func.count(func.distinct(BibRecordSubject.bib_record_id)))
        .filter(BibRecordSubject.organization_id == org_id, BibRecordSubject.subject_id.in_(ids))
        .group_by(BibRecordSubject.subject_id)
        .all()
    )


def _get_subject(db: Session, org_id: UUID, subject_id: UUID) -> LibrarySubject:
    subject = db.query(LibrarySubject).filter(
        LibrarySubject.subject_id == subject_id, LibrarySubject.organization_id == org_id,
    ).first()
    if not subject:
        raise HTTPException(status_code=404, detail="Subject not found")
    return subject


@router.get(_BASE + "/subjects", response_model=LibrarySubjectListResponse, summary="List library subjects")
def list_library_subjects(
    org_id: UUID,
    q: str | None = Query(None, description="Matches the heading or the authority identifier"),
    subject_type: SubjectType | None = Query(None),
    vocabulary: SubjectVocabulary | None = Query(None),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    """Subject headings, ordered by heading."""
    query = db.query(LibrarySubject).filter(LibrarySubject.organization_id == org_id)
    if subject_type:
        query = query.filter(LibrarySubject.subject_type == subject_type)
    if vocabulary:
        query = query.filter(LibrarySubject.vocabulary == vocabulary)
    if q and q.strip():
        term = f"%{escape_ilike(q.strip())}%"
        query = query.filter(or_(
            LibrarySubject.heading.ilike(term, escape="\\"),
            LibrarySubject.authority_id == q.strip(),
        ))
    total = query.count()
    subjects = (
        query.order_by(func.lower(LibrarySubject.heading), LibrarySubject.created_at)
        .offset(offset).limit(limit).all()
    )
    counts = _subject_record_counts(db, org_id, [s.subject_id for s in subjects])
    return {
        "items": [_serialize_subject(s, counts.get(s.subject_id, 0)) for s in subjects],
        "total": total, "limit": limit, "offset": offset,
    }


@router.post(_BASE + "/subjects", status_code=201, response_model=LibrarySubjectOut, summary="Create library subject")
def create_library_subject(
    org_id: UUID,
    body: LibrarySubjectCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    subject = LibrarySubject(organization_id=org_id, created_by_id=auth.user_id, updated_by_id=auth.user_id,
                             **body.model_dump())
    db.add(subject)
    _commit(db, _SUBJECT_CONFLICT)
    db.refresh(subject)
    return _serialize_subject(subject)


@router.get(_BASE + "/subjects/{subject_id}", response_model=LibrarySubjectOut, summary="Get library subject")
def get_library_subject(
    org_id: UUID,
    subject_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    subject = _get_subject(db, org_id, subject_id)
    return _serialize_subject(subject, _subject_record_counts(db, org_id, [subject.subject_id]).get(subject.subject_id, 0))


@router.patch(_BASE + "/subjects/{subject_id}", response_model=LibrarySubjectOut, summary="Update library subject")
def update_library_subject(
    org_id: UUID,
    subject_id: UUID,
    body: LibrarySubjectUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    subject = _get_subject(db, org_id, subject_id)
    changes = body.model_dump(exclude_unset=True)
    for required in ("heading", "subject_type", "vocabulary"):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{required.replace('_', ' ').capitalize()} is required")
    for key, value in changes.items():
        setattr(subject, key, value)
    subject.updated_by_id = auth.user_id
    subject.updated_at = _now()
    _commit(db, _SUBJECT_CONFLICT)
    db.refresh(subject)
    return _serialize_subject(subject, _subject_record_counts(db, org_id, [subject.subject_id]).get(subject.subject_id, 0))


@router.delete(_BASE + "/subjects/{subject_id}", response_model=MessageResponse, summary="Delete library subject")
def delete_library_subject(
    org_id: UUID,
    subject_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_DELETE)),
    db: Session = Depends(get_db),
):
    """Delete a subject heading. Refused while a record uses it."""
    subject = _get_subject(db, org_id, subject_id)
    used = _subject_record_counts(db, org_id, [subject.subject_id]).get(subject.subject_id, 0)
    if used:
        raise HTTPException(
            status_code=409,
            detail=f"{subject.heading} is on {_plural(used, 'record', 'records')}. Remove it from them first.",
        )
    db.delete(subject)
    db.commit()
    return {"message": "Subject deleted"}


# ============================================================================
# Shelving locations
# ============================================================================

_LOCATION_CONFLICT = "Another shelving location in this library already has that code"


def _location_counts(db: Session, org_id: UUID) -> tuple[dict, dict, dict]:
    """Per location: holdings shelved there; copies whose own or temporary
    location it is (each copy once); and the locations directly inside it."""
    holdings = dict(
        db.query(BibHolding.location_id, func.count())
        .filter(BibHolding.organization_id == org_id, BibHolding.location_id.isnot(None))
        .group_by(BibHolding.location_id).all()
    )
    placed = union_all(*(
        select(column.label("location_id"), BibItem.item_id)
        .where(BibItem.organization_id == org_id, column.isnot(None))
        for column in (BibItem.location_id, BibItem.temporary_location_id)
    )).subquery()
    items = dict(
        db.query(placed.c.location_id, func.count(func.distinct(placed.c.item_id)))
        .group_by(placed.c.location_id).all()
    )
    children = dict(
        db.query(ShelvingLocation.parent_id, func.count())
        .filter(ShelvingLocation.organization_id == org_id, ShelvingLocation.parent_id.isnot(None))
        .group_by(ShelvingLocation.parent_id).all()
    )
    return holdings, items, children


def _serialize_location(loc: ShelvingLocation, paths: dict, counts: tuple[dict, dict, dict]) -> dict:
    holdings, items, children = counts
    where = paths.get(loc.location_id)
    return {
        "location_id": str(loc.location_id),
        "parent_id": str(loc.parent_id) if loc.parent_id else None,
        "name": loc.name,
        "code": loc.code,
        "path": where.path if where else loc.name,
        "depth": where.depth if where else 0,
        "notes": loc.notes,
        "is_active": loc.is_active,
        "sort_order": loc.sort_order,
        "holding_count": holdings.get(loc.location_id, 0),
        "item_count": items.get(loc.location_id, 0),
        "child_count": children.get(loc.location_id, 0),
        "created_at": _iso(loc.created_at),
        "updated_at": _iso(loc.updated_at),
    }


def _location_out(db: Session, org_id: UUID, loc: ShelvingLocation) -> dict:
    from app.services.library_locations import location_paths

    return _serialize_location(loc, location_paths(db, org_id), _location_counts(db, org_id))


def _get_location(db: Session, org_id: UUID, location_id: UUID) -> ShelvingLocation:
    loc = db.query(ShelvingLocation).filter(
        ShelvingLocation.location_id == location_id, ShelvingLocation.organization_id == org_id,
    ).first()
    if not loc:
        raise HTTPException(status_code=404, detail="Shelving location not found")
    return loc


def _resolve_parent(db: Session, org_id: UUID, values: dict) -> dict:
    out = dict(values)
    if out.get("parent_id"):
        pid = parse_uuid_or_raise(out["parent_id"], "parent_id")
        _get_location(db, org_id, pid)
        out["parent_id"] = pid
    return out


@router.get(_BASE + "/locations", response_model=ShelvingLocationListResponse, summary="List shelving locations")
def list_shelving_locations(
    org_id: UUID,
    include_inactive: bool = Query(False),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    """Every shelving location, ordered as a tree (each under its parent)."""
    from app.services.library_locations import location_paths

    query = db.query(ShelvingLocation).filter(ShelvingLocation.organization_id == org_id)
    if not include_inactive:
        query = query.filter(ShelvingLocation.is_active.is_(True))
    locations = query.all()
    paths = location_paths(db, org_id)
    counts = _location_counts(db, org_id)

    # Order depth-first: siblings by sort order then name, children under their parent.
    by_parent: dict = {}
    ids = {loc.location_id for loc in locations}
    for loc in locations:
        parent = loc.parent_id if loc.parent_id in ids else None
        by_parent.setdefault(parent, []).append(loc)
    ordered: list = []

    def walk(parent):
        for loc in sorted(by_parent.get(parent, []), key=lambda item: (item.sort_order, item.name.lower())):
            ordered.append(loc)
            walk(loc.location_id)

    walk(None)
    return {
        "items": [_serialize_location(loc, paths, counts) for loc in ordered],
        "total": len(ordered),
    }


@router.post(_BASE + "/locations", status_code=201, response_model=ShelvingLocationOut, summary="Create shelving location")
def create_shelving_location(
    org_id: UUID,
    body: ShelvingLocationCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    values = _resolve_parent(db, org_id, body.model_dump())
    loc = ShelvingLocation(organization_id=org_id, created_by_id=auth.user_id, updated_by_id=auth.user_id, **values)
    db.add(loc)
    _commit(db, _LOCATION_CONFLICT)
    db.refresh(loc)
    return _location_out(db, org_id, loc)


@router.get(_BASE + "/locations/{location_id}", response_model=ShelvingLocationOut, summary="Get shelving location")
def get_shelving_location(
    org_id: UUID,
    location_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    return _location_out(db, org_id, _get_location(db, org_id, location_id))


@router.patch(_BASE + "/locations/{location_id}", response_model=ShelvingLocationOut, summary="Update shelving location")
def update_shelving_location(
    org_id: UUID,
    location_id: UUID,
    body: ShelvingLocationUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    from app.services.library_locations import would_create_cycle

    loc = _get_location(db, org_id, location_id)
    changes = _resolve_parent(db, org_id, body.model_dump(exclude_unset=True))
    for required in ("name", "is_active", "sort_order"):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{required.replace('_', ' ').capitalize()} is required")
    if changes.get("parent_id") and would_create_cycle(db, org_id, location_id, changes["parent_id"]):
        raise HTTPException(status_code=422, detail="A location cannot be placed inside itself or one of its own sub-locations")
    for key, value in changes.items():
        setattr(loc, key, value)
    loc.updated_by_id = auth.user_id
    loc.updated_at = _now()
    _commit(db, _LOCATION_CONFLICT)
    db.refresh(loc)
    return _location_out(db, org_id, loc)


@router.delete(_BASE + "/locations/{location_id}", response_model=MessageResponse, summary="Delete shelving location")
def delete_shelving_location(
    org_id: UUID,
    location_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_DELETE)),
    db: Session = Depends(get_db),
):
    """Delete a shelving location. Refused while holdings or copies are
    shelved there, copies are kept there for now, it has sub-locations, a
    circulation rule names it, an inventory was taken there, or a saved
    report is about it."""
    loc = _get_location(db, org_id, location_id)
    holdings, items, children = _location_counts(db, org_id)
    in_use = []
    if holdings.get(loc.location_id):
        in_use.append(_plural(holdings[loc.location_id], "holding is", "holdings are") + " shelved there")
    if items.get(loc.location_id):
        in_use.append(_plural(items[loc.location_id], "copy has", "copies have") + " it as their own or temporary location")
    if children.get(loc.location_id):
        in_use.append("it has " + _plural(children[loc.location_id], "sub-location", "sub-locations"))
    rules = db.query(LibraryCirculationRule).filter(
        LibraryCirculationRule.organization_id == org_id, LibraryCirculationRule.location_id == loc.location_id,
    ).count()
    if rules:
        in_use.append(_plural(rules, "circulation rule names", "circulation rules name") + " it")
    inventories = db.query(LibraryInventory).filter(
        LibraryInventory.organization_id == org_id, LibraryInventory.location_id == loc.location_id,
    ).count()
    if inventories:
        in_use.append(_plural(inventories, "inventory was", "inventories were") + " taken there")
    saved = db.query(LibrarySavedReport).filter(
        LibrarySavedReport.organization_id == org_id, LibrarySavedReport.location_id == loc.location_id,
    ).count()
    if saved:
        in_use.append(_plural(saved, "saved report is", "saved reports are") + " about it")
    if in_use:
        raise HTTPException(
            status_code=409,
            detail=f"{loc.name} cannot be deleted: {_listed(in_use)}. Move them first, or mark it inactive.",
        )
    db.delete(loc)
    db.commit()
    return {"message": "Shelving location deleted"}

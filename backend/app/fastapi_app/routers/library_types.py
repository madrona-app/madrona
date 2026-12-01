"""The library's own lists: material types, loan types and patron
categories (FastAPI).

Material types say what a copy is (a book, a braille volume, an audio CD),
loan types how it lends (standard, short loan, reading room only). A copy may
have one of each, and a loan type for now (routers/library.py,
services/library_items.py). Patron categories say what kind of patron
someone is (a visiting researcher, staff, a reader by post) and how long
their registration lasts (routers/library_patrons.py). Circulation rules
match on all three (routers/library_circulation.py).

Every route requires the Library app. Types take the library permissions
shelving locations do; categories are kept by whoever registers patrons:

  view   -> library.view (both)
  create -> library.create; categories library.patrons.edit
  edit   -> library.edit; categories library.patrons.edit
  delete -> library.delete; categories library.patrons.edit
            (refused while a copy, a patron or a circulation rule has it)

Names are unique in a library whatever their case, and so are codes.

Routes (all under /api/organizations/{org_id}/library):
  GET/POST  /material-types     GET/PATCH/DELETE /material-types/{material_type_id}
  GET/POST  /loan-types         GET/PATCH/DELETE /loan-types/{loan_type_id}
  GET/POST  /patron-categories  GET/PATCH/DELETE /patron-categories/{patron_category_id}
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import (
    LibraryLoanTypeListResponse,
    LibraryLoanTypeOut,
    LibraryMaterialTypeListResponse,
    LibraryMaterialTypeOut,
    LibraryPatronCategoryCreate,
    LibraryPatronCategoryListResponse,
    LibraryPatronCategoryOut,
    LibraryPatronCategoryUpdate,
    LibraryTypeCreate,
    LibraryTypeUpdate,
)
from app.models import (
    BibItem,
    LibraryCirculationRule,
    LibraryLoanType,
    LibraryMaterialType,
    LibraryPatron,
    LibraryPatronCategory,
)
from app.permissions import Permission

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library"
_APP = "library"


@dataclass(frozen=True)
class _Kind:
    model: type
    key: str  # the primary key and the id field in responses
    noun: str  # "material type"
    named_by: tuple  # the columns that give a row a type of this kind
    counted: Any  # those rows' primary key, so each row counts once
    count_field: str  # "item_count"
    in_use: tuple[str, str]  # ("copy has", "copies have")
    rule_column: Any  # the circulation rule column that can name one
    extra: tuple[str, ...] = ()  # fields this kind has beyond the shared ones

    @property
    def id_column(self):
        return getattr(self.model, self.key)


_COPIES = dict(counted=BibItem.item_id, count_field="item_count", in_use=("copy has", "copies have"))
_MATERIAL = _Kind(
    LibraryMaterialType, "material_type_id", "material type", (BibItem.material_type_id,),
    rule_column=LibraryCirculationRule.material_type_id, **_COPIES,
)
_LOAN = _Kind(
    LibraryLoanType, "loan_type_id", "loan type", (BibItem.loan_type_id, BibItem.temporary_loan_type_id),
    rule_column=LibraryCirculationRule.loan_type_id, **_COPIES,
)
_CATEGORY = _Kind(
    LibraryPatronCategory, "patron_category_id", "patron category", (LibraryPatron.category_id,),
    counted=LibraryPatron.patron_id, count_field="patron_count", in_use=("patron has", "patrons have"),
    rule_column=LibraryCirculationRule.patron_category_id, extra=("registration_months", "associated", "max_holds"),
)


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _counts(db: Session, org_id: UUID, kind: _Kind) -> dict:
    """Copies (or patrons) per type, each once: a loan type may be a copy's
    own and its type for now."""
    named = union_all(*(
        select(column.label("type_id"), kind.counted.label("counted_id"))
        .where(kind.counted.class_.organization_id == org_id, column.isnot(None))
        for column in kind.named_by
    )).subquery()
    return dict(
        db.query(named.c.type_id, func.count(func.distinct(named.c.counted_id))).group_by(named.c.type_id).all()
    )


def _serialize(row, kind: _Kind, counts: dict) -> dict:
    type_id = getattr(row, kind.key)
    return {
        kind.key: str(type_id),
        "name": row.name,
        "code": row.code,
        "description": row.description,
        "is_active": row.is_active,
        "sort_order": row.sort_order,
        kind.count_field: counts.get(type_id, 0),
        **{field: getattr(row, field) for field in kind.extra},
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _get(db: Session, org_id: UUID, kind: _Kind, type_id: UUID):
    row = db.query(kind.model).filter(kind.id_column == type_id, kind.model.organization_id == org_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"{kind.noun.capitalize()} not found")
    return row


def _check_unique(db: Session, org_id: UUID, kind: _Kind, values: dict, own_id: UUID | None = None) -> None:
    """Names, and codes, are unique in a library whatever their case. Said
    here so the refusal names the clash; the database holds it too."""
    for field in ("name", "code"):
        value = values.get(field)
        if not value:
            continue
        query = db.query(kind.model).filter(
            kind.model.organization_id == org_id, func.lower(getattr(kind.model, field)) == value.lower(),
        )
        if own_id is not None:
            query = query.filter(kind.id_column != own_id)
        clash = query.first()
        if clash is not None:
            raise HTTPException(status_code=409, detail=(
                f"There is already a {kind.noun} called {clash.name}" if field == "name"
                else f"The {kind.noun} {clash.name} already has the code {clash.code}"
            ))


def _commit(db: Session, conflict: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, conflict) from None


def _taken(kind: _Kind) -> str:
    return f"Another {kind.noun} in this library already has that name or code"


def _list(db: Session, org_id: UUID, kind: _Kind, include_inactive: bool) -> dict:
    query = db.query(kind.model).filter(kind.model.organization_id == org_id)
    if not include_inactive:
        query = query.filter(kind.model.is_active.is_(True))
    rows = query.order_by(kind.model.sort_order, func.lower(kind.model.name)).all()
    counts = _counts(db, org_id, kind)
    return {"items": [_serialize(r, kind, counts) for r in rows], "total": len(rows)}


def _create(db: Session, org_id: UUID, kind: _Kind, body: LibraryTypeCreate, auth: AuthContext) -> dict:
    # body may be a subclass with the kind's own fields (LibraryPatronCategoryCreate).
    values = body.model_dump()
    _check_unique(db, org_id, kind, values)
    row = kind.model(organization_id=org_id, created_by_id=auth.user_id, updated_by_id=auth.user_id, **values)
    db.add(row)
    _commit(db, _taken(kind))
    db.refresh(row)
    return _serialize(row, kind, _counts(db, org_id, kind))


def _update(db: Session, org_id: UUID, kind: _Kind, type_id: UUID, body: LibraryTypeUpdate, auth: AuthContext) -> dict:
    row = _get(db, org_id, kind, type_id)
    changes = body.model_dump(exclude_unset=True)
    for required in ("name", "is_active", "sort_order"):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{required.replace('_', ' ').capitalize()} is required")
    _check_unique(db, org_id, kind, changes, own_id=type_id)
    for key, value in changes.items():
        setattr(row, key, value)
    row.updated_by_id = auth.user_id
    row.updated_at = datetime.now(timezone.utc)
    _commit(db, _taken(kind))
    db.refresh(row)
    return _serialize(row, kind, _counts(db, org_id, kind))


def _delete(db: Session, org_id: UUID, kind: _Kind, type_id: UUID) -> dict:
    row = _get(db, org_id, kind, type_id)
    in_use = _counts(db, org_id, kind).get(type_id, 0)
    if in_use:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{row.name} cannot be deleted: {_plural(in_use, *kind.in_use)} it. "
                f"Give them another {kind.noun} first, or mark it not in use."
            ),
        )
    rules = db.query(LibraryCirculationRule).filter(
        LibraryCirculationRule.organization_id == org_id, kind.rule_column == type_id,
    ).count()
    if rules:
        raise HTTPException(
            status_code=409,
            detail=f"{row.name} cannot be deleted: {_plural(rules, 'circulation rule names', 'circulation rules name')} it. Change them first, or mark it not in use.",
        )
    db.delete(row)
    # A copy (or patron) given the type a moment ago: the foreign key still refuses.
    _commit(db, f"{row.name} is in use; it cannot be deleted")
    return {"message": f"{kind.noun.capitalize()} deleted"}


# ============================================================================
# Material types
# ============================================================================

@router.get(_BASE + "/material-types", response_model=LibraryMaterialTypeListResponse, summary="List material types")
def list_material_types(
    org_id: UUID,
    include_inactive: bool = Query(False),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    return _list(db, org_id, _MATERIAL, include_inactive)


@router.post(_BASE + "/material-types", status_code=201, response_model=LibraryMaterialTypeOut, summary="Add material type")
def create_material_type(
    org_id: UUID,
    body: LibraryTypeCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    return _create(db, org_id, _MATERIAL, body, auth)


@router.get(_BASE + "/material-types/{material_type_id}", response_model=LibraryMaterialTypeOut, summary="Get material type")
def get_material_type(
    org_id: UUID,
    material_type_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    return _serialize(_get(db, org_id, _MATERIAL, material_type_id), _MATERIAL, _counts(db, org_id, _MATERIAL))


@router.patch(_BASE + "/material-types/{material_type_id}", response_model=LibraryMaterialTypeOut, summary="Update material type")
def update_material_type(
    org_id: UUID,
    material_type_id: UUID,
    body: LibraryTypeUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _update(db, org_id, _MATERIAL, material_type_id, body, auth)


@router.delete(_BASE + "/material-types/{material_type_id}", response_model=MessageResponse, summary="Delete material type")
def delete_material_type(
    org_id: UUID,
    material_type_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_DELETE)),
    db: Session = Depends(get_db),
):
    """Delete a material type. Refused while a copy has it."""
    return _delete(db, org_id, _MATERIAL, material_type_id)


# ============================================================================
# Loan types
# ============================================================================

@router.get(_BASE + "/loan-types", response_model=LibraryLoanTypeListResponse, summary="List loan types")
def list_loan_types(
    org_id: UUID,
    include_inactive: bool = Query(False),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    return _list(db, org_id, _LOAN, include_inactive)


@router.post(_BASE + "/loan-types", status_code=201, response_model=LibraryLoanTypeOut, summary="Add loan type")
def create_loan_type(
    org_id: UUID,
    body: LibraryTypeCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    return _create(db, org_id, _LOAN, body, auth)


@router.get(_BASE + "/loan-types/{loan_type_id}", response_model=LibraryLoanTypeOut, summary="Get loan type")
def get_loan_type(
    org_id: UUID,
    loan_type_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    return _serialize(_get(db, org_id, _LOAN, loan_type_id), _LOAN, _counts(db, org_id, _LOAN))


@router.patch(_BASE + "/loan-types/{loan_type_id}", response_model=LibraryLoanTypeOut, summary="Update loan type")
def update_loan_type(
    org_id: UUID,
    loan_type_id: UUID,
    body: LibraryTypeUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    return _update(db, org_id, _LOAN, loan_type_id, body, auth)


@router.delete(_BASE + "/loan-types/{loan_type_id}", response_model=MessageResponse, summary="Delete loan type")
def delete_loan_type(
    org_id: UUID,
    loan_type_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_DELETE)),
    db: Session = Depends(get_db),
):
    """Delete a loan type. Refused while a copy has it, as its own or for now."""
    return _delete(db, org_id, _LOAN, loan_type_id)


# ============================================================================
# Patron categories
# ============================================================================

@router.get(
    _BASE + "/patron-categories", response_model=LibraryPatronCategoryListResponse, summary="List patron categories",
)
def list_patron_categories(
    org_id: UUID,
    include_inactive: bool = Query(False),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    return _list(db, org_id, _CATEGORY, include_inactive)


@router.post(
    _BASE + "/patron-categories", status_code=201, response_model=LibraryPatronCategoryOut,
    summary="Add patron category",
)
def create_patron_category(
    org_id: UUID,
    body: LibraryPatronCategoryCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    return _create(db, org_id, _CATEGORY, body, auth)


@router.get(
    _BASE + "/patron-categories/{patron_category_id}", response_model=LibraryPatronCategoryOut,
    summary="Get patron category",
)
def get_patron_category(
    org_id: UUID,
    patron_category_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    return _serialize(_get(db, org_id, _CATEGORY, patron_category_id), _CATEGORY, _counts(db, org_id, _CATEGORY))


@router.patch(
    _BASE + "/patron-categories/{patron_category_id}", response_model=LibraryPatronCategoryOut,
    summary="Update patron category",
)
def update_patron_category(
    org_id: UUID,
    patron_category_id: UUID,
    body: LibraryPatronCategoryUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Changing the registration period changes no patron's end date: it
    applies to registrations and renewals from now on."""
    return _update(db, org_id, _CATEGORY, patron_category_id, body, auth)


@router.delete(
    _BASE + "/patron-categories/{patron_category_id}", response_model=MessageResponse,
    summary="Delete patron category",
)
def delete_patron_category(
    org_id: UUID,
    patron_category_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Delete a patron category. Refused while a patron has it."""
    return _delete(db, org_id, _CATEGORY, patron_category_id)

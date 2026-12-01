"""Library patrons (FastAPI): registering the people who use the library.

A patron is a researcher in the reading room now, and a borrower once
lending exists. Patrons are personal data, so their routes take their own
permissions, not the cataloguing ones, and require the Library app:

  list, get       -> library.patrons.view
  register, change, renew -> library.patrons.edit
  delete          -> library.patrons.delete

Patrons are not in the search index: staff find them here, by name, card
number or email. Each has an optional card number, unique in the library
whatever its case, and may have one of the library's patron categories
(routers/library_types.py). A registration runs from its start date to its
end date; a new one in a category with a registration period ends that many
months after it starts unless an end date is given, and renewing adds the
period again (services/library_patrons.py).

Routes (all under /api/organizations/{org_id}/library):
  GET/POST          /patrons
  GET/PATCH/DELETE  /patrons/{patron_id}
  POST              /patrons/{patron_id}/renew
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import (
    LibraryPatronCreate,
    LibraryPatronListResponse,
    LibraryPatronOut,
    LibraryPatronUpdate,
)
from app.models import LibraryPatron, LibraryPatronCategory
from app.permissions import Permission
from app.services import library_patrons, library_requests
from app.services.api_security import escape_ilike
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/patrons"
_APP = "library"
_CARD_TAKEN = "Another patron in this library already has that card number"


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _summary(patron: LibraryPatron, today: date) -> dict:
    category = patron.category
    return {
        "patron_id": str(patron.patron_id),
        "card_number": patron.card_number,
        "family_name": patron.family_name,
        "given_names": patron.given_names,
        "display_name": library_patrons.display_name(patron),
        "email": patron.email,
        "category_id": str(patron.category_id) if patron.category_id else None,
        "category_name": category.name if category else None,
        "registered_on": _iso(patron.registered_on),
        "expires_on": _iso(patron.expires_on),
        "status": library_patrons.status(patron, today),
    }


def _full(patron: LibraryPatron) -> dict:
    category = patron.category
    return {
        **_summary(patron, date.today()),
        "phone": patron.phone,
        "address": patron.address,
        "affiliation": patron.affiliation,
        "research_topic": patron.research_topic,
        "identity_checked_on": _iso(patron.identity_checked_on),
        "rules_accepted_on": _iso(patron.rules_accepted_on),
        "notes": patron.notes,
        "category_registration_months": category.registration_months if category else None,
        "created_at": _iso(patron.created_at),
        "updated_at": _iso(patron.updated_at),
    }


def _get(db: Session, org_id: UUID, patron_id: UUID) -> LibraryPatron:
    patron = (
        db.query(LibraryPatron)
        .options(selectinload(LibraryPatron.category))
        .filter(LibraryPatron.patron_id == patron_id, LibraryPatron.organization_id == org_id)
        .first()
    )
    if patron is None:
        raise HTTPException(status_code=404, detail="Patron not found")
    return patron


def _category(db: Session, org_id: UUID, value: str | None) -> LibraryPatronCategory | None:
    """A patron's category must be this library's."""
    if not value:
        return None
    category_id = parse_uuid_or_raise(value, "category_id")
    category = db.query(LibraryPatronCategory).filter(
        LibraryPatronCategory.patron_category_id == category_id,
        LibraryPatronCategory.organization_id == org_id,
    ).first()
    if category is None:
        raise HTTPException(status_code=400, detail="Patron category not found")
    return category


def _check_card(db: Session, org_id: UUID, card_number: str | None, own_id: UUID | None = None) -> None:
    """Card numbers are unique in a library whatever their case. Said here so
    the refusal is plain; the database holds it too."""
    if not card_number:
        return
    query = db.query(LibraryPatron.patron_id).filter(
        LibraryPatron.organization_id == org_id,
        func.lower(LibraryPatron.card_number) == card_number.lower(),
    )
    if own_id is not None:
        query = query.filter(LibraryPatron.patron_id != own_id)
    if query.first() is not None:
        raise HTTPException(status_code=409, detail=_CARD_TAKEN)


def _check_dates(patron: LibraryPatron) -> None:
    if patron.expires_on is not None and patron.expires_on < patron.registered_on:
        raise HTTPException(status_code=422, detail="The registration cannot end before it starts")


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _CARD_TAKEN) from None


def _touch(patron: LibraryPatron, auth: AuthContext) -> None:
    patron.updated_by_id = auth.user_id
    patron.updated_at = datetime.now(timezone.utc)


@router.get(_BASE, response_model=LibraryPatronListResponse, summary="List patrons")
def list_patrons(
    org_id: UUID,
    q: str | None = Query(None, max_length=200, description="Name, card number or email"),
    category_id: UUID | None = Query(None),
    status: Literal["current", "expired"] | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_VIEW)),
    db: Session = Depends(get_db),
):
    """Patrons by name. ``q`` finds a name in either order ("Jane Smith",
    "Smith, Jane"), part of a card number or an email address."""
    query = db.query(LibraryPatron).filter(LibraryPatron.organization_id == org_id)
    if q and q.strip():
        term = f"%{escape_ilike(q.strip())}%"
        query = query.filter(or_(
            func.concat_ws(" ", LibraryPatron.given_names, LibraryPatron.family_name).ilike(term, escape="\\"),
            func.concat_ws(" ", LibraryPatron.family_name, LibraryPatron.given_names).ilike(term, escape="\\"),
            func.concat_ws(", ", LibraryPatron.family_name, LibraryPatron.given_names).ilike(term, escape="\\"),
            LibraryPatron.card_number.ilike(term, escape="\\"),
            LibraryPatron.email.ilike(term, escape="\\"),
        ))
    if category_id is not None:
        query = query.filter(LibraryPatron.category_id == category_id)
    today = date.today()
    if status == "expired":
        query = query.filter(LibraryPatron.expires_on < today)
    elif status == "current":
        query = query.filter(or_(LibraryPatron.expires_on.is_(None), LibraryPatron.expires_on >= today))

    total = query.count()
    patrons = (
        query.options(selectinload(LibraryPatron.category))
        .order_by(
            func.lower(LibraryPatron.family_name),
            func.lower(func.coalesce(LibraryPatron.given_names, "")),
            LibraryPatron.patron_id,
        )
        .offset(offset).limit(limit).all()
    )
    return {"items": [_summary(p, today) for p in patrons], "total": total, "limit": limit, "offset": offset}


@router.post(_BASE, status_code=201, response_model=LibraryPatronOut, summary="Register patron")
def create_patron(
    org_id: UUID,
    body: LibraryPatronCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Register a patron. Unless an end date is given, a registration in a
    category with a registration period ends that many months after it starts."""
    values = body.model_dump(exclude={"category_id"})
    category = _category(db, org_id, body.category_id)
    _check_card(db, org_id, values["card_number"])
    values["registered_on"] = values["registered_on"] or date.today()
    if "expires_on" not in body.model_fields_set and category is not None and category.registration_months:
        values["expires_on"] = library_patrons.add_months(values["registered_on"], category.registration_months)
    patron = LibraryPatron(
        organization_id=org_id,
        category_id=category.patron_category_id if category else None,
        created_by_id=auth.user_id,
        updated_by_id=auth.user_id,
        **values,
    )
    _check_dates(patron)
    db.add(patron)
    _commit(db)
    return _full(_get(db, org_id, patron.patron_id))


@router.get(_BASE + "/{patron_id}", response_model=LibraryPatronOut, summary="Get patron")
def get_patron(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_VIEW)),
    db: Session = Depends(get_db),
):
    return _full(_get(db, org_id, patron_id))


@router.patch(_BASE + "/{patron_id}", response_model=LibraryPatronOut, summary="Update patron")
def update_patron(
    org_id: UUID,
    patron_id: UUID,
    body: LibraryPatronUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Change a patron: only the fields sent. Changing the category does not
    change the end date."""
    patron = _get(db, org_id, patron_id)
    changes = body.model_dump(exclude_unset=True)
    for required, label in (("family_name", "Family name"), ("registered_on", "Registered on")):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{label} is required")
    if "category_id" in changes:
        category = _category(db, org_id, changes.pop("category_id"))
        patron.category_id = category.patron_category_id if category else None
    if "card_number" in changes:
        _check_card(db, org_id, changes["card_number"], own_id=patron_id)
    for key, value in changes.items():
        setattr(patron, key, value)
    _check_dates(patron)
    _touch(patron, auth)
    _commit(db)
    db.expire_all()
    return _full(_get(db, org_id, patron_id))


@router.post(_BASE + "/{patron_id}/renew", response_model=LibraryPatronOut, summary="Renew patron registration")
def renew_patron(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Add the patron's category's registration period to the end date, or
    to today if that has passed."""
    patron = _get(db, org_id, patron_id)
    if patron.expires_on is None:
        raise HTTPException(status_code=409, detail="This registration does not end, so there is nothing to renew")
    category = patron.category
    if category is None or not category.registration_months:
        raise HTTPException(
            status_code=409,
            detail=(
                "The patron's category has no registration period. Give the category one, "
                "or change the end date by hand."
                if category is not None
                else "The patron has no category to renew by. Give them one, or change the end date by hand."
            ),
        )
    patron.expires_on = library_patrons.renewed_until(patron, category.registration_months)
    _touch(patron, auth)
    _commit(db)
    db.expire_all()
    return _full(_get(db, org_id, patron_id))


@router.delete(_BASE + "/{patron_id}", response_model=MessageResponse, summary="Delete patron")
def delete_patron(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_DELETE)),
    db: Session = Depends(get_db),
):
    """Delete a patron and everything kept about them. Their history keeps
    only that they were registered and changed, by whom and when, and their
    past reading-room requests stay, without them, for the statistics. A
    patron with open requests is not deleted until those are closed."""
    patron = _get(db, org_id, patron_id)
    open_requests = library_requests.open_requests_of(db, org_id, patron_id)
    if open_requests:
        raise HTTPException(status_code=409, detail=(
            f"This patron has {open_requests} open request{'s' if open_requests != 1 else ''}; "
            "finish or cancel them first"
        ))
    db.delete(patron)
    db.commit()
    return {"message": "Patron deleted"}

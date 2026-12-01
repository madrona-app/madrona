"""The reading-room sign-in register (FastAPI): patrons sign in at the desk
as they arrive and out as they leave.

A visit says who was in the reading room when, so its routes take the
request permissions, and require the Library app:

  list                                  -> library.circulation.view
  sign in, sign out, sign everyone out,
  delete a sign-in made by mistake      -> library.circulation.edit

The patron is given by id or card number, so a desk can scan the card. A
patron signs in only while their registration is current and no block stops
them, and is signed in once at a time (services/library_visits.py). Days are
the organization's own, midnight to midnight, as the statistics count them.

Routes (all under /api/organizations/{org_id}/library/visits):
  GET    ""                       list (a day, still signed in, a patron, pages)
  POST   ""                       sign in
  POST   /sign-out-all            sign everyone still in out, now
  POST   /{visit_id}/sign-out     now, or when they left
  DELETE /{visit_id}              a sign-in made by mistake
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Date, cast, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import (
    LibraryVisitCreate,
    LibraryVisitListResponse,
    LibraryVisitOut,
    LibraryVisitSignOut,
    LibraryVisitSignOutAll,
)
from app.models import LibraryPatron, LibraryVisit, Organization, User
from app.permissions import Permission
from app.services import library_patrons, library_visits
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/visits"
_APP = "library"
_SIGNED_IN = "This patron is signed in already; sign them out first"


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _zone(db: Session, org_id: UUID) -> tuple[str, ZoneInfo]:
    name = db.query(Organization.timezone).filter(Organization.organization_id == org_id).scalar() or "UTC"
    try:
        return name, ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return "UTC", ZoneInfo("UTC")


def _user_names(db: Session, visits: list[LibraryVisit]) -> dict:
    ids = {v.signed_in_by_id for v in visits} | {v.signed_out_by_id for v in visits}
    ids.discard(None)
    if not ids:
        return {}
    return {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(ids))
    }


def _patron_out(patron: LibraryPatron | None, today: date) -> dict | None:
    if patron is None:
        return None
    return {
        "patron_id": str(patron.patron_id),
        "display_name": library_patrons.display_name(patron),
        "card_number": patron.card_number,
        "expires_on": _iso(patron.expires_on),
        "status": library_patrons.status(patron, today),
        "blocked": library_patrons.block_in_force(patron, today) is not None,
    }


def _serialize(v: LibraryVisit, names: dict, zone: ZoneInfo, today: date) -> dict:
    local_today = _now().astimezone(zone).date()
    return {
        "visit_id": str(v.visit_id),
        "patron": _patron_out(v.patron, today),
        "signed_in_at": v.signed_in_at.isoformat(),
        "signed_in_by": names.get(v.signed_in_by_id),
        "signed_out_at": _iso(v.signed_out_at),
        "signed_out_by": names.get(v.signed_out_by_id),
        "left_open": v.signed_out_at is None and v.signed_in_at.astimezone(zone).date() < local_today,
    }


def _loads():
    return (selectinload(LibraryVisit.patron).selectinload(LibraryPatron.blocks),)


def _one(db: Session, org_id: UUID, visit_id: UUID) -> dict:
    db.expire_all()
    v = _get(db, org_id, visit_id)
    _, zone = _zone(db, org_id)
    return _serialize(v, _user_names(db, [v]), zone, date.today())


def _get(db: Session, org_id: UUID, visit_id: UUID, *, lock: bool = False) -> LibraryVisit:
    query = db.query(LibraryVisit).filter(LibraryVisit.visit_id == visit_id, LibraryVisit.organization_id == org_id)
    if lock:
        query = query.with_for_update(of=LibraryVisit)
    v = query.options(*_loads()).first()
    if v is None:
        raise HTTPException(status_code=404, detail="Visit not found")
    return v


def _refused(exc: library_visits.VisitRefused) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get(_BASE, response_model=LibraryVisitListResponse, summary="List reading-room visits")
def list_visits(
    org_id: UUID,
    day: date | None = Query(None, description="Visits signed in on this day, in the library's time zone"),
    signed_in: bool | None = Query(None, description="true: still signed in; false: signed out"),
    patron_id: UUID | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)),
    db: Session = Depends(get_db),
):
    """Newest first. ``signed_in_now`` is everyone still signed in."""
    tz, zone = _zone(db, org_id)
    base = db.query(LibraryVisit).filter(LibraryVisit.organization_id == org_id)
    query = base
    if day is not None:
        query = query.filter(cast(func.timezone(tz, LibraryVisit.signed_in_at), Date) == day)
    if signed_in is True:
        query = query.filter(LibraryVisit.signed_out_at.is_(None))
    elif signed_in is False:
        query = query.filter(LibraryVisit.signed_out_at.isnot(None))
    if patron_id is not None:
        query = query.filter(LibraryVisit.patron_id == patron_id)
    total = query.count()
    visits = (
        query.options(*_loads())
        .order_by(LibraryVisit.signed_in_at.desc(), LibraryVisit.visit_id)
        .offset(offset).limit(limit).all()
    )
    names = _user_names(db, visits)
    today = date.today()
    return {
        "items": [_serialize(v, names, zone, today) for v in visits],
        "total": total,
        "limit": limit,
        "offset": offset,
        "signed_in_now": base.filter(LibraryVisit.signed_out_at.is_(None)).count(),
    }


@router.post(_BASE, status_code=201, response_model=LibraryVisitOut, summary="Sign a patron in")
def sign_in(
    org_id: UUID,
    body: LibraryVisitCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    """Sign a patron into the reading room, by id or card number."""
    query = db.query(LibraryPatron).filter(LibraryPatron.organization_id == org_id)
    if body.patron_id is not None:
        query = query.filter(LibraryPatron.patron_id == parse_uuid_or_raise(body.patron_id, "patron_id"))
        missing = "Patron not found"
    else:
        query = query.filter(func.lower(LibraryPatron.card_number) == body.card_number.lower())
        missing = "No patron in this library has that card number"
    # The same card scanned twice: the second waits here, then finds them in.
    patron = query.with_for_update().first()
    if patron is None:
        raise HTTPException(status_code=400, detail=missing)
    try:
        library_visits.check_can_sign_in(patron, date.today())
    except library_visits.VisitRefused as exc:
        raise _refused(exc) from None
    if library_visits.open_visit_of(db, org_id, patron.patron_id) is not None:
        raise HTTPException(status_code=409, detail=_SIGNED_IN)
    visit = LibraryVisit(
        organization_id=org_id, patron_id=patron.patron_id, signed_in_at=_now(), signed_in_by_id=auth.user_id,
    )
    db.add(visit)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _SIGNED_IN) from None
    return _one(db, org_id, visit.visit_id)


@router.post(_BASE + "/sign-out-all", response_model=LibraryVisitSignOutAll, summary="Sign everyone out")
def sign_out_all(
    org_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    """At closing: sign out everyone still signed in, now. The statistics
    count a visit's time only within the day it began, so one left open from
    an earlier day adds no more than the rest of that day."""
    now = _now()
    visits = (
        db.query(LibraryVisit)
        .filter(LibraryVisit.organization_id == org_id, LibraryVisit.signed_out_at.is_(None))
        .with_for_update().all()
    )
    for v in visits:
        v.signed_out_at = max(now, v.signed_in_at)
        v.signed_out_by_id = auth.user_id
    db.commit()
    return {"signed_out": len(visits)}


@router.post(_BASE + "/{visit_id}/sign-out", response_model=LibraryVisitOut, summary="Sign a patron out")
def sign_out(
    org_id: UUID,
    visit_id: UUID,
    body: LibraryVisitSignOut,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    """Sign out now, or at the time they left (for a reader who forgot)."""
    visit = _get(db, org_id, visit_id, lock=True)
    now = _now()
    at = body.at or now
    if at.tzinfo is None:
        raise HTTPException(status_code=422, detail="Give the time with its time zone")
    try:
        library_visits.sign_out(visit, auth.user_id, at, now)
    except library_visits.VisitRefused as exc:
        raise _refused(exc) from None
    db.commit()
    return _one(db, org_id, visit_id)


@router.delete(_BASE + "/{visit_id}", response_model=MessageResponse, summary="Delete a sign-in")
def delete_visit(
    org_id: UUID,
    visit_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    """Remove a sign-in made by mistake (the wrong card), so the statistics
    don't count it."""
    db.delete(_get(db, org_id, visit_id))
    db.commit()
    return {"message": "Sign-in deleted"}

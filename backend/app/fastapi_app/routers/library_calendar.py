"""The library's calendar (FastAPI): the days it is closed.

The library is closed on the weekdays it always closes and during its
closures, once or every year. Loans due on a closed day move as their loan
policy says, and patrons can't ask from the public catalog for a copy on one
(services/library_calendar.py).

A change here never moves a loan already out. The calendar says how many
open loans fall due on a day now closed, and staff move them to the next
open day with /calendar/move-due-dates.

Every route requires the Library app:

  see the calendar                                  -> library.circulation.view
  change it, move loans due on closed days          -> library.circulation.manage

Routes (all under /api/organizations/{org_id}/library):
  GET           /calendar                   weekdays, closures, loans due on closed days
  PUT           /calendar/weekdays          the weekdays it is always closed
  GET           /calendar/days?from=&to=    each day open or closed, and why (up to a year)
  POST          /calendar/closures
  PATCH/DELETE  /calendar/closures/{closure_id}
  POST          /calendar/move-due-dates
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import (
    LibraryCalendarDaysResponse,
    LibraryCalendarOut,
    LibraryClosedWeekdaysUpdate,
    LibraryClosureCreate,
    LibraryClosureOut,
    LibraryClosureUpdate,
    LibraryMoveDueDatesOut,
)
from app.models import LibraryClosure, LibrarySettings
from app.permissions import Permission
from app.services import library_calendar, library_time

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/calendar"
_APP = "library"
_MAX_DAYS = 366

_VIEW = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)
_MANAGE = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_MANAGE)


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _closure_out(c: LibraryClosure, today: date) -> dict:
    upcoming = library_calendar.Closure(c.name, c.starts_on, c.ends_on, c.every_year).next_occurrence(today)
    return {
        "closure_id": str(c.closure_id),
        "name": c.name,
        "starts_on": c.starts_on.isoformat(),
        "ends_on": c.ends_on.isoformat(),
        "every_year": c.every_year,
        "next_starts_on": _iso(upcoming[0]) if upcoming else None,
        "next_ends_on": _iso(upcoming[1]) if upcoming else None,
        "created_at": _iso(c.created_at),
        "updated_at": _iso(c.updated_at),
    }


def _ordered(closures: list[dict]) -> list[dict]:
    coming = sorted((c for c in closures if c["next_starts_on"]), key=lambda c: (c["next_starts_on"], c["name"].lower()))
    past = sorted((c for c in closures if not c["next_starts_on"]), key=lambda c: c["ends_on"], reverse=True)
    return coming + past


def _get_closure(db: Session, org_id: UUID, closure_id: UUID) -> LibraryClosure:
    c = db.query(LibraryClosure).filter(
        LibraryClosure.closure_id == closure_id, LibraryClosure.organization_id == org_id,
    ).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Closure not found")
    return c


def _check_dates(c: LibraryClosure) -> None:
    if c.ends_on < c.starts_on:
        raise HTTPException(status_code=422, detail="A closure ends on or after the day it starts")
    if c.every_year and (c.ends_on - c.starts_on).days >= 365:
        raise HTTPException(status_code=422, detail="A closure that comes every year must last less than a year")


@router.get(_BASE, response_model=LibraryCalendarOut, summary="Get the library's calendar")
def get_calendar(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    today = library_time.today(db, org_id)
    calendar = library_calendar.load(db, org_id)
    zone = library_time.zone(db, org_id)
    rows = db.query(LibraryClosure).filter(LibraryClosure.organization_id == org_id).all()
    return {
        "closed_weekdays": sorted(calendar.closed_weekdays),
        "closures": _ordered([_closure_out(c, today) for c in rows]),
        "loans_due_on_closed_days": library_calendar.count_due_on_closed_days(db, org_id, calendar, zone, _now()),
        "today": today.isoformat(),
        "time_zone": library_time.zone_name(db, org_id),
    }


@router.put(_BASE + "/weekdays", response_model=LibraryCalendarOut, summary="Set the weekdays the library is closed")
def set_closed_weekdays(
    org_id: UUID, body: LibraryClosedWeekdaysUpdate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    row = db.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first()
    if row is None:
        row = LibrarySettings(organization_id=org_id, catalog_requests_enabled=False)
        db.add(row)
    if list(row.closed_weekdays or []) != body.closed_weekdays:
        row.closed_weekdays = body.closed_weekdays
        row.updated_at = _now()
        row.updated_by = auth.user_id
        db.commit()
        logger.info("Library closed weekdays for org %s set to %s by user %s", org_id, body.closed_weekdays, auth.user_id)
    return get_calendar(org_id, auth, db)


@router.get(_BASE + "/days", response_model=LibraryCalendarDaysResponse, summary="Which days the library is open")
def list_days(
    org_id: UUID,
    from_: date = Query(..., alias="from"),
    to: date = Query(...),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    """Each day from ``from`` to ``to``, both included, open or closed, and why."""
    if to < from_:
        raise HTTPException(status_code=422, detail="'to' is on or after 'from'")
    if (to - from_).days >= _MAX_DAYS:
        raise HTTPException(status_code=422, detail=f"Ask for at most {_MAX_DAYS} days at a time")
    calendar = library_calendar.load(db, org_id)
    days = (from_ + timedelta(days=n) for n in range((to - from_).days + 1))
    items = []
    for day in days:
        because = calendar.closed_because(day)
        items.append({"date": day.isoformat(), "open": because is None, "closed_because": because})
    return {"items": items}


@router.post(_BASE + "/closures", status_code=201, response_model=LibraryClosureOut, summary="Add a closure")
def create_closure(
    org_id: UUID, body: LibraryClosureCreate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    c = LibraryClosure(
        organization_id=org_id,
        name=body.name,
        starts_on=body.starts_on,
        ends_on=body.ends_on or body.starts_on,
        every_year=body.every_year,
        created_by_id=auth.user_id,
        updated_by_id=auth.user_id,
    )
    _check_dates(c)
    db.add(c)
    db.commit()
    return _closure_out(c, library_time.today(db, org_id))


@router.patch(_BASE + "/closures/{closure_id}", response_model=LibraryClosureOut, summary="Change a closure")
def update_closure(
    org_id: UUID,
    closure_id: UUID,
    body: LibraryClosureUpdate,
    auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    """Change a closure: only the fields sent. Loans already out stay due
    when they were."""
    c = _get_closure(db, org_id, closure_id)
    changes = body.model_dump(exclude_unset=True)
    for required in ("name", "starts_on", "ends_on", "every_year"):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{required.replace('_', ' ').capitalize()} is required")
    for key, value in changes.items():
        setattr(c, key, value)
    _check_dates(c)
    c.updated_by_id = auth.user_id
    c.updated_at = _now()
    db.commit()
    return _closure_out(c, library_time.today(db, org_id))


@router.delete(_BASE + "/closures/{closure_id}", response_model=MessageResponse, summary="Delete a closure")
def delete_closure(org_id: UUID, closure_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    """Loans moved off it stay due when they are now."""
    db.delete(_get_closure(db, org_id, closure_id))
    db.commit()
    return {"message": "Closure deleted"}


@router.post(
    _BASE + "/move-due-dates", response_model=LibraryMoveDueDatesOut,
    summary="Move loans due on closed days to the next open day",
)
def move_due_dates(org_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    """Open loans, not yet overdue, due on a day the library is closed are
    due at the end of the next open day, whatever their policy says: a loan
    already out is never made due sooner."""
    calendar = library_calendar.load(db, org_id)
    moved = library_calendar.move_due_dates(db, org_id, calendar, library_time.zone(db, org_id), _now())
    db.commit()
    if moved:
        logger.info("Moved %d library loans off closed days for org %s, by user %s", moved, org_id, auth.user_id)
    return {"moved": moved}

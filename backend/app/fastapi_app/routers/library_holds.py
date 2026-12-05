"""Holds (FastAPI): patrons waiting to borrow a title, and the hold shelf.

A hold says which patron wants which title, so its routes take the
circulation permissions, and require the Library app:

  list, get, copies to pull                              -> library.circulation.view
  place, change, cancel, put a copy aside, clear shelf   -> library.circulation.edit

The patron is given by id or card number, and the title by its record, or
by a copy (id or barcode): a hold on that copy only with ``item_level``,
else on its title. Which holds a copy can fill, and for how long it waits
on the hold shelf, is services/library_holds.py. Copies come back for
holds through check-in (routers/library_loans.py), or, pulled from the
shelf, through /put-aside.

Routes (all under /api/organizations/{org_id}/library/holds):
  GET    ""                 list (open, waiting, ready, closed; patron, record, q, pages)
  POST   ""                 place a hold
  GET    /to-pull           copies on the shelf that holds are waiting for, in shelf order
  POST   /put-aside         put a copy pulled from the shelf aside for its next hold
  POST   /clear-shelf       expire holds not collected, and waiting holds no longer needed
  GET    /{hold_id}
  PATCH  /{hold_id}         suspend, the day it's no longer needed, notes
  POST   /{hold_id}/cancel
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.routers.library_requests import _item_out, _patron_out
from app.fastapi_app.schemas.library import (
    LibraryHoldCancel,
    LibraryHoldCancelOut,
    LibraryHoldClearOut,
    LibraryHoldCreate,
    LibraryHoldListResponse,
    LibraryHoldOut,
    LibraryHoldPullListResponse,
    LibraryHoldPutAside,
    LibraryHoldUpdate,
)
from app.models import (
    LIBRARY_HOLD_CLOSED_STATUSES,
    LIBRARY_HOLD_OPEN_STATUSES,
    BibHolding,
    BibItem,
    BibRecord,
    LibraryHold,
    LibraryPatron,
    User,
)
from app.permissions import Permission
from app.services import library_calendar, library_holds, library_reads, library_time
from app.services.api_security import escape_ilike
from app.services.library_locations import location_paths
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/holds"
_APP = "library"
_TAKEN = "This patron has a hold on this already"

_VIEW = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)
_EDIT = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)

StatusFilter = Literal["open", "waiting", "ready", "closed", "all"]


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _item_loads(path):
    return path.selectinload(BibItem.holding).selectinload(BibHolding.record)


def _loads():
    return (
        selectinload(LibraryHold.patron).selectinload(LibraryPatron.blocks),
        selectinload(LibraryHold.record),
        _item_loads(selectinload(LibraryHold.item)),
    )


def _names(db: Session, holds: list[LibraryHold]) -> dict:
    ids = {x for h in holds for x in (h.placed_by_id, h.closed_by_id)}
    ids.discard(None)
    if not ids:
        return {}
    return {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(ids))
    }


class _Context:
    """What serializing holds needs, read once."""

    def __init__(self, db: Session, org_id: UUID, holds: list[LibraryHold]):
        self.paths = location_paths(db, org_id)
        self.names = _names(db, holds)
        self.today = library_time.today(db, org_id)
        self.positions = library_holds.queue_positions(
            db, org_id, (h.bib_record_id for h in holds if h.status == "waiting"),
        )


def _serialize(h: LibraryHold, ctx: _Context) -> dict:
    record = h.record
    waiting = h.status == "waiting"
    return {
        "hold_id": str(h.hold_id),
        "status": h.status,
        "patron": _patron_out(h.patron, ctx.today),
        "record": {
            "bib_record_id": str(record.bib_record_id),
            "title": record.title,
            "statement_of_responsibility": record.statement_of_responsibility,
        } if record is not None else None,
        "item": _item_out(h.item, ctx.paths) if h.item is not None and h.item.holding is not None else None,
        "item_level": h.item_level,
        "queue_position": ctx.positions.get(h.hold_id) if waiting else None,
        "suspended": waiting and library_holds.is_suspended(h, ctx.today),
        "lapsed": waiting and library_holds.has_lapsed(h, ctx.today),
        "suspended_until": _iso(h.suspended_until),
        "expires_on": _iso(h.expires_on),
        "notes": h.notes,
        "cancel_reason": h.cancel_reason,
        "placed_online": h.placed_online,
        "placed_at": h.placed_at.isoformat(),
        "placed_by": ctx.names.get(h.placed_by_id),
        "ready_at": _iso(h.ready_at),
        "pickup_by": _iso(h.pickup_by),
        "past_pickup": library_holds.past_pickup(h, ctx.today),
        "loan_id": str(h.loan_id) if h.loan_id else None,
        "closed_at": _iso(h.closed_at),
        # No longer naming the patron (services/library_privacy.py).
        "anonymized": h.anonymized_at is not None,
        "closed_by": ctx.names.get(h.closed_by_id),
    }


def serialize_holds(db: Session, org_id: UUID, holds: list[LibraryHold]) -> list[dict]:
    ctx = _Context(db, org_id, holds)
    return [_serialize(h, ctx) for h in holds]


def _get(db: Session, org_id: UUID, hold_id: UUID, *, lock: bool = False) -> LibraryHold:
    query = db.query(LibraryHold).filter(LibraryHold.hold_id == hold_id, LibraryHold.organization_id == org_id)
    if lock:
        query = query.with_for_update(of=LibraryHold)
    hold = query.options(*_loads()).first()
    if hold is None:
        raise HTTPException(status_code=404, detail="Hold not found")
    return hold


def hold_out(db: Session, org_id: UUID, hold_id: UUID) -> dict:
    db.expire_all()
    return serialize_holds(db, org_id, [_get(db, org_id, hold_id)])[0]


def shelving_out(db: Session, org_id: UUID, shelving: library_holds.Shelving) -> dict:
    """Where a copy went: put aside for a hold, or back to the shelf."""
    item = (
        db.query(BibItem).populate_existing()
        .options(selectinload(BibItem.holding).selectinload(BibHolding.record))
        .filter(BibItem.item_id == shelving.item.item_id).one()
    )
    return {
        "item": _item_out(item, location_paths(db, org_id)),
        "hold": hold_out(db, org_id, shelving.hold.hold_id) if shelving.hold is not None else None,
    }


def _refused(exc: library_holds.HoldRefused) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


def _find_item(db: Session, org_id: UUID, item_id: str | None, barcode: str | None) -> BibItem:
    query = db.query(BibItem).filter(BibItem.organization_id == org_id)
    if item_id is not None:
        item = query.filter(BibItem.item_id == parse_uuid_or_raise(item_id, "item_id")).first()
        missing = "Copy not found"
    else:
        item = query.filter(BibItem.barcode == barcode).first()
        missing = "No copy in this library has that barcode"
    if item is None:
        raise HTTPException(status_code=400, detail=missing)
    return item


def _shelf_terms(db: Session, org_id: UUID) -> dict:
    return {
        "calendar": library_calendar.load(db, org_id),
        "days": library_holds.pickup_days(db, org_id),
    }


@router.get(_BASE, response_model=LibraryHoldListResponse, summary="List holds")
def list_holds(
    org_id: UUID,
    status: StatusFilter = Query("open"),
    patron_id: UUID | None = Query(None),
    bib_record_id: UUID | None = Query(None),
    q: str | None = Query(None, max_length=200, description="A patron's name or card number, or a title"),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    """Ready holds first, by the last day to collect them; then waiting ones
    in the order they were placed; closed ones most recent first."""
    query = db.query(LibraryHold).filter(LibraryHold.organization_id == org_id)
    if status == "open":
        query = query.filter(LibraryHold.status.in_(LIBRARY_HOLD_OPEN_STATUSES))
    elif status == "closed":
        query = query.filter(LibraryHold.status.in_(LIBRARY_HOLD_CLOSED_STATUSES))
    elif status != "all":
        query = query.filter(LibraryHold.status == status)
    if patron_id is not None:
        query = query.filter(LibraryHold.patron_id == patron_id)
    if bib_record_id is not None:
        query = query.filter(LibraryHold.bib_record_id == bib_record_id)
    if q and q.strip():
        term = f"%{escape_ilike(q.strip())}%"
        query = (
            query.outerjoin(LibraryPatron, LibraryPatron.patron_id == LibraryHold.patron_id)
            .outerjoin(BibRecord, BibRecord.bib_record_id == LibraryHold.bib_record_id)
            .filter(or_(
                func.concat_ws(" ", LibraryPatron.given_names, LibraryPatron.family_name).ilike(term, escape="\\"),
                func.concat_ws(", ", LibraryPatron.family_name, LibraryPatron.given_names).ilike(term, escape="\\"),
                LibraryPatron.card_number.ilike(term, escape="\\"),
                BibRecord.title.ilike(term, escape="\\"),
            ))
        )
    total = query.count()
    if status == "closed":
        order = (LibraryHold.closed_at.desc(), LibraryHold.hold_id)
    else:
        order = (
            case((LibraryHold.status == "ready", 0), (LibraryHold.status == "waiting", 1), else_=2),
            LibraryHold.pickup_by, LibraryHold.placed_at, LibraryHold.closed_at.desc(), LibraryHold.hold_id,
        )
    holds = query.options(*_loads()).order_by(*order).offset(offset).limit(limit).all()
    out = {"items": serialize_holds(db, org_id, holds), "total": total, "limit": limit, "offset": offset}
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in(out["items"]), "holds", out)


@router.post(_BASE, status_code=201, response_model=LibraryHoldOut, summary="Place a hold")
def place_hold(org_id: UUID, body: LibraryHoldCreate, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """A hold for a patron on a title, or on one copy. A copy already on the
    shelf is then on the list of copies to pull."""
    patrons = db.query(LibraryPatron).filter(LibraryPatron.organization_id == org_id)
    if body.patron_id is not None:
        patron = patrons.filter(LibraryPatron.patron_id == parse_uuid_or_raise(body.patron_id, "patron_id")).first()
        missing = "Patron not found"
    else:
        patron = patrons.filter(func.lower(LibraryPatron.card_number) == body.card_number.lower()).first()
        missing = "No patron in this library has that card number"
    if patron is None:
        raise HTTPException(status_code=400, detail=missing)
    item = None
    if body.bib_record_id is not None:
        record = db.query(BibRecord).filter(
            BibRecord.organization_id == org_id,
            BibRecord.bib_record_id == parse_uuid_or_raise(body.bib_record_id, "bib_record_id"),
        ).first()
        if record is None:
            raise HTTPException(status_code=400, detail="Record not found")
    else:
        copy = _find_item(db, org_id, body.item_id, body.barcode)
        record = copy.holding.record
        item = copy if body.item_level else None
    # Limits and repeats count this patron's holds: one desk at a time per patron.
    db.query(LibraryPatron.patron_id).filter(LibraryPatron.patron_id == patron.patron_id).with_for_update().one()
    now = _now()
    try:
        hold = library_holds.place(
            db, org_id, patron, record, item, user_id=auth.user_id, now=now, today=library_time.today(db, org_id),
            suspended_until=body.suspended_until, expires_on=body.expires_on, notes=body.notes,
        )
    except library_holds.HoldRefused as exc:
        raise _refused(exc) from None
    db.add(hold)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _TAKEN) from None
    return hold_out(db, org_id, hold.hold_id)


@router.get(_BASE + "/to-pull", response_model=LibraryHoldPullListResponse, summary="Copies to pull for holds")
def copies_to_pull(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    """Copies on the shelf that holds are waiting for, each with the hold it
    would be put aside for, in shelf order: by location, then call number."""
    pulls = library_holds.to_pull(db, org_id, library_time.today(db, org_id))
    holds = serialize_holds(db, org_id, [hold for _, hold in pulls])
    paths = location_paths(db, org_id)
    rows = [{"item": _item_out(item, paths), "hold": out} for (item, _), out in zip(pulls, holds)]
    rows.sort(key=lambda r: (
        (r["item"]["location_path"] or "").lower(), (r["item"]["call_number"] or "").lower(),
        r["item"]["barcode"] or "", r["hold"]["placed_at"],
    ))
    patrons = library_reads.named_in([r["hold"] for r in rows])
    return library_reads.shown(db, org_id, auth.user_id, patrons, "holds", {"items": rows})


@router.post(_BASE + "/put-aside", response_model=LibraryHoldOut, summary="Put a copy aside for its next hold")
def put_aside(org_id: UUID, body: LibraryHoldPutAside, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """A copy pulled from the shelf: put it aside for the first hold it can
    fill, on the hold shelf, and say whose. A copy on loan comes back for
    holds by being checked in."""
    item = _find_item(db, org_id, body.item_id, body.barcode)
    db.query(BibItem.item_id).filter(BibItem.item_id == item.item_id).with_for_update().one()
    db.refresh(item)
    if item.status != "available":
        held = library_holds.ready_hold_on(db, org_id, item.item_id)
        if held is not None:
            raise HTTPException(status_code=409, detail="This copy is put aside for a hold already")
        if item.status == "checked_out":
            raise HTTPException(status_code=409, detail="This copy is on loan; check it in, and it goes to its next hold")
        raise HTTPException(status_code=409, detail="This copy isn't on the shelf, so it can't be put aside")
    now = _now()
    hold = library_holds.put_aside(
        db, org_id, item, user_id=auth.user_id, now=now, today=library_time.today(db, org_id), **_shelf_terms(db, org_id),
    )
    if hold is None:
        db.rollback()
        raise HTTPException(status_code=409, detail="No hold is waiting that this copy can fill")
    item.updated_by_id = auth.user_id
    item.updated_at = now
    db.commit()
    return hold_out(db, org_id, hold.hold_id)


@router.post(_BASE + "/clear-shelf", response_model=LibraryHoldClearOut, summary="Clear the hold shelf")
def clear_shelf(org_id: UUID, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """Expire holds not collected by their day, and waiting holds past the
    day they were needed by. Says where each copy that was put aside goes
    now: to the next hold, or back to the shelf."""
    now = _now()
    moved, lapsed = library_holds.clear_shelf(
        db, org_id, user_id=auth.user_id, now=now, today=library_time.today(db, org_id), **_shelf_terms(db, org_id),
    )
    for shelving in moved:
        shelving.item.updated_by_id = auth.user_id
        shelving.item.updated_at = now
    db.commit()
    return {"expired": len(moved), "copies": [shelving_out(db, org_id, s) for s in moved], "lapsed": lapsed}


@router.get(_BASE + "/{hold_id}", response_model=LibraryHoldOut, summary="Get a hold")
def get_hold(org_id: UUID, hold_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    out = serialize_holds(db, org_id, [_get(db, org_id, hold_id)])[0]
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in([out]), "holds", out)


@router.patch(_BASE + "/{hold_id}", response_model=LibraryHoldOut, summary="Change a hold")
def update_hold(
    org_id: UUID, hold_id: UUID, body: LibraryHoldUpdate, auth: AuthContext = Depends(_EDIT),
    db: Session = Depends(get_db),
):
    """Suspend a waiting hold (it keeps its place), say the day it is no
    longer needed, or change its notes: only the fields sent."""
    hold = _get(db, org_id, hold_id, lock=True)
    if not library_holds.is_open(hold):
        raise HTTPException(status_code=409, detail="This hold is closed")
    changes = body.model_dump(exclude_unset=True)
    if hold.status == "ready" and (
        changes.get("suspended_until") is not None or changes.get("expires_on") is not None
    ):
        raise HTTPException(
            status_code=409, detail="A copy is put aside for this hold already; it can't be suspended or given an end now",
        )
    # The dates as they will be; only a newly given end must be ahead.
    suspended_until = changes.get("suspended_until", hold.suspended_until)
    expires_on = changes.get("expires_on", hold.expires_on)
    try:
        library_holds.check_dates(
            suspended_until, expires_on if "expires_on" in changes else None, library_time.today(db, org_id),
        )
        library_holds.check_dates(suspended_until, expires_on, None)
    except library_holds.HoldRefused as exc:
        raise _refused(exc) from None
    for key, value in changes.items():
        setattr(hold, key, value)
    hold.updated_at = _now()
    hold.updated_by_id = auth.user_id
    db.commit()
    return hold_out(db, org_id, hold_id)


@router.post(_BASE + "/{hold_id}/cancel", response_model=LibraryHoldCancelOut, summary="Cancel a hold")
def cancel_hold(
    org_id: UUID, hold_id: UUID, body: LibraryHoldCancel, auth: AuthContext = Depends(_EDIT),
    db: Session = Depends(get_db),
):
    """Cancel an open hold. A copy put aside for it goes to the next hold,
    or back to the shelf, as ``copy_now`` says."""
    hold = _get(db, org_id, hold_id, lock=True)
    if hold.status == "ready" and hold.item_id is not None:
        db.query(BibItem.item_id).filter(BibItem.item_id == hold.item_id).with_for_update().one()
    now = _now()
    try:
        shelving = library_holds.cancel(
            db, org_id, hold, reason=body.reason, user_id=auth.user_id, now=now,
            today=library_time.today(db, org_id), **_shelf_terms(db, org_id),
        )
    except library_holds.HoldRefused as exc:
        raise _refused(exc) from None
    if shelving is not None:
        shelving.item.updated_by_id = auth.user_id
        shelving.item.updated_at = now
    db.commit()
    return {
        "hold": hold_out(db, org_id, hold_id),
        "copy_now": shelving_out(db, org_id, shelving) if shelving is not None else None,
    }


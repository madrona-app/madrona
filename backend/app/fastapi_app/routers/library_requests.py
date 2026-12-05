"""Reading-room requests (FastAPI): a patron asks for a copy, staff fetch it,
keep it at the desk, hand it out and take it back, then return it to the
shelf.

A request says which patron read which copy, so its routes take their own
permissions, and require the Library app:

  list, get, paging list            -> library.circulation.view
  place, change, every step, cancel -> library.circulation.edit

The patron is given by id or card number and the copy by id or barcode, so a
desk can scan both. The rules for what may be requested and how a request
moves, with the copy's status at each step, are in
services/library_requests.py.

Routes (all under /api/organizations/{org_id}/library/requests):
  GET    ""                     list (status, patron, copy, q, pages)
  POST   ""                     place a request
  GET    /paging                waiting to be fetched, in shelf order
  GET    /statistics            reading-room statistics for a period
                                (services/library_reading_room_stats.py)
  GET    /{request_id}          with each hand-out
  PATCH  /{request_id}          the day it is needed, notes
  POST   /{request_id}/deliver  the copy is at the desk
  POST   /{request_id}/issue    hand it to the researcher
  POST   /{request_id}/return   take it back to the desk
  POST   /{request_id}/complete back to the shelf
  POST   /{request_id}/cancel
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
from app.fastapi_app.schemas.library import (
    LibraryPagingListResponse,
    LibraryReadingRoomStatistics,
    LibraryRequestCancel,
    LibraryRequestCreate,
    LibraryRequestListResponse,
    LibraryRequestOut,
    LibraryRequestUpdate,
)
from app.models import (
    LIBRARY_REQUEST_CLOSED_STATUSES,
    LIBRARY_REQUEST_OPEN_STATUSES,
    BibHolding,
    BibItem,
    BibRecord,
    LibraryPatron,
    LibraryRequest,
    User,
)
from app.permissions import Permission
from app.services import (
    library_holdings,
    library_patrons,
    library_reading_room_stats,
    library_reads,
    library_requests,
    library_time,
)
from app.services.api_security import escape_ilike
from app.services.library_locations import location_paths
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/requests"
_APP = "library"
_COPY_HELD = "This copy is already requested; it can be requested again once that request is closed"
# The paging list is a day's fetching, not a report; past this it is cut.
_PAGING_LIMIT = 500

StatusFilter = Literal["open", "closed", "pending", "on_hold", "in_use", "completed", "cancelled"]


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _loads():
    item = selectinload(LibraryRequest.item)
    return (
        selectinload(LibraryRequest.patron).selectinload(LibraryPatron.blocks),
        item.selectinload(BibItem.holding).selectinload(BibHolding.record),
        selectinload(LibraryRequest.uses),
    )


def _user_names(db: Session, requests: list[LibraryRequest], *, detail: bool) -> dict:
    ids = set()
    for r in requests:
        ids |= {r.created_by_id, r.closed_by_id}
        if detail:
            for u in r.uses:
                ids |= {u.issued_by_id, u.returned_by_id}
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


def _item_out(item: BibItem | None, paths: dict) -> dict | None:
    if item is None:
        return None
    holding = item.holding
    record = holding.record
    location_id = library_holdings.effective_location_id(item, holding)
    path = paths.get(location_id) if location_id else None
    return {
        "item_id": str(item.item_id),
        "holding_id": str(holding.holding_id),
        "bib_record_id": str(record.bib_record_id),
        "title": record.title,
        "statement_of_responsibility": record.statement_of_responsibility,
        "barcode": item.barcode,
        "copy_number": item.copy_number,
        "enumeration": item.enumeration,
        "chronology": item.chronology,
        "call_number": library_holdings.effective_call_number(item, holding),
        "location_id": str(location_id) if location_id else None,
        "location_path": path.path if path else None,
        "status": item.status,
        "restricted": item.restricted,
        "not_for_loan": item.not_for_loan,
    }


def _serialize(r: LibraryRequest, paths: dict, names: dict, today: date, *, detail: bool = False) -> dict:
    open_use = next((u for u in r.uses if u.returned_at is None), None)
    out = {
        "request_id": str(r.request_id),
        "status": r.status,
        "status_label": library_requests.STATUS_LABELS[r.status],
        "needed_on": _iso(r.needed_on),
        "notes": r.notes,
        "cancel_reason": r.cancel_reason,
        "patron": _patron_out(r.patron, today),
        "item": _item_out(r.item, paths),
        "placed_online": r.placed_online,
        "created_at": _iso(r.created_at),
        "created_by": names.get(r.created_by_id),
        "delivered_at": _iso(r.delivered_at),
        "closed_at": _iso(r.closed_at),
        "closed_by": names.get(r.closed_by_id),
        "use_count": len(r.uses),
        "in_use_since": _iso(open_use.issued_at) if open_use else None,
    }
    if detail:
        out["uses"] = [
            {
                "use_id": str(u.use_id),
                "issued_at": _iso(u.issued_at),
                "issued_by": names.get(u.issued_by_id),
                "returned_at": _iso(u.returned_at),
                "returned_by": names.get(u.returned_by_id),
            }
            for u in r.uses
        ]
    return out


def _many(db: Session, org_id: UUID, requests: list[LibraryRequest]) -> list[dict]:
    paths = location_paths(db, org_id)
    names = _user_names(db, requests, detail=False)
    today = library_time.today(db, org_id)
    return [_serialize(r, paths, names, today) for r in requests]


def _one(db: Session, org_id: UUID, request_id: UUID) -> dict:
    db.expire_all()
    r = _get(db, org_id, request_id)
    return _serialize(
        r, location_paths(db, org_id), _user_names(db, [r], detail=True), library_time.today(db, org_id), detail=True,
    )


def _get(db: Session, org_id: UUID, request_id: UUID, *, lock: bool = False) -> LibraryRequest:
    query = db.query(LibraryRequest).filter(
        LibraryRequest.request_id == request_id, LibraryRequest.organization_id == org_id,
    )
    if lock:
        # Two people at the desk acting on one request: the second waits, then
        # sees what the first did.
        query = query.with_for_update(of=LibraryRequest)
    r = query.options(*_loads()).first()
    if r is None:
        raise HTTPException(status_code=404, detail="Request not found")
    return r


def _find_patron(db: Session, org_id: UUID, body: LibraryRequestCreate) -> LibraryPatron:
    query = db.query(LibraryPatron).filter(LibraryPatron.organization_id == org_id)
    if body.patron_id is not None:
        patron = query.filter(LibraryPatron.patron_id == parse_uuid_or_raise(body.patron_id, "patron_id")).first()
        missing = "Patron not found"
    else:
        patron = query.filter(func.lower(LibraryPatron.card_number) == body.card_number.lower()).first()
        missing = "No patron in this library has that card number"
    if patron is None:
        raise HTTPException(status_code=400, detail=missing)
    return patron


def _find_item(db: Session, org_id: UUID, body: LibraryRequestCreate) -> BibItem:
    query = db.query(BibItem).filter(BibItem.organization_id == org_id)
    if body.item_id is not None:
        item = query.filter(BibItem.item_id == parse_uuid_or_raise(body.item_id, "item_id")).first()
        missing = "Copy not found"
    else:
        item = query.filter(BibItem.barcode == body.barcode).first()
        missing = "No copy in this library has that barcode"
    if item is None:
        raise HTTPException(status_code=400, detail=missing)
    return item


def _refused(exc: library_requests.RequestRefused) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _COPY_HELD) from None


def _touch(r: LibraryRequest, auth: AuthContext) -> None:
    r.updated_by_id = auth.user_id
    r.updated_at = _now()
    if r.item is not None:
        r.item.updated_by_id = auth.user_id
        r.item.updated_at = r.updated_at


@router.get(_BASE, response_model=LibraryRequestListResponse, summary="List reading-room requests")
def list_requests(
    org_id: UUID,
    status: StatusFilter | None = Query(None, description="A status, or open / closed"),
    patron_id: UUID | None = Query(None),
    item_id: UUID | None = Query(None),
    q: str | None = Query(None, max_length=200, description="Patron name or card number, barcode, or title"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)),
    db: Session = Depends(get_db),
):
    """Open requests oldest first, the order they were asked for; closed ones
    most recently closed first; all of them newest first."""
    query = db.query(LibraryRequest).filter(LibraryRequest.organization_id == org_id)
    if status == "open":
        query = query.filter(LibraryRequest.status.in_(LIBRARY_REQUEST_OPEN_STATUSES))
    elif status == "closed":
        query = query.filter(LibraryRequest.status.in_(LIBRARY_REQUEST_CLOSED_STATUSES))
    elif status is not None:
        query = query.filter(LibraryRequest.status == status)
    if patron_id is not None:
        query = query.filter(LibraryRequest.patron_id == patron_id)
    if item_id is not None:
        query = query.filter(LibraryRequest.item_id == item_id)
    if q and q.strip():
        term = f"%{escape_ilike(q.strip())}%"
        query = (
            query.outerjoin(LibraryPatron, LibraryPatron.patron_id == LibraryRequest.patron_id)
            .outerjoin(BibItem, BibItem.item_id == LibraryRequest.item_id)
            .outerjoin(BibHolding, BibHolding.holding_id == BibItem.holding_id)
            .outerjoin(BibRecord, BibRecord.bib_record_id == BibHolding.bib_record_id)
            .filter(or_(
                func.concat_ws(" ", LibraryPatron.given_names, LibraryPatron.family_name).ilike(term, escape="\\"),
                func.concat_ws(" ", LibraryPatron.family_name, LibraryPatron.given_names).ilike(term, escape="\\"),
                func.concat_ws(", ", LibraryPatron.family_name, LibraryPatron.given_names).ilike(term, escape="\\"),
                LibraryPatron.card_number.ilike(term, escape="\\"),
                BibItem.barcode.ilike(term, escape="\\"),
                BibRecord.title.ilike(term, escape="\\"),
            ))
        )

    if status in ("open", *LIBRARY_REQUEST_OPEN_STATUSES):
        order = (LibraryRequest.created_at, LibraryRequest.request_id)
    elif status in ("closed", *LIBRARY_REQUEST_CLOSED_STATUSES):
        order = (LibraryRequest.closed_at.desc(), LibraryRequest.request_id)
    else:
        order = (LibraryRequest.created_at.desc(), LibraryRequest.request_id)
    total = query.count()
    requests = query.options(*_loads()).order_by(*order).offset(offset).limit(limit).all()
    out = {"items": _many(db, org_id, requests), "total": total, "limit": limit, "offset": offset}
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in(out["items"]), "requests", out)


@router.get(_BASE + "/paging", response_model=LibraryPagingListResponse, summary="Paging list")
def paging_list(
    org_id: UUID,
    location_id: UUID | None = Query(None, description="Only copies at this location or inside it"),
    through: date | None = Query(None, description="Needed on or before this day; default today"),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)),
    db: Session = Depends(get_db),
):
    """Requests waiting to be fetched, in the order a page walks the shelves:
    by location, then call number. A request for a later day waits until that
    day comes (``through`` looks further ahead)."""
    through = through or library_time.today(db, org_id)
    requests = (
        db.query(LibraryRequest)
        .filter(
            LibraryRequest.organization_id == org_id,
            LibraryRequest.status == "pending",
            or_(LibraryRequest.needed_on.is_(None), LibraryRequest.needed_on <= through),
        )
        .options(*_loads())
        .all()
    )
    if location_id is not None:
        inside = library_holdings.within(db, org_id, {location_id})
        requests = [
            r for r in requests
            if r.item is not None and library_holdings.effective_location_id(r.item, r.item.holding) in inside
        ]
    paths = location_paths(db, org_id)

    def shelf_order(r: LibraryRequest):
        if r.item is None:
            return ("￿", "", "", r.created_at)
        location = library_holdings.effective_location_id(r.item, r.item.holding)
        path = paths.get(location).path if location in paths else "￿"
        call_number = library_holdings.effective_call_number(r.item, r.item.holding) or ""
        return (path.lower(), call_number.lower(), r.item.holding.record.title.lower(), r.created_at)

    requests.sort(key=shelf_order)
    names = _user_names(db, requests, detail=False)
    today = library_time.today(db, org_id)
    out = {
        "items": [_serialize(r, paths, names, today) for r in requests[:_PAGING_LIMIT]],
        "total": len(requests),
        "through": through.isoformat(),
    }
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in(out["items"]), "requests", out)


# A decade is more than any report asks for, and keeps one query bounded.
_LONGEST_PERIOD_DAYS = 3660


@router.get(_BASE + "/statistics", response_model=LibraryReadingRoomStatistics, summary="Reading-room statistics")
def reading_room_statistics(
    org_id: UUID,
    start: date = Query(..., description="First day of the period"),
    end: date = Query(..., description="Last day of the period"),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)),
    db: Session = Depends(get_db),
):
    """User days, checkouts, usage hours and users for a period, by month,
    patron category and location, with the most used records. Days run
    midnight to midnight in the organization's time zone."""
    if end < start:
        raise HTTPException(status_code=422, detail="The period cannot end before it starts")
    if (end - start).days >= _LONGEST_PERIOD_DAYS:
        raise HTTPException(status_code=422, detail="Choose a period of ten years or less")
    return library_reading_room_stats.statistics(db, org_id, start, end, library_time.zone_name(db, org_id))


@router.post(_BASE, status_code=201, response_model=LibraryRequestOut, summary="Place a reading-room request")
def place_request(
    org_id: UUID,
    body: LibraryRequestCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    patron = _find_patron(db, org_id, body)
    item = _find_item(db, org_id, body)
    # Two desks requesting one copy: the second waits here, then finds it held.
    db.query(BibItem.item_id).filter(BibItem.item_id == item.item_id).with_for_update().one()
    db.refresh(item)
    if library_requests.item_is_held(db, org_id, item.item_id):
        raise HTTPException(status_code=409, detail=_COPY_HELD)
    try:
        library_requests.check_can_request(patron, item, library_time.today(db, org_id))
    except library_requests.RequestRefused as exc:
        raise _refused(exc) from None
    r = LibraryRequest(
        organization_id=org_id,
        patron_id=patron.patron_id,
        item_id=item.item_id,
        needed_on=body.needed_on,
        notes=body.notes,
        # The moment it was asked for, which orders the desk's lists; not the
        # transaction's start.
        created_at=_now(),
        created_by_id=auth.user_id,
        updated_by_id=auth.user_id,
    )
    db.add(r)
    library_requests.place(r, item)
    item.updated_by_id = auth.user_id
    item.updated_at = _now()
    _commit(db)
    return _one(db, org_id, r.request_id)


@router.get(_BASE + "/{request_id}", response_model=LibraryRequestOut, summary="Get a reading-room request")
def get_request(
    org_id: UUID,
    request_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)),
    db: Session = Depends(get_db),
):
    out = _one(db, org_id, request_id)
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in([out]), "requests", out)


@router.patch(_BASE + "/{request_id}", response_model=LibraryRequestOut, summary="Change a reading-room request")
def update_request(
    org_id: UUID,
    request_id: UUID,
    body: LibraryRequestUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    r = _get(db, org_id, request_id, lock=True)
    if not library_requests.is_open(r):
        raise HTTPException(status_code=409, detail="This request is closed, so it can't be changed")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(r, key, value)
    r.updated_by_id = auth.user_id
    r.updated_at = _now()
    _commit(db)
    return _one(db, org_id, request_id)


def _step(db: Session, org_id: UUID, request_id: UUID, auth: AuthContext, do) -> dict:
    r = _get(db, org_id, request_id, lock=True)
    if r.item is not None:
        # Hold the copy too, so a staff change to it waits for this step.
        db.query(BibItem.item_id).filter(BibItem.item_id == r.item_id).with_for_update().one()
    try:
        do(r, _now())
    except library_requests.RequestRefused as exc:
        db.rollback()
        raise _refused(exc) from None
    _touch(r, auth)
    _commit(db)
    return _one(db, org_id, request_id)


@router.post(_BASE + "/{request_id}/deliver", response_model=LibraryRequestOut, summary="The copy is at the desk")
def deliver_request(
    org_id: UUID,
    request_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    return _step(db, org_id, request_id, auth, lambda r, now: library_requests.deliver(r, auth.user_id, now))


@router.post(_BASE + "/{request_id}/issue", response_model=LibraryRequestOut, summary="Hand the copy out")
def issue_request(
    org_id: UUID,
    request_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    return _step(
        db, org_id, request_id, auth,
        lambda r, now: library_requests.issue(r, auth.user_id, now, library_time.today(db, org_id)),
    )


@router.post(_BASE + "/{request_id}/return", response_model=LibraryRequestOut, summary="Take the copy back")
def return_request(
    org_id: UUID,
    request_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    return _step(db, org_id, request_id, auth, lambda r, now: library_requests.take_back(r, auth.user_id, now))


@router.post(_BASE + "/{request_id}/complete", response_model=LibraryRequestOut, summary="Return the copy to the shelf")
def complete_request(
    org_id: UUID,
    request_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    return _step(db, org_id, request_id, auth, lambda r, now: library_requests.complete(r, auth.user_id, now))


@router.post(_BASE + "/{request_id}/cancel", response_model=LibraryRequestOut, summary="Cancel a reading-room request")
def cancel_request(
    org_id: UUID,
    request_id: UUID,
    body: LibraryRequestCancel | None = None,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)),
    db: Session = Depends(get_db),
):
    body = body or LibraryRequestCancel()
    return _step(
        db, org_id, request_id, auth,
        lambda r, now: library_requests.cancel(
            r, auth.user_id, now, reason=body.reason, not_on_shelf=body.not_on_shelf,
        ),
    )

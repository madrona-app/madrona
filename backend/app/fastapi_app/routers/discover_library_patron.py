"""Patrons in the public library catalog (FastAPI): sign in by emailed link,
request copies to use in the reading room, and see and cancel one's own
requests.

Routes live under ``/api/discover/{org_slug}/library/patron``:

  GET    /session                  {"enabled": true, "note", "closed", "patron" | null}
  POST   /sign-in/request          email a sign-in link (same answer whoever asks)
  POST   /sign-in/exchange         spend the link, set the session cookie
  POST   /sign-out
  GET    /requests                 my requests
  POST   /requests                 request a copy
  POST   /requests/{id}/cancel     cancel one still to be fetched

Access control
--------------
Anonymous and on ``get_admin_db`` (BYPASSRLS) like the rest of the portal,
so the gates are in the code, in order:

  1. The slug resolves to an organization whose public library catalog is
     on (discovery_service.get_library_catalog_org) and whose library has
     turned on requests from the catalog (``LibrarySettings
     .catalog_requests_enabled``). Otherwise 404, as for an unknown catalog.
  2. Everything but the session check and sign-in needs a valid patron
     session cookie (services/library_patron_sessions.py); staff credentials
     are never read. Every query is scoped to the organization and, for
     requests, to the signed-in patron.

A patron is who the library registered: the sign-in link goes only to the
email on their patron record, and only when one patron has that address.
Requests follow the desk's rules (services/library_requests.py): a current
registration, no block, a copy on the shelf and shown in the public catalog.
A patron can't ask for a copy on a day the library is closed
(services/library_calendar.py); the session says which days those are.

CSRF: state-changing requests here are checked (middleware/csrf.py), since
the session is an ambient cookie.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.database import get_admin_db
from app.models import (
    LIBRARY_REQUEST_OPEN_STATUSES,
    BibHolding,
    BibItem,
    BibRecord,
    LibraryPatron,
    LibraryRequest,
    LibrarySettings,
    Organization,
)
from app.services import library_calendar, library_items, library_patrons, library_requests, library_time
from app.services.library_patron_sessions import (
    PATRON_SESSION_COOKIE,
    SESSION_RENEW_AFTER_SECONDS,
    clear_session_cookie,
    consume_login_token,
    end_sessions,
    issue_login_token,
    normalize_email,
    patron_for_email,
    resolve_session,
    send_sign_in_email,
    set_session_cookie,
    sign_in_url,
)
from app.services.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)

router = APIRouter(tags=["discover-library"])

_BASE = "/api/discover/{org_slug}/library/patron"

# Per caller IP, and per (library, address) so one inbox cannot be flooded
# from many addresses. Both apply whether or not the address is a patron's,
# so a 429 reveals nothing.
_signin_ip_limiter = RateLimiter(max_requests=10, window_seconds=900)
_signin_email_limiter = RateLimiter(max_requests=5, window_seconds=900)
_exchange_ip_limiter = RateLimiter(max_requests=20, window_seconds=900)

#: A patron's requests from the catalog still open at once; the desk can
#: place more.
MAX_OPEN_ONLINE_REQUESTS = 20
#: Closed requests a patron sees: the most recent.
SHOWN_CLOSED = 50

SIGN_IN_REQUEST_MESSAGE = (
    "If that address is on a library patron's record, a sign-in link is on its way. "
    "If none comes, ask the library which address they have for you."
)
_INVALID_LINK_MESSAGE = "This sign-in link is not valid. It may have been used already or expired. Request a new one."

# What a request's course means to the patron.
PATRON_STATUS_LABELS = {
    "pending": "Requested",
    "on_hold": "Ready at the desk",
    "in_use": "In use",
    "completed": "Returned",
    "cancelled": "Cancelled",
}


class SignInRequestBody(BaseModel):
    email: str = Field(..., max_length=320)


class SignInExchangeBody(BaseModel):
    token: str = Field(..., max_length=200)


class PatronRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: UUID
    # The day they will come; empty: as soon as it can be fetched.
    needed_on: date | None = None
    # What they want within the copy ("box 3, folder 2").
    notes: str | None = Field(None, max_length=1000)

    @field_validator("notes", mode="before")
    @classmethod
    def _strip(cls, value):
        if isinstance(value, str):
            value = value.strip()
        return value or None


# =============================================================================
# Gates
# =============================================================================


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, "details": {}})


def _rate_limited() -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"error": {"code": "rate_limit_exceeded", "message": "Too many requests, please try again later", "details": {}}},
        headers={"Retry-After": "900"},
    )


def _client_ip(request: Request) -> str:
    from app.fastapi_app.routers.auth import _get_client_ip

    return _get_client_ip(request) or "unknown"


class Catalog:
    def __init__(self, org: Organization, settings: LibrarySettings):
        self.org = org
        self.settings = settings


def requests_catalog(org_slug: str, db: Session = Depends(get_admin_db)) -> Catalog:
    """The library behind the slug, if its public catalog is on and it takes
    requests from the catalog."""
    from app.services.discovery_service import get_library_catalog_org

    org = get_library_catalog_org(db, org_slug)
    if org is None:
        raise _error(404, "not_found", "Not found")
    settings = db.query(LibrarySettings).filter(LibrarySettings.organization_id == org.organization_id).first()
    if settings is None or not settings.catalog_requests_enabled:
        raise _error(404, "not_found", "Not found")
    return Catalog(org, settings)


class PatronContext:
    def __init__(self, catalog: Catalog, patron: LibraryPatron):
        self.org = catalog.org
        self.settings = catalog.settings
        self.patron = patron


def current_patron(
    request: Request,
    response: Response,
    org_slug: str,
    catalog: Catalog = Depends(requests_catalog),
    db: Session = Depends(get_admin_db),
) -> PatronContext:
    """The signed-in patron, from the patron session cookie only; 401
    otherwise. Slides the idle window."""
    resolved = resolve_session(db, catalog.org, request.cookies.get(PATRON_SESSION_COOKIE))
    if not resolved:
        raise _error(401, "unauthorized", "Sign in to request items")
    patron, payload = resolved
    response.headers["Cache-Control"] = "no-store"
    issued_at = payload.get("iat")
    if isinstance(issued_at, (int, float)) and datetime.now(timezone.utc).timestamp() - issued_at > SESSION_RENEW_AFTER_SECONDS:
        set_session_cookie(response, patron, org_slug, auth_time=payload["auth_time"])
    return PatronContext(catalog, patron)


# =============================================================================
# What the patron sees
# =============================================================================


def _patron_out(patron: LibraryPatron, today: date) -> dict:
    block = library_patrons.block_in_force(patron, today)
    return {
        "display_name": library_patrons.display_name(patron),
        "card_number": patron.card_number,
        "registration_current": not library_patrons.is_expired(patron, today),
        "registration_ends": patron.expires_on.isoformat() if patron.expires_on else None,
        "blocked": block is not None,
        "blocked_until": block.ends_on.isoformat() if block is not None and block.ends_on else None,
        # What the library tells the patron; never the staff reason.
        "block_message": block.message if block is not None else None,
    }


def _copy_label(item: BibItem | None) -> str | None:
    if item is None:
        return None
    return ", ".join(p for p in (item.enumeration, item.chronology, item.copy_number and f"copy {item.copy_number}") if p) or None


def _request_out(r: LibraryRequest) -> dict:
    item = r.item
    record = item.holding.record if item is not None else None
    shown = record is not None and not record.suppressed
    return {
        "request_id": str(r.request_id),
        "status": r.status,
        "status_label": PATRON_STATUS_LABELS[r.status],
        "title": record.title if record is not None else None,
        # A link to the record only while the public catalog shows it.
        "bib_record_id": str(record.bib_record_id) if shown else None,
        "copy": _copy_label(item),
        "needed_on": r.needed_on.isoformat() if r.needed_on else None,
        "notes": r.notes,
        "requested_at": r.created_at.isoformat() if r.created_at else None,
        "closed_at": r.closed_at.isoformat() if r.closed_at else None,
        "can_cancel": r.status == "pending",
    }


def _loads():
    return (selectinload(LibraryRequest.item).selectinload(BibItem.holding).selectinload(BibHolding.record),)


def _patron_problem(patron: LibraryPatron, today: date) -> str | None:
    """Why the patron can't request anything today, said to them."""
    if library_patrons.is_expired(patron, today):
        return (
            f"Your registration ended on {patron.expires_on.isoformat()}. "
            "Ask the library to renew it, then you can request items again."
        )
    block = library_patrons.block_in_force(patron, today)
    if block is not None:
        until = f" until {block.ends_on.isoformat()}" if block.ends_on else ""
        text = f"You can't request items{until}."
        return f"{text} {block.message}" if block.message else f"{text} Please contact the library."
    return None


# How far ahead the session lists the library's closures.
CLOSURES_AHEAD_DAYS = 180


def _closed_out(db: Session, org_id: UUID, today: date) -> dict:
    """When the library is closed, for the request form: the weekdays, and
    closures in the coming months by their next dates."""
    calendar = library_calendar.load(db, org_id)
    horizon = today + timedelta(days=CLOSURES_AHEAD_DAYS)
    closures = []
    for closure in calendar.closures:
        upcoming = closure.next_occurrence(today)
        if upcoming is not None and upcoming[0] <= horizon:
            closures.append({"name": closure.name, "starts_on": upcoming[0].isoformat(), "ends_on": upcoming[1].isoformat()})
    closures.sort(key=lambda c: (c["starts_on"], c["name"].lower()))
    return {"weekdays": sorted(calendar.closed_weekdays), "closures": closures}


# =============================================================================
# Session and sign-in
# =============================================================================


@router.get(_BASE + "/session", summary="The signed-in library patron, if any")
def get_session(
    request: Request,
    response: Response,
    catalog: Catalog = Depends(requests_catalog),
    db: Session = Depends(get_admin_db),
):
    """``{"enabled": true, "note": ..., "closed": {...}, "patron": {...} |
    null}``; 404 when the library doesn't take requests from the catalog.
    ``closed`` is when the library is closed: ``weekdays`` (ISO numbers,
    Monday 1) and the coming ``closures``."""
    response.headers["Cache-Control"] = "no-store"
    resolved = resolve_session(db, catalog.org, request.cookies.get(PATRON_SESSION_COOKIE))
    oid = catalog.org.organization_id
    today = library_time.today(db, oid)
    return {
        "enabled": True,
        "note": catalog.settings.catalog_requests_note,
        "closed": _closed_out(db, oid, today),
        "patron": _patron_out(resolved[0], today) if resolved else None,
    }


@router.post(_BASE + "/sign-in/request", status_code=202, summary="Email a library patron a sign-in link")
def request_sign_in_link(
    org_slug: str,
    body: SignInRequestBody,
    request: Request,
    background: BackgroundTasks,
    catalog: Catalog = Depends(requests_catalog),
    db: Session = Depends(get_admin_db),
):
    """Email a one-time sign-in link to the patron with this address. The
    answer is the same whether or not the address is a patron's, and the
    email is sent after it, so neither the body nor the timing tells a
    caller who is registered."""
    if not _signin_ip_limiter.allow(_client_ip(request), "library_patron_sign_in"):
        return _rate_limited()
    ok = {"message": SIGN_IN_REQUEST_MESSAGE}
    email = normalize_email(body.email)
    if not email:
        return ok
    if not _signin_email_limiter.allow(f"{catalog.org.organization_id}:{email}", "library_patron_sign_in"):
        return _rate_limited()
    patron = patron_for_email(db, catalog.org, email)
    if patron is None:
        return ok
    token = issue_login_token(db, patron)
    db.commit()
    url = sign_in_url(org_slug, token)
    if get_settings().is_development and not get_settings().email_enabled:
        logger.info("[DEV] Library patron sign-in link for %s: %s", email, url)
    background.add_task(send_sign_in_email, email, catalog.org.name, url)
    return ok


@router.post(_BASE + "/sign-in/exchange", summary="Exchange a sign-in link for a session")
def exchange_sign_in_link(
    org_slug: str,
    body: SignInExchangeBody,
    request: Request,
    catalog: Catalog = Depends(requests_catalog),
    db: Session = Depends(get_admin_db),
):
    if not _exchange_ip_limiter.allow(_client_ip(request), "library_patron_exchange"):
        return _rate_limited()
    patron = consume_login_token(db, catalog.org, body.token)
    if patron is None:
        db.commit()  # a spent token stays spent
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "invalid_link", "message": _INVALID_LINK_MESSAGE, "details": {}}},
        )
    db.commit()
    response = JSONResponse(content={"patron": _patron_out(patron, library_time.today(db, catalog.org.organization_id))})
    response.headers["Cache-Control"] = "no-store"
    set_session_cookie(response, patron, org_slug)
    return response


@router.post(_BASE + "/sign-out", summary="Sign out of the library catalog")
def sign_out(
    org_slug: str,
    request: Request,
    catalog: Catalog = Depends(requests_catalog),
    db: Session = Depends(get_admin_db),
):
    resolved = resolve_session(db, catalog.org, request.cookies.get(PATRON_SESSION_COOKIE))
    if resolved:
        end_sessions(resolved[0])
        db.commit()
    response = JSONResponse(content={"signed_out": True})
    clear_session_cookie(response, org_slug)
    return response


# =============================================================================
# Requests
# =============================================================================


@router.get(_BASE + "/requests", summary="My reading-room requests")
def list_my_requests(ctx: PatronContext = Depends(current_patron), db: Session = Depends(get_admin_db)):
    """Open requests, oldest first, then the most recent closed ones."""
    mine = db.query(LibraryRequest).filter(
        LibraryRequest.organization_id == ctx.org.organization_id,
        LibraryRequest.patron_id == ctx.patron.patron_id,
    )
    open_ = (
        mine.filter(LibraryRequest.status.in_(LIBRARY_REQUEST_OPEN_STATUSES))
        .options(*_loads()).order_by(LibraryRequest.created_at, LibraryRequest.request_id).all()
    )
    closed = (
        mine.filter(LibraryRequest.status.notin_(LIBRARY_REQUEST_OPEN_STATUSES))
        .options(*_loads()).order_by(LibraryRequest.closed_at.desc(), LibraryRequest.request_id)
        .limit(SHOWN_CLOSED).all()
    )
    return {
        "patron": _patron_out(ctx.patron, library_time.today(db, ctx.org.organization_id)),
        "open": [_request_out(r) for r in open_],
        "closed": [_request_out(r) for r in closed],
    }


@router.post(_BASE + "/requests", status_code=201, summary="Request a copy to use in the reading room")
def place_my_request(
    body: PatronRequestBody,
    ctx: PatronContext = Depends(current_patron),
    db: Session = Depends(get_admin_db),
):
    oid = ctx.org.organization_id
    today = library_time.today(db, oid)
    item = (
        db.query(BibItem)
        .join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .join(BibRecord, BibRecord.bib_record_id == BibHolding.bib_record_id)
        .filter(
            BibItem.item_id == body.item_id,
            BibItem.organization_id == oid,
            BibItem.withdrawn == False,  # noqa: E712
            BibHolding.suppressed == False,  # noqa: E712
            BibRecord.suppressed == False,  # noqa: E712
        )
        .first()
    )
    if item is None:
        raise _error(404, "not_found", "That copy isn't in the catalog")
    problem = _patron_problem(ctx.patron, today)
    if problem:
        raise _error(409, "cannot_request", problem)
    if body.needed_on is not None and body.needed_on < today:
        raise _error(422, "validation_error", "Choose today or a later day")
    if body.needed_on is not None:
        closed = library_calendar.closed_message(library_calendar.load(db, oid), body.needed_on)
        if closed:
            raise _error(422, "closed", closed)
    open_count = db.query(LibraryRequest).filter(
        LibraryRequest.organization_id == oid,
        LibraryRequest.patron_id == ctx.patron.patron_id,
        LibraryRequest.placed_online == True,  # noqa: E712
        LibraryRequest.status.in_(LIBRARY_REQUEST_OPEN_STATUSES),
    ).count()
    if open_count >= MAX_OPEN_ONLINE_REQUESTS:
        raise _error(409, "limit_reached", (
            f"You have {MAX_OPEN_ONLINE_REQUESTS} requests open. Cancel some, or finish with them in the "
            "reading room, before asking for more."
        ))
    # Two people asking for one copy: the second waits here, then finds it taken.
    db.query(BibItem.item_id).filter(BibItem.item_id == item.item_id).with_for_update().one()
    db.refresh(item)
    taken = "Someone else has asked for this copy. Try again once it's back on the shelf."
    if library_requests.item_is_held(db, oid, item.item_id):
        raise _error(409, "unavailable", taken)
    if item.status != "available":
        label = library_items.STATUS_LABELS.get(item.status, item.status)
        raise _error(409, "unavailable", f"This copy is “{label}”, so it can't be requested now.")
    now = datetime.now(timezone.utc)
    r = LibraryRequest(
        organization_id=oid,
        patron_id=ctx.patron.patron_id,
        item_id=item.item_id,
        needed_on=body.needed_on,
        notes=body.notes,
        placed_online=True,
        created_at=now,
    )
    db.add(r)
    library_requests.place(r, item)
    item.updated_at = now
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _error(409, "unavailable", taken) from None
    db.expire_all()
    placed = db.query(LibraryRequest).filter(LibraryRequest.request_id == r.request_id).options(*_loads()).one()
    return _request_out(placed)


@router.post(_BASE + "/requests/{request_id}/cancel", summary="Cancel one of my requests")
def cancel_my_request(
    request_id: UUID,
    ctx: PatronContext = Depends(current_patron),
    db: Session = Depends(get_admin_db),
):
    """Cancel a request the library hasn't fetched yet. Once the copy is at
    the desk, tell the desk."""
    r = (
        db.query(LibraryRequest)
        .filter(
            LibraryRequest.request_id == request_id,
            LibraryRequest.organization_id == ctx.org.organization_id,
            LibraryRequest.patron_id == ctx.patron.patron_id,
        )
        .with_for_update(of=LibraryRequest)
        .options(*_loads())
        .first()
    )
    if r is None:
        raise _error(404, "not_found", "Request not found")
    if r.status != "pending":
        raise _error(409, "cannot_cancel", (
            "The library has fetched this copy already; tell the reading-room desk if you no longer need it."
            if library_requests.is_open(r) else "This request is closed already."
        ))
    if r.item is not None:
        db.query(BibItem.item_id).filter(BibItem.item_id == r.item_id).with_for_update().one()
    library_requests.cancel(r, None, datetime.now(timezone.utc), reason="Cancelled by the patron", not_on_shelf=False)
    db.commit()
    db.expire_all()
    done = db.query(LibraryRequest).filter(LibraryRequest.request_id == request_id).options(*_loads()).one()
    return _request_out(done)

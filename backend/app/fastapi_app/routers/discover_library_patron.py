"""Patrons in the public library catalog (FastAPI): sign in by emailed link
or with their card number and PIN, see what they have on loan, their holds and their reading-room requests;
renew loans, place and cancel holds, and request copies to use in the
reading room, as the library allows.

Routes live under ``/api/discover/{org_slug}/library/patron``:

  GET    /session                  {"enabled": true, "features", "note", "closed", "patron" | null}
  POST   /sign-in/request          email a sign-in link (same answer whoever asks)
  POST   /sign-in/exchange         spend the link, set the session cookie
  POST   /sign-in/pin              card number and PIN, set the session cookie (PINs)
  GET    /oidc/start               off to the library's sign-in service; ?link=1 to link my account there
  GET    /oidc/callback            back from it: signed in, or linked                 (sign-in service)
  DELETE /oidc/identity            unlink my account there
  POST   /sign-out
  PUT    /pin                      choose my PIN                  (PINs)
  GET    /loans                    what I have on loan
  POST   /loans/{id}/renew         renew one                      (renewals)
  GET    /charges                  what I owe the library
  GET    /holds                    my holds
  POST   /holds                    hold a title, or one copy      (holds)
  POST   /holds/{id}/cancel        cancel one                     (holds)
  GET    /requests                 my requests
  POST   /requests                 request a copy                 (requests)
  POST   /requests/{id}/cancel     cancel one still to be fetched

Access control
--------------
Anonymous and on ``get_admin_db`` (BYPASSRLS) like the rest of the portal,
so the gates are in the code, in order:

  1. The slug resolves to an organization whose public library catalog is
     on (discovery_service.get_library_catalog_org) and whose library lets
     patrons sign in to it (``LibrarySettings.catalog_accounts_enabled``).
     Otherwise 404, as for an unknown catalog.
  2. Everything but the session check and sign-in needs a valid patron
     session cookie (services/library_patron_sessions.py); staff credentials
     are never read. Every query is scoped to the organization and to the
     signed-in patron.
  3. Signing in with a PIN, choosing one, renewing, holds, and placing
     requests each need the library to have turned them on as well (services/library_settings.CatalogAccounts);
     otherwise 404. What the patron has stays theirs to see, and a request
     theirs to cancel.

A patron is who the library registered: the sign-in link goes only to the
email on their patron record, and only when one patron has that address; a
PIN is one staff gave them or they chose when signed in, and wrong ones lock
it for a while (services/library_patron_pins.py); an account at the
library's sign-in service signs in only once the patron, signed in another
way, has linked it (services/library_patron_oidc.py).
Everything follows the desk's rules: a current registration and no block,
and, to renew or place holds, not owing the library its limit or more
(services/library_fines.py); renewals by the circulation rules, and never while another patron's hold
waits (services/library_loans.py); holds on titles the public catalog shows,
filled by copies it shows (services/library_holds.py); requests for a copy
on the shelf and shown in the catalog (services/library_requests.py). A
patron can't ask for a copy on a day the library is closed
(services/library_calendar.py); the session says which days those are.

CSRF: state-changing requests here are checked (middleware/csrf.py), since
the session is an ambient cookie.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.database import get_admin_db
from app.models import (
    LIBRARY_HOLD_OPEN_STATUSES,
    LIBRARY_REQUEST_OPEN_STATUSES,
    BibHolding,
    BibItem,
    BibRecord,
    LibraryCharge,
    LibraryHold,
    LibraryLoan,
    LibraryLoanPolicy,
    LibraryPatron,
    LibraryRequest,
    LibrarySettings,
    Organization,
)
from app.services import (
    library_calendar,
    library_fines,
    library_holds,
    library_items,
    library_loans,
    library_lost,
    library_patron_oidc,
    library_patron_pins,
    library_patrons,
    library_requests,
    library_time,
)
from app.services.library_settings import CatalogAccounts
from app.services.library_patron_sessions import (
    PATRON_SESSION_COOKIE,
    SESSION_RENEW_AFTER_SECONDS,
    _cookie_secure,
    clear_session_cookie,
    consume_login_token,
    end_sessions,
    issue_login_token,
    normalize_email,
    patron_cookie_path,
    patron_for_email,
    resolve_session,
    send_sign_in_email,
    set_session_cookie,
    sign_in_url,
    signed_in_with,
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
# PIN sign-in per caller IP; each card's own PIN locks after a few wrong ones
# however many callers try it (services/library_patron_pins.py).
_pin_ip_limiter = RateLimiter(max_requests=20, window_seconds=900)
# Coming back from the sign-in service, per caller IP: each costs a call to it.
_oidc_ip_limiter = RateLimiter(max_requests=30, window_seconds=900)

#: A patron's requests from the catalog still open at once; the desk can
#: place more.
MAX_OPEN_ONLINE_REQUESTS = 20
#: Closed requests a patron sees: the most recent.
SHOWN_CLOSED = 50
#: Closed holds a patron sees: those closed in these last days, the most
#: recent first, up to SHOWN_CLOSED.
CLOSED_HOLDS_DAYS = 30

SIGN_IN_REQUEST_MESSAGE = (
    "If that address is on a library patron's record, a sign-in link is on its way. "
    "If none comes, ask the library which address they have for you."
)
_INVALID_LINK_MESSAGE = "This sign-in link is not valid. It may have been used already or expired. Request a new one."
_WRONG_PIN_MESSAGE = "That card number and PIN don't match. Check them and try again."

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


class PinSignInBody(BaseModel):
    card_number: str = Field(..., max_length=64)
    pin: str = Field(..., max_length=200)


class PatronPinBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_pin: str = Field(..., max_length=200)
    # Needed to change a PIN when signed in with it; a sign-in link is enough
    # on its own (it is how a forgotten PIN is replaced).
    current_pin: str | None = Field(None, max_length=200)


class PatronHoldBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bib_record_id: UUID
    # One copy only (a volume of a set); empty: the next copy of the title.
    item_id: UUID | None = None
    # The last day they want it; empty: until it comes.
    expires_on: date | None = None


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
        self.may = CatalogAccounts.of(settings)


def account_catalog(org_slug: str, db: Session = Depends(get_admin_db)) -> Catalog:
    """The library behind the slug, if its public catalog is on and it lets
    patrons sign in to it."""
    from app.services.discovery_service import get_library_catalog_org

    org = get_library_catalog_org(db, org_slug)
    if org is None:
        raise _error(404, "not_found", "Not found")
    settings = db.query(LibrarySettings).filter(LibrarySettings.organization_id == org.organization_id).first()
    if not CatalogAccounts.of(settings).accounts:
        raise _error(404, "not_found", "Not found")
    return Catalog(org, settings)


class PatronContext:
    def __init__(self, catalog: Catalog, patron: LibraryPatron, payload: dict | None = None):
        self.org = catalog.org
        self.settings = catalog.settings
        self.may = catalog.may
        self.patron = patron
        self.payload = payload or {}


def current_patron(
    request: Request,
    response: Response,
    org_slug: str,
    catalog: Catalog = Depends(account_catalog),
    db: Session = Depends(get_admin_db),
) -> PatronContext:
    """The signed-in patron, from the patron session cookie only; 401
    otherwise. Slides the idle window."""
    resolved = resolve_session(db, catalog.org, request.cookies.get(PATRON_SESSION_COOKIE))
    if not resolved:
        raise _error(401, "unauthorized", "Sign in to see your account")
    patron, payload = resolved
    response.headers["Cache-Control"] = "no-store"
    issued_at = payload.get("iat")
    if isinstance(issued_at, (int, float)) and datetime.now(timezone.utc).timestamp() - issued_at > SESSION_RENEW_AFTER_SECONDS:
        set_session_cookie(response, patron, org_slug, auth_time=payload["auth_time"], via=signed_in_with(payload))
    return PatronContext(catalog, patron, payload)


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
        "has_pin": patron.pin_hash is not None,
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


def _patron_problem(patron: LibraryPatron, today: date, verb: str = "request items") -> str | None:
    """Why the patron can't ``verb`` ("renew loans") today, said to them."""
    return library_patrons.problem_told_to_patron(patron, today, verb)


def _stopped(db: Session, ctx: PatronContext, today: date, verb: str) -> str | None:
    """Why the patron can't ``verb`` ("renew loans", "place holds") today,
    said to them: their registration, a block, or owing the library its
    limit or more (services/library_fines.py)."""
    return _patron_problem(ctx.patron, today, verb) or library_fines.owing_problem(
        db, ctx.org.organization_id, ctx.patron, verb, online=True,
    )


def _offered(on: bool, what: str) -> None:
    """404 unless the library lets patrons do ``what`` from its catalog."""
    if not on:
        raise _error(404, "not_found", f"This library doesn't take {what} from its online catalog.")


def _features_out(may: CatalogAccounts) -> dict:
    return {"pins": may.pins, "renewals": may.renewals, "holds": may.holds, "requests": may.requests}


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
    catalog: Catalog = Depends(account_catalog),
    db: Session = Depends(get_admin_db),
):
    """``{"enabled": true, "features": {...}, "note": ..., "closed": {...},
    "patron": {...} | null, "signed_in_with": "link" | "pin" | null}``; 404
    when the library doesn't let patrons sign in to its catalog.
    ``features`` says what they may do there: ``pins`` (sign in with a card
    number and PIN, and choose one), ``renewals``, ``holds``, ``requests``.
    ``closed`` is when the library is closed: ``weekdays`` (ISO numbers,
    Monday 1) and the coming ``closures``."""
    response.headers["Cache-Control"] = "no-store"
    resolved = resolve_session(db, catalog.org, request.cookies.get(PATRON_SESSION_COOKIE))
    oid = catalog.org.organization_id
    today = library_time.today(db, oid)
    return {
        "enabled": True,
        "features": _features_out(catalog.may),
        "note": catalog.settings.catalog_requests_note,
        "closed": _closed_out(db, oid, today),
        "patron": _patron_out(resolved[0], today) if resolved else None,
        "signed_in_with": signed_in_with(resolved[1]) if resolved else None,
        "sign_in_service": _service_out(db, catalog, resolved[0] if resolved else None),
    }


def _service_out(db: Session, catalog: Catalog, patron: LibraryPatron | None) -> dict | None:
    """The library's sign-in service, if it has one on: its name, and
    whether the signed-in patron's account there is linked."""
    cfg = library_patron_oidc.config(catalog.settings)
    if cfg is None:
        return None
    linked = patron is not None and library_patron_oidc.identity_of(db, patron, cfg.issuer) is not None
    return {"label": cfg.label, "linked": linked}


@router.post(_BASE + "/sign-in/request", status_code=202, summary="Email a library patron a sign-in link")
def request_sign_in_link(
    org_slug: str,
    body: SignInRequestBody,
    request: Request,
    background: BackgroundTasks,
    catalog: Catalog = Depends(account_catalog),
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
    catalog: Catalog = Depends(account_catalog),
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


def _pin_refused(result: library_patron_pins.PinCheck, now: datetime, wrong: str = _WRONG_PIN_MESSAGE) -> JSONResponse:
    """A PIN refused: locked, saying for how long, or simply wrong."""
    if result.locked_until is not None:
        minutes = library_patron_pins.minutes_left(result.locked_until, now)
        code, message = "pin_locked", (
            f"Too many wrong PINs for this card. Try again in {minutes} minute{'' if minutes == 1 else 's'}, "
            "or sign in with a link sent to your email."
        )
    else:
        code, message = "wrong_pin", wrong
    return JSONResponse(status_code=400, content={"error": {"code": code, "message": message, "details": {}}})


@router.post(_BASE + "/sign-in/pin", summary="Sign in with a card number and PIN")
def sign_in_with_pin(
    org_slug: str,
    body: PinSignInBody,
    request: Request,
    catalog: Catalog = Depends(account_catalog),
    db: Session = Depends(get_admin_db),
):
    """Sign in with the card number on the patron's record and their PIN,
    where the library lets patrons. A card number that is no patron's and a
    wrong PIN get the same answer; wrong PINs in a row lock the card's PIN
    for a while (services/library_patron_pins.py)."""
    if not catalog.may.pins:
        raise _error(404, "not_found", "This library's catalog doesn't sign in with a PIN.")
    if not _pin_ip_limiter.allow(_client_ip(request), "library_patron_pin"):
        return _rate_limited()
    now = datetime.now(timezone.utc)
    patron = library_patron_pins.patron_for_card(db, catalog.org.organization_id, body.card_number)
    result = library_patron_pins.check(db, patron, body.pin, now)
    if not result.ok:
        db.commit()  # the wrong PIN stays counted
        return _pin_refused(result, now)
    patron.last_signed_in_at = now
    db.commit()
    response = JSONResponse(content={"patron": _patron_out(patron, library_time.today(db, catalog.org.organization_id))})
    response.headers["Cache-Control"] = "no-store"
    set_session_cookie(response, patron, org_slug, via="pin")
    return response


@router.put(_BASE + "/pin", summary="Choose my PIN")
def choose_pin(
    org_slug: str,
    body: PatronPinBody,
    ctx: PatronContext = Depends(current_patron),
    db: Session = Depends(get_admin_db),
):
    """Set the signed-in patron's PIN, where the library lets patrons sign in
    with one. Changing a PIN when signed in with it needs the current one;
    signed in with a link it doesn't, which is how a forgotten PIN is
    replaced. Every other session of theirs ends; this one carries on."""
    if not ctx.may.pins:
        raise _error(404, "not_found", "This library's catalog doesn't sign in with a PIN.")
    problem = library_patron_pins.pin_problem(body.new_pin)
    if problem:
        raise _error(422, "invalid_pin", problem)
    patron = ctx.patron
    now = datetime.now(timezone.utc)
    via = signed_in_with(ctx.payload)
    if patron.pin_hash is not None and via == "pin":
        if not body.current_pin:
            raise _error(422, "current_pin_required", "Enter your current PIN.")
        result = library_patron_pins.check(db, patron, body.current_pin, now)
        if not result.ok:
            db.commit()  # the wrong PIN stays counted
            return _pin_refused(result, now, wrong="That is not your current PIN.")
    library_patron_pins.set_pin(patron, body.new_pin, now)
    db.commit()
    response = JSONResponse(content={"patron": _patron_out(patron, library_time.today(db, ctx.org.organization_id))})
    response.headers["Cache-Control"] = "no-store"
    set_session_cookie(response, patron, org_slug, auth_time=ctx.payload.get("auth_time"), via=via)
    return response


@router.post(_BASE + "/sign-out", summary="Sign out of the library catalog")
def sign_out(
    org_slug: str,
    request: Request,
    catalog: Catalog = Depends(account_catalog),
    db: Session = Depends(get_admin_db),
):
    resolved = resolve_session(db, catalog.org, request.cookies.get(PATRON_SESSION_COOKIE))
    logout_url = None
    if resolved:
        end_sessions(resolved[0])
        db.commit()
        cfg = library_patron_oidc.config(catalog.settings)
        if cfg is not None and signed_in_with(resolved[1]) == "oidc":
            # Out of the sign-in service too, where it offers that.
            logout_url = library_patron_oidc.logout_url(cfg, org_slug)
    response = JSONResponse(content={"signed_out": True, "logout_url": logout_url})
    clear_session_cookie(response, org_slug)
    return response


# =============================================================================
# The library's sign-in service (services/library_patron_oidc.py)
# =============================================================================

def _oidc_cookie_path(org_slug: str) -> str:
    return f"{patron_cookie_path(org_slug)}/oidc"


def _back(org_slug: str, page: str, **query: str) -> RedirectResponse:
    """Back to a page of the catalog's patron pages, after the service."""
    from urllib.parse import urlencode

    url = f"/c/{org_slug}/library/patron/{page}" + (f"?{urlencode(query)}" if query else "")
    response = RedirectResponse(url, status_code=302)
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(library_patron_oidc.FLOW_COOKIE, path=_oidc_cookie_path(org_slug))
    return response


def _service(catalog: Catalog) -> library_patron_oidc.Config:
    cfg = library_patron_oidc.config(catalog.settings)
    if cfg is None:
        raise _error(404, "not_found", "This library's catalog doesn't sign in with another service.")
    return cfg


@router.get(_BASE + "/oidc/start", summary="Off to the library's sign-in service")
def start_sign_in_service(
    org_slug: str,
    request: Request,
    link: bool = False,
    catalog: Catalog = Depends(account_catalog),
    db: Session = Depends(get_admin_db),
):
    """Send the patron to the sign-in service, to sign in with their linked
    account there, or (``link``, signed in already) to link it."""
    cfg = _service(catalog)
    link_patron = None
    if link:
        resolved = resolve_session(db, catalog.org, request.cookies.get(PATRON_SESSION_COOKIE))
        if resolved is None:
            return _back(org_slug, "sign-in", service_error="sign_in_first")
        link_patron = resolved[0].patron_id
    try:
        url, flow = library_patron_oidc.start(cfg, catalog.org.organization_id, org_slug, link_patron=link_patron)
    except library_patron_oidc.SignInRefused as exc:
        logger.warning("Library sign-in service for org %s: %s", catalog.org.organization_id, exc)
        return _back(org_slug, "account" if link else "sign-in", service_error=exc.code)
    response = RedirectResponse(url, status_code=302)
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        key=library_patron_oidc.FLOW_COOKIE, value=flow, httponly=True, secure=_cookie_secure(), samesite="lax",
        max_age=int(library_patron_oidc.FLOW_TTL.total_seconds()), path=_oidc_cookie_path(org_slug),
    )
    return response


@router.get(_BASE + "/oidc/callback", summary="Back from the library's sign-in service")
def finish_sign_in_service(
    org_slug: str,
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    catalog: Catalog = Depends(account_catalog),
    db: Session = Depends(get_admin_db),
):
    """The service's answer: sign the patron in as the patron their account
    there is linked to, or link it to the patron who started from their
    account. Anything wrong sends them back to say so, nothing changed."""
    cfg = _service(catalog)
    oid = catalog.org.organization_id
    if not _oidc_ip_limiter.allow(_client_ip(request), "library_patron_oidc"):
        return _back(org_slug, "sign-in", service_error="busy")
    if error:
        return _back(org_slug, "sign-in", service_error="cancelled" if error == "access_denied" else "refused")
    try:
        signed = library_patron_oidc.finish(
            cfg, oid, org_slug, request.cookies.get(library_patron_oidc.FLOW_COOKIE), state, code,
        )
    except library_patron_oidc.SignInRefused as exc:
        logger.info("Library sign-in service for org %s refused: %s", oid, exc)
        return _back(org_slug, "sign-in", service_error=exc.code)

    if signed.link_patron is not None:
        # Linking: still signed in, as the patron who started.
        resolved = resolve_session(db, catalog.org, request.cookies.get(PATRON_SESSION_COOKIE))
        if resolved is None or resolved[0].patron_id != signed.link_patron:
            return _back(org_slug, "sign-in", service_error="sign_in_first")
        try:
            library_patron_oidc.link(db, resolved[0], cfg.issuer, signed.subject)
        except library_patron_oidc.SignInRefused as exc:
            db.rollback()
            return _back(org_slug, "account", service_error=exc.code)
        db.commit()
        logger.info("Library patron %s in org %s linked an account at the sign-in service", signed.link_patron, oid)
        return _back(org_slug, "account", linked="1")

    patron = library_patron_oidc.patron_for(db, oid, cfg.issuer, signed.subject)
    if patron is None:
        db.commit()
        return _back(org_slug, "sign-in", service_error="not_linked")
    patron.last_signed_in_at = datetime.now(timezone.utc)
    db.commit()
    response = _back(org_slug, "account")
    set_session_cookie(response, patron, org_slug, via="oidc")
    return response


@router.delete(_BASE + "/oidc/identity", summary="Unlink my account at the library's sign-in service")
def unlink_sign_in_service(
    org_slug: str,
    ctx: PatronContext = Depends(current_patron),
    db: Session = Depends(get_admin_db),
):
    """Unlink the signed-in patron's account at the sign-in service: it no
    longer signs them in. Signing in another way still does."""
    identity = library_patron_oidc.identity_of(db, ctx.patron)
    if identity is not None:
        db.delete(identity)
        db.commit()
    return {"linked": False}


# =============================================================================
# Loans
# =============================================================================


def _loan_loads():
    return (
        selectinload(LibraryLoan.item).selectinload(BibItem.holding).selectinload(BibHolding.record),
        selectinload(LibraryLoan.loan_policy).selectinload(LibraryLoanPolicy.fine_policy),
    )


def _record_of(item: BibItem | None) -> BibRecord | None:
    return item.holding.record if item is not None and item.holding is not None else None


def _due_out(loan: LibraryLoan, zone) -> dict:
    """When it is due, in the library's own time: the day, and the time
    only when it isn't the day's close (loans counted in hours)."""
    local = loan.due_at.astimezone(zone)
    at_close = (local.hour, local.minute) == (23, 59)
    return {"due_on": local.date().isoformat(), "due_time": None if at_close else local.strftime("%H:%M")}


def _loan_out(db: Session, ctx: PatronContext, loan: LibraryLoan, *, today: date, now: datetime, zone,
              stopped: bool) -> dict:
    record = _record_of(loan.item)
    problem = None
    if ctx.may.renewals and not stopped:
        problem, _ = library_loans.renewal_problem(db, ctx.org.organization_id, loan, today=today, online=True)
    lost_on = library_lost.lost_on(loan, zone)
    return {
        "loan_id": str(loan.loan_id),
        "title": record.title if record is not None else None,
        "bib_record_id": str(record.bib_record_id) if record is not None and not record.suppressed else None,
        "copy": _copy_label(loan.item),
        "loaned_at": loan.loaned_at.isoformat(),
        "due_at": loan.due_at.isoformat(),
        **_due_out(loan, zone),
        "overdue": library_loans.is_overdue(loan, now),
        # The day it will be counted as lost, if its fine policy says so.
        "lost_on": lost_on.isoformat() if lost_on is not None else None,
        "renewals": loan.renewals,
        # Renewing here: only where the library lets patrons, and nothing
        # stops them. ``renew_problem`` says why a loan can't be.
        "can_renew": ctx.may.renewals and not stopped and problem is None,
        "renew_problem": problem,
    }


def _my_loans(db: Session, ctx: PatronContext):
    return db.query(LibraryLoan).filter(
        LibraryLoan.organization_id == ctx.org.organization_id,
        LibraryLoan.patron_id == ctx.patron.patron_id,
    )


@router.get(_BASE + "/loans", summary="What I have on loan")
def list_my_loans(ctx: PatronContext = Depends(current_patron), db: Session = Depends(get_admin_db)):
    """Open loans, soonest due first. Returned ones are not kept for the
    patron to see. ``renew_problem`` (renewals on) says, of a loan that
    can't be renewed, why not; ``cannot_renew`` why none can, when the
    patron's registration or a block stops them."""
    oid = ctx.org.organization_id
    today, now, zone = library_time.today(db, oid), datetime.now(timezone.utc), library_time.zone(db, oid)
    stopped = _stopped(db, ctx, today, "renew loans") if ctx.may.renewals else None
    loans = (
        _my_loans(db, ctx).filter(LibraryLoan.returned_at.is_(None))
        .options(*_loan_loads()).order_by(LibraryLoan.due_at, LibraryLoan.loan_id).all()
    )
    return {
        "patron": _patron_out(ctx.patron, today),
        "cannot_renew": stopped,
        "loans": [_loan_out(db, ctx, loan, today=today, now=now, zone=zone, stopped=bool(stopped)) for loan in loans],
    }


@router.post(_BASE + "/loans/{loan_id}/renew", summary="Renew one of my loans")
def renew_my_loan(loan_id: UUID, ctx: PatronContext = Depends(current_patron), db: Session = Depends(get_admin_db)):
    """By the rules as they are now, as at the desk: due again by the
    policy, never earlier than before."""
    _offered(ctx.may.renewals, "renewals")
    oid = ctx.org.organization_id
    loan = (
        _my_loans(db, ctx).filter(LibraryLoan.loan_id == loan_id)
        .with_for_update(of=LibraryLoan).options(*_loan_loads()).first()
    )
    if loan is None:
        raise _error(404, "not_found", "Loan not found")
    today, now, zone = library_time.today(db, oid), datetime.now(timezone.utc), library_time.zone(db, oid)
    stopped = _stopped(db, ctx, today, "renew loans")
    if stopped:
        raise _error(409, "cannot_renew", stopped)
    try:
        library_loans.renew(
            db, oid, loan, now=now, today=today, zone=zone, calendar=library_calendar.load(db, oid), online=True,
        )
    except library_loans.LoanRefused as exc:
        raise _error(409, "cannot_renew", str(exc)) from None
    db.commit()
    db.expire_all()
    renewed = _my_loans(db, ctx).filter(LibraryLoan.loan_id == loan_id).options(*_loan_loads()).one()
    return _loan_out(db, ctx, renewed, today=today, now=now, zone=zone, stopped=False)


# =============================================================================
# Charges
# =============================================================================


@router.get(_BASE + "/charges", summary="What I owe the library")
def list_my_charges(ctx: PatronContext = Depends(current_patron), db: Session = Depends(get_admin_db)):
    """Charges with something still owed, oldest first, and the total. They
    are paid at the library, not here. Money the library owes the patron
    back (a lost copy that came back) is given back there too."""
    oid = ctx.org.organization_id
    zone, t = library_time.zone(db, oid), library_fines.terms(db, oid)
    charges = (
        db.query(LibraryCharge)
        .filter(
            LibraryCharge.organization_id == oid,
            LibraryCharge.patron_id == ctx.patron.patron_id,
            LibraryCharge.outstanding > 0,
        )
        .order_by(LibraryCharge.created_at, LibraryCharge.charge_id).all()
    )
    return {
        "currency": t.currency,
        "balance": str(library_fines.money(sum((c.outstanding for c in charges), library_fines.ZERO))),
        "limit": str(t.limit) if t.limit is not None else None,
        "refund_due": str(library_fines.refund_due(db, oid, ctx.patron.patron_id)),
        "charges": [
            {
                "charge_id": str(c.charge_id),
                "kind": c.kind,
                "label": library_fines.KIND_LABELS.get(c.kind, c.kind),
                "description": (
                    library_fines.describe_overdue(c.overdue_units, c.overdue_unit) if c.kind == "overdue"
                    else c.description
                ),
                "title": c.title,
                "copy": c.item_label,
                "charged_on": c.created_at.astimezone(zone).date().isoformat(),
                "amount": str(c.amount),
                "outstanding": str(c.outstanding),
            }
            for c in charges
        ],
    }


# =============================================================================
# Holds
# =============================================================================


def _hold_loads():
    return (
        selectinload(LibraryHold.record),
        selectinload(LibraryHold.item).selectinload(BibItem.holding),
    )


def _hold_status_label(hold: LibraryHold, today: date) -> str:
    if hold.status == "waiting":
        return "Suspended" if library_holds.is_suspended(hold, today) else "Waiting"
    if hold.status == "ready":
        return "Ready to collect"
    if hold.status == "fulfilled":
        return "Checked out to you"
    if hold.status == "expired":
        # Put aside and not collected, or still waiting on its last day.
        return "Not collected in time" if hold.ready_at is not None else "No longer needed"
    return "Cancelled"


def _hold_out(ctx: PatronContext, hold: LibraryHold, *, today: date, positions: dict) -> dict:
    record = hold.record
    shown = record is not None and not record.suppressed
    # Which copy: the one a hold on one copy is for, or the one put aside.
    copy = _copy_label(hold.item) if hold.item_level or hold.status == "ready" else None
    is_open = library_holds.is_open(hold)
    return {
        "hold_id": str(hold.hold_id),
        "status": hold.status,
        "status_label": _hold_status_label(hold, today),
        "title": record.title if record is not None else None,
        "bib_record_id": str(record.bib_record_id) if shown else None,
        "item_level": hold.item_level,
        "copy": copy,
        # Its place among the title's waiting holds, first 1.
        "queue_position": positions.get(hold.hold_id) if hold.status == "waiting" else None,
        # Not put aside for them until this day has passed.
        "suspended": hold.status == "waiting" and library_holds.is_suspended(hold, today),
        "suspended_until": hold.suspended_until.isoformat() if hold.suspended_until else None,
        "expires_on": hold.expires_on.isoformat() if hold.expires_on else None,
        "placed_at": hold.placed_at.isoformat(),
        "pickup_by": hold.pickup_by.isoformat() if hold.status == "ready" and hold.pickup_by else None,
        "closed_at": hold.closed_at.isoformat() if hold.closed_at else None,
        "can_cancel": is_open and ctx.may.holds,
    }


def _my_holds(db: Session, ctx: PatronContext):
    return db.query(LibraryHold).filter(
        LibraryHold.organization_id == ctx.org.organization_id,
        LibraryHold.patron_id == ctx.patron.patron_id,
    )


def _holds_out(db: Session, ctx: PatronContext, holds: list[LibraryHold], today: date) -> list[dict]:
    positions = library_holds.queue_positions(
        db, ctx.org.organization_id, [h.bib_record_id for h in holds if h.status == "waiting"],
    )
    return [_hold_out(ctx, h, today=today, positions=positions) for h in holds]


@router.get(_BASE + "/holds", summary="My holds")
def list_my_holds(ctx: PatronContext = Depends(current_patron), db: Session = Depends(get_admin_db)):
    """Open holds, ready ones first, then as placed; then those closed in the
    last 30 days, the most recent first. ``cannot_hold`` (holds on) says
    why the patron can't place holds now, if they can't."""
    oid = ctx.org.organization_id
    today = library_time.today(db, oid)
    open_ = (
        _my_holds(db, ctx).filter(LibraryHold.status.in_(LIBRARY_HOLD_OPEN_STATUSES)).options(*_hold_loads())
        .order_by((LibraryHold.status == "ready").desc(), LibraryHold.placed_at, LibraryHold.hold_id).all()
    )
    since = datetime.now(timezone.utc) - timedelta(days=CLOSED_HOLDS_DAYS)
    closed = (
        _my_holds(db, ctx)
        .filter(LibraryHold.status.notin_(LIBRARY_HOLD_OPEN_STATUSES), LibraryHold.closed_at >= since)
        .options(*_hold_loads()).order_by(LibraryHold.closed_at.desc(), LibraryHold.hold_id)
        .limit(SHOWN_CLOSED).all()
    )
    return {
        "patron": _patron_out(ctx.patron, today),
        "cannot_hold": _stopped(db, ctx, today, "place holds") if ctx.may.holds else None,
        "pickup_days": library_holds.pickup_days(db, oid),
        "open": _holds_out(db, ctx, open_, today),
        "closed": _holds_out(db, ctx, closed, today),
    }


def _one_hold(db: Session, ctx: PatronContext, hold_id: UUID, today: date) -> dict:
    db.expire_all()
    hold = _my_holds(db, ctx).filter(LibraryHold.hold_id == hold_id).options(*_hold_loads()).one()
    return _holds_out(db, ctx, [hold], today)[0]


@router.post(_BASE + "/holds", status_code=201, summary="Place a hold on a title, or one copy")
def place_my_hold(body: PatronHoldBody, ctx: PatronContext = Depends(current_patron), db: Session = Depends(get_admin_db)):
    """A hold on a title the public catalog shows, filled by the next of its
    shown copies the rules lend the patron; or, with ``item_id``, on that
    copy only. A copy on the shelf is put aside when staff pull it."""
    _offered(ctx.may.holds, "holds")
    oid = ctx.org.organization_id
    today = library_time.today(db, oid)
    record = db.query(BibRecord).filter(
        BibRecord.bib_record_id == body.bib_record_id,
        BibRecord.organization_id == oid,
        BibRecord.suppressed == False,  # noqa: E712
    ).first()
    if record is None:
        raise _error(404, "not_found", "That title isn't in the catalog")
    item = None
    if body.item_id is not None:
        item = (
            db.query(BibItem)
            .join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
            .filter(
                BibItem.item_id == body.item_id,
                BibItem.organization_id == oid,
                BibItem.withdrawn == False,  # noqa: E712
                BibHolding.bib_record_id == record.bib_record_id,
                BibHolding.suppressed == False,  # noqa: E712
            )
            .options(selectinload(BibItem.holding))
            .first()
        )
        if item is None:
            raise _error(404, "not_found", "That copy isn't in the catalog")
    stopped = _stopped(db, ctx, today, "place holds")
    if stopped:
        raise _error(409, "cannot_hold", stopped)
    # Limits and repeats count this patron's holds: one at a time per patron,
    # here and at the desk.
    db.query(LibraryPatron.patron_id).filter(LibraryPatron.patron_id == ctx.patron.patron_id).with_for_update().one()
    try:
        hold = library_holds.place(
            db, oid, ctx.patron, record, item, user_id=None, now=datetime.now(timezone.utc), today=today,
            online=True, expires_on=body.expires_on,
        )
    except library_holds.HoldRefused as exc:
        raise _error(exc.status_code, "cannot_hold" if exc.status_code == 409 else "validation_error", str(exc)) from None
    db.add(hold)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _error(409, "cannot_hold", "You have a hold on this title already.") from None
    return _one_hold(db, ctx, hold.hold_id, today)


@router.post(_BASE + "/holds/{hold_id}/cancel", summary="Cancel one of my holds")
def cancel_my_hold(hold_id: UUID, ctx: PatronContext = Depends(current_patron), db: Session = Depends(get_admin_db)):
    """Cancel an open hold, waiting or ready. A copy put aside for it goes
    to the next hold, or back to the shelf."""
    _offered(ctx.may.holds, "holds")
    oid = ctx.org.organization_id
    hold = (
        _my_holds(db, ctx).filter(LibraryHold.hold_id == hold_id)
        .with_for_update(of=LibraryHold).options(*_hold_loads()).first()
    )
    if hold is None:
        raise _error(404, "not_found", "Hold not found")
    if hold.status == "ready" and hold.item_id is not None:
        db.query(BibItem.item_id).filter(BibItem.item_id == hold.item_id).with_for_update().one()
    now, today = datetime.now(timezone.utc), library_time.today(db, oid)
    try:
        shelving = library_holds.cancel(
            db, oid, hold, reason="Cancelled by the patron", user_id=None, now=now, today=today,
            calendar=library_calendar.load(db, oid), days=library_holds.pickup_days(db, oid),
        )
    except library_holds.HoldRefused as exc:
        raise _error(409, "cannot_cancel", str(exc)) from None
    if shelving is not None:
        shelving.item.updated_at = now
    db.commit()
    return _one_hold(db, ctx, hold_id, today)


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
    _offered(ctx.may.requests, "requests")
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

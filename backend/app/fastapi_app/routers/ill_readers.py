"""Interlibrary loan (Bridge, FastAPI): readers' pages.

Under /api/borrow/{org_slug}, for anyone:

  GET     (nothing)                  the libraries, and what they let readers do
  GET     /search/stream             search every library's catalog
  GET     /search/title              whether a title is in
  POST    /requests                  ask one's library for something
  GET     /requests/{id}             see where it is      its key, or signed in
  POST    /requests/{id}/cancel      not to want it       its key, or signed in
  POST    /requests/{id}/renew       ask for more time    its key, or signed in
  GET     /mine                      what one has asked for          signed in
  GET     /session                   who is signed in
  POST    /session                   sign in, with a library card and its PIN
  DELETE  /session                   sign out
  POST    /links                     be emailed a link to each of one's requests

Access control
--------------
Anonymous and on ``get_admin_db`` (BYPASSRLS) like the rest of what the public
sees, so the gates are in the code, and every query names the organization:

  1. The slug is an active organization's that has Bridge on, and whose
     interlibrary loan has readers' pages on (IllSettings.reader_pages).
     Otherwise 404, as for one that doesn't exist.
  2. A request is shown to whoever has its key (services/ill_links.py, sent as
     X-Request-Key), or is signed in with the card it was asked for with; to
     anyone else it doesn't exist. Not once who it was for is forgotten.
  3. Signing in is by a card and PIN that the reader's own library's system
     says are right (services/ill_readers.py). Staff credentials are never
     read, and a reader's cookie never counts as staff's.

Asking, signing in and searching are limited by caller, and PINs by card too.
State-changing requests are checked for CSRF (middleware/csrf.py), since a
reader's session is an ambient cookie.
"""

from __future__ import annotations

import json
import re
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, Response
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload
from starlette.responses import StreamingResponse

from app.config import get_settings
from app.database import Turn, get_admin_db, get_turn
from app.fastapi_app.routers.ill_requests import _holdings
from app.fastapi_app.routers.ill_search import Key, _Asked, _look, _run, lines
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.ill import IllHoldings
from app.fastapi_app.schemas.ill_readers import (
    ReaderLinks,
    ReaderPages,
    ReaderPlaced,
    ReaderRequestCreate,
    ReaderRequestList,
    ReaderRequestOut,
    ReaderSession,
    ReaderSignIn,
)
from app.models import ILL_CLOSED, IllLibrary, IllRequest, IllSettings, Organization
from app.services import ill_libraries, ill_links, ill_mail, ill_outside, ill_readers, ill_requests, ill_search, library_time
from app.services.ill_libraries import Access
from app.services.ill_readers import DIRECT, OFF, Reader
from app.services.ill_requests import Problem, Work
from app.services.ill_search import FORMATS
from app.services.rate_limiter import RateLimiter

router = APIRouter(tags=["interlibrary loan"])

_BASE = "/api/borrow/{org_slug}"

# By caller. A library's public computers are often one caller, so these are
# for holding off machines, not people.
_search_limit = RateLimiter(max_requests=200, window_seconds=300)
_place_limit = RateLimiter(max_requests=40, window_seconds=900)
_pin_limit = RateLimiter(max_requests=60, window_seconds=900)
_links_limit = RateLimiter(max_requests=20, window_seconds=900)
# By card, so that its PIN can't be guessed from many places; and by address,
# so that an inbox can't be filled.
_card_limit = RateLimiter(max_requests=8, window_seconds=900)
_inbox_limit = RateLimiter(max_requests=3, window_seconds=900)
_inbox_place_limit = RateLimiter(max_requests=15, window_seconds=3600)

LINKS_MESSAGE = ("If you’ve asked for something with that address, an email with a link to it is on its way. "
                 "If none comes, ask your library.")
_WRONG = "That card number and PIN don’t match. Check them and try again."


class Group:
    """The libraries whose readers' pages these are."""

    def __init__(self, org: Organization, settings: IllSettings):
        self.org, self.settings = org, settings
        self.id, self.slug = org.organization_id, org.slug


def _group(org_slug: str, db: Session = Depends(get_admin_db)) -> Group:
    from app.services.discovery_service import get_public_org

    org = get_public_org(db, org_slug, "bridge")
    settings = None if org is None else db.query(IllSettings).filter(
        IllSettings.organization_id == org.organization_id, IllSettings.reader_pages).first()
    if settings is None:
        raise HTTPException(status_code=404, detail="Not found")
    return Group(org, settings)


def _limit(limiter: RateLimiter, who: str, what: str) -> None:
    if not limiter.allow(who, f"ill_{what}"):
        raise HTTPException(status_code=429, detail="That’s been tried too often. Wait a few minutes, then try again.",
                            headers={"Retry-After": "900"})


def _caller(request: Request) -> str:
    from app.fastapi_app.routers.auth import _get_client_ip

    return _get_client_ip(request) or "unknown"


# ---------------------------------------------------------------------------
# Signed in
# ---------------------------------------------------------------------------

def _set_cookie(response: Response, group: Group, reader: Reader, since: int | None = None) -> None:
    _cookie(response, group, ill_readers.seal(group.id, reader, since), ill_readers.IDLE_SECONDS)


def _cookie(response: Response, group: Group, value: str, seconds: int) -> None:
    settings = get_settings()
    response.set_cookie(
        key=ill_readers.COOKIE, value=value, max_age=seconds, httponly=True, samesite="lax",
        secure=not (settings.is_development or settings.is_testing), path=f"/api/borrow/{group.slug}")


def _reader(request: Request, response: Response, group: Group = Depends(_group)) -> Reader | None:
    """Who is signed in, if anyone."""
    response.headers["Cache-Control"] = "no-store"
    found = ill_readers.unseal(group.id, request.cookies.get(ill_readers.COOKIE))
    if found is None:
        return None
    reader, since, again = found
    if again:
        _set_cookie(response, group, reader, since)
    return reader


# ---------------------------------------------------------------------------
# What readers are told
# ---------------------------------------------------------------------------

class _Libraries:
    """How to tell readers of libraries."""

    def __init__(self, db: Session, group: Group, libraries: list[IllLibrary]):
        self.group, self.today = group, library_time.today(db, group.id)
        self.closures = ill_libraries.closures_now(db, group.id, self.today)
        self.targets = ill_readers.card_targets(db, group.id, libraries)

    def out(self, library: IllLibrary) -> dict:
        return {
            "library_id": str(library.library_id), "name": library.name, "city": library.city, "state": library.state,
            "phone": library.phone, "email": library.email, "website": library.website,
            "closed_until": ill_libraries.closed_until(library.library_id, self.today, self.closures),
            "requests": ill_readers.mode(library, self.group.settings) != OFF,
            "checks_cards": library.library_id in self.targets,
        }


def _may(request: IllRequest, settings: IllSettings) -> list[str]:
    out = []
    if request.status in ill_readers.CANCELLABLE:
        out.append("cancel")
    if request.status == "received" and request.lender_id is not None and request.renewal != "asked" \
            and request.renewals < ill_requests.max_renewals(request, settings):
        out.append("renew")
    return out


def _requests(db: Session, group: Group, requests: list[IllRequest]) -> list[dict]:
    libraries = _Libraries(db, group, [r.borrower for r in requests])
    return [{
        "request_id": str(r.request_id), "number": r.number, "status": r.status, "title": r.title, "author": r.author,
        "format_label": FORMATS.get(r.format, r.format), "year": r.year, "library": libraries.out(r.borrower),
        "lender": r.lender.name if r.lender is not None and r.status not in ("asking", "cancelled") else None,
        "needed_by": r.needed_by, "due_on": r.due_on,
        "overdue": r.due_on is not None and r.status == "received" and r.due_on < libraries.today,
        "collected": r.collected_at is not None, "renewal": r.renewal if r.status == "received" else None,
        "asked_at": r.created_at, "closed_at": r.closed_at, "may": _may(r, group.settings),
    } for r in requests]


@router.get(_BASE, response_model=ReaderPages, summary="The libraries, for readers")
def about(group: Group = Depends(_group), db: Session = Depends(get_admin_db)):
    libraries = db.query(IllLibrary).filter(IllLibrary.organization_id == group.id, IllLibrary.is_active, ~IllLibrary.outside).order_by(
        func.lower(IllLibrary.name)).all()
    tell = _Libraries(db, group, libraries)
    return {"name": group.org.name, "note": group.settings.reader_note, "libraries": [tell.out(x) for x in libraries]}


def _searching(request: Request, group: Group = Depends(_group)) -> Group:
    _limit(_search_limit, _caller(request), "search")
    return group


@router.get(_BASE + "/search/stream", summary="Search every library's catalog, hearing from each as it answers",
            response_class=StreamingResponse,
            responses={200: {"content": {"application/x-ndjson": {}}, "description": "A line of JSON per answer"}})
async def search(
    asked: _Asked = Depends(), group: Group = Depends(_searching), db: Session = Depends(get_admin_db),
    turn: Turn = Depends(get_turn),
):
    found = await _run(group.id, asked, db, turn)

    async def for_readers():
        async for said in found:
            # What went wrong with a library's system is for staff to know.
            yield {**said, "catalogs": [{**c, "message": None} for c in said["catalogs"]]}

    return lines(for_readers())


@router.get(_BASE + "/search/title", response_model=IllHoldings, summary="Whether a title in the shared catalog is in")
async def search_title(
    key: str = Key, group: Group = Depends(_searching), db: Session = Depends(get_admin_db),
    turn: Turn = Depends(get_turn),
):
    return await _look(group.id, key, db, turn)


# ---------------------------------------------------------------------------
# Asking
# ---------------------------------------------------------------------------

_LINK = re.compile(r"://|\bwww\.", re.IGNORECASE)


def _library(db: Session, group: Group, library_id: UUID) -> IllLibrary:
    found = ill_libraries.library(db, group.id, library_id)
    if found is None or not found.is_active or found.outside:
        raise HTTPException(status_code=404, detail="That library isn’t one of these")
    return found


@router.post(_BASE + "/requests", status_code=201, response_model=ReaderPlaced, summary="Ask your library for something")
def place(
    body: ReaderRequestCreate, request: Request, background: BackgroundTasks, group: Group = Depends(_group),
    reader: Reader | None = Depends(_reader), db: Session = Depends(get_admin_db),
):
    _limit(_place_limit, _caller(request), "place")
    library = _library(db, group, body.library_id)
    if ill_readers.mode(library, group.settings) == OFF:
        raise HTTPException(status_code=409, detail=f"{library.name} doesn’t take requests here. Ask its staff.")
    if body.needed_by is not None and body.needed_by < library_time.today(db, group.id):
        raise HTTPException(status_code=422, detail="The day you need it by has passed")

    if reader is not None and reader.library_id == library.library_id:
        who, checked = Reader(library.library_id, reader.card, reader.name or body.name, body.email or reader.email,
                              body.phone or reader.phone), True
    else:
        if not body.card or not body.name:
            raise HTTPException(status_code=422, detail="Give your name and library card number")
        who, checked = Reader(library.library_id, body.card, body.name, body.email, body.phone), False
        target = ill_readers.card_targets(db, group.id, [library]).get(library.library_id)
        if target is not None:
            if not body.pin:
                raise HTTPException(status_code=422, detail="Give your library card’s PIN or password")
            who, checked = _check(db, group, request, target, who, body.pin)
            if not checked and who is None:
                raise HTTPException(status_code=422, detail=_WRONG)
    if not who.email and not who.phone:
        raise HTTPException(status_code=422, detail="Give an email address or phone number, so that you can be told when it comes")
    if not checked:
        # Nobody knows who wrote this, and it will be emailed.
        if any(_LINK.search(text) for text in (body.title, body.author or "", who.name or "")):
            raise HTTPException(status_code=422, detail="Give the title and author, and your name, without web addresses")
        if who.email:
            _limit(_inbox_place_limit, f"{group.id}:{who.email.lower()}", "place_inbox")

    # Only staff ask libraries outside the group.
    outside = {x for (x,) in db.query(IllLibrary.library_id).filter(IllLibrary.organization_id == group.id, IllLibrary.outside)}
    lenders = [x for x in _holdings(body.lenders) if x.library_id not in outside]
    # Not what their own library has in, nor what no other has.
    sendable = any(x.library_id != library.library_id for x in lenders) and not any(
        x.library_id == library.library_id and x.status == "available" for x in lenders)
    work = Work(db, group.id, as_reader=True)
    try:
        # One at a time, so that two at once can't be one too many.
        settings = ill_requests.settings_of(db, group.id, lock=True)
        library = _library(db, group, body.library_id)
        ill_readers.check_room(db, group.id, library, who.card, who.email, body.title, settings)
        made = work.place(
            library,
            {**body.model_dump(include={"title", "author", "format", "publisher", "year", "edition", "isbns", "oclc", "lccn",
                                        "needed_by"}),
             # For their library, not the one lending it: it may say who they are.
             "staff_note": body.note,
             "patron_name": who.name, "patron_barcode": who.card, "patron_email": who.email, "patron_phone": who.phone,
             "placed_by": "patron", "reader_checked": checked},
            lenders, review=not (checked and sendable and ill_readers.mode(library, settings) == DIRECT))
    except Problem as problem:
        db.rollback()
        raise HTTPException(status_code=problem.status, detail=problem.message) from None
    db.refresh(made)
    out = {"request": _requests(db, group, [made])[0], "key": ill_links.key_of(made.request_id),
           "emailed": any(m.to == made.patron_email for m in work.mail)}
    db.commit()
    _afterwards(group, work, made, background)
    return out


def _afterwards(group: Group, work: Work, request: IllRequest, background: BackgroundTasks) -> None:
    if work.mail:
        background.add_task(ill_mail.send, work.mail)
    if work.telling:
        background.add_task(ill_outside.deliver_soon, group.id, request.request_id)


def _check(db: Session, group: Group, request: Request, target, who: Reader, pin: str) -> tuple[Reader | None, bool]:
    """Ask a reader's library's system about them: who it says they are, and
    whether it vouches for them. Nobody, if it says they aren't who they say.
    If it doesn't answer, or say about the PIN, they are who they say they are,
    and not vouched for."""
    _limit(_pin_limit, _caller(request), "pin")
    _limit(_card_limit, f"{group.id}:{who.library_id}:{who.card.lower()}", "card")
    # It may take seconds, and others want the database.
    db.commit()
    person = ill_readers.check(target, who.card, pin)
    if person is None:
        return who, False
    if not person.valid or person.pin_ok is False:
        return None, False
    if person.blocked:
        raise HTTPException(status_code=409, detail="Your library says your card can’t be used to borrow now. Ask them why.")
    return Reader(who.library_id, who.card, person.name or who.name, who.email or person.email,
                  who.phone or person.phone), ill_readers.known(person)


# ---------------------------------------------------------------------------
# What they have asked for
# ---------------------------------------------------------------------------

def _find(db: Session, group: Group, request_id: UUID, key: str | None, reader: Reader | None, *, lock: bool = False) -> IllRequest:
    found = None
    by_key = ill_links.is_key(request_id, key)
    if by_key or reader is not None:
        query = db.query(IllRequest).filter(IllRequest.organization_id == group.id, IllRequest.request_id == request_id)
        if lock:
            query = query.with_for_update(of=IllRequest).populate_existing()
        found = query.first()
    if found is None or not ill_readers.is_remembered(found) or not (by_key or ill_readers.is_theirs(found, reader)):
        raise HTTPException(status_code=404, detail="That request isn’t here. It may be over, or the link may be wrong.")
    return found


_KEY = Header(None, alias="X-Request-Key", max_length=100, description="The request's key, from the link to it")


@router.get(_BASE + "/requests/{request_id}", response_model=ReaderRequestOut, summary="Where your request is")
def get_request(
    request_id: UUID, key: str | None = _KEY, group: Group = Depends(_group), reader: Reader | None = Depends(_reader),
    db: Session = Depends(get_admin_db),
):
    return _requests(db, group, [_find(db, group, request_id, key, reader)])[0]


def _do(db: Session, group: Group, request: IllRequest, action: str, background: BackgroundTasks) -> dict:
    work = Work(db, group.id, as_reader=True)
    try:
        # For the reader's library, as its staff would.
        work.do(request, action, Access(works_for={request.borrower_id}), {})
    except Problem as problem:
        db.rollback()
        raise HTTPException(status_code=problem.status, detail=problem.message) from None
    db.flush()
    db.refresh(request)
    out = _requests(db, group, [request])[0]
    db.commit()
    _afterwards(group, work, request, background)
    return out


@router.post(_BASE + "/requests/{request_id}/cancel", response_model=ReaderRequestOut, summary="Cancel your request")
def cancel(
    request_id: UUID, background: BackgroundTasks, key: str | None = _KEY, group: Group = Depends(_group),
    reader: Reader | None = Depends(_reader), db: Session = Depends(get_admin_db),
):
    found = _find(db, group, request_id, key, reader, lock=True)
    if found.status not in ill_readers.CANCELLABLE:
        raise HTTPException(status_code=409, detail="It’s over already" if found.status in ILL_CLOSED
                            else "It’s too late to cancel it here: a library is sending it. Tell your library.")
    return _do(db, group, found, "cancel", background)


@router.post(_BASE + "/requests/{request_id}/renew", response_model=ReaderRequestOut, summary="Ask to keep something for longer")
def renew(
    request_id: UUID, background: BackgroundTasks, key: str | None = _KEY, group: Group = Depends(_group),
    reader: Reader | None = Depends(_reader), db: Session = Depends(get_admin_db),
):
    return _do(db, group, _find(db, group, request_id, key, reader, lock=True), "ask_renewal", background)


@router.get(_BASE + "/mine", response_model=ReaderRequestList, summary="What you have asked for")
def mine(group: Group = Depends(_group), reader: Reader | None = Depends(_reader), db: Session = Depends(get_admin_db)):
    if reader is None:
        raise HTTPException(status_code=401, detail="Sign in to see what you’ve asked for")
    found = db.query(IllRequest).options(selectinload(IllRequest.borrower), selectinload(IllRequest.lender)).filter(
        *ill_readers.of_card(group.id, reader.library_id, reader.card),
    ).order_by(IllRequest.status.in_(ILL_CLOSED), IllRequest.created_at.desc(), IllRequest.number.desc()).limit(200).all()
    return {"items": _requests(db, group, found)}


@router.post(_BASE + "/links", response_model=MessageResponse, summary="Be emailed links to what you have asked for")
def links(
    body: ReaderLinks, request: Request, background: BackgroundTasks, group: Group = Depends(_group),
    db: Session = Depends(get_admin_db),
):
    email = body.email.lower()
    # Whether or not there is anything, so that being refused says nothing.
    _limit(_links_limit, _caller(request), "links")
    _limit(_inbox_limit, f"{group.id}:{email}", "links_inbox")
    found = db.query(IllRequest).options(selectinload(IllRequest.borrower)).filter(
        IllRequest.organization_id == group.id, func.lower(IllRequest.patron_email) == email,
        IllRequest.status.notin_(ILL_CLOSED)).order_by(IllRequest.created_at.desc(), IllRequest.number.desc()).limit(50).all()
    if found:
        background.add_task(ill_mail.send, [ill_mail.with_links(found[0].patron_email, found, group.slug)])
    return {"message": LINKS_MESSAGE}


# ---------------------------------------------------------------------------
# Signing in
# ---------------------------------------------------------------------------

def _session(db: Session, group: Group, reader: Reader | None) -> dict:
    library = None if reader is None else ill_libraries.library(db, group.id, reader.library_id)
    if library is None or not library.is_active:
        return {"reader": None}
    return {"reader": {"library_id": str(library.library_id), "library": library.name, "card": reader.card,
                       "name": reader.name, "email": reader.email, "phone": reader.phone}}


@router.get(_BASE + "/session", response_model=ReaderSession, summary="Who is signed in")
def get_session(group: Group = Depends(_group), reader: Reader | None = Depends(_reader), db: Session = Depends(get_admin_db)):
    return _session(db, group, reader)


@router.post(_BASE + "/session", response_model=ReaderSession, summary="Sign in with your library card")
def sign_in(
    body: ReaderSignIn, request: Request, response: Response, group: Group = Depends(_group), db: Session = Depends(get_admin_db),
):
    response.headers["Cache-Control"] = "no-store"
    library = _library(db, group, body.library_id)
    target = ill_readers.card_targets(db, group.id, [library]).get(library.library_id)
    if target is None:
        raise HTTPException(status_code=422, detail=f"You can’t sign in with a card from {library.name}. "
                                                    "Use the link in the email you were sent.")
    _limit(_pin_limit, _caller(request), "pin")
    _limit(_card_limit, f"{group.id}:{library.library_id}:{body.card.lower()}", "card")
    db.commit()
    person = ill_readers.check(target, body.card, body.pin)
    if person is None:
        raise HTTPException(status_code=503, detail="Your library’s system isn’t answering. Try again later.")
    if not ill_readers.known(person):
        raise HTTPException(status_code=422, detail=_WRONG)
    # One whose card is blocked can still see what they have.
    reader = Reader(body.library_id, body.card, person.name, person.email, person.phone)
    _set_cookie(response, group, reader)
    return _session(db, group, reader)


@router.delete(_BASE + "/session", response_model=ReaderSession, summary="Sign out")
def sign_out(response: Response, group: Group = Depends(_group)):
    _cookie(response, group, "", 0)
    return {"reader": None}

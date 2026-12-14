"""Interlibrary loan (Library, FastAPI): its requests.

Under /api/organizations/{org_id}/ill:

  GET     /requests                    those of your libraries     ill.view
  POST    /requests                    ask to borrow something     ill.request
  GET     /requests/counts             how many, of what           ill.view
  GET     /requests/{id}                                           ill.view
  PATCH   /requests/{id}                                           ill.request
  POST    /requests/{id}/read          you have read its messages  ill.view
  POST    /requests/{id}/{action}      do something to it          ill.request
  POST    /route                       who would be asked          ill.request
  GET     /libraries/{id}/lenders      whom it prefers, or blocks  ill.view
  PUT     /libraries/{id}/lenders      ill.manage, or its manager
  GET     /settings                                                ill.view
  PATCH   /settings                                                ill.manage

Someone sees and does only what is for the libraries they work for, unless
they run interlibrary loan (services/ill_libraries.py Access). Who a request is
for is told only to the borrowing library's own staff: not to the library
lending it, nor to those who run interlibrary loan. What can be done when:
services/ill_requests.py ACTIONS.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.ill_requests import (
    IllAction,
    IllActionName,
    IllCounts,
    IllLenderIn,
    IllPreferences,
    IllPreferencesSet,
    IllRequestCreate,
    IllRequestList,
    IllRequestOut,
    IllRequestUpdate,
    IllRoute,
    IllRouteIn,
    IllSettingsOut,
    IllSettingsUpdate,
    IllStatus,
)
from app.models import (
    ILL_CLOSED,
    IllAttempt,
    IllEvent,
    IllLibrary,
    IllMessage,
    IllRequest,
    User,
)
from app.permissions import Permission
from app.services import ill_libraries, ill_links, ill_mail, ill_outside, ill_requests, ill_routing, library_time
from app.services.ill_libraries import Access
from app.services.ill_requests import BORROWER, LENDER, READER_FIELDS, Problem, Work
from app.services.ill_search import FORMATS
from app.services.public_cache import invalidate_org_cache_by_id

router = APIRouter(tags=["interlibrary loan"])

_BASE = "/api/organizations/{org_id}/ill"
_VIEW = require_app_permission("library", Permission.ILL_VIEW)
_REQUEST = require_app_permission("library", Permission.ILL_REQUEST)
_MANAGE = require_app_permission("library", Permission.ILL_MANAGE)

# What the library lending something is told of what was done: by itself, or by both.
_LENDERS_OWN = ("asked", "will_send", "cannot", "changed")
_SHARED = ("shipped", "received", "returned", "done", "renewal_asked", "renewed", "renewal_refused", "lost",
           "cancelled", "undone", "not_told", "noted")


def _http(problem: Problem) -> HTTPException:
    return HTTPException(status_code=problem.status, detail=problem.message)


def _library(db: Session, org_id: UUID, library_id: UUID) -> IllLibrary:
    found = ill_libraries.library(db, org_id, library_id)
    if found is None:
        raise HTTPException(status_code=404, detail="That library isn't in the directory")
    return found


def _find(db: Session, org_id: UUID, request_id: UUID, access: Access, *, lock: bool = False) -> IllRequest:
    found = ill_requests.find(db, org_id, request_id, access, lock=lock)
    if found is None:
        raise HTTPException(status_code=404, detail="That request isn't one of your libraries'")
    return found


def _name(library: IllLibrary | None) -> dict | None:
    return None if library is None else {
        "library_id": str(library.library_id), "name": library.name, "code": library.code}


def _holdings(lenders: list[IllLenderIn]) -> list[ill_routing.Holding]:
    return [ill_routing.Holding(x.library_id, x.status, x.call_number, x.location) for x in lenders]


def _unread(db: Session, ids: list[uuid.UUID], side: str) -> set[uuid.UUID]:
    if not ids:
        return set()
    return {r for (r,) in db.query(IllRequest.request_id).filter(
        IllRequest.request_id.in_(ids), ill_requests.unread_by(side))}


def _rows(db: Session, org_id: UUID, requests: list[IllRequest], access: Access) -> list[dict]:
    today = library_time.today(db, org_id)
    ids = [r.request_id for r in requests]
    unread = {side: _unread(db, ids, side) for side in (BORROWER, LENDER)}
    waiting = {side: {i for (i,) in db.query(IllRequest.request_id).filter(
        IllRequest.request_id.in_(ids), ill_requests.needs(side, today))} if ids else set() for side in (BORROWER, LENDER)}
    asked = {
        (a.request_id, a.library_id): a
        for a in db.query(IllAttempt).filter(IllAttempt.request_id.in_(ids), IllAttempt.status.in_(("asked", "yes")))
    } if ids else {}
    out = []
    for r in requests:
        mine = ill_requests.sides(r, access)
        # What is unread by those who work for neither library isn't theirs to read.
        working = {side for side, library_id in ((BORROWER, r.borrower_id), (LENDER, r.lender_id))
                   if library_id in access.works_for}
        attempt = asked.get((r.request_id, r.lender_id))
        readers = access.may_see_readers_of(r.borrower_id)
        out.append({
            "request_id": str(r.request_id), "number": r.number, "status": r.status, "title": r.title,
            "author": r.author, "format": r.format, "format_label": FORMATS.get(r.format, r.format), "year": r.year,
            "borrower": _name(r.borrower), "lender": _name(r.lender),
            "patron_name": r.patron_name if readers else None, "sees_reader": readers, "placed_by": r.placed_by,
            "reader_checked": r.reader_checked, "needed_by": r.needed_by,
            "respond_by": attempt.respond_by if attempt is not None and attempt.status == "asked" else None,
            "due_on": r.due_on,
            "overdue": r.due_on is not None and r.status in ("shipped", "received") and r.due_on < today,
            "call_number": (attempt.call_number if attempt else None) or r.call_number,
            "location": attempt.location if attempt else None, "renewal": r.renewal,
            "unread": any(r.request_id in unread[side] for side in working),
            "sides": sorted(mine), "to_do": sorted(side for side in mine if r.request_id in waiting[side]),
            "created_at": r.created_at, "updated_at": r.updated_at,
        })
    return out


def _out(db: Session, org_id: UUID, request: IllRequest, access: Access) -> dict:
    settings = ill_requests.settings_of(db, org_id)
    mine = ill_requests.sides(request, access)
    borrowing = BORROWER in mine
    # Who it is for: told to its own staff, not to everyone who acts for it.
    readers = access.may_see_readers_of(request.borrower_id)
    may = ill_requests.may(db, request, access, settings)
    today = library_time.today(db, org_id)

    attempts = db.query(IllAttempt).options(selectinload(IllAttempt.library)).filter(
        IllAttempt.request_id == request.request_id).order_by(IllAttempt.position).all()
    own = next((a for a in attempts if a.library_id == request.lender_id), None)
    events = db.query(IllEvent, IllLibrary.name, User).outerjoin(
        IllLibrary, IllLibrary.library_id == IllEvent.library_id).outerjoin(
        User, User.user_id == IllEvent.user_id).filter(
        IllEvent.request_id == request.request_id).order_by(IllEvent.at).all()
    messages = db.query(IllMessage, IllLibrary.name, User).outerjoin(
        IllLibrary, IllLibrary.library_id == IllMessage.library_id).outerjoin(
        User, User.user_id == IllMessage.user_id).filter(
        IllMessage.request_id == request.request_id).order_by(IllMessage.at).all()
    if not borrowing:
        since = own.asked_at if own is not None else None
        attempts = [own] if own is not None else []
        events = [row for row in events if since is not None and row[0].at >= since and (
            row[0].what in _SHARED or (row[0].what in _LENDERS_OWN and row[0].library_id == request.lender_id))]
        messages = [row for row in messages if row[0].lender_id == request.lender_id]

    def who(user: User | None, library_id: UUID | None) -> str | None:
        if user is None or not access.may_act_for(library_id):
            return None
        return user.display_name or user.email

    usual = None
    if "ship" in may:
        usual = today + timedelta(days=request.lender.loan_days or settings.loan_days)
    elif "renew" in may:
        usual = ill_requests.renewed_until(request, settings, today)
    return {
        **_rows(db, org_id, [request], access)[0],
        "publisher": request.publisher, "edition": request.edition, "isbns": request.isbns or [],
        "oclc": request.oclc, "lccn": request.lccn, "note": request.note, "item_barcode": request.item_barcode,
        "renewals": request.renewals, "collected_at": request.collected_at, "shipped_at": request.shipped_at,
        "received_at": request.received_at, "returned_at": request.returned_at, "closed_at": request.closed_at,
        **{name: getattr(request, name) if readers else None for name in READER_FIELDS},
        "attempts": [{
            "library": _name(a.library), "status": a.status, "call_number": a.call_number, "location": a.location,
            "asked_at": a.asked_at, "respond_by": a.respond_by, "answered_at": a.answered_at, "reason": a.reason,
            "note": a.note,
        } for a in attempts],
        "events": [{
            "at": e.at, "what": e.what, "library": name, "who": who(user, e.library_id),
            "detail": e.detail or {},
        } for e, name, user in events],
        "messages": [{
            "message_id": str(m.message_id), "at": m.at, "library": name, "who": who(user, m.library_id),
            "side": BORROWER if m.library_id == request.borrower_id else LENDER if m.library_id else None,
            "body": m.body,
        } for m, name, user in messages],
        "usual_due_on": usual, "outside": ill_outside.about(db, request, borrowing), "may": may,
    }


def _saved(db: Session, org_id: UUID, work: Work, request: IllRequest, access: Access, background: BackgroundTasks) -> dict:
    """What a request has become, saved; its email sent once that is said."""
    db.flush()
    db.refresh(request)
    out, request_id = _out(db, org_id, request, access), request.request_id
    db.commit()
    if work.mail:
        background.add_task(ill_mail.send, work.mail)
    if work.telling:
        background.add_task(ill_outside.deliver_soon, org_id, request_id)
    return out


# ---------------------------------------------------------------------------
# Finding them
# ---------------------------------------------------------------------------

def _of_my_libraries(access: Access, side: str, library_id: UUID | None) -> list:
    """Filters: the requests one side of which is a library someone acts for."""
    column = IllRequest.borrower_id if side == BORROWER else IllRequest.lender_id
    if library_id is not None:
        if not access.may_act_for(library_id):
            raise HTTPException(status_code=403, detail="That library isn't one of yours")
        return [column == library_id]
    if access.everything:
        return [column.isnot(None)]
    return [column.in_(access.works_for)]


_NUMBER = re.compile(r"(?:ill)?[\s#-]*(\d{1,9})", re.IGNORECASE)


@router.get(_BASE + "/requests", response_model=IllRequestList, summary="Your libraries' requests")
def list_requests(
    org_id: UUID,
    side: Literal["borrowing", "lending"] = Query(..., description="What they borrow, or what they lend"),
    library: UUID | None = Query(None, description="Only this library's"),
    show: Literal["todo", "open", "closed", "all"] = Query("open", description="todo: those waiting for your library"),
    status: list[IllStatus] = Query([], description="Only these, whatever else is asked for"),
    q: str = Query("", max_length=300, description="Its number, title or author; or who it is for, at your own libraries"),
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    access = ill_libraries.access(db, org_id, auth.user_id)
    which = BORROWER if side == "borrowing" else LENDER
    query = db.query(IllRequest).filter(
        IllRequest.organization_id == org_id, *_of_my_libraries(access, which, library))
    if status:
        query = query.filter(IllRequest.status.in_(status))
    elif show == "todo":
        query = query.filter(ill_requests.needs(which, library_time.today(db, org_id)))
    elif show != "all":
        query = query.filter(IllRequest.status.in_(ILL_CLOSED) if show == "closed"
                             else IllRequest.status.notin_(ILL_CLOSED))
    q = q.strip()
    if q:
        number = _NUMBER.fullmatch(q)
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        found = [IllRequest.title.ilike(like), IllRequest.author.ilike(like), IllRequest.item_barcode == q]
        if which == BORROWER and access.works_for:
            # Who it is for, only of those whose reader they may see (Access.may_see_readers_of).
            found.append(and_(IllRequest.borrower_id.in_(access.works_for),
                              or_(IllRequest.patron_name.ilike(like), IllRequest.patron_barcode == q)))
        if number:
            found.append(IllRequest.number == int(number.group(1)))
        query = query.filter(or_(*found))
    total = query.count()
    rows = query.options(selectinload(IllRequest.borrower), selectinload(IllRequest.lender)).order_by(
        IllRequest.created_at.desc(), IllRequest.number.desc()).offset(offset).limit(limit).all()
    return {"items": _rows(db, org_id, rows, access), "total": total}


@router.get(_BASE + "/requests/counts", response_model=IllCounts, summary="How many requests your libraries have")
def count_requests(
    org_id: UUID, library: UUID | None = Query(None), auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    access = ill_libraries.access(db, org_id, auth.user_id)
    today = library_time.today(db, org_id)

    def side(which: str) -> dict:
        mine = [IllRequest.organization_id == org_id, *_of_my_libraries(access, which, library)]
        return {
            "todo": db.query(func.count()).select_from(IllRequest).filter(
                *mine, ill_requests.needs(which, today)).scalar(),
            "by_status": dict(db.query(IllRequest.status, func.count()).filter(*mine).group_by(IllRequest.status).all()),
        }

    return {"borrowing": side(BORROWER), "lending": side(LENDER)}


@router.get(_BASE + "/requests/{request_id}", response_model=IllRequestOut, summary="One request")
def get_request(org_id: UUID, request_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    access = ill_libraries.access(db, org_id, auth.user_id)
    out = _out(db, org_id, _find(db, org_id, request_id, access), access)
    # The group's settings may have been made.
    db.commit()
    return out


# ---------------------------------------------------------------------------
# Doing things to them
# ---------------------------------------------------------------------------

def _not_past(db: Session, org_id: UUID, day, what: str) -> None:
    if day is not None and day < library_time.today(db, org_id):
        raise HTTPException(status_code=422, detail=f"The day {what} has passed")


@router.post(_BASE + "/requests", status_code=201, response_model=IllRequestOut, summary="Ask to borrow something")
def create_request(
    org_id: UUID, body: IllRequestCreate, background: BackgroundTasks, auth: AuthContext = Depends(_REQUEST),
    db: Session = Depends(get_db),
):
    access = ill_libraries.access(db, org_id, auth.user_id)
    borrower = _library(db, org_id, body.borrower_id)
    if not access.may_act_for(borrower.library_id):
        raise HTTPException(status_code=403, detail="That library isn't one of yours")
    _not_past(db, org_id, body.needed_by, "it is needed by")
    work = Work(db, org_id, auth.user_id)
    try:
        request = work.place(borrower, body.model_dump(exclude={"borrower_id", "lenders", "keep_order"}),
                             _holdings(body.lenders), keep_order=body.keep_order)
    except Problem as problem:
        db.rollback()
        raise _http(problem) from None
    return _saved(db, org_id, work, request, access, background)


@router.patch(_BASE + "/requests/{request_id}", response_model=IllRequestOut, summary="Change what a request says")
def update_request(
    org_id: UUID, request_id: UUID, body: IllRequestUpdate, background: BackgroundTasks,
    auth: AuthContext = Depends(_REQUEST), db: Session = Depends(get_db),
):
    access = ill_libraries.access(db, org_id, auth.user_id)
    request = _find(db, org_id, request_id, access, lock=True)
    fields = body.model_dump(exclude_unset=True)
    if fields.get("needed_by") != request.needed_by:
        _not_past(db, org_id, fields.get("needed_by"), "it is needed by")
    work = Work(db, org_id, auth.user_id)
    try:
        work.change(request, access, fields)
    except Problem as problem:
        db.rollback()
        raise _http(problem) from None
    return _saved(db, org_id, work, request, access, background)


@router.post(_BASE + "/requests/{request_id}/read", response_model=MessageResponse,
             summary="Say you have read a request's messages")
def read_messages(org_id: UUID, request_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    access = ill_libraries.access(db, org_id, auth.user_id)
    request = _find(db, org_id, request_id, access, lock=True)
    work = Work(db, org_id, auth.user_id)
    # Those who run interlibrary loan may look without either library having.
    for side, library_id in ((BORROWER, request.borrower_id), (LENDER, request.lender_id)):
        if library_id in access.works_for:
            work.read(request, side)
    db.commit()
    return {"message": "Read"}


@router.post(_BASE + "/requests/{request_id}/{action}", response_model=IllRequestOut, summary="Do something to a request")
def act(
    org_id: UUID, request_id: UUID, action: IllActionName, background: BackgroundTasks, body: IllAction = IllAction(),
    auth: AuthContext = Depends(_REQUEST), db: Session = Depends(get_db),
):
    access = ill_libraries.access(db, org_id, auth.user_id)
    request = _find(db, org_id, request_id, access, lock=True)
    if (body.status is not None and body.status != request.status) or (
            body.lender_id is not None and body.lender_id != request.lender_id):
        raise HTTPException(status_code=409, detail="This request has changed since you opened it. Look again first")
    if action == "message" and not body.note:
        raise HTTPException(status_code=422, detail="Write the message")
    if action == "lenders" and body.lenders is None:
        raise HTTPException(status_code=422, detail="Say which libraries to ask")
    _not_past(db, org_id, body.due_on, "it is due back")
    work = Work(db, org_id, auth.user_id)
    given = {**body.model_dump(), "lenders": _holdings(body.lenders or [])}
    try:
        work.do(request, action, access, given)
    except Problem as problem:
        db.rollback()
        raise _http(problem) from None
    return _saved(db, org_id, work, request, access, background)


# ---------------------------------------------------------------------------
# Who is asked
# ---------------------------------------------------------------------------

@router.post(_BASE + "/route", response_model=IllRoute, summary="Which libraries would be asked, in order")
def route(org_id: UUID, body: IllRouteIn, auth: AuthContext = Depends(_REQUEST), db: Session = Depends(get_db)):
    access = ill_libraries.access(db, org_id, auth.user_id)
    if not access.may_act_for(_library(db, org_id, body.borrower_id).library_id):
        raise HTTPException(status_code=403, detail="That library isn't one of yours")
    try:
        to_ask, not_to = ill_routing.choose(
            db, org_id, body.borrower_id, body.format, _holdings(body.lenders), ill_requests.settings_of(db, org_id))
    except ill_routing.UnknownLibrary as error:
        raise HTTPException(status_code=422, detail=str(error)) from None

    def out(c: ill_routing.Choice) -> dict:
        return {**_name(c.library), "status": c.holding.status, "call_number": c.holding.call_number,
                "location": c.holding.location, "preferred": c.preferred, "closed_until": c.closed_until, "why": c.why}

    answer = {"lenders": [out(c) for c in to_ask], "left_out": [out(c) for c in not_to]}
    db.commit()
    return answer


def _preferences(db: Session, org_id: UUID, library_id: UUID, access: Access) -> dict:
    preferred, blocked = ill_routing.preferences(db, org_id, library_id)
    named = {lib.library_id: _name(lib) for lib in db.query(IllLibrary).filter(
        IllLibrary.organization_id == org_id, IllLibrary.library_id.in_([*preferred, *blocked]))}
    return {
        "preferred": [named[x] for x in preferred],
        "blocked": sorted((named[x] for x in blocked), key=lambda x: x["name"].lower()),
        "may_edit": access.may_change(library_id),
    }


@router.get(_BASE + "/libraries/{library_id}/lenders", response_model=IllPreferences,
            summary="Whom a library would rather ask, or not ask")
def get_preferences(org_id: UUID, library_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    access = ill_libraries.access(db, org_id, auth.user_id)
    _library(db, org_id, library_id)
    if not access.may_act_for(library_id):
        raise HTTPException(status_code=403, detail="That library isn't one of yours")
    return _preferences(db, org_id, library_id, access)


@router.put(_BASE + "/libraries/{library_id}/lenders", response_model=IllPreferences,
            summary="Say whom a library would rather ask, or not ask")
def set_preferences(
    org_id: UUID, library_id: UUID, body: IllPreferencesSet, auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    access = ill_libraries.access(db, org_id, auth.user_id)
    # Locked: two people saving it at once would each add theirs.
    library = db.query(IllLibrary).filter(
        IllLibrary.organization_id == org_id, IllLibrary.library_id == library_id).with_for_update().first()
    if library is None:
        raise HTTPException(status_code=404, detail="That library isn't in the directory")
    if not access.may_change(library_id):
        raise HTTPException(status_code=403, detail="Only the library's managers can change whom it asks")
    preferred, blocked = list(dict.fromkeys(body.preferred)), set(body.blocked)
    everyone = {*preferred, *blocked}
    if set(preferred) & blocked:
        raise HTTPException(status_code=422, detail="A library can't be both asked first and never asked")
    if library_id in everyone:
        raise HTTPException(status_code=422, detail="A library doesn't borrow from itself")
    known = {x for (x,) in db.query(IllLibrary.library_id).filter(
        IllLibrary.organization_id == org_id, IllLibrary.library_id.in_(everyone))}
    if everyone - known:
        raise HTTPException(status_code=422, detail="One of those libraries isn't in the directory")
    ill_routing.set_preferences(db, org_id, library_id, preferred, blocked)
    db.flush()
    out = _preferences(db, org_id, library_id, access)
    db.commit()
    return out


# ---------------------------------------------------------------------------
# What is the same for every library
# ---------------------------------------------------------------------------

def _settings_out(db: Session, settings) -> dict:
    return {**{name: getattr(settings, name) for name in IllSettingsOut.model_fields if name != "reader_address"},
            "reader_address": ill_links.pages(ill_links.slug_of(db, settings.organization_id))}


@router.get(_BASE + "/settings", response_model=IllSettingsOut, summary="Interlibrary loan's settings")
def get_ill_settings(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    out = _settings_out(db, ill_requests.settings_of(db, org_id))
    db.commit()
    return out


@router.patch(_BASE + "/settings", response_model=IllSettingsOut, summary="Change interlibrary loan's settings")
def update_ill_settings(
    org_id: UUID, body: IllSettingsUpdate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    settings = ill_requests.settings_of(db, org_id, lock=True)
    for name, value in body.model_dump(exclude_unset=True).items():
        # Only what readers are told can be nothing.
        if value is not None or name == "reader_note":
            setattr(settings, name, value)
    settings.updated_at, settings.updated_by_id = func.now(), auth.user_id
    db.flush()
    db.refresh(settings)
    out = _settings_out(db, settings)
    db.commit()
    if body.reader_pages is not None:
        # The organization's public site, which is cached, says whether there are any.
        invalidate_org_cache_by_id(org_id, section="info")
    return out

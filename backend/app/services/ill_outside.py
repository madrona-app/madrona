"""Interlibrary loan: libraries outside the group, and the systems they are
reached through (connectors/core/ill_system.py).

When something is done to a request that a library outside the group should
hear of, its system is told: what to tell it is written down with the rest of
the work (``tell``; models/ill_requests.py IllSystemMessage) and sent once that
is saved (``deliver``), in the order it happened. A system that doesn't answer
is tried again every hour for a day. One that won't listen, or never answers,
is left for staff to see to, on the request's page.

What such a system tells us is ill_outside_in.py's. Nothing here says who a
request is for.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import requests
from sqlalchemy.orm import Session, aliased

from app.config import get_settings
from app.connectors.core import ill_system
from app.connectors.core.ill_system import ILLIAD, ISO18626, OPENURL
from app.models import (
    ILL_CLOSED,
    ConnectorDefinition,
    ConnectorInstance,
    IllAttempt,
    IllEvent,
    IllLibrary,
    IllRequest,
    IllSystemMessage,
)
from app.services import iso18626, library_time
from app.services.oidc_client import derived_key
from app.services.url_guard import UnsafeURLError, validate_public_url

if TYPE_CHECKING:
    from app.services.ill_requests import Work

logger = logging.getLogger(__name__)

# How long a system has to answer: to let us in, and then to say something.
SECONDS = (5, 20)
MOST_BYTES = 1024 * 1024
RETRY_AFTER = timedelta(minutes=55)
MOST_TRIES = 24
# How many transactions are looked up in ILLiad at a time.
MOST_LOOKED_UP = 200

# What ISO 18626 calls things.
TYPES = {
    "book": "Book", "large_print": "Book", "braille": "Book", "audiobook": "AudioBook", "music": "MusicRecording",
    "dvd": "Movie", "bluray": "Movie", "video": "Movie", "periodical": "Journal", "score": "MusicScore", "map": "Map",
    "software": "Game", "manuscript": "Manuscript",
}
REFUSALS = {"not_on_shelf": "NotOnShelf", "in_use": "OnLoan", "not_lent": "NonCirculating", "not_owned": "NotHeld"}
# How a loan is getting on, to a library borrowing it.
_STATUSES = {
    "review": "RequestReceived", "asking": "RequestReceived", "unfilled": "Unfilled", "sending": "WillSupply",
    "shipped": "Loaned", "received": "Loaned", "returned": "Loaned", "done": "LoanCompleted", "cancelled": "Cancelled",
    "lost": "Loaned",
}
# What a library we borrow from is told we did.
_ACTIONS = {
    "cancelled": "Cancel", "received": "Received", "returned": "ShippedReturn", "renewal_asked": "Renew",
    "message": "Notification", "lost": "Notification",
}
# What a library we lend to is told: why we say so, how the loan is, and
# whether the answer is yes.
_SAYS = {
    "will_send": ("RequestResponse", "WillSupply", None),
    "shipped": ("StatusChange", "Loaned", None),
    "unfilled": ("RequestResponse", "Unfilled", None),
    "done": ("StatusChange", "LoanCompleted", None),
    "renewed": ("RenewResponse", "Loaned", True),
    "renewal_refused": ("RenewResponse", "Loaned", False),
    "cancelled": ("CancelResponse", "Cancelled", True),
    "cancel_refused": ("CancelResponse", None, False),
    "status": ("StatusRequestResponse", None, None),
    "message": ("Notification", None, None),
    "lost": ("Notification", None, None),
}
_LOST = "It has been lost."


@dataclass(frozen=True)
class System:
    """An interlibrary loan system that is connected, and on."""
    id: uuid.UUID
    name: str
    kind: str
    config: dict[str, Any]

    @classmethod
    def of(cls, connection: ConnectorInstance) -> "System":
        config = connection.config or {}
        return cls(connection.connector_instance_id, connection.name, config.get("kind") or ISO18626, config)


def connections(db: Session, org_id: uuid.UUID):
    """The query for an organization's connections to such systems."""
    return db.query(ConnectorInstance).join(
        ConnectorDefinition, ConnectorDefinition.connector_definition_id == ConnectorInstance.connector_definition_id,
    ).filter(ConnectorInstance.organization_id == org_id, ConnectorDefinition.key == ill_system.ILL_SYSTEM_KEY)


def system_of(db: Session, library: IllLibrary | None) -> System | None:
    """The system a library outside the group is reached through. None: it is
    one of the group, it is reached by hand, or its connection is off."""
    if library is None or not library.outside or library.system_id is None:
        return None
    found = connections(db, library.organization_id).filter(
        ConnectorInstance.connector_instance_id == library.system_id, ConnectorInstance.status == "active").first()
    return System.of(found) if found is not None else None


# ---------------------------------------------------------------------------
# Where it tells us things
# ---------------------------------------------------------------------------

def key_of(connection_id: uuid.UUID) -> str:
    """What lets a system tell us things: in the address it is given. Worked
    out from the server's secret, so that nothing need be kept."""
    made = hmac.new(derived_key(b"interlibrary loan system"), connection_id.bytes, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(made[:24]).decode()


def is_key(connection_id: uuid.UUID, key: str) -> bool:
    return hmac.compare_digest(key_of(connection_id).encode(), key.encode())


def address_of(connection_id: uuid.UUID) -> str:
    """Where an ISO 18626 system sends its messages."""
    return f"{get_settings().app_base_url.rstrip('/')}/api/ill/iso18626/{connection_id}/{quote(key_of(connection_id))}"


# ---------------------------------------------------------------------------
# What to tell it
# ---------------------------------------------------------------------------

def attempt_of(request: IllRequest) -> IllAttempt | None:
    """The asking of the library being asked, or that is lending it."""
    return next((a for a in request.attempts if a.library_id == request.lender_id), None)


def reference(request: IllRequest) -> str:
    """What a library we ask is to call the request: another each time one is
    asked, so that a late answer isn't taken for the next one's."""
    attempt = attempt_of(request)
    return f"{request.number}-{attempt.position if attempt is not None else 0}"


def tell(work: "Work", request: IllRequest, library: IllLibrary | None, what: str, *, note: str | None = None) -> None:
    """Tell ``library``, the one a request is to or from, what was done: if it
    is outside the group, and its system is one to be told."""
    system = system_of(work.db, library)
    if system is None:
        return
    if system.kind == ISO18626:
        if not library.symbol:
            return
        body = (_to_lender if library.library_id == request.lender_id else _to_borrower)(
            work, system, request, library, what, note)
    elif system.kind == ILLIAD and what == "asked":
        body = json.dumps(_transaction(system, request))
    else:
        return
    work.db.add(IllSystemMessage(
        organization_id=work.org_id, request_id=request.request_id, connector_instance_id=system.id,
        library_id=library.library_id, what=what, body=body, created_at=work._moment(),
        next_try_at=library_time.now()))
    work.db.flush()
    work.telling = True


def _place(library: IllLibrary) -> iso18626.Place:
    return iso18626.Place(library.name, library.contact_name, library.street, library.city, library.state,
                          library.postal_code)


def _to_lender(work: "Work", system: System, request: IllRequest, lender: IllLibrary, what: str, note: str | None) -> str:
    if what == "asked":
        request.outside_as = request.borrower.symbol or system.config["symbol"]
    header = iso18626.Header(
        supplier=lender.symbol, requester=request.outside_as or system.config["symbol"], requester_id=reference(request),
        supplier_id=request.outside_id, account=system.config.get("user"), password=system.config.get("password"))
    if what != "asked":
        return iso18626.from_requester(header, work.now, _ACTIONS[what], note or (_LOST if what == "lost" else None))
    wanted = iso18626.Wanted(
        request.title, request.author, request.edition, request.publisher, request.year, TYPES.get(request.format),
        tuple(request.isbns or ()), request.oclc, request.lccn)
    return iso18626.request(header, work.now, wanted, _place(request.borrower), needed_by=request.needed_by,
                            note=request.note)


def _to_borrower(work: "Work", system: System, request: IllRequest, borrower: IllLibrary, what: str, note: str | None) -> str:
    reason, status, yes = _SAYS[what]
    lender = request.lender
    header = iso18626.Header(
        supplier=request.outside_as or (lender.symbol if lender is not None else None) or system.config["symbol"],
        requester=borrower.symbol, requester_id=request.outside_id or str(request.number),
        supplier_id=str(request.number), account=system.config.get("user"), password=system.config.get("password"))
    if reason == "RequestResponse" and work.db.query(IllSystemMessage.message_id).filter(
            IllSystemMessage.request_id == request.request_id).first() is not None:
        # It has had its answer: this is another.
        reason = "StatusChange"
    refused = [a.reason for a in sorted(request.attempts, key=lambda a: a.position) if a.reason]
    on_loan = request.status in ("shipped", "received", "returned")
    return iso18626.from_supplier(
        header, work.now, reason, status or _STATUSES[request.status], yes=yes,
        note=note or (_LOST if what == "lost" else None),
        unfilled=(REFUSALS.get(refused[-1], "Other") if refused else "NotAvailableForILL") if what == "unfilled" else None,
        due_on=request.due_on if on_loan else None,
        sent_at=request.shipped_at if what == "shipped" else None,
        item=request.item_barcode if what == "shipped" else None,
        return_to=_place(lender) if what == "shipped" and lender is not None else None)


def _transaction(system: System, request: IllRequest) -> dict:
    """What ILLiad is to borrow."""
    said = {
        "Username": system.config["user"].strip(), "ProcessType": "Borrowing", "RequestType": "Loan",
        "LoanTitle": request.title[:255], "LoanAuthor": _fit(request.author, 100),
        "LoanPublisher": _fit(request.publisher, 40), "LoanDate": str(request.year) if request.year else None,
        "LoanEdition": _fit(request.edition, 30), "ISSN": (request.isbns or [None])[0],
        "ESPNumber": _fit(request.oclc, 32), "NotWantedAfter": request.needed_by.isoformat() if request.needed_by else None,
        "CitedIn": f"Interlibrary loan {request.number}",
    }
    return {k: v for k, v in said.items() if v}


def _fit(text: str | None, size: int) -> str | None:
    return text[:size] if text else None


# ---------------------------------------------------------------------------
# Telling it
# ---------------------------------------------------------------------------

class NotNow(Exception):
    """It didn't answer: it may later."""


class Never(Exception):
    """It doesn't want to hear it, and won't later."""


def _call(method: str, url: str, **kwargs) -> bytes:
    """Ask a system for something: what it says. It isn't followed elsewhere:
    what it is sent is for it alone."""
    try:
        if not get_settings().ill_private_addresses:
            validate_public_url(url)
        with requests.request(method, url, timeout=SECONDS, allow_redirects=False, stream=True, **kwargs) as answer:
            data = b""
            for chunk in answer.iter_content(65536):
                data += chunk
                if len(data) > MOST_BYTES:
                    raise Never("It said too much")
            code = answer.status_code
    except UnsafeURLError as error:
        if "resolve host" in str(error):
            raise NotNow("Its address wasn't found") from error
        raise Never("Its address isn't one on the internet") from error
    except requests.Timeout as error:
        raise NotNow("It took too long to answer") from error
    except (requests.RequestException, ValueError) as error:
        raise NotNow("It couldn't be reached") from error
    if code >= 500 or code in (408, 429):
        raise NotNow(f"It had a problem (it said {code})")
    if code in (401, 403):
        raise Never(f"It wouldn't let us in (it said {code})")
    if not 200 <= code < 300:
        raise Never(f"It didn't understand (it said {code})")
    return data


def _iso(system: System, body: str) -> None:
    answer = _call("POST", system.config["url"].strip(), data=body.encode(),
                   headers={"Content-Type": f"{iso18626.MEDIA_TYPE}; charset=utf-8", "Accept": iso18626.MEDIA_TYPE})
    try:
        said = iso18626.read(answer)
    except iso18626.BadMessage as error:
        raise Never("What it said wasn't ISO 18626") from error
    if said.text("confirmationHeader/messageStatus") != "OK":
        why = ": ".join(filter(None, (said.text("errorData/errorType"), said.text("errorData/errorValue"))))
        raise Never(f"It refused it ({why})" if why else "It refused it")


def _illiad(system: System, method: str, path: str, body: str | None = None) -> dict:
    headers = {"ApiKey": system.config["api_key"].strip(), "ApiVersion": "1", "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    answer = _call(method, ill_system.illiad_address(system.config, path), headers=headers,
                   data=body.encode() if body is not None else None)
    try:
        said = json.loads(answer)
    except ValueError as error:
        raise Never("What it said wasn't from ILLiad") from error
    return said if isinstance(said, dict) else {}


def deliver(db: Session, org_id: uuid.UUID, request_id: uuid.UUID | None = None) -> int:
    """Tell systems what they are waiting to be told (about one request, or any
    of an organization's): how many were. It may be run by the database's
    owner, so each query names the organization."""
    now = library_time.now()
    waiting = db.query(IllSystemMessage.message_id).filter(
        IllSystemMessage.organization_id == org_id, IllSystemMessage.status == "waiting",
        *([IllSystemMessage.request_id == request_id] if request_id else [IllSystemMessage.next_try_at <= now]))
    ids = [m for (m,) in waiting.order_by(IllSystemMessage.created_at)]
    return sum(_deliver(db, org_id, message_id) for message_id in ids)


def deliver_soon(org_id: uuid.UUID, request_id: uuid.UUID) -> None:
    """The same, once a web request has been answered. What isn't sent now is
    tried again by the hourly task."""
    from app.tasks.rls_helpers import admin_db_session

    try:
        with admin_db_session() as db:
            deliver(db, org_id, request_id)
    except Exception:  # noqa: BLE001 - it is written down, and tried again
        logger.exception("Interlibrary loan: another system couldn't be told of request %s", request_id)


def _message(db: Session, org_id: uuid.UUID, message_id: uuid.UUID, **lock) -> IllSystemMessage | None:
    return db.query(IllSystemMessage).filter(
        IllSystemMessage.organization_id == org_id, IllSystemMessage.message_id == message_id,
    ).with_for_update(**lock).populate_existing().first()


def _deliver(db: Session, org_id: uuid.UUID, message_id: uuid.UUID) -> bool:
    message = _message(db, org_id, message_id, skip_locked=True)
    connection = None if message is None else connections(db, org_id).filter(
        ConnectorInstance.connector_instance_id == message.connector_instance_id,
        ConnectorInstance.status == "active").first()
    other = aliased(IllSystemMessage)
    if connection is None or message.status != "waiting" or db.query(other.message_id).filter(
        other.organization_id == org_id, other.request_id == message.request_id, other.status == "waiting",
        other.connector_instance_id == message.connector_instance_id, other.created_at < message.created_at,
    ).first() is not None:
        # Being sent by someone else, its connection is off, or there is
        # something to say before it.
        db.rollback()
        return False
    system, what, body, request_id = System.of(connection), message.what, message.body, message.request_id
    # It is ours to send: nobody else will try till the next time. The
    # database isn't kept waiting for the other system.
    message.tries += 1
    message.next_try_at = library_time.now() + RETRY_AFTER
    tries = message.tries
    db.commit()

    error, over, number, status = None, False, None, None
    try:
        if system.kind == ILLIAD:
            made = _illiad(system, "POST", "Transaction/", body)
            number, status = made.get("TransactionNumber"), made.get("TransactionStatus")
        else:
            _iso(system, body)
    except (NotNow, Never) as problem:
        error, over = str(problem), isinstance(problem, Never) or tries >= MOST_TRIES

    # The request first, then the message: the order staff's work locks them in.
    request = db.query(IllRequest).filter(
        IllRequest.organization_id == org_id, IllRequest.request_id == request_id,
    ).with_for_update(of=IllRequest).populate_existing().one()
    message = _message(db, org_id, message_id)
    message.error = error
    if error is None:
        message.status, message.sent_at = "sent", library_time.now()
        if what == "asked" and request.lender_id == message.library_id:
            request.outside_id = str(number)[:255] if number else request.outside_id
            request.outside_status = str(status)[:100] if status else request.outside_status or "RequestReceived"
    elif over and message.status == "waiting":
        message.status = "failed"
        db.add(IllEvent(
            organization_id=org_id, request_id=request_id, at=library_time.now(), library_id=message.library_id,
            what="not_told", detail={"told": what, "why": error}))
    db.commit()
    if error is not None:
        logger.warning("Interlibrary loan: %s wasn't told of request %s (%s): %s", system.name, request_id, what, error)
    return error is None


# ---------------------------------------------------------------------------
# Asking it
# ---------------------------------------------------------------------------

def look(db: Session, org_id: uuid.UUID) -> int:
    """See how what was passed to ILLiad is getting on: how many have moved."""
    systems = {s.id: s for s in map(System.of, connections(db, org_id).filter(ConnectorInstance.status == "active"))
               if s.kind == ILLIAD}
    if not systems:
        return 0
    found = db.query(IllRequest.request_id, IllRequest.lender_id, IllRequest.outside_id, IllLibrary.system_id).join(
        IllLibrary, IllLibrary.library_id == IllRequest.lender_id,
    ).filter(
        IllRequest.organization_id == org_id, IllRequest.status.notin_(ILL_CLOSED), IllRequest.outside_id.isnot(None),
        IllLibrary.outside, IllLibrary.system_id.in_(systems),
    ).order_by(IllRequest.created_at.desc()).limit(MOST_LOOKED_UP).all()
    db.commit()
    moved, down = 0, set()
    for request_id, lender_id, number, system_id in found:
        if system_id in down or not number.isdigit():
            continue
        try:
            status = _illiad(systems[system_id], "GET", f"Transaction/{number}").get("TransactionStatus")
        except NotNow:
            down.add(system_id)
            continue
        except Never:
            continue
        if status:
            moved += db.query(IllRequest).filter(
                IllRequest.organization_id == org_id, IllRequest.request_id == request_id,
                IllRequest.lender_id == lender_id, IllRequest.outside_id == number,
                IllRequest.outside_status.is_distinct_from(str(status)[:100]),
            ).update({"outside_status": str(status)[:100]}, synchronize_session=False)
            db.commit()
    return moved


def try_connection(config: dict[str, Any]) -> dict:
    """Whether a system answers."""
    try:
        ill_system.check_config(config)
        system = System(uuid.uuid4(), "", config["kind"], config)
        if system.kind == ILLIAD:
            _illiad_version(system)
            return {"ok": True, "message": "ILLiad answered, and the key is right."}
        if system.kind == OPENURL:
            return {"ok": True, "message": "Requests will open there in a new window, filled in."}
        # About a request there isn't: it should answer that there isn't one.
        header = iso18626.Header(config["symbol"], config["symbol"], "0-0", account=config.get("user"),
                                 password=config.get("password"))
        try:
            _iso(system, iso18626.from_requester(header, library_time.now(), "StatusRequest"))
        except Never as error:
            if not str(error).startswith("It refused it"):
                raise
        return {"ok": True, "message": "It answered, in ISO 18626."}
    except (NotNow, Never, ill_system.IllSystemError) as error:
        return {"ok": False, "message": f"{str(error).rstrip('.')}."}


def _illiad_version(system: System) -> None:
    _call("GET", ill_system.illiad_address(system.config, "SystemInfo/SecurePlatformVersion"),
          headers={"ApiKey": system.config["api_key"].strip(), "ApiVersion": "1"})


# ---------------------------------------------------------------------------
# To staff
# ---------------------------------------------------------------------------

def about(db: Session, request: IllRequest, borrowing: bool) -> dict | None:
    """What staff are shown of a request to or from a library outside the group."""
    side, library = ("lender", request.lender) if request.lender is not None and request.lender.outside else (
        "borrower", request.borrower)
    if not library.outside:
        return None
    system = system_of(db, library)
    wanted = {k: getattr(request, k) for k in ("title", "author", "edition", "publisher", "year", "isbns", "oclc", "lccn")}
    unsent = db.query(IllSystemMessage).filter(
        IllSystemMessage.request_id == request.request_id, IllSystemMessage.library_id == library.library_id,
        IllSystemMessage.status.in_(("waiting", "failed"))).order_by(IllSystemMessage.created_at).all()
    return {
        "side": side, "library": library.name, "how": system.kind if system is not None else None,
        "system": system.name if system is not None else None, "number": request.outside_id,
        "status": request.outside_status,
        "link": ill_system.open_url(system.config, wanted)
        if system is not None and system.kind == OPENURL and side == "lender" and borrowing else None,
        "unsent": [{"message_id": str(m.message_id), "what": m.what, "failed": m.status == "failed", "why": m.error}
                   for m in unsent if m.status == "failed" or m.error],
    }

"""Interlibrary loan: what other systems tell us, in ISO 18626, about loans to
and from libraries outside the group.

What a library did is done to the request here as if its staff had
(ill_requests.py ``Work``), so that everything follows as it would: emails,
the next library asked. One whose request can't take what it is told (it has
moved on) has it written in its history, and the other system isn't troubled
with it.

A request from outside is for the library it is addressed to, which is asked
for it; or, addressed to the group, for those who run interlibrary loan to say
who to ask.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import ILL_CLOSED, ConnectorInstance, IllLibrary, IllRequest
from app.services import ill_outside, iso18626, library_time
from app.services.ill_libraries import Access
from app.services.ill_outside import REFUSALS, TYPES, System
from app.services.ill_requests import Problem, Work, settings_of
from app.services.ill_routing import Holding
from app.services.iso18626 import BAD, BAD_ACTION, BAD_VALUE, Message

# The first format that is each of what ISO 18626 knows.
_FORMATS = {kind: name for name, kind in reversed(TYPES.items())}
_REASONS = {theirs: ours for ours, theirs in REFUSALS.items()}
_ON_LOAN = ("shipped", "received", "returned")


class Refused(Exception):
    """A message that can't be understood: which of ISO 18626's errors, and what."""

    def __init__(self, error: str, value: str | None = None):
        super().__init__(error, value)
        self.error = (error, value)


def receive(db: Session, connection: ConnectorInstance, data: bytes) -> tuple[str, Work | None, uuid.UUID | None]:
    """Do what a message says: the answer to it, and the work that was done, to
    which request; to be saved. The connection's organization is named in every
    query: this is run by the database's owner."""
    message = None
    try:
        message = iso18626.read(data)
        act = {iso18626.REQUEST: _request, iso18626.SUPPLIER: _supplier, iso18626.REQUESTER: _requester}.get(message.kind)
        if act is None:
            raise Refused(BAD, message.kind)
        work = Work(db, connection.organization_id)
        request = act(work, System.of(connection), message)
    except iso18626.BadMessage as error:
        return iso18626.confirm(None, library_time.now(), (BAD, str(error))), None, None
    except Refused as refused:
        return iso18626.confirm(message, library_time.now(), refused.error), None, None
    return iso18626.confirm(message, library_time.now()), work, request.request_id


def _note(message: Message, path: str) -> str | None:
    return (message.text(path) or "")[:2000] or None


def _find(work: Work, system: System, side, *which) -> IllRequest:
    """A request to, or from, a library reached through ``system``."""
    found = work.db.query(IllRequest).join(IllLibrary, IllLibrary.library_id == side).filter(
        IllRequest.organization_id == work.org_id, IllLibrary.organization_id == work.org_id, IllLibrary.outside,
        IllLibrary.system_id == system.id, *which,
    ).order_by(IllRequest.created_at.desc()).with_for_update(of=IllRequest).populate_existing().first()
    if found is None:
        raise Refused(BAD_VALUE, "requestingAgencyRequestId")
    return found


def _do(work: Work, request: IllRequest, library_id: uuid.UUID, action: str, **body) -> bool:
    """Do one of ill_requests.ACTIONS, as the library outside the group would."""
    try:
        work.do(request, action, Access(everything=True, works_for={library_id}), body)
    except Problem:
        return False
    work.db.refresh(request)
    return True


# ---------------------------------------------------------------------------
# A library outside the group asks for something
# ---------------------------------------------------------------------------

def _library(work: Work, symbol: str | None, *which) -> IllLibrary | None:
    if not symbol:
        return None
    return work.db.query(IllLibrary).filter(
        IllLibrary.organization_id == work.org_id, func.lower(IllLibrary.symbol) == symbol.lower(),
        IllLibrary.is_active, *which).first()


def _request(work: Work, system: System, message: Message) -> IllRequest:
    supplier, number = message.symbol("header/supplyingAgencyId"), message.text("header/requestingAgencyRequestId")
    borrower = _library(work, message.symbol("header/requestingAgencyId"), IllLibrary.outside,
                        IllLibrary.system_id == system.id)
    if borrower is None:
        raise Refused(BAD_VALUE, "requestingAgencyId")
    title = message.text("bibliographicInfo/title")
    if not number or len(number) > 255 or not title:
        raise Refused(BAD_VALUE, "bibliographicInfo/title" if number else "requestingAgencyRequestId")
    if message.text("serviceInfo/serviceType") == "Copy":
        # Things are lent here, not copied.
        raise Refused(BAD_VALUE, "serviceType: Copy")
    lender = _library(work, supplier, ~IllLibrary.outside)
    if lender is None and not iso18626.same_symbol(supplier, system.config.get("symbol")):
        raise Refused(BAD_VALUE, "supplyingAgencyId")

    # One at a time, so that one sent twice, at once, isn't made twice.
    settings_of(work.db, work.org_id, lock=True)
    made = work.db.query(IllRequest).filter(
        IllRequest.organization_id == work.org_id, IllRequest.borrower_id == borrower.library_id,
        IllRequest.outside_id == number).first()
    if made is not None:
        return made
    records = message.pairs("bibliographicInfo/bibliographicRecordId", "bibliographicRecordIdentifierCode",
                            "bibliographicRecordIdentifier")
    items = message.pairs("bibliographicInfo/bibliographicItemId", "bibliographicItemIdentifierCode",
                          "bibliographicItemIdentifier")
    year = re.search(r"\d{4}", message.text("publicationInfo/publicationDate") or "")
    needed_by = message.day("serviceInfo/needBeforeDate")
    fields = {
        "title": title[:1000], "author": (message.text("bibliographicInfo/author") or "")[:500] or None,
        "edition": (message.text("bibliographicInfo/edition") or "")[:300] or None,
        "publisher": (message.text("publicationInfo/publisher") or "")[:500] or None,
        "year": int(year.group()) if year else None,
        "format": _FORMATS.get(message.text("publicationInfo/publicationType") or "", "book"),
        "isbns": [value[:20] for code, value in items if code == "ISBN"][:20],
        "oclc": next((value[:40] for code, value in records if code == "OCLC"), None),
        "lccn": next((value[:40] for code, value in records if code == "LCCN"), None),
        "note": _note(message, "serviceInfo/note"),
        "needed_by": needed_by if needed_by is not None and needed_by >= work.today else None,
        "outside_id": number, "outside_as": supplier[:100],
    }
    try:
        return work.place(borrower, fields, [Holding(lender.library_id)] if lender else [], review=lender is None)
    except Problem:
        raise Refused(BAD_VALUE, "requestingAgencyId") from None


# What a library outside the group does with what it borrowed, and what has to
# have been done by then, whether or not it said.
_REQUESTER = {"Received": ("receive",), "ShippedReturn": ("receive", "return"), "Renew": ("receive", "ask_renewal")}


def _requester(work: Work, system: System, message: Message) -> IllRequest:
    """What the library outside the group that asked for something did."""
    action, note = message.text("action") or "", _note(message, "note")
    if action not in (*_REQUESTER, "Cancel", "Notification", "StatusRequest"):
        raise Refused(BAD_ACTION, action or None)
    request = _find(work, system, IllRequest.borrower_id,
                    IllRequest.outside_id == message.text("header/requestingAgencyRequestId"))
    borrower = request.borrower
    asked_before = request.renewal == "asked"
    steps = _REQUESTER.get(action, ())
    for step in steps:
        if step != "receive" or request.status == "shipped" or action == "Received":
            _do(work, request, borrower.library_id, step, note=note)
    if action == "Renew" and request.renewal != "asked" and not asked_before:
        ill_outside.tell(work, request, borrower, "renewal_refused")
    elif action == "Cancel" and not _do(work, request, borrower.library_id, "cancel", note=note, theirs=True):
        ill_outside.tell(work, request, borrower, "cancelled" if request.status == "cancelled" else "cancel_refused")
    elif action == "StatusRequest":
        ill_outside.tell(work, request, borrower, "status")
    if note and action not in ("Cancel", "Renew"):
        _write(work, request, borrower.library_id, note)
    return request


# ---------------------------------------------------------------------------
# A library outside the group is asked for something
# ---------------------------------------------------------------------------

_REFERENCE = re.compile(r"(\d{1,9})-(\d{1,4})")


def _supplier(work: Work, system: System, message: Message) -> IllRequest:
    """How the library outside the group that was asked is getting on."""
    number = _REFERENCE.fullmatch(message.text("header/requestingAgencyRequestId") or "")
    if number is None:
        raise Refused(BAD_VALUE, "requestingAgencyRequestId")
    request = work.db.query(IllRequest).filter(
        IllRequest.organization_id == work.org_id, IllRequest.number == int(number.group(1)),
    ).with_for_update(of=IllRequest).populate_existing().first()
    attempt = None if request is None else next(
        (a for a in request.attempts if a.position == int(number.group(2)) and a.library.system_id == system.id), None)
    if attempt is None:
        raise Refused(BAD_VALUE, "requestingAgencyRequestId")
    status, reason = message.text("statusInfo/status") or "", message.text("messageInfo/reasonForMessage")
    note, due_on = _note(message, "messageInfo/note"), message.day("statusInfo/dueDate")
    if attempt.library_id != request.lender_id:
        # Someone else has been asked since.
        work._log(request, "late", library_id=attempt.library_id, status=status, note=note)
        return request

    lender_id = attempt.library_id
    request.outside_id = (message.text("header/supplyingAgencyRequestId") or "")[:255] or request.outside_id
    request.outside_status = status[:100] or request.outside_status
    work.db.flush()
    # What its staff would do to say the same: what is to be done, if
    # anything, and whether that passes on the note.
    action, body = None, {}
    if reason == "RenewResponse" and request.renewal == "asked":
        yes = message.text("messageInfo/answerYesNo") != "N"
        action, body = ("renew", {"due_on": due_on}) if yes else ("refuse_renewal", {})
    elif reason == "CancelResponse":
        if message.text("messageInfo/answerYesNo") == "N":
            work._log(request, "cancel_refused", library_id=lender_id, note=note)
            return request
    elif status == "WillSupply" and request.status == "asking":
        action = "will_send"
    elif status == "Loaned" and request.status in ("asking", "sending"):
        action, body = "ship", {"due_on": due_on, "item_barcode": (message.text("deliveryInfo/itemId") or "")[:80] or None}
    elif status == "Loaned" and request.status in ("shipped", "received"):
        if due_on is not None and due_on != request.due_on:
            work.change(request, Access(everything=True, works_for={lender_id}), {"due_on": due_on})
    elif status in ("Unfilled", "RetryPossible", "Cancelled") and request.status in ("asking", "sending"):
        action, body = "cannot", {"reason": _REASONS.get(message.text("messageInfo/reasonUnfilled") or "", "other")}
    elif status in ("LoanCompleted", "CompletedWithoutReturn") and request.status in _ON_LOAN:
        action = "complete"
    done = action is not None and _do(work, request, lender_id, action, note=note, **body)
    if note and not (done and action in ("ship", "cannot", "renew", "refuse_renewal")):
        _write(work, request, lender_id, note)
    return request


def _write(work: Work, request: IllRequest, library_id: uuid.UUID, note: str) -> None:
    """A library's note about a request: a message, while it is open."""
    if request.status in ILL_CLOSED or not _do(work, request, library_id, "message", note=note):
        work._log(request, "noted", library_id=library_id, note=note)

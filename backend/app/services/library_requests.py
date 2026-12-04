"""Reading-room requests: what may be requested, how a request moves, and
the copy's status at each step.

A request is placed for one copy, for a patron whose registration is
current and who is not blocked, while the copy is on the shelf. Then:

  pending   (to fetch)      --deliver-->  on_hold  (at the desk)
  pending or on_hold        --issue-->    in_use   (with the researcher)
  in_use                    --return-->   on_hold
  on_hold or in_use         --complete--> completed (back on the shelf)
  pending or on_hold        --cancel-->   cancelled

While the request is open the copy's status follows it: paged while it is
fetched, awaiting pickup at the desk, in use with the researcher, and
available again once the request is closed. A copy that was not on the shelf
when staff went to fetch it can be marked missing as the request is
cancelled.

Each hand-out opens a use and each return (or completing) closes it. These
are what the SAA/ACRL-RBMS reading-room statistics count: every hand-out is a
checkout, and the time until it came back is its usage time.
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import exists
from sqlalchemy.orm import Session

from app.models import (
    LIBRARY_REQUEST_OPEN_STATUSES,
    BibHolding,
    BibItem,
    LibraryPatron,
    LibraryRequest,
    LibraryRequestUse,
)
from app.services import library_items, library_patrons

STATUS_LABELS = {
    "pending": "To fetch",
    "on_hold": "At the desk",
    "in_use": "In use",
    "completed": "Finished",
    "cancelled": "Cancelled",
}
# The copy's status while a request in each open status holds it.
ITEM_STATUS = {"pending": "paged", "on_hold": "awaiting_pickup", "in_use": "in_use"}


class RequestRefused(ValueError):
    """A request, or a step of one, that the rules above do not allow.
    ``status_code`` is 409: the refusal is about the state things are in."""

    status_code = 409


def is_open(request: LibraryRequest) -> bool:
    return request.status in LIBRARY_REQUEST_OPEN_STATUSES


def check_can_request(patron: LibraryPatron, item: BibItem, today: date) -> None:
    """Raise ``RequestRefused`` unless ``patron`` may request ``item`` now."""
    problem = (
        library_patrons.registration_problem(patron, today, "placing a request")
        or library_patrons.blocked_problem(patron, today, "place requests")
    )
    if problem:
        raise RequestRefused(problem)
    if item.withdrawn:
        raise RequestRefused("This copy has been withdrawn, so it can't be requested.")
    if item.status != "available":
        label = library_items.STATUS_LABELS.get(item.status, item.status)
        raise RequestRefused(f"This copy is “{label}”, so it can't be requested now.")


def place(request: LibraryRequest, item: BibItem) -> None:
    """A new request holds the copy, which is now to be fetched."""
    request.status = "pending"
    item.status = ITEM_STATUS["pending"]


def _closed_problem(request: LibraryRequest) -> str | None:
    if request.status == "completed":
        return "This request is finished already."
    if request.status == "cancelled":
        return "This request was cancelled."
    return None


# Request statuses in which staff have had the copy in hand: brought to the
# desk, handed out, taken back.
_HANDLED = ("on_hold", "in_use", "completed")


def _follow(request: LibraryRequest, status: str, now: datetime) -> None:
    handled = status in _HANDLED or (status == "cancelled" and request.status in _HANDLED)
    request.status = status
    item = request.item
    if item is None:
        return
    item.status = ITEM_STATUS.get(status, "available")
    if handled:
        item.last_seen_at = now


def _open_use(request: LibraryRequest) -> LibraryRequestUse | None:
    return next((u for u in request.uses if u.returned_at is None), None)


def _close_use(request: LibraryRequest, user_id: UUID | None, now: datetime) -> None:
    use = _open_use(request)
    if use is not None:
        use.returned_at = now
        use.returned_by_id = user_id


def _mark_delivered(request: LibraryRequest, user_id: UUID | None, now: datetime) -> None:
    if request.delivered_at is None:
        request.delivered_at = now
        request.delivered_by_id = user_id


def deliver(request: LibraryRequest, user_id: UUID | None, now: datetime) -> None:
    """The copy has been fetched and is at the reading-room desk."""
    problem = _closed_problem(request)
    if problem is None and request.status != "pending":
        problem = (
            "The copy is at the desk already." if request.status == "on_hold"
            else "The copy is with the researcher; take it back to keep it at the desk."
        )
    if problem:
        raise RequestRefused(problem)
    _mark_delivered(request, user_id, now)
    _follow(request, "on_hold", now)


def issue(request: LibraryRequest, user_id: UUID | None, now: datetime, today: date) -> None:
    """Hand the copy to the researcher: from the desk, or straight from the
    shelf. Not to a patron whose registration has ended or who is blocked;
    taking back, returning to the shelf and cancelling are always allowed."""
    problem = _closed_problem(request)
    if problem is None and request.status == "in_use":
        problem = "The copy is with the researcher already."
    if problem is None and request.patron is not None:
        problem = (
            library_patrons.registration_problem(request.patron, today, "handing the copy out")
            or library_patrons.blocked_problem(request.patron, today, "be handed anything")
        )
    if problem:
        raise RequestRefused(problem)
    _mark_delivered(request, user_id, now)
    request.uses.append(LibraryRequestUse(
        organization_id=request.organization_id, issued_at=now, issued_by_id=user_id,
    ))
    _follow(request, "in_use", now)


def take_back(request: LibraryRequest, user_id: UUID | None, now: datetime) -> None:
    """The researcher has given the copy back; it stays at the desk for them."""
    problem = _closed_problem(request)
    if problem is None and request.status != "in_use":
        problem = "Only a copy that is in use can be taken back."
    if problem:
        raise RequestRefused(problem)
    _close_use(request, user_id, now)
    _follow(request, "on_hold", now)


def complete(request: LibraryRequest, user_id: UUID | None, now: datetime) -> None:
    """The researcher has finished with the copy, which goes back to the shelf."""
    problem = _closed_problem(request)
    if problem is None and request.status == "pending":
        problem = "The copy hasn't been fetched yet; cancel the request instead."
    if problem:
        raise RequestRefused(problem)
    _close_use(request, user_id, now)
    request.closed_at = now
    request.closed_by_id = user_id
    _follow(request, "completed", now)


def cancel(
    request: LibraryRequest, user_id: UUID | None, now: datetime, *, reason: str | None, not_on_shelf: bool,
) -> None:
    """Withdraw the request. ``not_on_shelf``: staff went to fetch the copy and
    it was not there, so it is marked missing rather than available."""
    problem = _closed_problem(request)
    if problem is None and request.status == "in_use":
        problem = "The copy is with the researcher; take it back before cancelling."
    if problem is None and not_on_shelf and request.status != "pending":
        problem = "Only a copy that was still to be fetched can be marked as not on the shelf."
    if problem:
        raise RequestRefused(problem)
    request.cancel_reason = reason
    request.closed_at = now
    request.closed_by_id = user_id
    _follow(request, "cancelled", now)
    if not_on_shelf and request.item is not None:
        request.item.status = "missing"


# ---------------------------------------------------------------------------
# What an open request holds
# ---------------------------------------------------------------------------

def _open_request_on(db: Session, org_id: UUID, *conditions) -> bool:
    return db.query(exists().where(
        LibraryRequest.organization_id == org_id,
        LibraryRequest.status.in_(LIBRARY_REQUEST_OPEN_STATUSES),
        *conditions,
    )).scalar()


def item_is_held(db: Session, org_id: UUID, item_id: UUID) -> bool:
    """An open request holds this copy."""
    return _open_request_on(db, org_id, LibraryRequest.item_id == item_id)


def holding_is_held(db: Session, org_id: UUID, holding_id: UUID) -> bool:
    """An open request holds a copy of this holding."""
    return _open_request_on(db, org_id, LibraryRequest.item_id.in_(
        db.query(BibItem.item_id).filter(BibItem.holding_id == holding_id)
    ))


def record_is_held(db: Session, org_id: UUID, record_id: UUID) -> bool:
    """An open request holds a copy of this record."""
    return _open_request_on(db, org_id, LibraryRequest.item_id.in_(
        db.query(BibItem.item_id).join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .filter(BibHolding.bib_record_id == record_id)
    ))


def open_requests_of(db: Session, org_id: UUID, patron_id: UUID) -> int:
    """How many open requests the patron has."""
    return db.query(LibraryRequest).filter(
        LibraryRequest.organization_id == org_id,
        LibraryRequest.patron_id == patron_id,
        LibraryRequest.status.in_(LIBRARY_REQUEST_OPEN_STATUSES),
    ).count()

"""Interlibrary loan: ask one library after another for what a library wants,
and follow it there and back.

``Work`` is something being done to requests, by someone or by the hourly
task: it changes them, writes down what was done (IllEvent) and gathers the
email to send once it is saved (``mail``). What may be done when, and by which
library, is ``ACTIONS``; ``may`` is what someone looking at a request may do.

A request has the attention of one library at a time. It has ``respond_days``
of the days it is open to answer, then the next is asked; a library closed for
a while is passed over, and asked when it opens if nobody else could. Who is
asked, and in what order, is ill_routing.py's.

Who a request is for is the borrowing library's business: nothing here tells
the lending library, and only the borrowing library's own staff see it, not
those who run interlibrary loan (Access.may_see_readers_of). Readers can ask
for things themselves, see where they are, and change their minds
(ill_readers.py): that is ``Work`` too, done ``as_reader``.

A library outside the group has nobody here. What it does with a request, the
library at the other end of it says it has (``STAND_IN``); or the system it is
reached through does, which is told in turn what this one's do (ill_outside.py).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import (
    ILL_CLOSED,
    IllAttempt,
    IllEvent,
    IllLibrary,
    IllMessage,
    IllRequest,
    IllSettings,
    IllSystemMessage,
    Organization,
)
from app.services import ill_libraries, ill_links, ill_mail, ill_outside, ill_routing, library_time
from app.services.ill_libraries import Access
from app.services.ill_routing import Choice, Holding

logger = logging.getLogger(__name__)

BORROWER, LENDER, EITHER = "borrower", "lender", "either"
PATRON_FIELDS = ("patron_name", "patron_barcode", "patron_email", "patron_phone")
# Who a request is for, and what its library noted, which may say: seen only
# by the borrowing library's staff.
READER_FIELDS = (*PATRON_FIELDS, "staff_note")
# How soon before it is due back a loan needs seeing to.
DUE_SOON = timedelta(days=2)
# How soon before that its reader is reminded.
REMIND_BEFORE = timedelta(days=3)
# The longest a library can be given to answer, whenever it is open.
LONGEST_TO_ANSWER = 60

STATUS_LABELS = {
    "review": "waiting for its library to send it on", "asking": "being asked for", "unfilled": "not found yet",
    "sending": "about to be sent", "shipped": "on its way", "received": "borrowed", "returned": "on its way back",
    "done": "finished", "cancelled": "cancelled", "lost": "lost",
}


class Problem(Exception):
    """It can't be done: said to whoever asked."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.message, self.status = message, status


@dataclass(frozen=True)
class Action:
    """Which library does it, and what a request must be for it to."""
    side: str
    when: tuple[str, ...]


ACTIONS = {
    "approve": Action(BORROWER, ("review",)),
    # Change which libraries are still to be asked.
    "lenders": Action(BORROWER, ("review", "asking", "unfilled")),
    "cancel": Action(BORROWER, ("review", "asking", "unfilled", "sending")),
    # Some libraries send things without saying so.
    "receive": Action(BORROWER, ("asking", "sending", "shipped")),
    # A library outside the group has been asked, some other way than here.
    "pass_on": Action(BORROWER, ("asking", "sending")),
    "collect": Action(BORROWER, ("received",)),
    "ask_renewal": Action(BORROWER, ("received",)),
    "return": Action(BORROWER, ("received",)),
    "will_send": Action(LENDER, ("asking",)),
    "cannot": Action(LENDER, ("asking", "sending")),
    "ship": Action(LENDER, ("asking", "sending")),
    "renew": Action(LENDER, ("shipped", "received")),
    "refuse_renewal": Action(LENDER, ("shipped", "received")),
    "complete": Action(LENDER, ("shipped", "received", "returned")),
    "lost": Action(EITHER, ("shipped", "received", "returned")),
    "message": Action(EITHER, ("asking", "sending", "shipped", "received", "returned", "lost")),
    "undo": Action(EITHER, ("shipped", "received", "returned", "done", "lost")),
}

# The events that can be undone: whose they are to undo, and what they set.
_UNDO = {
    "shipped": (LENDER, ("shipped_at", "due_on")),
    "received": (BORROWER, ("received_at", "collected_at", "renewal")),
    "returned": (BORROWER, ("returned_at",)),
    "done": (LENDER, ("closed_at",)),
    "lost": (EITHER, ("closed_at",)),
}

# What may be done for a library outside the group by the one at the other end.
STAND_IN = frozenset({
    "receive", "ask_renewal", "return", "will_send", "cannot", "ship", "renew", "refuse_renewal", "complete", "undo",
})


def sides(request: IllRequest, access: Access) -> set[str]:
    """Which of a request's libraries someone acts for."""
    out = set()
    if access.may_act_for(request.borrower_id):
        out.add(BORROWER)
    if request.lender_id is not None and access.may_act_for(request.lender_id):
        out.add(LENDER)
    return out


def _stands_in_for(request: IllRequest, mine: set[str]) -> set[str]:
    """Which of a request's libraries is outside the group, with those who act
    for the other to say what it does."""
    out = set()
    if LENDER in mine and request.borrower.outside:
        out.add(BORROWER)
    if BORROWER in mine and request.lender is not None and request.lender.outside:
        out.add(LENDER)
    return out


def may(db: Session, request: IllRequest, access: Access, settings: IllSettings) -> list[str]:
    """What someone may do to a request, of ACTIONS."""
    mine = sides(request, access)
    return [name for name in ACTIONS if _why_not(db, request, name, mine, settings) is None]


def _why_not(db: Session, request: IllRequest, name: str, mine: set[str], settings: IllSettings) -> Problem | None:
    action = ACTIONS[name]
    side = action.side
    if name == "undo":
        last = _last_step(db, request) if request.status in action.when else None
        if last is None:
            return Problem("There is nothing to undo")
        side = _UNDO[last.what][0]
    if name in STAND_IN:
        mine = mine | _stands_in_for(request, mine)
    if not (mine if side == EITHER else side in mine):
        return Problem("That is for the other library to do", 403)
    if request.status not in action.when:
        return Problem(f"This request has moved on: it is {STATUS_LABELS[request.status]}")
    if (action.side in (LENDER, EITHER) or name == "receive") and request.lender_id is None:
        return Problem("No library is being asked for it")
    if name == "pass_on" and not (request.lender is not None and request.lender.outside):
        return Problem("The library being asked is one of the group: it has been told")
    if name in ("renew", "refuse_renewal") and request.renewal != "asked":
        return Problem("Nobody has asked for more time")
    if name == "ask_renewal":
        if request.renewal == "asked":
            return Problem("More time has been asked for already")
        if request.renewals >= max_renewals(request, settings):
            return Problem("It has been renewed as often as it can be")
    if name == "collect" and request.collected_at is not None:
        return Problem("It has been collected already")
    return None


def _last_step(db: Session, request: IllRequest) -> IllEvent | None:
    """The last thing that moved a request on, if it can be undone."""
    last = db.query(IllEvent).filter(
        IllEvent.request_id == request.request_id, IllEvent.to_status.isnot(None),
        IllEvent.to_status.is_distinct_from(IllEvent.from_status),
    ).order_by(IllEvent.at.desc(), IllEvent.event_id).first()
    return last if last is not None and last.what in _UNDO and last.to_status == request.status else None


def max_renewals(request: IllRequest, settings: IllSettings) -> int:
    """How many times what is lent can be renewed: as its lender says."""
    own = request.lender.max_renewals if request.lender is not None else None
    return settings.max_renewals if own is None else own


def renewed_until(request: IllRequest, settings: IllSettings, today: date) -> date:
    """When something renewed today is due, unless its lender chooses a day."""
    own = request.lender.renewal_days if request.lender is not None else None
    return max(request.due_on or today, today) + timedelta(days=own or settings.renewal_days)


def settings_of(db: Session, org_id: uuid.UUID, *, lock: bool = False) -> IllSettings:
    """The group's settings: made, if it has none."""
    query = db.query(IllSettings).filter(IllSettings.organization_id == org_id)
    found = query.with_for_update().populate_existing().first() if lock else query.first()
    if found is None:
        db.execute(insert(IllSettings).values(organization_id=org_id).on_conflict_do_nothing())
        found = query.with_for_update().populate_existing().one() if lock else query.one()
    return found


class Work:
    """Something being done to requests, all in one transaction."""

    def __init__(self, db: Session, org_id: uuid.UUID, user_id: uuid.UUID | None = None, *, as_reader: bool = False):
        self.db, self.org_id, self.user_id, self.as_reader = db, org_id, user_id, as_reader
        self.today: date = library_time.today(db, org_id)
        self.now: datetime = library_time.now()
        self.settings = settings_of(db, org_id)
        self.mail: list[ill_mail.Mail] = []
        # Whether another system is to be told something (ill_outside.deliver).
        self.telling = False

    @cached_property
    def closures(self) -> list:
        return ill_libraries.closures_now(self.db, self.org_id, self.today, days=366)

    @cached_property
    def slug(self) -> str:
        return ill_links.slug_of(self.db, self.org_id)

    # -- What happened -----------------------------------------------------

    def _log(self, request: IllRequest, what: str, *, to: str | None = None, library_id: uuid.UUID | None = None,
             **detail) -> None:
        was = request.status
        if self.as_reader:
            detail["by"] = "reader"
        if to is not None:
            request.status = to
            request.closed_at = self.now if to in ILL_CLOSED else None
        request.updated_at = self.now
        self.db.add(IllEvent(
            organization_id=self.org_id, request_id=request.request_id, at=self._moment(), user_id=self.user_id,
            library_id=library_id, what=what, from_status=was if to is not None else None, to_status=to,
            detail={k: v.isoformat() if isinstance(v, date) else v for k, v in detail.items() if v is not None},
        ))
        self.db.flush()

    def _moment(self) -> datetime:
        # Each after the one before, for things done in one go.
        self.now += timedelta(microseconds=1)
        return self.now

    def _tell(self, library: IllLibrary | None, what: str, request: IllRequest, **more) -> None:
        mail = ill_mail.compose(library, what, request, **more)
        if mail is not None:
            self.mail.append(mail)

    def _tell_reader(self, what: str, request: IllRequest) -> None:
        mail = ill_mail.to_reader(request, what, self.settings, self.slug)
        if mail is not None:
            self.mail.append(mail)

    # -- Asking ------------------------------------------------------------

    def place(self, borrower: IllLibrary, fields: dict, holdings: list[Holding], *, keep_order: bool = False,
              review: bool = False) -> IllRequest:
        """Make a request and ask the first library for it; or, to
        ``review``, leave it to its library to."""
        if not (borrower.is_active and borrower.borrows):
            raise Problem(f"{borrower.name} doesn't borrow from the others")
        counter = settings_of(self.db, self.org_id, lock=True)
        request = IllRequest(
            organization_id=self.org_id, number=counter.next_number, borrower_id=borrower.library_id, status="review",
            created_by_id=self.user_id, **fields)
        counter.next_number += 1
        self.db.add(request)
        self.db.flush()
        self.db.refresh(request)
        self._log(request, "placed", library_id=borrower.library_id)
        self.set_lenders(request, holdings, keep_order=keep_order, log=False)
        if review:
            self._tell(borrower, "review", request)
        else:
            self.ask_next(request)
        if self.as_reader:
            self._tell_reader("placed", request)
        return request

    def set_lenders(self, request: IllRequest, holdings: list[Holding], *, keep_order: bool = False,
                    log: bool = True) -> list[Choice]:
        """Say which libraries are still to be asked, in place of those that
        were. One that has answered can be asked again. The ones it turns out
        not to ask are returned."""
        try:
            to_ask, not_to = ill_routing.choose(
                self.db, self.org_id, request.borrower_id, request.format, holdings, self.settings,
                keep_order=keep_order)
        except ill_routing.UnknownLibrary as error:
            raise Problem(str(error), 422) from None
        tried = {a.library_id: a for a in request.attempts}
        wanted = [c for c in to_ask
                  if c.library.library_id not in tried or tried[c.library.library_id].status not in ("asked", "yes")]
        chosen = {c.library.library_id for c in wanted}
        for library_id, attempt in tried.items():
            if attempt.status == "queued" and library_id not in chosen:
                if attempt.asked_at is None:
                    request.attempts.remove(attempt)
                else:
                    # It was asked once, and was to be again.
                    attempt.status = "withdrawn"
        first = max((a.position for a in request.attempts if a.status != "queued"), default=0) + 1
        for position, choice in enumerate(wanted, first):
            attempt = tried.get(choice.library.library_id)
            if attempt is None:
                attempt = IllAttempt(organization_id=self.org_id, library_id=choice.library.library_id)
                request.attempts.append(attempt)
            attempt.position, attempt.status = position, "queued"
            attempt.respond_by = attempt.answered_at = attempt.reason = attempt.note = None
            # What was known of its copy stays known.
            attempt.call_number = _fit(choice.holding.call_number) or attempt.call_number
            attempt.location = _fit(choice.holding.location) or attempt.location
        self.db.flush()
        if log:
            self._log(request, "lenders", library_id=request.borrower_id, libraries=len(wanted))
        return not_to

    def ask_next(self, request: IllRequest) -> None:
        """Ask the next library; if there is none, tell the one that wants it."""
        was_waiting = request.status == "asking" and request.lender_id is None
        request.lender_id = request.lender_read_at = request.call_number = None
        if not request.borrower.outside:
            request.outside_id = request.outside_status = request.outside_as = None
        # A library is told of one it is no longer asked for before the next
        # is: only one is asked at a time (uq_ill_attempts_asked).
        self.db.flush()
        if request.needed_by is not None and request.needed_by < self.today:
            return self._nobody(request, "too_late")
        closed = False
        for attempt in sorted((a for a in request.attempts if a.status == "queued"), key=lambda a: a.position):
            library = attempt.library or self.db.get(IllLibrary, attempt.library_id)
            if not ill_routing.may_be_asked(library):
                attempt.status = "withdrawn"
                continue
            if ill_routing.closed_for_a_while(library.library_id, self.today, self.closures):
                closed = True
                continue
            attempt.status, attempt.asked_at = "asked", self.now
            attempt.respond_by = self._answer_by(library)
            request.lender_id, request.call_number = library.library_id, attempt.call_number
            self._log(request, "asked", to="asking", library_id=library.library_id, respond_by=attempt.respond_by)
            self.db.refresh(request, ["lender"])
            self._tell(library, "asked", request, respond_by=attempt.respond_by)
            ill_outside.tell(self, request, library, "asked")
            return None
        if not closed:
            return self._nobody(request, "no_more")
        if not was_waiting:
            # Those left are closed: one is asked when it opens.
            self._log(request, "waiting", to="asking")
        return None

    def _nobody(self, request: IllRequest, why: str) -> None:
        if request.borrower.outside:
            # It will look elsewhere.
            self._log(request, "unfilled", to="cancelled", library_id=request.borrower_id, why=why)
            return ill_outside.tell(self, request, request.borrower, "unfilled")
        self._log(request, "unfilled", to="unfilled", library_id=request.borrower_id, why=why)
        self._tell(request.borrower, "unfilled", request, why=why)

    def _answer_by(self, library: IllLibrary) -> date:
        """The last day it has to answer: so many days it is open from now."""
        left, day = self.settings.outside_days if library.outside else self.settings.respond_days, self.today
        for _ in range(LONGEST_TO_ANSWER):
            day += timedelta(days=1)
            if ill_libraries.open_on(library, day, self.closures):
                left -= 1
                if left == 0:
                    break
        return day

    def _answer(self, request: IllRequest, status: str, reason: str | None = None, note: str | None = None) -> None:
        """What the library being asked, or that was going to send it, said."""
        for attempt in request.attempts:
            if attempt.library_id == request.lender_id and attempt.status in ("asked", "yes"):
                attempt.reason, attempt.note = reason, note
                if attempt.status != status:
                    attempt.status, attempt.answered_at = status, self.now
        self.db.flush()

    # -- What people do ----------------------------------------------------

    def do(self, request: IllRequest, name: str, access: Access, body: dict) -> None:
        """Do one of ACTIONS. Problem if it can't be, or isn't theirs to do."""
        problem = _why_not(self.db, request, name, sides(request, access), self.settings)
        if problem is not None:
            raise problem
        getattr(self, f"_do_{name}")(request, access, body)

    def _do_approve(self, request, access, body):
        self._log(request, "approved", library_id=request.borrower_id)
        self.ask_next(request)

    def _do_lenders(self, request, access, body):
        self.set_lenders(request, body["lenders"], keep_order=body.get("keep_order", False))
        # Whoever is being asked goes on being; one that is waiting for a
        # library to open, or has run out of them, needn't.
        if request.status != "review" and request.lender_id is None:
            self.ask_next(request)

    def _do_cancel(self, request, access, body):
        lender = request.lender
        self._answer(request, "withdrawn")
        self._log(request, "cancelled", to="cancelled", library_id=request.borrower_id, note=body.get("note"))
        if lender is not None:
            self._tell(lender, "cancelled", request, note=body.get("note"))
            ill_outside.tell(self, request, lender, "cancelled", note=body.get("note"))
        # One outside the group is told it can't have it, if it isn't it that
        # no longer wants it.
        ill_outside.tell(self, request, request.borrower, "cancelled" if body.get("theirs") else "unfilled",
                         note=None if body.get("theirs") else body.get("note"))
        if not self.as_reader:
            self._tell_reader("cancelled", request)

    def _do_pass_on(self, request, access, body):
        request.outside_id = body.get("outside_id") or request.outside_id
        request.outside_status = request.outside_status or "passed_on"
        self._log(request, "passed_on", library_id=request.borrower_id, number=body.get("outside_id"))

    def _do_receive(self, request, access, body):
        self._answer(request, "yes")
        request.received_at = self.now
        if request.due_on is None:
            request.due_on = self._due(request)
        self._log(request, "received", to="received", library_id=request.borrower_id)
        self._tell_reader("arrived", request)
        ill_outside.tell(self, request, request.lender, "received")

    def _do_collect(self, request, access, body):
        request.collected_at = self.now
        self._log(request, "collected", library_id=request.borrower_id)

    def _do_ask_renewal(self, request, access, body):
        request.renewal = "asked"
        self._log(request, "renewal_asked", library_id=request.borrower_id, note=body.get("note"))
        self._tell(request.lender, "renewal_asked", request, note=body.get("note"))
        ill_outside.tell(self, request, request.lender, "renewal_asked", note=body.get("note"))

    def _do_return(self, request, access, body):
        request.returned_at = self.now
        if request.renewal == "asked":
            request.renewal = None
        self._log(request, "returned", to="returned", library_id=request.borrower_id)
        ill_outside.tell(self, request, request.lender, "returned")

    def _do_will_send(self, request, access, body):
        self._answer(request, "yes")
        self._log(request, "will_send", to="sending", library_id=request.lender_id)
        ill_outside.tell(self, request, request.borrower, "will_send")

    def _do_cannot(self, request, access, body):
        lender_id, note = request.lender_id, body.get("note")
        self._answer(request, "no", body.get("reason") or "other", note)
        self._log(request, "cannot", library_id=lender_id, reason=body.get("reason") or "other", note=note)
        self.ask_next(request)

    def _do_ship(self, request, access, body):
        self._answer(request, "yes")
        request.shipped_at = self.now
        request.due_on = body.get("due_on") or self._due(request)
        request.item_barcode = body.get("item_barcode") or request.item_barcode
        self._log(request, "shipped", to="shipped", library_id=request.lender_id, due_on=request.due_on,
                  note=body.get("note"))
        self._tell(request.borrower, "shipped", request, note=body.get("note"))
        ill_outside.tell(self, request, request.borrower, "shipped", note=body.get("note"))

    def _due(self, request: IllRequest) -> date:
        lender = request.lender
        return self.today + timedelta(days=(lender.loan_days if lender else None) or self.settings.loan_days)

    def _do_renew(self, request, access, body):
        request.due_on = body.get("due_on") or renewed_until(request, self.settings, self.today)
        request.renewal, request.renewals = "yes", request.renewals + 1
        self._log(request, "renewed", library_id=request.lender_id, due_on=request.due_on, note=body.get("note"))
        self._tell(request.borrower, "renewed", request, note=body.get("note"))
        ill_outside.tell(self, request, request.borrower, "renewed", note=body.get("note"))
        if request.status == "received":
            self._tell_reader("renewed", request)

    def _do_refuse_renewal(self, request, access, body):
        request.renewal = "no"
        self._log(request, "renewal_refused", library_id=request.lender_id, note=body.get("note"))
        self._tell(request.borrower, "renewal_refused", request, note=body.get("note"))
        ill_outside.tell(self, request, request.borrower, "renewal_refused", note=body.get("note"))
        if request.status == "received":
            self._tell_reader("renewal_refused", request)

    def _do_complete(self, request, access, body):
        request.returned_at = request.returned_at or self.now
        self._log(request, "done", to="done", library_id=request.lender_id)
        ill_outside.tell(self, request, request.borrower, "done")

    def _do_lost(self, request, access, body):
        side, library_id = self._as(request, access, body)
        self._log(request, "lost", to="lost", library_id=library_id, note=body.get("note"))
        for told, library in ((LENDER, request.lender), (BORROWER, request.borrower)):
            if side != told:
                self._tell(library, "lost", request, note=body.get("note"))
                ill_outside.tell(self, request, library, "lost", note=body.get("note"))

    def _do_message(self, request, access, body):
        side, library_id = self._as(request, access, body)
        message = IllMessage(
            organization_id=self.org_id, request_id=request.request_id, library_id=library_id,
            lender_id=request.lender_id, user_id=self.user_id, at=self._moment(), body=body["note"])
        self.db.add(message)
        request.updated_at = self.now
        self.read(request, side)
        if side != LENDER:
            self._tell(request.lender, "message", request, note=message.body, sender=request.borrower if side else None)
            ill_outside.tell(self, request, request.lender, "message", note=message.body)
        if side != BORROWER:
            self._tell(request.borrower, "message", request, note=message.body, sender=request.lender if side else None)
            ill_outside.tell(self, request, request.borrower, "message", note=message.body)

    def _do_undo(self, request, access, body):
        last = _last_step(self.db, request)
        for column in _UNDO[last.what][1]:
            setattr(request, column, None)
        self._log(request, "undone", to=last.from_status, library_id=last.library_id, undid=last.what)

    @staticmethod
    def _as(request: IllRequest, access: Access, body: dict) -> tuple[str | None, uuid.UUID | None]:
        """Which side someone speaks for: the one they work for; if that is
        both, or neither (they run interlibrary loan), the one they say."""
        mine = {side for side, library_id in ((BORROWER, request.borrower_id), (LENDER, request.lender_id))
                if library_id is not None and library_id in access.works_for}
        side = body.get("side") if body.get("side") in sides(request, access) else None
        if len(mine) == 1:
            side = next(iter(mine))
        elif len(mine) == 2 and side is None:
            side = BORROWER
        return side, {BORROWER: request.borrower_id, LENDER: request.lender_id, None: None}[side]

    def read(self, request: IllRequest, side: str | None) -> None:
        """Note that a library has read the messages about a request."""
        if side == BORROWER:
            request.borrower_read_at = self.now
        elif side == LENDER:
            request.lender_read_at = self.now
        self.db.flush()

    def change(self, request: IllRequest, access: Access, fields: dict) -> None:
        """Change what a request says."""
        mine = sides(request, access)
        mine |= _stands_in_for(request, mine) & {LENDER}
        if not mine:
            raise Problem("That is for its libraries to change", 403)
        if request.status in ILL_CLOSED:
            raise Problem(f"This request is {STATUS_LABELS[request.status]}")
        theirs = {"due_on", "item_barcode"}
        if (set(fields) & theirs) and LENDER not in mine:
            raise Problem("That is for the library lending it to change", 403)
        if (set(fields) - theirs) and BORROWER not in mine:
            raise Problem("That is for the library borrowing it to change", 403)
        if set(fields) & set(READER_FIELDS) and not access.may_see_readers_of(request.borrower_id):
            # Even to nothing: what it was isn't theirs to know, nor to lose.
            raise Problem("Only the staff of the library borrowing it can change who it is for", 403)
        if "due_on" in fields and (fields["due_on"] is None or request.status not in ("shipped", "received", "returned")):
            raise Problem("It isn't on loan" if fields["due_on"] else "Say when it is due back", 422)
        changed = [k for k, v in fields.items() if getattr(request, k) != v]
        for name in changed:
            setattr(request, name, fields[name])
        if changed:
            by = request.lender_id if set(changed) <= theirs else request.borrower_id
            # What changed, not to what: who it is for isn't kept here too.
            self._log(request, "changed", library_id=by, fields=sorted(changed))


def _fit(text: str | None, size: int = 200) -> str | None:
    return (text or "").strip()[:size] or None


# ---------------------------------------------------------------------------
# Finding them
# ---------------------------------------------------------------------------

def find(db: Session, org_id: uuid.UUID, request_id: uuid.UUID, access: Access, *, lock: bool = False) -> IllRequest | None:
    """A request, if it is one of the libraries' someone acts for."""
    query = db.query(IllRequest).filter(IllRequest.organization_id == org_id, IllRequest.request_id == request_id)
    if lock:
        query = query.with_for_update(of=IllRequest).populate_existing()
    found = query.first()
    return found if found is not None and sides(found, access) else None


def unread_by(side: str):
    """Whether the other library has written since ``side`` last read."""
    if side == BORROWER:
        own, read_at = IllRequest.borrower_id, IllRequest.borrower_read_at
    else:
        own, read_at = IllRequest.lender_id, IllRequest.lender_read_at
    return exists(select(IllMessage.message_id).where(
        IllMessage.request_id == IllRequest.request_id, IllMessage.library_id.is_distinct_from(own),
        IllMessage.lender_id == IllRequest.lender_id, or_(read_at.is_(None), IllMessage.at > read_at),
    ).correlate(IllRequest))


def needs(side: str, today: date):
    """The requests waiting for ``side`` to do something."""
    not_told = exists(select(IllSystemMessage.message_id).where(
        IllSystemMessage.request_id == IllRequest.request_id, IllSystemMessage.status == "failed",
    ).correlate(IllRequest))
    if side == BORROWER:
        mine, other = IllRequest.borrower_id, IllRequest.lender_id
        doing = or_(
            IllRequest.status.in_(("review", "unfilled")),
            and_(IllRequest.status == "received", IllRequest.due_on <= today + DUE_SOON, ~_outside(mine)),
            # To be passed on, to a library outside the group.
            and_(IllRequest.status == "asking", IllRequest.outside_status.is_(None), _outside(other)),
        )
    else:
        mine, other = IllRequest.lender_id, IllRequest.borrower_id
        doing = and_(~_outside(mine), or_(
            IllRequest.status.in_(("asking", "sending", "returned")),
            and_(IllRequest.status.in_(("shipped", "received")), IllRequest.renewal == "asked"),
        ))
    return or_(doing, and_(_outside(other), not_told),
               and_(IllRequest.status.notin_(ILL_CLOSED), ~_outside(mine), unread_by(side)))


def _outside(column):
    """Whether a library of a request's is outside the group."""
    return exists(select(IllLibrary.library_id).where(
        IllLibrary.library_id == column, IllLibrary.outside).correlate(IllRequest))


# ---------------------------------------------------------------------------
# Every hour
# ---------------------------------------------------------------------------

# How early in the day a library is sent its one email, where the group is.
DAILY_HOUR = 7


def run_scheduled(db: Session) -> dict:
    """Every group: ask the next library where one hasn't answered, or has
    opened; email libraries that like to be told once a day, and readers with
    something due; forget who old loans were for; hear from other systems, and
    tell them what they haven't been. Names each organization in every query:
    it is run by the database's owner, for all of them."""
    totals = {"expired": 0, "asked": 0, "forgotten": 0, "emailed": 0, "reminded": 0, "told": 0, "seen": 0, "failed": 0}
    for (org_id,) in db.query(IllSettings.organization_id).join(
        Organization, Organization.organization_id == IllSettings.organization_id,
    ).filter(Organization.status == "active").all():
        for name, step in (("expired", expire), ("asked", ask_waiting), ("forgotten", forget_patrons),
                           ("emailed", email_daily), ("reminded", remind_readers), ("told", ill_outside.deliver),
                           ("seen", ill_outside.look)):
            try:
                totals[name] += step(db, org_id)
                db.commit()
            except Exception:  # noqa: BLE001 - one group's failure must not stop the others
                db.rollback()
                totals["failed"] += 1
                logger.exception("Interlibrary loan: %s failed for org %s", step.__name__, org_id)
    return totals


def _each(db: Session, org_id: uuid.UUID, ids: list[uuid.UUID], still, act) -> int:
    """Do something to each request, if it is ``still`` to be done once no one
    else is doing anything to it, and save it before the next."""
    done = 0
    for request_id in ids:
        request = db.query(IllRequest).filter(
            IllRequest.organization_id == org_id, IllRequest.request_id == request_id,
        ).with_for_update(of=IllRequest, skip_locked=True).populate_existing().first()
        if request is None or not still(request):
            db.rollback()
            continue
        work = Work(db, org_id)
        act(work, request)
        db.commit()
        ill_mail.send(work.mail)
        done += 1
    return done


def expire(db: Session, org_id: uuid.UUID) -> int:
    """Ask the next library where one hasn't said."""
    today = library_time.today(db, org_id)
    ids = [r for (r,) in db.query(IllAttempt.request_id).filter(
        IllAttempt.organization_id == org_id, IllAttempt.status == "asked", IllAttempt.respond_by < today)]

    def late(request: IllRequest) -> bool:
        db.refresh(request, ["attempts"])
        return request.status == "asking" and any(a.status == "asked" and a.respond_by < today for a in request.attempts)

    def act(work: Work, request: IllRequest) -> None:
        lender_id = request.lender_id
        # One outside the group should stop looking.
        ill_outside.tell(work, request, request.lender, "cancelled")
        work._answer(request, "expired")
        work._log(request, "expired", library_id=lender_id)
        work.ask_next(request)

    return _each(db, org_id, ids, late, act)


def ask_waiting(db: Session, org_id: uuid.UUID) -> int:
    """Ask libraries that have opened."""
    ids = [r for (r,) in db.query(IllRequest.request_id).filter(
        IllRequest.organization_id == org_id, IllRequest.status == "asking", IllRequest.lender_id.is_(None))]
    moved = 0

    def act(work: Work, request: IllRequest) -> None:
        nonlocal moved
        work.ask_next(request)
        moved += request.lender_id is not None or request.status != "asking"

    _each(db, org_id, ids, lambda r: r.status == "asking" and r.lender_id is None, act)
    return moved


def forget_patrons(db: Session, org_id: uuid.UUID) -> int:
    """Forget who a request was for, some days after it is over: and what its
    library noted, which may say."""
    days = settings_of(db, org_id).forget_patron_days
    return db.query(IllRequest).filter(
        IllRequest.organization_id == org_id, IllRequest.status.in_(ILL_CLOSED),
        IllRequest.closed_at < library_time.now() - timedelta(days=days),
        or_(*(getattr(IllRequest, name).isnot(None) for name in READER_FIELDS)),
    ).update(dict.fromkeys(READER_FIELDS), synchronize_session=False)


def email_daily(db: Session, org_id: uuid.UUID) -> int:
    """Email the libraries that like to be told once a day, in the morning of
    a day they are open, if there is anything for them to do."""
    here = library_time.now().astimezone(library_time.zone(db, org_id))
    today = here.date()
    if here.hour < DAILY_HOUR:
        return 0
    closures = ill_libraries.closures_now(db, org_id, today)
    sent = 0
    for library in db.query(IllLibrary).filter(
        IllLibrary.organization_id == org_id, IllLibrary.is_active, ~IllLibrary.outside, IllLibrary.notify == "daily",
        IllLibrary.email.isnot(None), or_(IllLibrary.notified_on.is_(None), IllLibrary.notified_on < today),
    ).with_for_update(skip_locked=True).all():
        if not ill_libraries.open_on(library, today, closures):
            continue
        waiting = {
            side: db.query(func.count()).select_from(IllRequest).filter(
                IllRequest.organization_id == org_id, column == library.library_id, needs(side, today)).scalar()
            for side, column in ((BORROWER, IllRequest.borrower_id), (LENDER, IllRequest.lender_id))
        }
        library.notified_on = today
        if any(waiting.values()):
            ill_mail.send([ill_mail.daily(library, waiting[BORROWER], waiting[LENDER])])
            sent += 1
    return sent


def remind_readers(db: Session, org_id: uuid.UUID) -> int:
    """Remind readers, in the morning, of what is due back soon, and of what is
    overdue: each once, or again if it is renewed."""
    here = library_time.now().astimezone(library_time.zone(db, org_id))
    today = here.date()
    if here.hour < DAILY_HOUR:
        return 0
    reminded, due = IllRequest.reader_reminded_on, IllRequest.due_on
    ids = [r for (r,) in db.query(IllRequest.request_id).filter(
        IllRequest.organization_id == org_id, IllRequest.status == "received", IllRequest.patron_email.isnot(None),
        due <= today + REMIND_BEFORE,
        or_(reminded.is_(None), reminded < due - REMIND_BEFORE.days, and_(due < today, reminded <= due)))]
    sent = 0

    def act(work: Work, request: IllRequest) -> None:
        nonlocal sent
        request.reader_reminded_on = today
        work._tell_reader("overdue" if request.due_on < today else "due", request)
        sent += len(work.mail)

    _each(db, org_id, ids, lambda r: r.status == "received" and r.reader_reminded_on != today, act)
    return sent

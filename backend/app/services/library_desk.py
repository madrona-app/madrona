"""Lending and taking back, as the loan desk (routers/library_loans.py) and
a self-check machine (app/sip2/) both do it: the steps around
services/library_loans.py.

Lending locks the copy and then the patron, so two desks lending one copy,
or one patron at two machines, go one after another; refuses a copy on loan
already; lends by the rules; and fills the patron's hold the copy answers,
letting another copy put aside for that hold go to the next. Taking back
locks the loan's copy, checks the loan in (fining it if it was late), and
puts the copy aside for the next hold it can fill. A copy declared lost
that is taken back has been found: its charges are refunded as its policy
says (services/library_lost.py), and it too is put aside for a hold.

Neither commits. A loan made at the same moment as another of the same copy
raises ``IntegrityError`` from the flush: the caller rolls back.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import BibItem, LibraryCharge, LibraryHold, LibraryLoan, LibraryPatron
from app.services import library_calendar, library_holds, library_loans, library_lost, library_time

ON_LOAN = "This copy is on loan already; check it in first"
ON_LOAN_TO_PATRON = "This item is on loan already. Please take it to the desk."


def shelf_terms(db: Session, org_id: UUID) -> dict:
    """What putting a copy aside on the hold shelf needs: the library's date,
    its calendar, and how many open days a copy waits."""
    return {
        "today": library_time.today(db, org_id),
        "calendar": library_calendar.load(db, org_id),
        "days": library_holds.pickup_days(db, org_id),
    }


@dataclass
class Lent:
    loan: LibraryLoan
    # Another of the patron's holds' copies, put aside for them, that this
    # loan made free for the next hold.
    other: LibraryHold | None


def lend(
    db: Session,
    org_id: UUID,
    patron: LibraryPatron,
    item: BibItem,
    *,
    user_id: UUID | None,
    now: datetime,
    self_check_id: UUID | None = None,
    to_patron: bool = False,
) -> Lent:
    """Lend ``item`` to ``patron``, or raise ``LoanRefused`` saying why not
    (``to_patron``: said to the patron, at a self-check machine)."""
    # Two desks lending one copy: the second waits here, then finds it out.
    db.query(BibItem.item_id).filter(BibItem.item_id == item.item_id).with_for_update().one()
    db.refresh(item)
    # Limits count this patron's loans: one desk at a time per patron.
    db.query(LibraryPatron.patron_id).filter(LibraryPatron.patron_id == patron.patron_id).with_for_update().one()
    if library_loans.item_on_loan(db, org_id, item.item_id):
        raise library_loans.LoanRefused(ON_LOAN_TO_PATRON if to_patron else ON_LOAN)
    terms = shelf_terms(db, org_id)
    loan = library_loans.check_out(
        db, org_id, patron, item, user_id=user_id, now=now,
        today=terms["today"], zone=library_time.zone(db, org_id), calendar=terms["calendar"], to_patron=to_patron,
    )
    loan.lent_at_self_check_id = self_check_id
    loan.lent_via = "self_check" if self_check_id is not None else "desk"
    db.add(loan)
    item.updated_by_id = user_id
    item.updated_at = now
    item.last_seen_at = now
    db.flush()
    _, other = library_holds.fill(db, org_id, patron, item, loan, user_id=user_id, now=now, **terms)
    if other is not None:
        other.item.updated_by_id = user_id
        other.item.updated_at = now
    return Lent(loan, other)


@dataclass
class TakenBack:
    loan: LibraryLoan
    # The fine charged for coming back late, if any.
    charge: LibraryCharge | None
    # The hold the copy was put aside for, if one wanted it.
    hold: LibraryHold | None


def take_back(
    db: Session,
    org_id: UUID,
    loan: LibraryLoan,
    *,
    user_id: UUID | None,
    now: datetime,
    self_check_id: UUID | None = None,
) -> TakenBack:
    """Check in ``loan`` (locked by the caller), or raise ``LoanRefused`` if
    it was checked in already."""
    if loan.item is not None:
        db.query(BibItem.item_id).filter(BibItem.item_id == loan.item_id).with_for_update().one()
    charge = library_loans.check_in(
        db, org_id, loan, user_id=user_id, now=now,
        zone=library_time.zone(db, org_id), calendar=library_calendar.load(db, org_id),
    )
    loan.returned_at_self_check_id = self_check_id
    loan.returned_via = "self_check" if self_check_id is not None else "desk"
    hold = None
    if loan.item is not None:
        loan.item.updated_by_id = user_id
        loan.item.updated_at = now
        loan.item.last_seen_at = now
        hold = library_holds.put_aside(db, org_id, loan.item, user_id=user_id, now=now, **shelf_terms(db, org_id))
    return TakenBack(loan, charge, hold)


@dataclass
class FoundBack:
    found: library_lost.Found
    # The hold the copy was put aside for, if one wanted it.
    hold: LibraryHold | None


def take_back_lost(db: Session, org_id: UUID, loan: LibraryLoan, *, user_id: UUID | None, now: datetime) -> FoundBack:
    """``loan`` (locked by the caller) was declared lost and its copy is
    back: refund as its policy says, and put the copy aside for a hold or
    back on the shelf."""
    if loan.item is not None:
        db.query(BibItem.item_id).filter(BibItem.item_id == loan.item_id).with_for_update().one()
    found = library_lost.find(db, org_id, loan, user_id=user_id, now=now, zone=library_time.zone(db, org_id))
    hold = None
    if loan.item is not None:
        loan.item.last_seen_at = now
        hold = library_holds.put_aside(db, org_id, loan.item, user_id=user_id, now=now, **shelf_terms(db, org_id))
    return FoundBack(found, hold)

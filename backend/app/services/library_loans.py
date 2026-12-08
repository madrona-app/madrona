"""Loans: lending a copy to a patron, renewing it, and checking it in.

A copy is lent when:

- the patron's registration is current, no block stops them, and they
  don't owe the library its limit or more (services/library_fines.py);
- the copy is on the shelf (available): not requested in the reading room,
  not out already, not missing; or it is on the hold shelf, put aside for
  this patron's hold (services/library_holds.py);
- the circulation rules choose a policy that lends it, and the copy itself
  isn't kept in the library (library use only, restricted, withdrawn), as
  services/library_circulation_rules.py decides;
- the patron has fewer copies out under that policy than it allows.

The loan is due by the policy (services/library_circulation_rules.due_at),
moved off a day the library is closed as the policy says
(services/library_calendar.py), and the copy is checked out until it comes
back.

Renewing asks the rules again, as they are now, for the same copy and
patron: the policy must still lend it and allow another renewal, the
patron must still be registered, not blocked and not owing the limit, and
no other patron's hold may be waiting that the copy could fill. The new due date runs from
the renewal by the policy, and is never earlier than the one it replaces.

Checking in is always allowed, whatever the patron's state.

A loan may instead end by being declared lost (services/library_lost.py).

A loan that comes back, or is renewed, after it was due is fined for the
time it was overdue if its policy names a fine policy
(services/library_fines.py): the fine is charged before the due date moves.

Registrations and blocks are judged by the library's own date, and due
dates counted in its time zone (services/library_time.py).
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func
from sqlalchemy.orm import Session

from app.models import (
    BibHolding, BibItem, LibraryCharge, LibraryLoan, LibraryLoanPolicy, LibraryLoanRenewal, LibraryPatron,
)
from app.services import library_circulation_rules as rules
from app.services import library_fines, library_holds, library_items, library_patrons, library_time
from app.services.library_calendar import Calendar


class LoanRefused(ValueError):
    """A loan, or a step of one, that the rules above do not allow.
    ``status_code`` is 409: the refusal is about the state things are in."""

    status_code = 409


def is_open(loan: LibraryLoan) -> bool:
    return loan.returned_at is None


def is_overdue(loan: LibraryLoan, now: datetime) -> bool:
    return loan.returned_at is None and loan.due_at < now


def due_in_library(loan: LibraryLoan, zone: ZoneInfo) -> dict:
    """When ``loan`` is due, in the library's own time: the day, and the time
    only when it isn't the day's close (loans counted in hours)."""
    local = loan.due_at.astimezone(zone)
    at_close = (local.hour, local.minute) == (23, 59)
    return {"due_on": local.date().isoformat(), "due_time": None if at_close else local.strftime("%H:%M")}


def keep_due_days(db: Session, org_id: UUID, before: str | None, after: str | None) -> None:
    """The library's time zone changes from ``before`` to ``after``: what is
    out and due by the close of a day stays due by the close of that day, not
    at the moment it was in the old zone (a library set up in UTC that then
    says it is in New York would have them due, and fined, from 6:59 in the
    evening). Not committed."""
    before, after = library_time.known_zone(before), library_time.known_zone(after)
    if before == after:
        return
    local = func.timezone(before, LibraryLoan.due_at)
    db.query(LibraryLoan).filter(
        LibraryLoan.organization_id == org_id,
        LibraryLoan.returned_at.is_(None),
        func.to_char(local, "HH24:MI") == "23:59",
    ).update({LibraryLoan.due_at: func.timezone(after, local)}, synchronize_session=False)


def _patron_problem(patron: LibraryPatron, today: date, doing: str, verb: str) -> str | None:
    return (
        library_patrons.registration_problem(patron, today, doing)
        or library_patrons.blocked_problem(patron, today, verb)
    )


def borrowing_problem(db: Session, org_id: UUID, patron: LibraryPatron, today: date) -> str | None:
    """Why ``patron`` can't borrow anything today, if they can't: said to
    staff."""
    return _patron_problem(patron, today, "borrowing", "borrow") or library_fines.owing_problem(
        db, org_id, patron, "borrow",
    )


def open_loans_under(db: Session, org_id: UUID, patron_id: UUID, policy_id: UUID) -> int:
    return db.query(LibraryLoan).filter(
        LibraryLoan.organization_id == org_id,
        LibraryLoan.patron_id == patron_id,
        LibraryLoan.loan_policy_id == policy_id,
        LibraryLoan.returned_at.is_(None),
    ).count()


def check_out(
    db: Session,
    org_id: UUID,
    patron: LibraryPatron,
    item: BibItem,
    *,
    user_id: UUID | None,
    now: datetime,
    today: date,
    zone: ZoneInfo,
    calendar: Calendar,
    to_patron: bool = False,
) -> LibraryLoan:
    """Lend ``item`` to ``patron``, or raise ``LoanRefused`` saying why not.
    ``to_patron``: said to the patron, borrowing at a self-check machine,
    who is told what to do and never another patron's name or a policy's."""
    if to_patron:
        problem = library_patrons.problem_told_to_patron(patron, today, "borrow") or library_fines.owing_problem(
            db, org_id, patron, "borrow", online=True,
        )
    else:
        problem = borrowing_problem(db, org_id, patron, today)
    if problem:
        raise LoanRefused(problem)
    held = library_holds.ready_hold_on(db, org_id, item.item_id)
    if held is not None and held.patron_id != patron.patron_id:
        if to_patron:
            raise LoanRefused("This item is being kept for someone else. Please take it to the desk.")
        for_whom = library_patrons.display_name(held.patron) if held.patron is not None else "another patron"
        raise LoanRefused(
            f"This copy is on the hold shelf for {for_whom}, to collect by {library_time.day_text(held.pickup_by)}."
        )
    if item.status != "available" and held is None:
        if to_patron:
            raise LoanRefused("This item can't be borrowed now. Please take it to the desk.")
        label = library_items.STATUS_LABELS.get(item.status, item.status)
        raise LoanRefused(f"This copy is “{label}”, so it can't be lent now.")
    resolution = rules.resolve(db, org_id, item, patron)
    if not resolution.loanable:
        raise LoanRefused(
            "This item can't be borrowed. Please ask at the desk." if to_patron else resolution.reason
        )
    policy = resolution.policy
    if policy.max_loans is not None and open_loans_under(db, org_id, patron.patron_id, policy.loan_policy_id) >= policy.max_loans:
        if to_patron:
            raise LoanRefused(
                f"You have {policy.max_loans} item{'s' if policy.max_loans != 1 else ''} like this "
                "on loan already, as many as the library lends at once."
            )
        raise LoanRefused(
            f"{library_patrons.display_name(patron)} has {policy.max_loans} "
            f"loan{'s' if policy.max_loans != 1 else ''} under “{policy.name}” already, the most it allows."
        )
    loan = LibraryLoan(
        organization_id=org_id,
        patron_id=patron.patron_id,
        item_id=item.item_id,
        loan_policy_id=policy.loan_policy_id,
        loaned_at=now,
        loaned_by_id=user_id,
        due_at=rules.due_at(policy, now, zone, calendar),
        # Kept for the statistics after the loan stops naming the patron,
        # when it gets its borrower key (services/library_privacy.py).
        patron_category_id=patron.category_id,
    )
    loan.loan_policy = policy
    item.status = "checked_out"
    return loan


def renewal_problem(
    db: Session, org_id: UUID, loan: LibraryLoan, *, today: date, online: bool = False,
) -> tuple[str | None, LibraryLoanPolicy | None]:
    """Why ``loan`` can't be renewed today, if it can't, and the policy a
    renewal would be under. ``online``: said to the patron, renewing in the
    public catalog, who is told what they can do and never a policy's name;
    their registration and blocks are the caller's to tell them about."""
    if not is_open(loan):
        if loan.lost_at is not None:
            return ("This item can't be renewed. Ask the library." if online
                    else "This loan ended when the copy was declared lost."), None
        return ("This copy has been returned already." if online
                else "This loan is closed: the copy was checked in."), None
    patron, item = loan.patron, loan.item
    if patron is None or item is None:
        return ("This loan can't be renewed online. Ask the library." if online
                else "This loan's patron or copy has been deleted, so it can't be renewed."), None
    problem = _patron_problem(patron, today, "renewing", "renew loans") or library_fines.owing_problem(
        db, org_id, patron, "renew loans", online=online,
    )
    if problem:
        return problem, None
    resolution = rules.resolve(db, org_id, item, patron)
    if not resolution.loanable:
        return ("The library doesn't lend this copy any more, so it can't be renewed." if online
                else f"This loan can't be renewed: {resolution.reason}"), None
    policy = resolution.policy
    if library_holds.wanted_by_others(db, org_id, item, patron.patron_id, today):
        return ("Someone else is waiting for this title, so it can't be renewed." if online
                else "Another patron has a hold on this title, so this loan can't be renewed."), None
    if loan.renewals >= policy.max_renewals:
        times = f"{loan.renewals} time{'s' if loan.renewals != 1 else ''}"
        if online:
            return ("Loans like this can't be renewed." if policy.max_renewals == 0
                    else f"You've renewed this loan {times}, as often as the library allows."), None
        return (
            f"Loans under “{policy.name}” can't be renewed." if policy.max_renewals == 0
            else f"This loan has been renewed {times}, the most “{policy.name}” allows."
        ), None
    return None, policy


def renew(
    db: Session, org_id: UUID, loan: LibraryLoan, *, now: datetime, today: date, zone: ZoneInfo, calendar: Calendar,
    online: bool = False, user_id: UUID | None = None, self_check_id: UUID | None = None,
) -> LibraryCharge | None:
    """Renew an open loan, or raise ``LoanRefused`` saying why not
    (``online``: to the patron, see ``renewal_problem``). An overdue loan is
    fined first, under the policy it was lent under; the fine, if any, is
    returned. The renewal is recorded (``LibraryLoanRenewal``): at the
    self-check machine ``self_check_id``, else by the patron in the catalog
    when ``online``, else by staff at the desk."""
    problem, policy = renewal_problem(db, org_id, loan, today=today, online=online)
    if problem:
        raise LoanRefused(problem)
    charge = library_fines.charge_overdue(db, org_id, loan, until=now, user_id=user_id, zone=zone, calendar=calendar)
    due_before = loan.due_at
    loan.due_at = max(rules.due_at(policy, now, zone, calendar), loan.due_at)
    db.add(LibraryLoanRenewal(
        organization_id=org_id,
        loan_id=loan.loan_id,
        renewed_at=now,
        via="self_check" if self_check_id is not None else "catalog" if online else "desk",
        renewed_by_id=user_id,
        self_check_account_id=self_check_id,
        due_before=due_before,
        due_after=loan.due_at,
    ))
    loan.renewals += 1
    loan.last_renewed_at = now
    loan.loan_policy_id = policy.loan_policy_id
    loan.loan_policy = policy
    return charge


def check_in(
    db: Session,
    org_id: UUID,
    loan: LibraryLoan,
    *,
    user_id: UUID | None,
    now: datetime,
    zone: ZoneInfo,
    calendar: Calendar,
) -> LibraryCharge | None:
    """The copy is back: the loan closes and the copy is on the shelf again.
    A loan back late is fined; the fine, if any, is returned."""
    if not is_open(loan):
        raise LoanRefused("This copy was checked in already.")
    charge = library_fines.charge_overdue(db, org_id, loan, until=now, user_id=user_id, zone=zone, calendar=calendar)
    loan.returned_at = now
    loan.returned_by_id = user_id
    if loan.item is not None:
        loan.item.status = "available"
    return charge


# ---------------------------------------------------------------------------
# What an open loan holds
# ---------------------------------------------------------------------------

def _open_loan_on(db: Session, org_id: UUID, *conditions) -> bool:
    return db.query(exists().where(
        LibraryLoan.organization_id == org_id, LibraryLoan.returned_at.is_(None), *conditions,
    )).scalar()


def item_on_loan(db: Session, org_id: UUID, item_id: UUID) -> bool:
    return _open_loan_on(db, org_id, LibraryLoan.item_id == item_id)


def holding_on_loan(db: Session, org_id: UUID, holding_id: UUID) -> bool:
    return _open_loan_on(db, org_id, LibraryLoan.item_id.in_(
        db.query(BibItem.item_id).filter(BibItem.holding_id == holding_id)
    ))


def record_on_loan(db: Session, org_id: UUID, record_id: UUID) -> bool:
    return _open_loan_on(db, org_id, LibraryLoan.item_id.in_(
        db.query(BibItem.item_id).join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .filter(BibHolding.bib_record_id == record_id)
    ))


def open_loans_of(db: Session, org_id: UUID, patron_id: UUID) -> int:
    return db.query(LibraryLoan).filter(
        LibraryLoan.organization_id == org_id,
        LibraryLoan.patron_id == patron_id,
        LibraryLoan.returned_at.is_(None),
    ).count()

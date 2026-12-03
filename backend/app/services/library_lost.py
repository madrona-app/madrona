"""Lost copies: declaring a loan lost, what the patron is charged, and what
is refunded when the copy comes back.

Declaring lost. Staff declare an open loan lost when the copy isn't coming
back. The loan is fined for the time it was overdue until then, as if it
had come back (services/library_fines.py), and then charged under its fine
policy (models.LibraryFinePolicy) as that policy is now:

- for the copy: its own replacement cost, if the policy charges
  replacement costs and the copy has one; else the policy's lost-item fee,
  if it has one;
- the policy's processing fee, if it has one.

The loan ends: it no longer counts against the patron's limits, is no
longer overdue, and is fined no more. The copy is "lost". A loan under no
fine policy, or whose patron has been deleted, is charged nothing.

Found. A lost copy checked in has come back. The copy is on the shelf
again, or put aside for a hold (services/library_desk.py), and the loan says
when it was found. If it came back within the policy's refund days of being
declared lost (counted in the library's days; no refund days: whenever it
does), the charge for the copy is refunded when the policy says so, and the
processing fee when it says so: what is still owed on them no longer is (a
"found" action), and what was paid on them is owed back to the patron until
the library gives it back (``library_fines.refund``). What was waived
stays waived, and overdue fines stand: the copy was late. The fine policy
as it is when the copy comes back counts.

A copy declared lost can't be given another status by hand
(routers/library.py): it is found by checking it in, so that the patron's
charges are settled.

Declared lost automatically. A loan still out its fine policy's
``lost_after_days`` after its due day (counted in the library's days) is
declared lost as if by staff, on the schedule (tasks/library.py), and says
so (``lost_automatically``). The policy as it is then counts: a library may
change the days, and loans follow. Every query names the organization: the
schedule runs as the owner.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.models import (
    LIBRARY_LOST_CHARGE_KINDS,
    BibItem,
    LibraryCharge,
    LibraryFinePolicy,
    LibraryLoan,
    LibraryLoanPolicy,
)
from app.services import library_calendar, library_fines, library_loans, library_time
from app.services.library_calendar import Calendar
from app.services.library_fines import ZERO, money

logger = logging.getLogger(__name__)

#: Loans one run declares lost in a library at most; the rest go on the next.
MAX_AGED_PER_RUN = 500


@dataclass(frozen=True)
class LostFees:
    """What declaring a loan lost charges: for the copy (``for_copy``; its
    own replacement cost when ``from_copy``) and for processing."""

    for_copy: Decimal | None
    from_copy: bool
    processing: Decimal | None


def fees(loan: LibraryLoan) -> LostFees | None:
    """What declaring ``loan`` lost would charge under its fine policy as it
    is now; None when nothing."""
    policy = library_fines.fine_policy_of(loan)
    if policy is None or loan.patron_id is None:
        return None
    item = loan.item
    for_copy, from_copy = None, False
    if policy.charge_replacement_cost and item is not None and item.replacement_cost is not None:
        for_copy, from_copy = money(item.replacement_cost), True
    elif policy.lost_item_fee is not None:
        for_copy = money(policy.lost_item_fee)
    processing = money(policy.lost_processing_fee) if policy.lost_processing_fee is not None else None
    if for_copy is None and processing is None:
        return None
    return LostFees(for_copy, from_copy, processing)


@dataclass
class Declared:
    loan: LibraryLoan
    # The fine for the time it was overdue until it was declared lost.
    overdue: LibraryCharge | None
    # For the copy, then for processing.
    charges: list[LibraryCharge]


def declare(
    db: Session,
    org_id: UUID,
    loan: LibraryLoan,
    *,
    user_id: UUID | None,
    now: datetime,
    zone: ZoneInfo,
    calendar: Calendar,
    automatically: bool = False,
) -> Declared:
    """Declare ``loan`` (locked by the caller) lost, or raise
    ``LoanRefused`` if it isn't open. ``automatically``: by the schedule,
    not by staff. Doesn't commit."""
    if not library_loans.is_open(loan):
        raise library_loans.LoanRefused(
            "This loan ended when the copy was declared lost." if loan.lost_at is not None
            else "This loan is closed: the copy was checked in."
        )
    item = loan.item
    if item is not None:
        db.query(BibItem.item_id).filter(BibItem.item_id == item.item_id).with_for_update().one()
    overdue = library_fines.charge_overdue(
        db, org_id, loan, until=now, user_id=user_id, zone=zone, calendar=calendar,
    )
    charges = []
    lost = fees(loan)
    if lost is not None:
        for step, (kind, amount, description) in enumerate((
            ("lost", lost.for_copy, "Replacement cost" if lost.from_copy else None),
            ("lost_processing", lost.processing, None),
        ), start=1):
            if amount is None:
                continue
            charge = LibraryCharge(
                organization_id=org_id,
                patron_id=loan.patron_id,
                kind=kind,
                description=description,
                amount=amount,
                outstanding=amount,
                loan_id=loan.loan_id,
                item_id=loan.item_id,
                title=library_fines.title_of(item),
                item_label=library_fines.item_label(item),
                # After the overdue fine, charged at ``now``, and in this
                # order: the ledger lists, and payments cover, the oldest first.
                created_at=now + timedelta(microseconds=step),
                created_by_id=user_id,
            )
            db.add(charge)
            charges.append(charge)
    loan.returned_at = now
    loan.returned_by_id = user_id
    loan.lost_at = now
    loan.lost_automatically = automatically
    if item is not None:
        item.status = "lost"
        item.updated_by_id = user_id
        item.updated_at = now
    db.flush()
    return Declared(loan, overdue, charges)


def lost_loan_of(db: Session, org_id: UUID, item_id: UUID) -> LibraryLoan | None:
    """The copy's loan declared lost, if it hasn't come back."""
    return db.query(LibraryLoan).filter(
        LibraryLoan.organization_id == org_id,
        LibraryLoan.item_id == item_id,
        LibraryLoan.lost_at.isnot(None),
        LibraryLoan.found_at.is_(None),
    ).first()


@dataclass
class Found:
    loan: LibraryLoan
    # Whether it came back in time for the policy to refund anything.
    in_time: bool
    # What was owed on refunded charges and no longer is.
    no_longer_owed: Decimal = ZERO
    # What was paid on them and is now owed back to the patron.
    refund_due: Decimal = ZERO
    # Charges for the copy refunded, and those that stand.
    refunded: list[LibraryCharge] = field(default_factory=list)
    kept: list[LibraryCharge] = field(default_factory=list)


def find(
    db: Session,
    org_id: UUID,
    loan: LibraryLoan,
    *,
    user_id: UUID | None,
    now: datetime,
    zone: ZoneInfo,
) -> Found:
    """``loan``'s copy, declared lost, has come back: refund its charges as
    its policy says, and put the copy back on the shelf. The caller locks
    the loan and the copy, and puts the copy aside for a hold. Doesn't
    commit."""
    if loan.lost_at is None or loan.found_at is not None:
        raise library_loans.LoanRefused("This copy wasn't declared lost, or has been found already.")
    loan.found_at = now
    loan.found_by_id = user_id
    policy = library_fines.fine_policy_of(loan)
    days = policy.lost_refund_days if policy is not None else None
    lost_on, back_on = loan.lost_at.astimezone(zone).date(), now.astimezone(zone).date()
    found = Found(loan, in_time=policy is not None and (days is None or (back_on - lost_on).days <= days))
    charges = (
        db.query(LibraryCharge)
        .options(selectinload(LibraryCharge.actions))
        .filter(
            LibraryCharge.organization_id == org_id,
            LibraryCharge.loan_id == loan.loan_id,
            LibraryCharge.kind.in_(LIBRARY_LOST_CHARGE_KINDS),
        )
        .with_for_update(of=LibraryCharge)
        .order_by(LibraryCharge.created_at, LibraryCharge.charge_id)
        .all()
    )
    batch_id = uuid.uuid4()
    for charge in charges:
        refunds = found.in_time and (
            policy.refund_lost_fee if charge.kind == "lost" else policy.refund_processing_fee
        )
        if not refunds:
            found.kept.append(charge)
            continue
        found.refunded.append(charge)
        action = library_fines.no_longer_owed(db, org_id, charge, user_id=user_id, now=now, batch_id=batch_id)
        if action is not None:
            found.no_longer_owed = money(found.no_longer_owed + action.amount)
        back = money(library_fines.paid_on(charge) - library_fines.refunded_on(charge) - charge.refund_due)
        if back > 0:
            charge.refund_due = money(charge.refund_due + back)
            found.refund_due = money(found.refund_due + back)
    item = loan.item
    if item is not None:
        item.status = "available"
        item.updated_by_id = user_id
        item.updated_at = now
    db.flush()
    return found


# ---------------------------------------------------------------------------
# Declared lost automatically
# ---------------------------------------------------------------------------

def lost_on(loan: LibraryLoan, zone: ZoneInfo) -> date | None:
    """The day an open loan is declared lost automatically, under its fine
    policy as it is now; None if it never is."""
    if not library_loans.is_open(loan):
        return None
    policy = library_fines.fine_policy_of(loan)
    if policy is None or policy.lost_after_days is None:
        return None
    return loan.due_at.astimezone(zone).date() + timedelta(days=policy.lost_after_days)


def _may_be_due(db: Session, org_id: UUID, now: datetime) -> list[UUID]:
    """Open loans whose fine policy declares them lost after some days and
    that may have been out that long, oldest due first: more than the
    days less one since they were due, whatever the library's time zone.
    ``lost_on`` decides."""
    return [
        row[0] for row in (
            db.query(LibraryLoan.loan_id)
            .join(LibraryLoanPolicy, LibraryLoanPolicy.loan_policy_id == LibraryLoan.loan_policy_id)
            .join(LibraryFinePolicy, LibraryFinePolicy.fine_policy_id == LibraryLoanPolicy.fine_policy_id)
            .filter(
                LibraryLoan.organization_id == org_id,
                LibraryLoanPolicy.organization_id == org_id,
                LibraryFinePolicy.organization_id == org_id,
                LibraryLoan.returned_at.is_(None),
                LibraryFinePolicy.lost_after_days.isnot(None),
                LibraryLoan.due_at + func.make_interval(0, 0, 0, LibraryFinePolicy.lost_after_days - 1) < now,
            )
            .order_by(LibraryLoan.due_at, LibraryLoan.loan_id)
            .limit(MAX_AGED_PER_RUN + 1)
        )
    ]


@dataclass
class Aged:
    declared: list[Declared] = field(default_factory=list)
    failed: int = 0
    #: Loans left for the next run.
    more: bool = False


def age(db: Session, org_id: UUID, *, now: datetime) -> Aged:
    """Declare lost the library's loans still out on their ``lost_on``
    day or later. Each is committed as it goes; one being changed at the
    desk is left for the next run."""
    zone = library_time.zone(db, org_id)
    calendar = library_calendar.load(db, org_id)
    today = now.astimezone(zone).date()
    aged = Aged()
    loan_ids = _may_be_due(db, org_id, now)
    if len(loan_ids) > MAX_AGED_PER_RUN:
        loan_ids, aged.more = loan_ids[:MAX_AGED_PER_RUN], True
    for loan_id in loan_ids:
        try:
            loan = (
                db.query(LibraryLoan)
                .filter(LibraryLoan.loan_id == loan_id, LibraryLoan.organization_id == org_id)
                .with_for_update(of=LibraryLoan, skip_locked=True)
                .populate_existing()
                .first()
            )
            day = lost_on(loan, zone) if loan is not None else None
            if day is None or day > today:
                db.rollback()
                continue
            aged.declared.append(declare(
                db, org_id, loan, user_id=None, now=now, zone=zone, calendar=calendar, automatically=True,
            ))
            db.commit()
        except Exception:  # noqa: BLE001 - one loan's failure must not stop the others
            db.rollback()
            logger.exception("Declaring loan %s lost automatically failed for org %s", loan_id, org_id)
            aged.failed += 1
    return aged


def org_ids_aging(db: Session) -> list[UUID]:
    """Libraries with a fine policy that declares loans lost automatically."""
    return [
        row[0] for row in db.query(LibraryFinePolicy.organization_id)
        .filter(LibraryFinePolicy.lost_after_days.isnot(None)).distinct()
    ]


def run_scheduled(db: Session, now: datetime | None = None) -> dict:
    """Every library with the Library app on: declare lost the loans due to
    be."""
    from app.services.discovery_service import public_app_on

    now = now or library_time.now()
    totals = {"libraries": 0, "declared": 0, "failed": 0, "more": 0}
    for org_id in org_ids_aging(db):
        if not public_app_on(db, org_id, "library"):
            continue
        try:
            aged = age(db, org_id, now=now)
        except Exception:  # noqa: BLE001 - one library's failure must not stop the others
            db.rollback()
            logger.exception("Declaring loans lost automatically failed for org %s", org_id)
            continue
        totals["libraries"] += 1
        totals["declared"] += len(aged.declared)
        totals["failed"] += aged.failed
        totals["more"] += int(aged.more)
    return totals


# ---------------------------------------------------------------------------
# What a patron is told
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Bill:
    """What a loan declared lost was charged (``for_copy``, ``processing``),
    and what would be refunded if the copy came back by ``refund_by``
    (None: whenever it does), under its policy as it is now."""

    for_copy: Decimal | None
    processing: Decimal | None
    refundable: Decimal
    refund_by: date | None


def bills(db: Session, org_id: UUID, loans: list[LibraryLoan], zone: ZoneInfo) -> dict[UUID, Bill]:
    """Loans declared lost and not found -> their bill."""
    lost = [loan for loan in loans if loan.lost_at is not None and loan.found_at is None]
    if not lost:
        return {}
    charged: dict[UUID, dict[str, Decimal]] = {}
    rows = db.query(LibraryCharge.loan_id, LibraryCharge.kind, LibraryCharge.amount).filter(
        LibraryCharge.organization_id == org_id,
        LibraryCharge.loan_id.in_([loan.loan_id for loan in lost]),
        LibraryCharge.kind.in_(LIBRARY_LOST_CHARGE_KINDS),
    )
    for loan_id, kind, amount in rows:
        charged.setdefault(loan_id, {})[kind] = money(amount)
    out = {}
    for loan in lost:
        amounts = charged.get(loan.loan_id, {})
        policy = library_fines.fine_policy_of(loan)
        refundable = ZERO
        if policy is not None:
            if policy.refund_lost_fee:
                refundable += amounts.get("lost", ZERO)
            if policy.refund_processing_fee:
                refundable += amounts.get("lost_processing", ZERO)
        days = policy.lost_refund_days if policy is not None else None
        out[loan.loan_id] = Bill(
            for_copy=amounts.get("lost"),
            processing=amounts.get("lost_processing"),
            refundable=money(refundable),
            refund_by=loan.lost_at.astimezone(zone).date() + timedelta(days=days) if days else None,
        )
    return out

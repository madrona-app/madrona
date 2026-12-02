"""Fines and fees: what a patron owes the library, and what brings it down.

Overdue fines. A loan policy may name a fine policy
(models.LibraryFinePolicy). A loan under it that comes back late, or is
renewed late, is charged for the time it was overdue:

- by the day: each day after the due day, up to and including the day it
  came back, counts as one;
- by the hour: each hour or part of one after the due time counts as one;
- time the library is closed (services/library_calendar.py) is not counted,
  unless the policy counts closed days: a closed day is not a day, and the
  hours of a closed day are not hours;
- a loan back within the grace period (that many days or hours) is not
  fined at all; one back later is fined for all of them;
- a loan's overdue fines together come to no more than the policy's
  maximum, less any cancelled as made in error.

A fine is charged when the copy is checked in, or when an overdue loan is
renewed, for the time until then, and never twice for one due date: a
renewed loan has a new due date, and is fined again only if it misses that
too. While a loan is out and overdue, ``overdue_fine`` says what it would be
charged if it came back now, for the desk to tell the patron; nothing is
owed until it is charged. The fine policy as it is when the fine is charged
counts, and a charge never changes after: changing a policy changes only
fines charged later. A loan whose patron has been deleted is never fined.

Other charges. Staff may charge a patron for anything else (a lost card, a
damaged copy, photocopies), saying what it is for.

Bringing a charge down. A payment (by cash, card, cheque or other means)
or a waiver (the library forgiving it, saying why) may cover several of a
patron's charges, oldest first, and may be part of what is owed; never more
than is owed on the charges it covers, since the ledger keeps no credit. A
charge made in error may be cancelled, saying why, unless some of it has
been paid: what was paid stays paid, and the rest may be waived.

Limits. A patron who owes the library's ``fines_limit`` or more can't
borrow, renew or place holds (services/library_loans.py,
services/library_holds.py) until they pay it down. Returning, and using the
reading room, are never stopped by what they owe.

Money is in the library's currency (``LibrarySettings.currency``), to the
cent, rounded half up.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import (
    BibItem,
    LibraryCharge,
    LibraryChargeAction,
    LibraryFinePolicy,
    LibraryLoan,
    LibraryPatron,
    LibrarySettings,
)
from app.services import library_patrons
from app.services.library_calendar import Calendar

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
DEFAULT_CURRENCY = "USD"

KIND_LABELS = {"overdue": "Overdue fine", "manual": "Charge"}
ACTION_LABELS = {"payment": "Paid", "waiver": "Waived", "cancellation": "Cancelled"}
METHOD_LABELS = {"cash": "Cash", "card": "Card", "cheque": "Cheque", "other": "Other"}

# Symbols for the currencies most libraries using this will have; any other
# is written with its code.
_SYMBOLS = {"USD": "$", "GBP": "£", "EUR": "€", "AUD": "A$", "CAD": "CA$", "NZD": "NZ$", "JPY": "¥", "INR": "₹"}


class FineRefused(ValueError):
    """A charge, or a step on one, that the rules above do not allow.
    ``status_code`` is 409 when it is about the state things are in, 422
    when about what was asked."""

    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def money(value) -> Decimal:
    """To the cent, half up."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def format_money(amount: Decimal, currency: str) -> str:
    """"$5.00", "£0.25", "5.00 SEK"."""
    amount = money(amount)
    symbol = _SYMBOLS.get(currency)
    return f"{symbol}{amount:,}" if symbol else f"{amount:,} {currency}"


# ---------------------------------------------------------------------------
# The library's terms
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Terms:
    currency: str = DEFAULT_CURRENCY
    limit: Decimal | None = None


def terms(db: Session, org_id: UUID) -> Terms:
    row = db.query(LibrarySettings.currency, LibrarySettings.fines_limit).filter(
        LibrarySettings.organization_id == org_id,
    ).first()
    if row is None:
        return Terms()
    return Terms(currency=row.currency or DEFAULT_CURRENCY, limit=row.fines_limit)


# ---------------------------------------------------------------------------
# Overdue fines
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Overdue:
    """What a loan is fined for the time it was overdue: ``units`` days or
    hours counted, and the ``amount`` (nothing within the grace period, or
    once the maximum is reached)."""

    units: int
    unit: str
    amount: Decimal


def _closed_seconds(start: datetime, end: datetime, zone: ZoneInfo, calendar: Calendar) -> float:
    """How much of ``start`` to ``end`` falls on days the library is closed."""
    total = 0.0
    day = start.astimezone(zone).date()
    last = end.astimezone(zone).date()
    while day <= last:
        if not calendar.is_open(day):
            day_start = datetime.combine(day, time(0), tzinfo=zone)
            day_end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=zone)
            overlap = (min(end, day_end) - max(start, day_start)).total_seconds()
            total += max(overlap, 0.0)
        day += timedelta(days=1)
    return total


def overdue_units(
    policy: LibraryFinePolicy, due_at: datetime, until: datetime, zone: ZoneInfo, calendar: Calendar | None,
) -> int:
    """The days or hours a loan due at ``due_at`` and back (or renewed) at
    ``until`` was overdue, as the policy counts them."""
    if until <= due_at:
        return 0
    skip_closed = calendar is not None and not policy.count_closed_days
    if policy.overdue_fine_unit == "day":
        due_day, last = due_at.astimezone(zone).date(), until.astimezone(zone).date()
        days = ((due_day + timedelta(days=n)) for n in range(1, (last - due_day).days + 1))
        return sum(1 for day in days if not skip_closed or calendar.is_open(day))
    seconds = (until - due_at).total_seconds()
    if skip_closed:
        seconds -= _closed_seconds(due_at, until, zone, calendar)
    return max(math.ceil(seconds / 3600 - 1e-9), 0)


def overdue_fine(
    policy: LibraryFinePolicy,
    due_at: datetime,
    until: datetime,
    zone: ZoneInfo,
    calendar: Calendar | None,
    *,
    already: Decimal = ZERO,
) -> Overdue:
    """The fine for a loan due at ``due_at``, overdue until ``until``.
    ``already``: the loan's overdue fines charged before, which count
    towards the maximum."""
    units = overdue_units(policy, due_at, until, zone, calendar)
    if units == 0 or units <= policy.grace_period:
        return Overdue(units, policy.overdue_fine_unit, ZERO)
    amount = money(policy.overdue_fine * units)
    if policy.max_overdue_fine is not None:
        amount = max(min(amount, money(policy.max_overdue_fine) - already), ZERO)
    return Overdue(units, policy.overdue_fine_unit, amount)


def fine_policy_of(loan: LibraryLoan) -> LibraryFinePolicy | None:
    policy = loan.loan_policy
    return policy.fine_policy if policy is not None else None


def charged_overdue(db: Session, org_id: UUID, loan_ids) -> dict[UUID, Decimal]:
    """Each loan's overdue fines charged so far, less what was cancelled as
    made in error: what counts towards the policy's maximum."""
    loan_ids = {i for i in loan_ids if i is not None}
    if not loan_ids:
        return {}
    cancelled = (
        db.query(LibraryChargeAction.charge_id, func.sum(LibraryChargeAction.amount).label("amount"))
        .filter(LibraryChargeAction.organization_id == org_id, LibraryChargeAction.kind == "cancellation")
        .group_by(LibraryChargeAction.charge_id).subquery()
    )
    rows = (
        db.query(LibraryCharge.loan_id, func.sum(LibraryCharge.amount - func.coalesce(cancelled.c.amount, 0)))
        .outerjoin(cancelled, cancelled.c.charge_id == LibraryCharge.charge_id)
        .filter(
            LibraryCharge.organization_id == org_id,
            LibraryCharge.kind == "overdue",
            LibraryCharge.loan_id.in_(loan_ids),
        )
        .group_by(LibraryCharge.loan_id).all()
    )
    return {loan_id: money(total) for loan_id, total in rows}


def fine_so_far(
    loan: LibraryLoan, now: datetime, zone: ZoneInfo, calendar: Calendar, already: Decimal = ZERO,
) -> Overdue | None:
    """What an open, overdue loan would be fined if it came back now; None
    when it isn't overdue or its policy doesn't fine."""
    policy = fine_policy_of(loan)
    if policy is None or loan.returned_at is not None or loan.due_at >= now or loan.patron_id is None:
        return None
    return overdue_fine(policy, loan.due_at, now, zone, calendar, already=already)


def item_label(item: BibItem | None) -> str | None:
    """The copy as the ledger names it: "v.2, copy 1", or its barcode."""
    if item is None:
        return None
    parts = (item.enumeration, item.chronology, item.copy_number and f"copy {item.copy_number}")
    return ", ".join(p for p in parts if p) or (f"barcode {item.barcode}" if item.barcode else None)


def _title(item: BibItem | None) -> str | None:
    record = item.holding.record if item is not None and item.holding is not None else None
    return record.title if record is not None else None


def charge_overdue(
    db: Session,
    org_id: UUID,
    loan: LibraryLoan,
    *,
    until: datetime,
    user_id: UUID | None,
    zone: ZoneInfo,
    calendar: Calendar,
) -> LibraryCharge | None:
    """Charge ``loan`` for the time it was overdue until ``until`` (it came
    back, or is being renewed), before its due date moves on. Adds the
    charge to the session and returns it; None when there is nothing to
    charge."""
    policy = fine_policy_of(loan)
    if policy is None or loan.patron_id is None or until <= loan.due_at:
        return None
    exists = db.query(LibraryCharge.charge_id).filter(
        LibraryCharge.organization_id == org_id,
        LibraryCharge.kind == "overdue",
        LibraryCharge.loan_id == loan.loan_id,
        LibraryCharge.due_at == loan.due_at,
    ).first()
    if exists is not None:
        return None
    already = charged_overdue(db, org_id, [loan.loan_id]).get(loan.loan_id, ZERO)
    fine = overdue_fine(policy, loan.due_at, until, zone, calendar, already=already)
    if fine.amount <= 0:
        return None
    charge = LibraryCharge(
        organization_id=org_id,
        patron_id=loan.patron_id,
        kind="overdue",
        amount=fine.amount,
        outstanding=fine.amount,
        loan_id=loan.loan_id,
        item_id=loan.item_id,
        title=_title(loan.item),
        item_label=item_label(loan.item),
        due_at=loan.due_at,
        overdue_until=until,
        overdue_units=fine.units,
        overdue_unit=fine.unit,
        created_at=until,
        created_by_id=user_id,
    )
    db.add(charge)
    db.flush()
    return charge


def describe_overdue(units: int, unit: str) -> str:
    """"5 days overdue", "1 hour overdue"."""
    return f"{units} {unit}{'s' if units != 1 else ''} overdue"


# ---------------------------------------------------------------------------
# What a patron owes
# ---------------------------------------------------------------------------

def balances(db: Session, org_id: UUID, patron_ids) -> dict[UUID, Decimal]:
    patron_ids = {i for i in patron_ids if i is not None}
    if not patron_ids:
        return {}
    rows = (
        db.query(LibraryCharge.patron_id, func.sum(LibraryCharge.outstanding))
        .filter(
            LibraryCharge.organization_id == org_id,
            LibraryCharge.patron_id.in_(patron_ids),
            LibraryCharge.outstanding > 0,
        )
        .group_by(LibraryCharge.patron_id).all()
    )
    return {patron_id: money(total) for patron_id, total in rows}


def balance(db: Session, org_id: UUID, patron_id: UUID) -> Decimal:
    return balances(db, org_id, [patron_id]).get(patron_id, ZERO)


def owing_problem(db: Session, org_id: UUID, patron: LibraryPatron, doing: str, *, online: bool = False) -> str | None:
    """Why ``patron`` can't ``doing`` ("borrow", "renew loans", "place
    holds") while they owe the library's limit or more, if they do."""
    t = terms(db, org_id)
    if t.limit is None:
        return None
    owed = balance(db, org_id, patron.patron_id)
    if owed < money(t.limit):
        return None
    owed_text = format_money(owed, t.currency)
    if online:
        return f"You owe the library {owed_text}. Please pay at the library before you {doing}."
    return (
        f"{library_patrons.display_name(patron)} owes {owed_text}, at or over the library's limit of "
        f"{format_money(t.limit, t.currency)}, so they can’t {doing} until they pay it down."
    )


# ---------------------------------------------------------------------------
# Charging by hand
# ---------------------------------------------------------------------------

def add_charge(
    db: Session,
    org_id: UUID,
    patron: LibraryPatron,
    *,
    amount: Decimal,
    description: str,
    item: BibItem | None,
    user_id: UUID | None,
    now: datetime,
) -> LibraryCharge:
    amount = money(amount)
    if amount <= 0:
        raise FineRefused("A charge must be more than nothing.", 422)
    charge = LibraryCharge(
        organization_id=org_id,
        patron_id=patron.patron_id,
        kind="manual",
        description=description,
        amount=amount,
        outstanding=amount,
        item_id=item.item_id if item is not None else None,
        title=_title(item),
        item_label=item_label(item),
        created_at=now,
        created_by_id=user_id,
    )
    db.add(charge)
    return charge


# ---------------------------------------------------------------------------
# Payments, waivers, cancellations
# ---------------------------------------------------------------------------

def owed_charges(db: Session, org_id: UUID, patron_id: UUID, charge_ids=None) -> list[LibraryCharge]:
    """The patron's charges with something owed, oldest first, locked for
    the payment or waiver about to be recorded. ``charge_ids``: only these,
    each of which must be the patron's and still owed."""
    query = db.query(LibraryCharge).filter(
        LibraryCharge.organization_id == org_id, LibraryCharge.patron_id == patron_id,
    )
    if charge_ids is not None:
        wanted = set(charge_ids)
        charges = query.filter(LibraryCharge.charge_id.in_(wanted)).with_for_update().all()
        if len(charges) != len(wanted):
            raise FineRefused("One of those charges isn't this patron's.", 422)
        if any(c.outstanding <= 0 for c in charges):
            raise FineRefused("One of those charges is settled already.")
    else:
        charges = query.filter(LibraryCharge.outstanding > 0).with_for_update().all()
    return sorted(charges, key=lambda c: (c.created_at, str(c.charge_id)))


def _bring_down(
    db: Session,
    org_id: UUID,
    charges: list[LibraryCharge],
    kind: str,
    amount: Decimal,
    *,
    method: str | None,
    reference: str | None,
    note: str | None,
    user_id: UUID | None,
    now: datetime,
) -> list[LibraryChargeAction]:
    """Take ``amount`` off ``charges``, oldest first."""
    batch_id = uuid.uuid4()
    actions, left = [], amount
    for charge in charges:
        if left <= 0:
            break
        part = min(left, charge.outstanding)
        if part <= 0:
            continue
        charge.outstanding = money(charge.outstanding - part)
        left -= part
        action = LibraryChargeAction(
            organization_id=org_id,
            charge_id=charge.charge_id,
            kind=kind,
            amount=part,
            method=method,
            reference=reference,
            note=note,
            batch_id=batch_id,
            created_at=now,
            created_by_id=user_id,
        )
        action.charge = charge
        db.add(action)
        actions.append(action)
    return actions


def _amount_for(charges: list[LibraryCharge], amount: Decimal | None, currency: str, doing: str) -> Decimal:
    owed = money(sum((c.outstanding for c in charges), ZERO))
    if owed <= 0:
        raise FineRefused("Nothing is owed.")
    if amount is None:
        return owed
    amount = money(amount)
    if amount <= 0:
        raise FineRefused(f"Say how much to {doing}: more than nothing.", 422)
    if amount > owed:
        raise FineRefused(
            f"That's more than is owed on {'that charge' if len(charges) == 1 else 'those charges'} "
            f"({format_money(owed, currency)}).",
            422,
        )
    return amount


def pay(
    db: Session,
    org_id: UUID,
    patron_id: UUID,
    *,
    amount: Decimal,
    method: str,
    reference: str | None,
    note: str | None,
    charge_ids=None,
    user_id: UUID | None,
    now: datetime,
) -> list[LibraryChargeAction]:
    """Record a payment of ``amount`` towards the patron's charges (those
    given, or all they owe), oldest first."""
    charges = owed_charges(db, org_id, patron_id, charge_ids)
    amount = _amount_for(charges, amount, terms(db, org_id).currency, "pay")
    return _bring_down(
        db, org_id, charges, "payment", amount,
        method=method, reference=reference, note=note, user_id=user_id, now=now,
    )


def waive(
    db: Session,
    org_id: UUID,
    patron_id: UUID,
    *,
    amount: Decimal | None,
    reason: str,
    charge_ids=None,
    user_id: UUID | None,
    now: datetime,
) -> list[LibraryChargeAction]:
    """Forgive ``amount`` (empty: all of it) of the patron's charges (those
    given, or all they owe), oldest first."""
    charges = owed_charges(db, org_id, patron_id, charge_ids)
    amount = _amount_for(charges, amount, terms(db, org_id).currency, "waive")
    return _bring_down(
        db, org_id, charges, "waiver", amount, method=None, reference=None, note=reason, user_id=user_id, now=now,
    )


def paid_on(charge: LibraryCharge) -> Decimal:
    return money(sum((a.amount for a in charge.actions if a.kind == "payment"), ZERO))


def cancel(
    db: Session, org_id: UUID, charge: LibraryCharge, *, reason: str, user_id: UUID | None, now: datetime,
) -> LibraryChargeAction:
    """Cancel what is still owed on a charge made in error."""
    if charge.outstanding <= 0:
        raise FineRefused("This charge is settled already.")
    if paid_on(charge) > 0:
        raise FineRefused("Some of this charge has been paid, so it can't be cancelled. Waive the rest instead.")
    return _bring_down(
        db, org_id, [charge], "cancellation", charge.outstanding,
        method=None, reference=None, note=reason, user_id=user_id, now=now,
    )[0]


def settled_by(charge: LibraryCharge) -> dict[str, Decimal]:
    """How much of a charge was paid, waived and cancelled."""
    out = {kind: ZERO for kind in ACTION_LABELS}
    for action in charge.actions:
        out[action.kind] = money(out[action.kind] + action.amount)
    return out


def local_day_bounds(day_from: date, day_to: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """From the start of ``day_from`` to the end of ``day_to`` in the
    library's time zone."""
    return (
        datetime.combine(day_from, time(0), tzinfo=zone),
        datetime.combine(day_to + timedelta(days=1), time(0), tzinfo=zone),
    )

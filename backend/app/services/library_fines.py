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

A fine policy may charge nothing for being late (``overdue_fine`` empty),
in a library that charges only for lost copies.

Lost copies. A loan declared lost is charged for the copy and for
processing it, and refunded if the copy comes back
(services/library_lost.py).

Other charges. Staff may charge a patron for anything else (a lost card, a
damaged copy, photocopies), saying what it is for.

Bringing a charge down. A payment (by cash, card, cheque or other means)
or a waiver (the library forgiving it, saying why) may cover several of a
patron's charges, oldest first, and may be part of what is owed; never more
than is owed on the charges it covers, since the ledger keeps no credit. A
charge made in error may be cancelled, saying why, unless some of it has
been paid: what was paid stays paid, and the rest may be waived.

Giving money back. What was paid on a lost copy's charges that are
refunded when it comes back is owed back to the patron (``refund_due``),
until the library records giving it back, by cash, card, cheque or other
means: a refund may cover several charges, oldest first, and may be part of
what is owed back, never more.

Setting off. A patron who is owed money back and owes the library too may
have one put towards the other (``set_off``): what is owed back comes down,
and what they owe comes down the same, oldest first on each side, a refund
and a payment by ``set_off`` in one batch. No money changes hands, so the
day's payments and refunds leave it out.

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
    LIBRARY_PAYMENT_METHODS,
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

KIND_LABELS = {
    "overdue": "Overdue fine", "lost": "Lost copy", "lost_processing": "Processing fee", "manual": "Charge",
}
ACTION_LABELS = {
    "payment": "Paid", "waiver": "Waived", "cancellation": "Cancelled", "found": "Copy came back",
    "refund": "Refunded",
}
METHOD_LABELS = {"cash": "Cash", "card": "Card", "cheque": "Cheque", "other": "Other", "set_off": "Set-off"}
# The methods that move money; a set-off moves none.
MONEY_METHODS = LIBRARY_PAYMENT_METHODS
SET_OFF = "set_off"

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


def fines_late(policy: LibraryFinePolicy | None) -> bool:
    """Whether loans under ``policy`` are fined for being late."""
    return policy is not None and policy.overdue_fine is not None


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
    if not fines_late(policy) or loan.returned_at is not None or loan.due_at >= now or loan.patron_id is None:
        return None
    return overdue_fine(policy, loan.due_at, now, zone, calendar, already=already)


def item_label(item: BibItem | None) -> str | None:
    """The copy as the ledger names it: "v.2, copy 1", or its barcode."""
    if item is None:
        return None
    parts = (item.enumeration, item.chronology, item.copy_number and f"copy {item.copy_number}")
    return ", ".join(p for p in parts if p) or (f"barcode {item.barcode}" if item.barcode else None)


def title_of(item: BibItem | None) -> str | None:
    """The copy's title as the ledger names it."""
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
    if not fines_late(policy) or loan.patron_id is None or until <= loan.due_at:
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
        title=title_of(loan.item),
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


def refunds_due(db: Session, org_id: UUID, patron_ids) -> dict[UUID, Decimal]:
    """What the library owes each patron back."""
    patron_ids = {i for i in patron_ids if i is not None}
    if not patron_ids:
        return {}
    rows = (
        db.query(LibraryCharge.patron_id, func.sum(LibraryCharge.refund_due))
        .filter(
            LibraryCharge.organization_id == org_id,
            LibraryCharge.patron_id.in_(patron_ids),
            LibraryCharge.refund_due > 0,
        )
        .group_by(LibraryCharge.patron_id).all()
    )
    return {patron_id: money(total) for patron_id, total in rows}


def refund_due(db: Session, org_id: UUID, patron_id: UUID) -> Decimal:
    return refunds_due(db, org_id, [patron_id]).get(patron_id, ZERO)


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
        title=title_of(item),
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
    against: str = "outstanding",
    batch_id: uuid.UUID | None = None,
) -> list[LibraryChargeAction]:
    """Take ``amount`` off ``charges``, oldest first: off what is owed on
    them, or (``against`` ``refund_due``) what is owed back."""
    batch_id = batch_id or uuid.uuid4()
    actions, left = [], amount
    for charge in charges:
        if left <= 0:
            break
        part = min(left, getattr(charge, against))
        if part <= 0:
            continue
        setattr(charge, against, money(getattr(charge, against) - part))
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


def no_longer_owed(
    db: Session, org_id: UUID, charge: LibraryCharge, *, user_id: UUID | None, now: datetime, batch_id: uuid.UUID,
) -> LibraryChargeAction | None:
    """The lost copy ``charge`` is for came back: what is still owed on it
    no longer is (services/library_lost.py)."""
    if charge.outstanding <= 0:
        return None
    return _bring_down(
        db, org_id, [charge], "found", charge.outstanding,
        method=None, reference=None, note=None, user_id=user_id, now=now, batch_id=batch_id,
    )[0]


def owed_back_charges(db: Session, org_id: UUID, patron_id: UUID, charge_ids=None) -> list[LibraryCharge]:
    """The patron's charges with something owed back on them, oldest first,
    locked for the refund about to be recorded. ``charge_ids``: only these,
    each of which must be the patron's with something owed back."""
    query = db.query(LibraryCharge).filter(
        LibraryCharge.organization_id == org_id, LibraryCharge.patron_id == patron_id,
    )
    if charge_ids is not None:
        wanted = set(charge_ids)
        charges = query.filter(LibraryCharge.charge_id.in_(wanted)).with_for_update().all()
        if len(charges) != len(wanted):
            raise FineRefused("One of those charges isn't this patron's.", 422)
        if any(c.refund_due <= 0 for c in charges):
            raise FineRefused("Nothing is owed back on one of those charges.")
    else:
        charges = query.filter(LibraryCharge.refund_due > 0).with_for_update().all()
    return sorted(charges, key=lambda c: (c.created_at, str(c.charge_id)))


def refunded_on(charge: LibraryCharge) -> Decimal:
    return money(sum((a.amount for a in charge.actions if a.kind == "refund"), ZERO))


def refund(
    db: Session,
    org_id: UUID,
    patron_id: UUID,
    *,
    amount: Decimal | None,
    method: str,
    reference: str | None,
    note: str | None,
    charge_ids=None,
    user_id: UUID | None,
    now: datetime,
) -> list[LibraryChargeAction]:
    """Record giving back ``amount`` (empty: all of it) of what is owed back
    to the patron on their charges (those given, or all), oldest first."""
    charges = owed_back_charges(db, org_id, patron_id, charge_ids)
    due = money(sum((c.refund_due for c in charges), ZERO))
    if due <= 0:
        raise FineRefused("Nothing is owed back.")
    if amount is not None:
        amount = money(amount)
        if amount <= 0:
            raise FineRefused("Say how much to give back: more than nothing.", 422)
        if amount > due:
            raise FineRefused(
                f"That's more than is owed back ({format_money(due, terms(db, org_id).currency)}).", 422,
            )
    return _bring_down(
        db, org_id, charges, "refund", amount if amount is not None else due,
        method=method, reference=reference, note=note, user_id=user_id, now=now, against="refund_due",
    )


def set_off(
    db: Session,
    org_id: UUID,
    patron_id: UUID,
    *,
    amount: Decimal | None,
    note: str | None,
    charge_ids=None,
    user_id: UUID | None,
    now: datetime,
) -> tuple[list[LibraryChargeAction], list[LibraryChargeAction]]:
    """Put ``amount`` (empty: as much as can be) of what is owed back to the
    patron towards what they owe on their charges (those given, or all),
    oldest first on each side: the refunds and the payments, by ``set_off``,
    in one batch."""
    owed = owed_charges(db, org_id, patron_id, charge_ids)
    back = owed_back_charges(db, org_id, patron_id)
    currency = terms(db, org_id).currency
    owed_total = money(sum((c.outstanding for c in owed), ZERO))
    back_total = money(sum((c.refund_due for c in back), ZERO))
    if back_total <= 0:
        raise FineRefused("Nothing is owed back to them.")
    if owed_total <= 0:
        raise FineRefused("Nothing is owed.")
    if amount is None:
        amount = min(owed_total, back_total)
    else:
        amount = money(amount)
        if amount <= 0:
            raise FineRefused("Say how much to set off: more than nothing.", 422)
        if amount > back_total:
            raise FineRefused(f"That's more than is owed back to them ({format_money(back_total, currency)}).", 422)
        if amount > owed_total:
            raise FineRefused(
                f"That's more than is owed on {'that charge' if len(owed) == 1 else 'those charges'} "
                f"({format_money(owed_total, currency)}).",
                422,
            )
    batch_id = uuid.uuid4()
    refunds = _bring_down(
        db, org_id, back, "refund", amount, method=SET_OFF, reference=None, note=note,
        user_id=user_id, now=now, against="refund_due", batch_id=batch_id,
    )
    payments = _bring_down(
        db, org_id, owed, "payment", amount, method=SET_OFF, reference=None, note=note,
        user_id=user_id, now=now, batch_id=batch_id,
    )
    return refunds, payments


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

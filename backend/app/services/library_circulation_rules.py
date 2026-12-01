"""Circulation rules: which loan policy applies to a copy for a patron, and
when a loan under it is due.

A rule names any of four things, each empty for "any":

- a shelving location, which covers copies there and anywhere below it;
- a patron category;
- a loan type (the copy's loan type for now, else its own);
- a material type.

Of the rules that match a copy and a patron, the one naming the most wins.
Between rules naming as many, the one naming a loan type wins, then one
naming a location (the closer to the copy, the stronger), then a patron
category, then a material type. This follows FOLIO's default ordering of
its rule criteria, and each combination is stored once, so the winner is
never a tie. With no matching rule, copies are for use in the library only:
a library that has set no rules lends nothing.

The copy itself can keep it in the library whatever the rule says: a copy
marked library use only, or restricted, is not lent, and a withdrawn copy
is no longer the library's to lend.

A due date that falls on a day the library is closed moves as the policy
says (services/library_calendar.py).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.models import BibHolding, BibItem, LibraryCirculationRule, LibraryLoanPolicy, LibraryPatron
from app.services import library_calendar, library_holdings, library_items
from app.services.library_locations import location_and_ancestors


@dataclass(frozen=True)
class Resolution:
    """What applies: the rule (None when none matches), its policy, whether
    the copy can be lent, and why not when it can't."""

    rule: LibraryCirculationRule | None
    policy: LibraryLoanPolicy | None
    loanable: bool
    reason: str | None


NO_RULE = "No circulation rule covers this copy, so it is for use in the library only."


def _rank(rule: LibraryCirculationRule, depth_of: dict[UUID, int]) -> tuple:
    named = sum(x is not None for x in (rule.location_id, rule.patron_category_id, rule.loan_type_id, rule.material_type_id))
    return (
        named,
        rule.loan_type_id is not None,
        depth_of.get(rule.location_id, -1) if rule.location_id is not None else -1,
        rule.patron_category_id is not None,
        rule.material_type_id is not None,
    )


def matching_rules(
    db: Session,
    org_id: UUID,
    *,
    location_id: UUID | None,
    patron_category_id: UUID | None,
    loan_type_id: UUID | None,
    material_type_id: UUID | None,
) -> list[LibraryCirculationRule]:
    """Every rule that matches, strongest first."""
    chain = location_and_ancestors(db, org_id, location_id)
    # Nearer locations are stronger: the copy's own is deepest.
    depth_of = {loc: len(chain) - i for i, loc in enumerate(chain)}
    R = LibraryCirculationRule

    def matcher(column, value):
        return column.is_(None) if value is None else or_(column.is_(None), column == value)

    rules = (
        db.query(R)
        .options(selectinload(R.loan_policy))
        .filter(
            R.organization_id == org_id,
            or_(R.location_id.is_(None), R.location_id.in_(chain)) if chain else R.location_id.is_(None),
            matcher(R.patron_category_id, patron_category_id),
            matcher(R.loan_type_id, loan_type_id),
            matcher(R.material_type_id, material_type_id),
        )
        .all()
    )
    return sorted(rules, key=lambda r: _rank(r, depth_of), reverse=True)


def copy_problem(item: BibItem) -> str | None:
    """Why the copy itself is not lent, whatever the rule."""
    if item.withdrawn:
        return "This copy has been withdrawn."
    if item.not_for_loan:
        return "This copy is for use in the library only."
    if item.restricted:
        return "This copy is restricted, so it is not lent."
    return None


def resolve(db: Session, org_id: UUID, item: BibItem, patron: LibraryPatron | None) -> Resolution:
    """The rule and policy for lending ``item`` to ``patron`` (None: a patron
    in no category, so only rules for any category apply)."""
    holding: BibHolding = item.holding
    loan_type = library_items.effective_loan_type(item)
    rules = matching_rules(
        db,
        org_id,
        location_id=library_holdings.effective_location_id(item, holding),
        patron_category_id=patron.category_id if patron is not None else None,
        loan_type_id=loan_type.loan_type_id if loan_type is not None else None,
        material_type_id=item.material_type_id,
    )
    rule = rules[0] if rules else None
    policy = rule.loan_policy if rule is not None else None
    reason = copy_problem(item)
    if reason is None and policy is None:
        reason = NO_RULE
    if reason is None and not policy.loanable:
        reason = f"Under “{policy.name}”, copies like this are for use in the library only."
    return Resolution(rule=rule, policy=policy, loanable=reason is None, reason=reason)


def _add_months(day: date, months: int) -> date:
    years, index = divmod(day.month - 1 + months, 12)
    year, month = day.year + years, index + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def due_at(
    policy: LibraryLoanPolicy, start: datetime, zone: ZoneInfo, calendar: library_calendar.Calendar | None = None,
) -> datetime:
    """When a loan made at ``start`` is due. Hours run from the moment; days,
    weeks and months end at the close of the last day, 23:59 in the
    library's time zone, as most libraries count them. With the library's
    ``calendar``, a due date on a closed day moves as the policy says
    (services/library_calendar.py)."""
    if not policy.loanable or policy.loan_period is None:
        raise ValueError("A policy that does not lend has no due date")

    def _settle(due: datetime) -> datetime:
        if calendar is None:
            return due
        return library_calendar.off_closed_days(due, start, zone, calendar, policy.closed_day_due)

    if policy.loan_period_unit == "hours":
        return _settle(start + timedelta(hours=policy.loan_period))
    local_day = start.astimezone(zone).date()
    if policy.loan_period_unit == "days":
        last = local_day + timedelta(days=policy.loan_period)
    elif policy.loan_period_unit == "weeks":
        last = local_day + timedelta(weeks=policy.loan_period)
    else:
        last = _add_months(local_day, policy.loan_period)
    return _settle(datetime.combine(last, time(23, 59), tzinfo=zone))

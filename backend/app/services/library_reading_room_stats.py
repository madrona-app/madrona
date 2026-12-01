"""Reading-room statistics, by the SAA/ACRL-RBMS "Standardized Statistical
Measures and Metrics for Public Services in Archival Repositories and Special
Collections Libraries" (2018).

Everything is counted from the hand-outs of requested copies
(``LibraryRequestUse``), by the day each was handed out in the library's own
time zone, midnight to midnight, as the standard counts days:

- **Checkouts** (4.1 All Checkouts, 4.2 Reading Room Use): every hand-out.
  A copy handed out again after lunch counts twice; a copy kept on hold at
  the desk counts nothing.
- **User days** (3.1): each patron once on each day they were handed
  something. A researcher who came and was handed nothing is not counted:
  visits are not recorded apart from hand-outs.
- **Usage hours** (4.3): the time from each hand-out to its return. A copy
  still out is counted as a checkout but not in the hours.
- **Unique users** (1.4): each patron once in the period; split into internal
  and external (1.1 User Association) by whether their patron category is
  ``associated`` with the library, and by category (1.2 User Affiliation).
  The category is the patron's current one.
- **Registered users** (1.3): patrons whose registration covers any of the
  period, leaving out those blocked for all of it, as the standard leaves
  out suspended or blocked users; **new registrations**, those that started
  in it; **returning users**, users in the period who registered before it
  began.

A patron who has been deleted is no longer known: each of their past
requests counts as its own user.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import Date, String, and_, case, cast, distinct, func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    BibHolding,
    BibItem,
    BibRecord,
    LibraryPatron,
    LibraryPatronBlock,
    LibraryPatronCategory,
    LibraryRequest,
    LibraryRequestUse,
)
from app.services.library_locations import location_paths

MOST_USED = 10


def _local_day(column, tz: str):
    """The calendar day of a timestamp in the library's time zone."""
    return cast(func.timezone(tz, column), Date)


def _hours(minutes) -> float:
    return round(float(minutes or 0) / 60, 2)


def _ratio(a, b) -> float | None:
    return round(a / b, 2) if b else None


def statistics(db: Session, org_id: UUID, start: date, end: date, tz: str) -> dict:
    U, R = LibraryRequestUse, LibraryRequest
    day = _local_day(U.issued_at, tz)
    # A deleted patron is cleared from their requests: each such request
    # stands for its own user.
    user = func.coalesce(cast(R.patron_id, String), func.concat("request:", cast(R.request_id, String)))
    minutes = case(
        (U.returned_at.isnot(None), func.extract("epoch", U.returned_at - U.issued_at) / 60),
        else_=None,
    )
    uses = (
        select(
            day.label("day"),
            func.to_char(day, "YYYY-MM").label("month"),
            user.label("user_key"),
            R.patron_id.label("patron_id"),
            R.item_id.label("item_id"),
            minutes.label("minutes"),
            U.returned_at.label("returned_at"),
        )
        .join(R, R.request_id == U.request_id)
        .where(U.organization_id == org_id, day >= start, day <= end)
        .cte("uses")
    )
    user_day = func.concat(uses.c.user_key, "|", cast(uses.c.day, String))

    def measures(*extra):
        return (
            *extra,
            func.count().label("checkouts"),
            func.count(distinct(user_day)).label("user_days"),
            func.count(distinct(uses.c.user_key)).label("unique_users"),
            func.sum(uses.c.minutes).label("minutes"),
        )

    def row_measures(row) -> dict:
        return {
            "checkouts": row.checkouts,
            "user_days": row.user_days,
            "unique_users": row.unique_users,
            "usage_hours": _hours(row.minutes),
        }

    totals = db.execute(select(
        *measures(
            func.count(distinct(uses.c.day)).label("days_open"),
            func.count().filter(uses.c.returned_at.is_(None)).label("still_out"),
            func.count().filter(uses.c.returned_at.isnot(None)).label("returned"),
        )
    ).select_from(uses)).one()

    by_month = [
        {"month": r.month, **row_measures(r)}
        for r in db.execute(
            select(*measures(uses.c.month)).select_from(uses).group_by(uses.c.month).order_by(uses.c.month)
        )
    ]

    P, C = LibraryPatron, LibraryPatronCategory
    category_rows = db.execute(
        select(*measures(
            C.patron_category_id, C.name, func.coalesce(C.associated, False).label("associated"),
            (uses.c.patron_id.is_(None)).label("patron_deleted"),
        ))
        .select_from(uses)
        .outerjoin(P, P.patron_id == uses.c.patron_id)
        .outerjoin(C, C.patron_category_id == P.category_id)
        .group_by(C.patron_category_id, C.name, C.associated, uses.c.patron_id.is_(None))
    ).all()
    by_category = sorted(
        (
            {
                "category_id": str(r.patron_category_id) if r.patron_category_id else None,
                "category_name": r.name,
                "associated": bool(r.associated),
                "patron_deleted": bool(r.patron_deleted),
                **row_measures(r),
            }
            for r in category_rows
        ),
        # Named categories by name, then patrons with none, then deleted ones.
        key=lambda c: (c["patron_deleted"], c["category_name"] is None, (c["category_name"] or "").lower()),
    )
    internal = db.execute(
        select(func.count(distinct(uses.c.user_key)))
        .select_from(uses)
        .join(P, P.patron_id == uses.c.patron_id)
        .join(C, C.patron_category_id == P.category_id)
        .where(C.associated.is_(True))
    ).scalar() or 0

    I, H = BibItem, BibHolding
    shelved = func.coalesce(I.location_id, H.location_id)
    paths = location_paths(db, org_id)
    by_location = sorted(
        (
            {
                "location_id": str(r.location_id) if r.location_id else None,
                "location_path": paths[r.location_id].path if r.location_id in paths else None,
                "copy_deleted": bool(r.copy_deleted),
                "checkouts": r.checkouts,
            }
            for r in db.execute(
                select(
                    shelved.label("location_id"),
                    (uses.c.item_id.is_(None)).label("copy_deleted"),
                    func.count().label("checkouts"),
                )
                .select_from(uses)
                .outerjoin(I, I.item_id == uses.c.item_id)
                .outerjoin(H, H.holding_id == I.holding_id)
                .group_by(shelved, uses.c.item_id.is_(None))
            )
        ),
        key=lambda loc: (loc["copy_deleted"], loc["location_path"] is None, (loc["location_path"] or "").lower()),
    )

    B = BibRecord
    most_used = [
        {"bib_record_id": str(r.bib_record_id), "title": r.title, "checkouts": r.checkouts, "unique_users": r.users}
        for r in db.execute(
            select(
                B.bib_record_id, B.title,
                func.count().label("checkouts"), func.count(distinct(uses.c.user_key)).label("users"),
            )
            .select_from(uses)
            .join(I, I.item_id == uses.c.item_id)
            .join(H, H.holding_id == I.holding_id)
            .join(B, B.bib_record_id == H.bib_record_id)
            .group_by(B.bib_record_id, B.title)
            .order_by(func.count().desc(), func.lower(B.title), B.bib_record_id)
            .limit(MOST_USED)
        )
    ]

    # Blocked from the first day to the last. A block lifted during a day
    # stopped them for only part of it.
    PB = LibraryPatronBlock
    blocked_throughout = select(PB.block_id).where(
        PB.patron_id == P.patron_id,
        PB.starts_on <= start,
        or_(PB.ends_on.is_(None), PB.ends_on >= end),
        or_(PB.lifted_at.is_(None), _local_day(PB.lifted_at, tz) > end),
    ).exists()
    registered = db.execute(select(
        func.count().filter(and_(
            P.registered_on <= end, or_(P.expires_on.is_(None), P.expires_on >= start),
            ~blocked_throughout,
        )).label("registered"),
        func.count().filter(P.registered_on.between(start, end)).label("new"),
    ).where(P.organization_id == org_id)).one()
    returning = db.execute(
        select(func.count(distinct(uses.c.patron_id)))
        .select_from(uses)
        .join(P, P.patron_id == uses.c.patron_id)
        .where(P.registered_on < start)
    ).scalar() or 0

    created_day = _local_day(R.created_at, tz)
    closed_day = _local_day(R.closed_at, tz)
    requests = db.execute(select(
        func.count().filter(and_(created_day >= start, created_day <= end)).label("placed"),
        func.count().filter(and_(R.status == "completed", closed_day >= start, closed_day <= end)).label("finished"),
        func.count().filter(and_(R.status == "cancelled", closed_day >= start, closed_day <= end)).label("cancelled"),
    ).where(R.organization_id == org_id)).one()

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "timezone": tz,
        "totals": {
            **row_measures(totals),
            "days_open": totals.days_open,
            "still_out": totals.still_out,
            "internal_users": internal,
            "external_users": totals.unique_users - internal,
            "registered_users": registered.registered,
            "new_registrations": registered.new,
            "returning_users": returning,
            "requests_placed": requests.placed,
            "requests_finished": requests.finished,
            "requests_cancelled": requests.cancelled,
            "checkouts_per_user_day": _ratio(totals.checkouts, totals.user_days),
            "user_days_per_day_open": _ratio(totals.user_days, totals.days_open),
            "average_use_minutes": round(float(totals.minutes) / totals.returned) if totals.returned else None,
        },
        "by_month": by_month,
        "by_category": by_category,
        "by_location": by_location,
        "most_used": most_used,
    }


__all__ = ["MOST_USED", "statistics"]

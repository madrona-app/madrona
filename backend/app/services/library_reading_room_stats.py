"""Reading-room statistics, by the SAA/ACRL-RBMS "Standardized Statistical
Measures and Metrics for Public Services in Archival Repositories and Special
Collections Libraries" (2018).

Everything is counted from the sign-in register (``LibraryVisit``) and the
hand-outs of requested copies (``LibraryRequestUse``), by the day each
happened in the library's own time zone, midnight to midnight, as the
standard counts days:

- **User days** (3.1): each patron once on each day they signed in or were
  handed something, however often they came and went.
- **User hours** (3.2): the time from signing in to signing out, counted
  within the day the visit began. A patron still signed in is a user day but
  not in the hours.
- **Checkouts** (4.1 All Checkouts, 4.2 Reading Room Use): every hand-out.
  A copy handed out again after lunch counts twice; a copy kept on hold at
  the desk counts nothing.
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
requests and visits counts as its own user.
"""

from __future__ import annotations

from datetime import date, timedelta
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
    LibraryVisit,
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
    U, R, V = LibraryRequestUse, LibraryRequest, LibraryVisit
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

    # Visits, each counted within the day it began: one left open past
    # midnight stops there.
    visit_day = _local_day(V.signed_in_at, tz)
    midnight = func.timezone(tz, func.date_trunc("day", func.timezone(tz, V.signed_in_at)) + timedelta(days=1))
    visit_minutes = case(
        (V.signed_out_at.isnot(None), func.extract("epoch", func.least(V.signed_out_at, midnight) - V.signed_in_at) / 60),
        else_=None,
    )
    visits = (
        select(
            visit_day.label("day"),
            func.to_char(visit_day, "YYYY-MM").label("month"),
            func.coalesce(cast(V.patron_id, String), func.concat("visit:", cast(V.visit_id, String))).label("user_key"),
            V.patron_id.label("patron_id"),
            visit_minutes.label("minutes"),
        )
        .where(V.organization_id == org_id, visit_day >= start, visit_day <= end)
        .cte("visits")
    )
    # Who was there each day: signed in, handed something, or both.
    presence = select(uses.c.day, uses.c.month, uses.c.user_key, uses.c.patron_id).union_all(
        select(visits.c.day, visits.c.month, visits.c.user_key, visits.c.patron_id)
    ).cte("presence")
    user_day = func.concat(presence.c.user_key, "|", cast(presence.c.day, String))
    visit_user_day = func.concat(visits.c.user_key, "|", cast(visits.c.day, String))

    P, C = LibraryPatron, LibraryPatronCategory

    def grouped(key_columns, joins=None):
        """Checkouts and usage minutes from hand-outs, user days and users
        from presence, user minutes from visits, each grouped by
        ``key_columns(cte)`` and merged by key."""
        rows: dict = {}

        def run(cte, measures):
            keys = key_columns(cte)
            query = select(*keys, *measures).select_from(cte)
            if joins:
                query = joins(query, cte)
            for r in db.execute(query.group_by(*keys)):
                key = tuple(r[: len(keys)])
                rows.setdefault(key, {}).update(r._mapping)

        run(uses, [func.count().label("checkouts"), func.sum(uses.c.minutes).label("use_minutes")])
        run(presence, [
            func.count(distinct(user_day)).label("user_days"),
            func.count(distinct(presence.c.user_key)).label("unique_users"),
        ])
        run(visits, [func.sum(visits.c.minutes).label("visit_minutes")])
        return rows

    def measures(r: dict) -> dict:
        return {
            "checkouts": r.get("checkouts") or 0,
            "user_days": r.get("user_days") or 0,
            "unique_users": r.get("unique_users") or 0,
            "usage_hours": _hours(r.get("use_minutes")),
            "user_hours": _hours(r.get("visit_minutes")),
        }

    use_totals = db.execute(select(
        func.count().label("checkouts"),
        func.sum(uses.c.minutes).label("minutes"),
        func.count().filter(uses.c.returned_at.is_(None)).label("still_out"),
        func.count().filter(uses.c.returned_at.isnot(None)).label("returned"),
    ).select_from(uses)).one()
    presence_totals = db.execute(select(
        func.count(distinct(user_day)).label("user_days"),
        func.count(distinct(presence.c.user_key)).label("unique_users"),
        func.count(distinct(presence.c.day)).label("days_open"),
    ).select_from(presence)).one()
    visit_totals = db.execute(select(
        func.count().label("sign_ins"),
        func.sum(visits.c.minutes).label("minutes"),
        func.count().filter(visits.c.minutes.is_(None)).label("still_in"),
        # Days a patron's visits are counted in the hours.
        func.count(distinct(visit_user_day)).filter(visits.c.minutes.isnot(None)).label("timed_days"),
    ).select_from(visits)).one()

    by_month = [
        {"month": key[0], **measures(r)}
        for key, r in sorted(grouped(lambda cte: [cte.c.month]).items())
    ]

    def category_joins(query, cte):
        return (
            query.outerjoin(P, P.patron_id == cte.c.patron_id)
            .outerjoin(C, C.patron_category_id == P.category_id)
        )

    category_rows = grouped(
        lambda cte: [
            C.patron_category_id, C.name, func.coalesce(C.associated, False).label("associated"),
            (cte.c.patron_id.is_(None)).label("patron_deleted"),
        ],
        category_joins,
    )
    by_category = sorted(
        (
            {
                "category_id": str(key[0]) if key[0] else None,
                "category_name": key[1],
                "associated": bool(key[2]),
                "patron_deleted": bool(key[3]),
                **measures(r),
            }
            for key, r in category_rows.items()
        ),
        # Named categories by name, then patrons with none, then deleted ones.
        key=lambda c: (c["patron_deleted"], c["category_name"] is None, (c["category_name"] or "").lower()),
    )
    internal = db.execute(
        select(func.count(distinct(presence.c.user_key)))
        .select_from(presence)
        .join(P, P.patron_id == presence.c.patron_id)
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
        select(func.count(distinct(presence.c.patron_id)))
        .select_from(presence)
        .join(P, P.patron_id == presence.c.patron_id)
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
            "checkouts": use_totals.checkouts,
            "user_days": presence_totals.user_days,
            "unique_users": presence_totals.unique_users,
            "usage_hours": _hours(use_totals.minutes),
            "user_hours": _hours(visit_totals.minutes),
            "days_open": presence_totals.days_open,
            "still_out": use_totals.still_out,
            "sign_ins": visit_totals.sign_ins,
            "still_signed_in": visit_totals.still_in,
            "internal_users": internal,
            "external_users": presence_totals.unique_users - internal,
            "registered_users": registered.registered,
            "new_registrations": registered.new,
            "returning_users": returning,
            "requests_placed": requests.placed,
            "requests_finished": requests.finished,
            "requests_cancelled": requests.cancelled,
            "checkouts_per_user_day": _ratio(use_totals.checkouts, presence_totals.user_days),
            "user_days_per_day_open": _ratio(presence_totals.user_days, presence_totals.days_open),
            "user_days_per_user": _ratio(presence_totals.user_days, presence_totals.unique_users),
            "average_use_minutes": (
                round(float(use_totals.minutes) / use_totals.returned) if use_totals.returned else None
            ),
            # The standard's average Reading Room Visit length: a patron's
            # time on a day, over the days timed.
            "average_visit_minutes": (
                round(float(visit_totals.minutes) / visit_totals.timed_days) if visit_totals.timed_days else None
            ),
        },
        "by_month": by_month,
        "by_category": by_category,
        "by_location": by_location,
        "most_used": most_used,
    }


__all__ = ["MOST_USED", "statistics"]

"""Interlibrary loan's reports: how much libraries borrow and lend, how
quickly, and how often they can.

Each is a table (``Report``) for a period, in the group's days, and for the
``libraries`` it is about: every one, or those someone works for. They are
worked out from the requests, and from what was done to them (IllEvent), which
remembers each library asked even when one is asked again. None says who a
request was for.

  borrowed   counted on the day it arrived
  lent       counted on the day it was sent (or arrived, if nobody said)
  filled     of the requests made in the period that came to something: those
             lent, rather than given up because nobody could
"""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Date, and_, case, cast, exists, extract, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models import ILL_CLOSED, IllAttempt, IllEvent, IllLibrary, IllRequest
from app.services import library_csv, library_time
from app.services.ill_search import FORMATS

MAX_ROWS = 50_000
SHOWN = 500

STATUSES = {
    "review": "To approve", "asking": "Being asked for", "unfilled": "Nobody could lend it", "sending": "About to be sent",
    "shipped": "On its way", "received": "Borrowed", "returned": "On its way back", "done": "Finished",
    "cancelled": "Cancelled", "lost": "Lost",
}
REFUSALS = {
    "not_on_shelf": "Not on the shelf", "in_use": "On loan or on hold", "not_lent": "Doesn’t lend it",
    "not_owned": "Doesn’t have it", "poor_condition": "In poor condition", "on_order": "Hasn’t come yet",
    "closed": "Closed", "other": "Another reason", "expired": "Didn’t answer",
}


@dataclass
class Scope:
    """What a report is of."""
    db: Session
    org_id: uuid.UUID
    # None: every library.
    libraries: set[uuid.UUID] | None
    start: date
    end: date

    def __post_init__(self):
        self.zone = library_time.zone_name(self.db, self.org_id)
        self.today = library_time.today(self.db, self.org_id)
        zone = library_time.zone(self.db, self.org_id)
        self._from = datetime.combine(self.start, time.min, zone)
        self._to = datetime.combine(self.end + timedelta(days=1), time.min, zone)

    def during(self, moment):
        return and_(moment >= self._from, moment < self._to)

    def of(self, *columns):
        """That one of these is a library it is about."""
        return True if self.libraries is None else or_(*(c.in_(self.libraries) for c in columns))

    def requests(self, *columns):
        return self.db.query(*columns).select_from(IllRequest).filter(IllRequest.organization_id == self.org_id)

    def events(self, *columns):
        return self.db.query(*columns).select_from(IllEvent).filter(IllEvent.organization_id == self.org_id)

    def day(self, moment):
        return cast(func.timezone(self.zone, moment), Date)

    def month(self, moment):
        return func.to_char(func.timezone(self.zone, moment), "YYYY-MM")


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    # text, number, days (a number of them), percent or date
    kind: str = "text"


@dataclass(frozen=True)
class Report:
    key: str
    title: str
    about: str
    columns: tuple[Column, ...]
    run: Callable[[Scope], "Table"]
    # False: as things are now, whatever the period.
    period: bool = True


@dataclass
class Table:
    rows: list[dict[str, Any]]
    totals: dict[str, Any] | None = None
    # How many rows there are, if not all are here.
    count: int = field(default=-1)

    def __post_init__(self):
        if self.count < 0:
            self.count = len(self.rows)


LENT_AT = func.coalesce(IllRequest.shipped_at, IllRequest.received_at)
# Nobody could: and whatever became of it since, nobody did.
_GIVEN_UP = and_(LENT_AT.is_(None), or_(
    IllRequest.status == "unfilled",
    and_(IllRequest.status == "cancelled", exists(select(IllEvent.event_id).where(
        IllEvent.request_id == IllRequest.request_id, IllEvent.what == "unfilled")).correlate(IllRequest)),
))


def _days(start, end):
    return extract("epoch", end - start) / 86400.0


def _percent(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


def _average(total: float | None, count: int) -> float | None:
    return round(float(total) / count, 1) if count and total is not None else None


def _names(scope: Scope) -> dict[uuid.UUID, IllLibrary]:
    query = scope.db.query(IllLibrary).filter(IllLibrary.organization_id == scope.org_id, scope.of(IllLibrary.library_id))
    return {lib.library_id: lib for lib in query.order_by(func.lower(IllLibrary.name))}


# ---------------------------------------------------------------------------
# The reports
# ---------------------------------------------------------------------------

_COUNTS = ("placed", "filled", "given_up", "arrived", "arrived_days", "asked", "lent", "sent_days", "cannot", "expired")


def _work(scope: Scope) -> dict[uuid.UUID, dict[str, float]]:
    """What each library asked for and was asked for."""
    out: dict[uuid.UUID, dict[str, float]] = {}

    def add(library_id, **counts) -> None:
        mine = out.setdefault(library_id, dict.fromkeys(_COUNTS, 0))
        for name, n in counts.items():
            mine[name] += float(n or 0) if name.endswith("days") else n or 0

    by = IllRequest.borrower_id
    for library_id, placed, filled, given_up in scope.requests(
        by, func.count(), func.count(LENT_AT), func.sum(case((_GIVEN_UP, 1), else_=0)),
    ).filter(scope.of(by), scope.during(IllRequest.created_at)).group_by(by):
        add(library_id, placed=placed, filled=filled, given_up=given_up)
    for library_id, n, days in scope.requests(
        by, func.count(), func.sum(_days(IllRequest.created_at, IllRequest.received_at)),
    ).filter(scope.of(by), scope.during(IllRequest.received_at)).group_by(by):
        add(library_id, arrived=n, arrived_days=days)
    by = IllRequest.lender_id
    for library_id, n, days in scope.requests(
        by, func.count(), func.sum(_days(IllAttempt.asked_at, LENT_AT)),
    ).outerjoin(IllAttempt, and_(
        IllAttempt.request_id == IllRequest.request_id, IllAttempt.library_id == IllRequest.lender_id,
    )).filter(scope.of(by), scope.during(LENT_AT)).group_by(by):
        add(library_id, lent=n, sent_days=days)
    by = IllEvent.library_id
    for library_id, what, n in scope.events(by, IllEvent.what, func.count()).filter(
        scope.of(by), scope.during(IllEvent.at), IllEvent.what.in_(("asked", "cannot", "expired")), by.isnot(None),
    ).group_by(by, IllEvent.what):
        add(library_id, **{what: n})
    return out


def _worked_out(w: dict[str, float]) -> dict[str, Any]:
    refused = w["cannot"] + w["expired"]
    return {
        "placed": int(w["placed"]), "borrowed": int(w["arrived"]),
        "filled": _percent(w["filled"], w["filled"] + w["given_up"]),
        "days_to_come": _average(w["arrived_days"], w["arrived"]),
        "asked": int(w["asked"]), "lent": int(w["lent"]), "cannot": int(w["cannot"]), "expired": int(w["expired"]),
        "lent_rate": _percent(w["lent"], w["lent"] + refused), "days_to_send": _average(w["sent_days"], w["lent"]),
        "net": int(w["lent"] - w["arrived"]),
    }


def _libraries(scope: Scope) -> Table:
    work = _work(scope)
    nothing = dict.fromkeys(_COUNTS, 0)
    rows = [
        {"library": lib.name, "code": lib.code, **_worked_out(work.get(library_id, nothing))}
        for library_id, lib in _names(scope).items() if (lib.is_active and not lib.outside) or library_id in work
    ]
    total = {name: sum(w[name] for w in work.values()) for name in _COUNTS}
    return Table(rows, {"library": "Together", **_worked_out(total)} if len(rows) > 1 else None)


_MONTHS = ("placed", "borrowed", "lent", "refused")


def _months(scope: Scope) -> Table:
    out: dict[str, dict[str, int]] = {}
    # Every month of it, those with nothing too.
    month = scope.start.replace(day=1)
    while month <= scope.end:
        out[f"{month:%Y-%m}"] = dict.fromkeys(_MONTHS, 0)
        month = (month + timedelta(days=32)).replace(day=1)

    def add(name: str, query) -> None:
        for key, n in query:
            out.setdefault(key, dict.fromkeys(_MONTHS, 0))[name] += n

    for name, at, by in (("placed", IllRequest.created_at, IllRequest.borrower_id),
                         ("borrowed", IllRequest.received_at, IllRequest.borrower_id),
                         ("lent", LENT_AT, IllRequest.lender_id)):
        key = scope.month(at).label("month")
        add(name, scope.requests(key, func.count()).filter(scope.of(by), scope.during(at)).group_by("month"))
    key = scope.month(IllEvent.at).label("month")
    add("refused", scope.events(key, func.count()).filter(
        scope.of(IllEvent.library_id), scope.during(IllEvent.at), IllEvent.what.in_(("cannot", "expired")),
    ).group_by("month"))
    rows = [{"month": key, **counts} for key, counts in sorted(out.items())]
    total = {name: sum(r[name] for r in rows) for name in _MONTHS}
    return Table(rows, {"month": "Together", **total} if len(rows) > 1 else None)


def _between(scope: Scope) -> Table:
    lender, borrower = aliased(IllLibrary), aliased(IllLibrary)
    n = func.count()
    found = scope.requests(lender.name, borrower.name, n).join(
        lender, lender.library_id == IllRequest.lender_id).join(
        borrower, borrower.library_id == IllRequest.borrower_id).filter(
        scope.of(IllRequest.lender_id, IllRequest.borrower_id), scope.during(LENT_AT),
    ).group_by(lender.library_id, lender.name, borrower.library_id, borrower.name).order_by(
        n.desc(), lender.name, borrower.name).limit(MAX_ROWS)
    return Table([{"lender": a, "borrower": b, "lent": c} for a, b, c in found])


def _titles(scope: Scope) -> Table:
    n = func.count()
    found = scope.requests(
        func.max(IllRequest.title), func.max(IllRequest.author), IllRequest.format, n, func.count(LENT_AT),
    ).filter(scope.of(IllRequest.borrower_id), scope.during(IllRequest.created_at)).group_by(
        func.lower(IllRequest.title), func.lower(func.coalesce(IllRequest.author, "")), IllRequest.format,
    ).order_by(n.desc(), func.max(IllRequest.title)).limit(MAX_ROWS)
    return Table([{"title": title, "author": author, "format": FORMATS.get(kind, kind), "placed": placed, "lent": lent}
                  for title, author, kind, placed, lent in found])


def _formats(scope: Scope) -> Table:
    out: dict[str, dict[str, int]] = {}
    for name, at, by in (("placed", IllRequest.created_at, IllRequest.borrower_id),
                         ("borrowed", IllRequest.received_at, IllRequest.borrower_id),
                         ("lent", LENT_AT, IllRequest.lender_id)):
        for kind, n in scope.requests(IllRequest.format, func.count()).filter(
                scope.of(by), scope.during(at)).group_by(IllRequest.format):
            out.setdefault(kind, {"placed": 0, "borrowed": 0, "lent": 0})[name] = n
    rows = [{"format": FORMATS.get(kind, kind), **counts} for kind, counts in out.items()]
    rows.sort(key=lambda r: (-r["placed"], -r["lent"], r["format"]))
    total = {name: sum(r[name] for r in rows) for name in ("placed", "borrowed", "lent")}
    return Table(rows, {"format": "Together", **total} if len(rows) > 1 else None)


def _refusals(scope: Scope) -> Table:
    reason = case((IllEvent.what == "expired", "expired"), else_=IllEvent.detail["reason"].as_string())
    n = func.count()
    found = scope.events(IllLibrary.name, reason.label("reason"), n).join(
        IllLibrary, IllLibrary.library_id == IllEvent.library_id).filter(
        scope.of(IllEvent.library_id), scope.during(IllEvent.at), IllEvent.what.in_(("cannot", "expired")),
    ).group_by(IllLibrary.library_id, IllLibrary.name, "reason").order_by(IllLibrary.name, n.desc())
    return Table([{"library": name, "why": REFUSALS.get(why, REFUSALS["other"]), "times": times}
                  for name, why, times in found])


def _asked_count():
    """How many libraries were asked."""
    return select(func.count(func.distinct(IllEvent.library_id))).where(
        IllEvent.request_id == IllRequest.request_id, IllEvent.what == "asked").correlate(IllRequest).scalar_subquery()


def _about(r: IllRequest) -> dict[str, Any]:
    return {"number": r.number, "title": r.title, "author": r.author, "format": FORMATS.get(r.format, r.format),
            "borrower": r.borrower.name}


def _unfilled(scope: Scope) -> Table:
    found = scope.requests(IllRequest, scope.day(IllRequest.created_at), _asked_count()).filter(
        scope.of(IllRequest.borrower_id), scope.during(IllRequest.created_at), _GIVEN_UP,
    ).order_by(IllRequest.created_at).limit(MAX_ROWS)
    return Table([{**_about(r), "placed": placed, "libraries": asked, "status": STATUSES[r.status]}
                  for r, placed, asked in found])


def _overdue(scope: Scope) -> Table:
    found = scope.requests(IllRequest).filter(
        scope.of(IllRequest.borrower_id, IllRequest.lender_id), IllRequest.status.in_(("shipped", "received")),
        IllRequest.due_on < scope.today,
    ).order_by(IllRequest.due_on, IllRequest.number).limit(MAX_ROWS)
    return Table([{**_about(r), "lender": r.lender.name if r.lender else None, "due": r.due_on,
                   "late": (scope.today - r.due_on).days} for r in found])


def _requests(scope: Scope) -> Table:
    # Those its libraries made, and those they lent.
    mine = True if scope.libraries is None else or_(
        IllRequest.borrower_id.in_(scope.libraries),
        and_(IllRequest.lender_id.in_(scope.libraries), LENT_AT.isnot(None)))
    dates = (IllRequest.created_at, IllRequest.shipped_at, IllRequest.received_at, IllRequest.returned_at,
             case((IllRequest.status.in_(ILL_CLOSED), IllRequest.closed_at)))
    found = scope.requests(IllRequest, *(scope.day(d) for d in dates), _asked_count(), LENT_AT).filter(
        mine, scope.during(IllRequest.created_at)).order_by(IllRequest.created_at, IllRequest.number).limit(MAX_ROWS)
    return Table([{
        **_about(r), "year": r.year, "isbn": (r.isbns or [None])[0],
        "lender": r.lender.name if r.lender is not None and lent_at is not None else None,
        "status": STATUSES[r.status], "placed": placed, "sent": sent, "arrived": arrived, "due": r.due_on,
        "sent_back": sent_back, "closed": closed, "libraries": asked,
        "placed_by": "Reader" if r.placed_by == "patron" else "Staff",
    } for r, placed, sent, arrived, sent_back, closed, asked, lent_at in found])


_REQUEST = (Column("number", "Number", "number"), Column("title", "Title"), Column("author", "Author"),
            Column("format", "Format"), Column("borrower", "Borrowing library"))

REPORTS = {r.key: r for r in (
    Report("libraries", "Borrowing and lending by library",
           "How much each library borrows and lends, how often its requests are filled, and how long that takes.",
           (Column("library", "Library"), Column("placed", "Requests made", "number"), Column("borrowed", "Borrowed", "number"),
            Column("filled", "Borrowing fill rate", "percent"), Column("days_to_come", "Days to arrive", "days"),
            Column("asked", "Requests received", "number"), Column("lent", "Lent", "number"),
            Column("cannot", "Couldn’t lend", "number"), Column("expired", "Didn’t answer", "number"),
            Column("lent_rate", "Lending fill rate", "percent"), Column("days_to_send", "Days to send", "days"),
            Column("net", "Net lending", "number")), _libraries),
    Report("months", "Month by month", "How much was requested, borrowed and lent each month.",
           (Column("month", "Month"), Column("placed", "Requests made", "number"), Column("borrowed", "Borrowed", "number"),
            Column("lent", "Lent", "number"), Column("refused", "Couldn’t lend, or didn’t answer", "number")), _months),
    Report("between", "Who lends to whom", "How many loans each library has made to each other.",
           (Column("lender", "Lending library"), Column("borrower", "Borrowing library"), Column("lent", "Loans", "number")), _between),
    Report("titles", "Most requested titles", "What libraries ask each other for most, and might buy.",
           (Column("title", "Title"), Column("author", "Author"), Column("format", "Format"),
            Column("placed", "Times requested", "number"), Column("lent", "Times lent", "number")), _titles),
    Report("formats", "Formats", "Books, films, music and the rest: how much of each is borrowed and lent.",
           (Column("format", "Format"), Column("placed", "Requests made", "number"), Column("borrowed", "Borrowed", "number"),
            Column("lent", "Lent", "number")), _formats),
    Report("refusals", "Why libraries couldn’t lend", "What each library said when it couldn’t, and when it didn’t say.",
           (Column("library", "Library"), Column("why", "Why"), Column("times", "Times", "number")), _refusals),
    Report("unfilled", "Requests nobody could fill", "Those made in the period that no library could lend.",
           (*_REQUEST, Column("placed", "Requested on", "date"), Column("libraries", "Libraries asked", "number"),
            Column("status", "Status")), _unfilled),
    Report("overdue", "Overdue now", "Loans that should be back.",
           (*_REQUEST, Column("lender", "Lending library"), Column("due", "Due back", "date"),
            Column("late", "Days late", "number")), _overdue, period=False),
    Report("requests", "Every request", "Each request made in the period, and when each thing happened to it.",
           (*_REQUEST, Column("lender", "Lending library"), Column("status", "Status"), Column("placed", "Requested on", "date"),
            Column("sent", "Sent on", "date"), Column("arrived", "Arrived on", "date"), Column("due", "Due back", "date"),
            Column("sent_back", "Sent back on", "date"), Column("closed", "Closed on", "date"),
            Column("libraries", "Libraries asked", "number"), Column("placed_by", "Requested by"),
            Column("year", "Year published"), Column("isbn", "ISBN")), _requests),
)}


# ---------------------------------------------------------------------------
# As a file
# ---------------------------------------------------------------------------

def _cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, date):
        return value.isoformat()
    return library_csv.escape(value) if isinstance(value, str) else value


def to_csv(report: Report, table: Table) -> str:
    buffer = io.StringIO()
    buffer.write(library_csv.BOM)
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([f"{c.label} (%)" if c.kind == "percent" else c.label for c in report.columns])
    for row in [*table.rows, *([table.totals] if table.totals else [])]:
        writer.writerow([_cell(row.get(c.key)) for c in report.columns])
    return buffer.getvalue()

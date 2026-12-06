"""A report as the library wants it, and saved reports.

The view of a report (``View``), over any of the ready-made reports
(services/library_reports.py):

- **columns**: which of the report's columns, in what order; none chosen:
  all of them, in the report's order;
- **sort**: one column, ascending or descending; none: the report's own
  order. Numbers sort as numbers (amounts too, whatever their currency
  sign), days (YYYY-MM-DD) in order, words whatever their case; empty cells
  go last either way;
- **filters**: up to ``MAX_FILTERS``, every one of which a row must meet:
  a column (shown or not) and ``contains`` (words, any case), ``is`` (the
  whole cell, any case), ``at_least`` or ``at_most`` (numbers as numbers;
  days and words in order).

It is applied to every row of the report before anything is shown or
written, so a file holds what the screen shows, all of it.

Patrons. A report's rows may name patrons (overdue loans); they are only
shown when the patron's name or card number is among the columns. Only then
is the report logged as showing them (services/library_reads.py), and a
file of it as patron data downloaded (services/library_sharing.py).

A saved report (models.LibrarySavedReport) is a ready-made report with its
options (period, location, how overdue, which problems) and a view, under a
name of the library's, to run again whenever wanted. Its period is one that
moves (``PERIODS``: this month, last month, ... worked out on the library's
day each time it runs) or its own dates. Seeing and running one takes what
its report takes; so does saving, changing or deleting one: saved reports
are the library's, for everyone who may run them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from app.services.library_reports import PATRON_ID, Report, ReportRefused

MAX_FILTERS = 10
MAX_VALUE = 200
FILTER_OPS = {"contains": "contains", "is": "is", "at_least": "is at least", "at_most": "is at most"}
PERIODS = {
    "this_month": "This month",
    "last_month": "Last month",
    "this_year": "This year",
    "last_year": "Last year",
    "last_30_days": "The last 30 days",
    "last_12_months": "The last 12 months",
    "dates": "Chosen dates",
}
# Columns that name a patron.
PATRON_COLUMNS = ("patron", "card_number")
_NUMBER = re.compile(r"^\s*[^\d\s.,-]{0,3}\s*(-?\d[\d,]*(?:\.\d+)?)\s*$")


@dataclass
class View:
    columns: list[str] = field(default_factory=list)
    sort: str | None = None
    descending: bool = False
    filters: list[dict] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.columns or self.sort or self.filters)


def view_from(data: dict | None) -> View:
    """A view from what was sent (columns, sort, descending, filters)."""
    if not data:
        return View()
    if not isinstance(data, dict):
        raise ReportRefused("The view isn't one.")
    columns = data.get("columns") or []
    filters = data.get("filters") or []
    if not isinstance(columns, list) or not all(isinstance(c, str) for c in columns):
        raise ReportRefused("Columns are a list of the report's columns.")
    if not isinstance(filters, list) or not all(isinstance(f, dict) for f in filters):
        raise ReportRefused("Filters are a list, each a column, a test and a value.")
    sort = data.get("sort") or None
    if sort is not None and not isinstance(sort, str):
        raise ReportRefused("Sort by one of the report's columns.")
    return View(
        columns=list(columns), sort=sort, descending=bool(data.get("descending")),
        filters=[{"field": f.get("field"), "op": f.get("op"), "value": f.get("value")} for f in filters],
    )


def check(view: View, report_columns: list[dict]) -> None:
    """Refuse a view the report can't have (ReportRefused)."""
    labels = {c["field"]: c["label"] for c in report_columns}
    unknown = [c for c in view.columns if c not in labels]
    if unknown:
        raise ReportRefused(f"This report has no column {unknown[0]!r}.")
    if len(set(view.columns)) != len(view.columns):
        raise ReportRefused("Each column once.")
    if view.sort is not None and view.sort not in labels:
        raise ReportRefused(f"This report has no column {view.sort!r} to sort by.")
    if len(view.filters) > MAX_FILTERS:
        raise ReportRefused(f"At most {MAX_FILTERS} filters.")
    for f in view.filters:
        if f["field"] not in labels:
            raise ReportRefused(f"This report has no column {f['field']!r} to filter by.")
        if f["op"] not in FILTER_OPS:
            raise ReportRefused("A filter is contains, is, at least or at most.")
        value = f["value"]
        if not isinstance(value, str) or not value.strip():
            raise ReportRefused(f"Say what {labels[f['field']]} {FILTER_OPS[f['op']]}.")
        if len(value) > MAX_VALUE:
            raise ReportRefused(f"A filter's value is at most {MAX_VALUE} characters.")


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = _NUMBER.match(value)
        if m:
            try:
                return float(m.group(1).replace(",", ""))
            except ValueError:
                return None
    return None


def _text(value) -> str:
    return "" if value is None else str(value).strip().casefold()


def _meets(cell, op: str, value: str) -> bool:
    if op == "contains":
        return value.strip().casefold() in _text(cell)
    if op == "is":
        return _text(cell) == value.strip().casefold()
    if _text(cell) == "":
        return False
    a, b = _number(cell), _number(value)
    if a is not None and b is not None:
        return a >= b if op == "at_least" else a <= b
    return _text(cell) >= value.strip().casefold() if op == "at_least" else _text(cell) <= value.strip().casefold()


def _sort_key(cell):
    n = _number(cell)
    return (0, n, "") if n is not None else (1, 0.0, _text(cell))


def apply(report: Report, view: View) -> Report:
    """``report`` as ``view`` has it. Rows keep the patron they are about
    (``PATRON_ID``), whatever the columns."""
    check(view, report.columns)
    if view.empty:
        return report
    rows = [r for r in report.rows if all(_meets(r.get(f["field"]), f["op"], f["value"]) for f in view.filters)]
    if view.sort is not None:
        filled = [r for r in rows if _text(r.get(view.sort)) != ""]
        empty = [r for r in rows if _text(r.get(view.sort)) == ""]
        filled.sort(key=lambda r: _sort_key(r.get(view.sort)), reverse=view.descending)
        rows = filled + empty
    columns = report.columns
    if view.columns:
        by_field = {c["field"]: c for c in report.columns}
        columns = [by_field[c] for c in view.columns]
    keep = {c["field"] for c in columns} | {PATRON_ID}
    rows = [{k: v for k, v in r.items() if k in keep} for r in rows]
    if view.filters:
        labels = {c["field"]: c["label"] for c in report.columns}
        said = "; ".join(f"{labels[f['field']]} {FILTER_OPS[f['op']]} {f['value'].strip()}" for f in view.filters)
        subtitle = f"{report.subtitle}. Only rows where {said}"
    else:
        subtitle = report.subtitle
    return replace(report, columns=columns, rows=rows, subtitle=subtitle)


def names_patrons(report: Report) -> bool:
    """Whether the report's columns show who its patrons are."""
    return any(c["field"] in PATRON_COLUMNS for c in report.columns)


def period_dates(period: str, today: date, start: date | None = None, end: date | None = None) -> tuple[date, date]:
    """The first and last day ``period`` means on ``today``."""
    if period == "dates":
        if start is None or end is None:
            raise ReportRefused("Choose the first and last day.")
        return start, end
    if period == "this_month":
        return today.replace(day=1), today
    if period == "last_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    if period == "this_year":
        return today.replace(month=1, day=1), today
    if period == "last_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if period == "last_30_days":
        return today - timedelta(days=29), today
    if period == "last_12_months":
        # This month so far and the eleven before it.
        return _months_back(today.replace(day=1), 11), today
    raise ReportRefused("Choose a period.")


def _months_back(first: date, months: int) -> date:
    year, month = first.year, first.month - months
    while month < 1:
        month += 12
        year -= 1
    return date(year, month, 1)

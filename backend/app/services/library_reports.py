"""The library's ready-made reports: a table each, to read on screen or
download as CSV, Excel, PDF or an accessible web page
(services/report_export.py).

- **Overdue loans**: what is out past its due date now, who has it, and
  what it would be fined if it came back now.
- **Patrons by category**: how many patrons each category has, their
  registrations current and ended, blocked, new in a period, and the
  patrons who borrowed in it.
- **Missing and lost copies**: copies marked missing or lost, and those
  damaged or withdrawn, with since when, by location.
- **Collection by location** and **collection by type**: records and
  copies, and what the copies are doing now (available, on loan, on the
  hold shelf or in the reading room, missing or lost, withdrawn).
- **Copies added**: copies added in a period.
- **Circulation**: the circulation statistics for a period
  (services/library_circulation_stats.py), a row a figure.

Each says what it needs: copies and records take library.view; anything
about loans or patrons takes library.circulation.view. Locations are a
copy's own, else its holding's; a location chosen takes the locations
within it too. Days are the library's.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import Date, cast, distinct, func, or_
from sqlalchemy.orm import Session, selectinload

from app.models import (
    BibHolding,
    BibItem,
    BibRecord,
    LibraryLoan,
    LibraryLoanPolicy,
    LibraryLoanType,
    LibraryMaterialType,
    LibraryPatron,
    LibraryPatronBlock,
    LibraryPatronCategory,
    ShelvingLocation,
)
from app.permissions import Permission
from app.services import (
    library_calendar,
    library_circulation_stats,
    library_fines,
    library_patrons,
    library_privacy,
    library_time,
)
from app.services.library_circulation_stats import RECORD_TYPE_LABELS
from app.services.library_locations import location_paths

# The most rows a report shows on screen; files have them all, up to MAX_ROWS.
SHOWN = 500
MAX_ROWS = 50_000
_MISSING_KINDS = ("missing", "lost", "damaged", "withdrawn")
_KIND_LABELS = {"missing": "Missing", "lost": "Lost", "damaged": "Damaged", "withdrawn": "Withdrawn"}


class ReportRefused(ValueError):
    """What was asked of a report can't be: a period the wrong way round."""


@dataclass
class Params:
    """What a report is asked for; each report reads the ones it takes."""
    start: date | None = None
    end: date | None = None
    location_id: UUID | None = None
    min_days: int | None = None
    kinds: list[str] = field(default_factory=list)


# A row's key naming the patron it is about, for the log of staff shown
# patrons' details (services/library_reads.py): not a column, never shown.
PATRON_ID = "_patron_id"


@dataclass
class Report:
    title: str
    # One line saying what the table is: the period, the location, "now".
    subtitle: str
    columns: list[dict]
    rows: list[dict]
    note: str | None = None


@dataclass(frozen=True)
class Definition:
    key: str
    title: str
    description: str
    permission: Permission
    # The parameters the report takes: period, location, min_days, kinds.
    params: tuple[str, ...]
    build: Callable[[Session, UUID, Params, datetime], Report]


def _col(field_: str, label: str) -> dict:
    return {"field": field_, "label": label}


def _within(db: Session, org_id: UUID, location_id: UUID | None) -> set[UUID] | None:
    """The location chosen and every location in it; None: anywhere."""
    if location_id is None:
        return None
    parents = dict(
        db.query(ShelvingLocation.location_id, ShelvingLocation.parent_id)
        .filter(ShelvingLocation.organization_id == org_id).all()
    )
    if location_id not in parents:
        raise ReportRefused("That shelving location isn't this library's.")
    chosen = {location_id}
    grew = True
    while grew:
        grew = False
        for loc_id, parent_id in parents.items():
            if loc_id not in chosen and parent_id in chosen:
                chosen.add(loc_id)
                grew = True
    return chosen


def _where(db: Session, org_id: UUID, location_id: UUID | None) -> str:
    if location_id is None:
        return "all locations"
    return location_paths(db, org_id)[location_id].path


def _period(p: Params, today: date) -> tuple[date, date]:
    start, end = p.start or today.replace(day=1), p.end or today
    if end < start:
        raise ReportRefused("The period cannot end before it starts.")
    if (end - start).days >= 3660:
        raise ReportRefused("Choose a period of ten years or less.")
    return start, end


def _day(value) -> str:
    return value.isoformat() if value is not None else ""


def _copy(item: BibItem) -> str:
    return ", ".join(x for x in (item.copy_number and f"copy {item.copy_number}", item.enumeration,
                                 item.chronology) if x)


# Where a copy is shelved: its own location, else its holding's.
_SHELVED = func.coalesce(BibItem.location_id, BibHolding.location_id)


# ---------------------------------------------------------------------------
# Overdue loans
# ---------------------------------------------------------------------------

def overdue(db: Session, org_id: UUID, p: Params, now: datetime) -> Report:
    today = library_time.today(db, org_id)
    zone = library_time.zone(db, org_id)
    within = _within(db, org_id, p.location_id)
    L = LibraryLoan
    query = (
        db.query(L)
        .filter(L.organization_id == org_id, L.returned_at.is_(None), L.due_at < now)
        .outerjoin(BibItem, BibItem.item_id == L.item_id)
        .outerjoin(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .options(
            selectinload(L.patron).selectinload(LibraryPatron.category),
            selectinload(L.item).selectinload(BibItem.holding).selectinload(BibHolding.record),
            selectinload(L.loan_policy).selectinload(LibraryLoanPolicy.fine_policy),
        )
    )
    if within is not None:
        query = query.filter(_SHELVED.in_(within))
    loans = query.order_by(L.due_at, L.loan_id).limit(MAX_ROWS).all()

    calendar = library_calendar.load(db, org_id)
    terms = library_fines.terms(db, org_id)
    already = library_fines.charged_overdue(
        db, org_id, [x.loan_id for x in loans if library_fines.fine_policy_of(x) is not None],
    )
    paths = location_paths(db, org_id)
    rows = []
    for loan in loans:
        days = (today - loan.due_at.astimezone(zone).date()).days
        if p.min_days and days < p.min_days:
            continue
        fine = library_fines.fine_so_far(loan, now, zone, calendar, already.get(loan.loan_id, library_fines.ZERO))
        item, patron = loan.item, loan.patron
        shelved = (item.location_id or item.holding.location_id) if item is not None else None
        rows.append({
            PATRON_ID: patron.patron_id if patron is not None else None,
            "patron": library_patrons.display_name(patron) if patron is not None else "A deleted patron",
            "card_number": patron.card_number if patron is not None else "",
            "category": patron.category.name if patron is not None and patron.category is not None else "",
            "title": item.holding.record.title if item is not None else "A deleted copy",
            "copy": (" ".join(x for x in (item.barcode, _copy(item) and f"({_copy(item)})") if x)
                     if item is not None else ""),
            "location": paths[shelved].path if shelved in paths else "",
            "due": loan.due_at.astimezone(zone).date().isoformat(),
            "days_overdue": days,
            "fine_now": library_fines.format_money(fine.amount, terms.currency) if fine is not None else "",
        })
    more = f", {p.min_days} days or more" if p.min_days else ""
    return Report(
        title="Overdue loans",
        subtitle=f"Out past their due date at {now.astimezone(zone):%Y-%m-%d %H:%M} ({_where(db, org_id, p.location_id)}{more})",
        columns=[
            _col("patron", "Patron"), _col("card_number", "Card number"), _col("category", "Category"),
            _col("title", "Title"), _col("copy", "Copy"), _col("location", "Location"), _col("due", "Due"),
            _col("days_overdue", "Days overdue"), _col("fine_now", "Fine if back now"),
        ],
        rows=rows,
        note="Days overdue are calendar days since the due day. The fine is what the loan's policy would charge if "
             "it came back now; nothing is owed until it is charged.",
    )


# ---------------------------------------------------------------------------
# Patrons by category
# ---------------------------------------------------------------------------

def patrons(db: Session, org_id: UUID, p: Params, now: datetime) -> Report:
    today = library_time.today(db, org_id)
    start, end = _period(p, today)
    P, C = LibraryPatron, LibraryPatronCategory
    current = or_(P.expires_on.is_(None), P.expires_on >= today)
    blocked = P.patron_id.in_(
        db.query(LibraryPatronBlock.patron_id).filter(
            LibraryPatronBlock.organization_id == org_id, library_patrons.in_force_clause(today),
        )
    )
    counts = {
        r.category_id: r for r in db.query(
            P.category_id.label("category_id"),
            func.count().label("total"),
            func.count().filter(current).label("current"),
            func.count().filter(~current).label("ended"),
            func.count().filter(blocked).label("blocked"),
            func.count().filter(P.registered_on.between(start, end)).label("new"),
        ).filter(P.organization_id == org_id).group_by(P.category_id)
    }
    # Borrowers by their borrower key (services/library_privacy.py), in the
    # category they borrowed in.
    zone_name = library_time.zone_name(db, org_id)
    L = LibraryLoan
    lent_day = cast(func.timezone(zone_name, L.loaned_at), Date)
    in_period = (L.organization_id == org_id, lent_day >= start, lent_day <= end)
    named = library_privacy.named_keys(
        org_id, (row[0] for row in db.query(L.patron_id).filter(*in_period, L.patron_id.isnot(None)).distinct()),
    )
    borrowers = dict(
        library_privacy.with_named(
            db.query(L.patron_category_id, func.count(distinct(library_privacy.borrower(named)))).select_from(L),
            named,
        ).filter(*in_period).group_by(L.patron_category_id).all()
    )
    categories = db.query(C).filter(C.organization_id == org_id).order_by(func.lower(C.name)).all()
    rows = []
    for category in [*categories, None]:
        key = category.patron_category_id if category is not None else None
        r = counts.get(key)
        if category is None and r is None and not borrowers.get(None):
            continue
        rows.append({
            "category": category.name if category is not None else "No category",
            "counted_as": "Internal" if category is not None and category.associated else "External",
            "total": r.total if r else 0,
            "current": r.current if r else 0,
            "ended": r.ended if r else 0,
            "blocked": r.blocked if r else 0,
            "new": r.new if r else 0,
            "borrowers": borrowers.get(key, 0),
        })
    totals = {k: sum(row[k] for row in rows) for k in ("total", "current", "ended", "blocked", "new")}
    rows.append({"category": "All categories", "counted_as": "", **totals,
                 "borrowers": sum(row["borrowers"] for row in rows)})
    return Report(
        title="Patrons by category",
        subtitle=f"Registrations as of {today}; new and borrowing {start} to {end}",
        columns=[
            _col("category", "Category"), _col("counted_as", "Counted as"), _col("total", "Patrons"),
            _col("current", "Registration current"), _col("ended", "Registration ended"),
            _col("blocked", "Blocked now"), _col("new", "New in the period"),
            _col("borrowers", "Borrowed in the period"),
        ],
        rows=rows,
        note="Borrowers are counted in the category they were in when they borrowed, each once in a category. "
             "A patron who borrowed in two categories counts in each, so the total row may count them twice.",
    )


# ---------------------------------------------------------------------------
# Missing and lost copies
# ---------------------------------------------------------------------------

def missing(db: Session, org_id: UUID, p: Params, now: datetime) -> Report:
    kinds = [k for k in (p.kinds or ["missing", "lost"]) if k in _MISSING_KINDS]
    if not kinds:
        raise ReportRefused("Choose what to list: missing, lost, damaged or withdrawn.")
    within = _within(db, org_id, p.location_id)
    I = BibItem  # noqa: E741
    matches = []
    if "missing" in kinds:
        matches.append(I.status == "missing")
    if "lost" in kinds:
        matches.append(I.status == "lost")
    if "damaged" in kinds:
        matches.append(I.damaged.is_(True))
    if "withdrawn" in kinds:
        matches.append(I.withdrawn.is_(True))
    query = (
        db.query(I).join(BibHolding, BibHolding.holding_id == I.holding_id)
        .filter(I.organization_id == org_id, or_(*matches))
        .options(selectinload(I.holding).selectinload(BibHolding.record))
    )
    if within is not None:
        query = query.filter(_SHELVED.in_(within))
    items = query.limit(MAX_ROWS).all()
    paths = location_paths(db, org_id)
    zone = library_time.zone(db, org_id)
    rows = []
    for item in items:
        for kind in kinds:
            since = None
            if kind in ("missing", "lost"):
                if item.status != kind:
                    continue
                since = item.status_changed_at.astimezone(zone).date() if item.status_changed_at else None
            elif not getattr(item, kind):
                continue
            else:
                since = getattr(item, f"{kind}_on")
            shelved = item.location_id or item.holding.location_id
            rows.append({
                "location": paths[shelved].path if shelved in paths else "",
                "call_number": item.call_number or item.holding.call_number or "",
                "title": item.holding.record.title,
                "barcode": item.barcode or "",
                "copy": _copy(item),
                "what": _KIND_LABELS[kind],
                "since": _day(since),
                "reason": (getattr(item, f"{kind}_reason", None) or "") if kind in ("damaged", "withdrawn") else "",
            })
    rows.sort(key=lambda r: (r["location"].lower(), r["call_number"].lower(), r["title"].lower(), r["barcode"]))
    return Report(
        title="Missing and lost copies",
        subtitle=f"{', '.join(_KIND_LABELS[k] for k in kinds)} copies now ({_where(db, org_id, p.location_id)})",
        columns=[
            _col("location", "Location"), _col("call_number", "Call number"), _col("title", "Title"),
            _col("barcode", "Barcode"), _col("copy", "Copy"), _col("what", "What"), _col("since", "Since"),
            _col("reason", "Reason"),
        ],
        rows=rows,
        note="In shelf order. Since: the day the copy was marked so, where it is known.",
    )


# ---------------------------------------------------------------------------
# The collection
# ---------------------------------------------------------------------------

def _doing(I):  # noqa: E741
    """Counts of what copies are doing now."""
    return [
        func.count().label("copies"),
        func.count().filter(I.status == "available", I.withdrawn.is_(False)).label("available"),
        func.count().filter(I.status == "checked_out").label("on_loan"),
        func.count().filter(I.status.in_(("paged", "awaiting_pickup", "in_use", "in_transit"))).label("held"),
        func.count().filter(I.status.in_(("missing", "lost"))).label("missing"),
        func.count().filter(I.withdrawn.is_(True)).label("withdrawn"),
    ]


_DOING_COLUMNS = [
    _col("copies", "Copies"), _col("available", "Available"), _col("on_loan", "On loan"),
    _col("held", "Held or in use"), _col("missing", "Missing or lost"), _col("withdrawn", "Withdrawn"),
]
_DOING_NOTE = ("Held or in use: on the hold shelf, fetched for the reading room, in use there, or in transit. "
               "Withdrawn copies are counted in the copies, and not as available.")


def _doing_out(r) -> dict:
    return {k: getattr(r, k) for k in ("copies", "available", "on_loan", "held", "missing", "withdrawn")}


def collection_by_location(db: Session, org_id: UUID, p: Params, now: datetime) -> Report:
    I = BibItem  # noqa: E741
    within = _within(db, org_id, p.location_id)

    def counted(*keys):
        query = (
            db.query(*keys, func.count(distinct(BibHolding.bib_record_id)).label("records"), *_doing(I))
            .join(BibHolding, BibHolding.holding_id == I.holding_id)
            .filter(I.organization_id == org_id)
        )
        return query.filter(_SHELVED.in_(within)) if within is not None else query

    paths = location_paths(db, org_id)
    rows = [
        {"location": paths[r.location_id].path if r.location_id in paths else "No shelving location",
         "records": r.records, **_doing_out(r)}
        for r in counted(_SHELVED.label("location_id")).group_by(_SHELVED)
    ]
    rows.sort(key=lambda r: (r["location"] == "No shelving location", r["location"].lower()))
    if rows:
        total = counted().one()
        rows.append({"location": "All", "records": total.records, **_doing_out(total)})
    return Report(
        title="Collection by location",
        subtitle=f"Records and copies now ({_where(db, org_id, p.location_id)})",
        columns=[_col("location", "Location"), _col("records", "Records"), *_DOING_COLUMNS],
        rows=rows,
        note="A copy is counted where it is shelved: its own location, else its holding's. A record with copies in "
             "two locations counts in each, and once in All. " + _DOING_NOTE,
    )


def collection_by_type(db: Session, org_id: UUID, p: Params, now: datetime) -> Report:
    I, MT, LT = BibItem, LibraryMaterialType, LibraryLoanType  # noqa: E741
    within = _within(db, org_id, p.location_id)
    query = (
        db.query(BibRecord.record_type, MT.name.label("material"), LT.name.label("loan"),
                 func.count(distinct(BibRecord.bib_record_id)).label("records"), *_doing(I))
        .join(BibHolding, BibHolding.holding_id == I.holding_id)
        .join(BibRecord, BibRecord.bib_record_id == BibHolding.bib_record_id)
        .outerjoin(MT, MT.material_type_id == I.material_type_id)
        .outerjoin(LT, LT.loan_type_id == I.loan_type_id)
        .filter(I.organization_id == org_id)
    )
    if within is not None:
        query = query.filter(_SHELVED.in_(within))
    rows = [
        {"record_type": RECORD_TYPE_LABELS.get(r.record_type, r.record_type), "material_type": r.material or "None",
         "loan_type": r.loan or "None", "records": r.records, **_doing_out(r)}
        for r in query.group_by(BibRecord.record_type, MT.name, LT.name)
    ]
    rows.sort(key=lambda r: (r["record_type"].lower(), r["material_type"] == "None", r["material_type"].lower(),
                             r["loan_type"] == "None", r["loan_type"].lower()))
    return Report(
        title="Collection by type",
        subtitle=f"Copies now by record type, material type and loan type ({_where(db, org_id, p.location_id)})",
        columns=[_col("record_type", "Record type"), _col("material_type", "Material type"),
                 _col("loan_type", "Loan type"), _col("records", "Records"), *_DOING_COLUMNS],
        rows=rows,
        note="A copy's own material and loan types, not a temporary loan type. " + _DOING_NOTE,
    )


def copies_added(db: Session, org_id: UUID, p: Params, now: datetime) -> Report:
    today = library_time.today(db, org_id)
    start, end = _period(p, today)
    zone_name = library_time.zone_name(db, org_id)
    I, MT, LT = BibItem, LibraryMaterialType, LibraryLoanType  # noqa: E741
    added = cast(func.timezone(zone_name, I.created_at), Date)
    within = _within(db, org_id, p.location_id)
    query = (
        db.query(I, MT.name.label("material"), LT.name.label("loan"), added.label("added"))
        .join(BibHolding, BibHolding.holding_id == I.holding_id)
        .outerjoin(MT, MT.material_type_id == I.material_type_id)
        .outerjoin(LT, LT.loan_type_id == I.loan_type_id)
        .filter(I.organization_id == org_id, added >= start, added <= end)
        .options(selectinload(I.holding).selectinload(BibHolding.record))
    )
    if within is not None:
        query = query.filter(_SHELVED.in_(within))
    paths = location_paths(db, org_id)
    rows = []
    for item, material, loan, day in query.order_by(I.created_at, I.item_id).limit(MAX_ROWS):
        shelved = item.location_id or item.holding.location_id
        rows.append({
            "added": day.isoformat(),
            "title": item.holding.record.title,
            "barcode": item.barcode or "",
            "copy": _copy(item),
            "location": paths[shelved].path if shelved in paths else "",
            "material_type": material or "",
            "loan_type": loan or "",
        })
    return Report(
        title="Copies added",
        subtitle=f"Copies added {start} to {end} ({_where(db, org_id, p.location_id)})",
        columns=[_col("added", "Added"), _col("title", "Title"), _col("barcode", "Barcode"), _col("copy", "Copy"),
                 _col("location", "Location"), _col("material_type", "Material type"),
                 _col("loan_type", "Loan type")],
        rows=rows,
    )


def circulation(db: Session, org_id: UUID, p: Params, now: datetime) -> Report:
    today = library_time.today(db, org_id)
    start, end = _period(p, today)
    stats = library_circulation_stats.statistics(db, org_id, start, end, library_time.zone_name(db, org_id))
    rows = [{"section": section, "group": group, "measure": measure, "value": value}
            for section, group, measure, value in library_circulation_stats.figures(stats)]
    return Report(
        title="Circulation",
        subtitle=f"Lent, renewed and returned {start} to {end}",
        columns=[_col("section", "Section"), _col("group", "Group"), _col("measure", "Measure"),
                 _col("value", "Value")],
        rows=rows,
        note="Loans are initial circulation; loans and renewals together, total circulation. The Circulation "
             "statistics page shows the same figures as tables.",
    )


REPORTS: dict[str, Definition] = {d.key: d for d in (
    Definition("overdue", "Overdue loans", "What is out past its due date now, who has it, and what it would be "
               "fined if it came back now.", Permission.LIBRARY_CIRCULATION_VIEW, ("location", "min_days"), overdue),
    Definition("patrons", "Patrons by category", "Patrons in each category: registrations current and ended, "
               "blocked, new in a period, and who borrowed in it.", Permission.LIBRARY_CIRCULATION_VIEW,
               ("period",), patrons),
    Definition("missing", "Missing and lost copies", "Copies marked missing or lost, or damaged or withdrawn, "
               "in shelf order.", Permission.LIBRARY_VIEW, ("location", "kinds"), missing),
    Definition("collection-by-location", "Collection by location", "Records and copies at each location, and "
               "what the copies are doing now.", Permission.LIBRARY_VIEW, ("location",), collection_by_location),
    Definition("collection-by-type", "Collection by type", "Copies by record type, material type and loan type, "
               "and what they are doing now.", Permission.LIBRARY_VIEW, ("location",), collection_by_type),
    Definition("copies-added", "Copies added", "The copies added in a period.", Permission.LIBRARY_VIEW,
               ("period", "location"), copies_added),
    Definition("circulation", "Circulation", "Loans, renewals, returns, holds and borrowers in a period, by month, "
               "where, type, location and category.", Permission.LIBRARY_CIRCULATION_VIEW, ("period",), circulation),
)}


def run(db: Session, org_id: UUID, key: str, p: Params, now: datetime | None = None) -> Report:
    return REPORTS[key].build(db, org_id, p, now or library_time.now())

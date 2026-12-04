"""Circulation statistics: what was lent, renewed and returned in a period.

Counted from the loans (``LibraryLoan``) and their renewals
(``LibraryLoanRenewal``), by the day each happened in the library's own
time zone, midnight to midnight:

- **Loans**: copies lent in the period. This is initial circulation, as the
  IPEDS Academic Libraries survey counts it: renewals left out.
- **Renewals**: renewals in the period, at the desk, at a self-check
  machine, or by the patron in the public catalog. Madrona dates renewals
  from migration 8d3f6a1c2e57 on; ones made before then aren't counted.
- **Circulation**: loans and renewals together, as the IMLS Public
  Libraries Survey counts total circulation.
- **Returns**: loans checked in during the period, and of them those that
  came back after their due date. A loan declared lost is not a return:
  those **declared lost** in the period (by staff, or automatically) and
  lost copies **found** in it are counted apart.
- **Active borrowers**: each patron once who borrowed or renewed in the
  period, told apart by their borrower key (services/library_privacy.py):
  kept by a loan that no longer names its patron, made for one that still
  does, so a patron counts once either way. A loan that was fined, or lent
  or renewed for another organization, counts as a borrower of its own, as
  does one with no key and no patron (lent before loans kept keys, its
  patron since deleted): those keep no key, so that finding them through
  the accounts or the data-sharing log leads to none of the patron's other
  loans. So a patron with such a loan in the period may count twice.
- **Holds** placed in the period, and filled, cancelled or expired in it.
- **New registrations**: patrons whose registration started in the period.

Loans, renewals and active borrowers are broken down by month; by the
record type, material type, loan type and shelving location of the copy as
it is now; by the patron's category when the copy was lent; and, with
returns, by
where they were made: the desk, each self-check machine, the catalog. The
most borrowed titles are the ten lent most often.

``to_csv`` writes it all as one table, a row a figure: section, group,
measure, value.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from uuid import UUID

from sqlalchemy import Date, and_, cast, distinct, func, literal, select, union, union_all
from sqlalchemy.orm import Session

from app.models import (
    BibHolding,
    BibItem,
    BibRecord,
    LibraryHold,
    LibraryLoan,
    LibraryLoanRenewal,
    LibraryLoanType,
    LibraryMaterialType,
    LibraryPatron,
    LibraryPatronCategory,
    LibrarySelfCheckAccount,
)
from app.services import library_csv, library_privacy
from app.services.library_locations import location_paths

MOST_BORROWED = 10

RECORD_TYPE_LABELS = {
    "book": "Book", "serial": "Serial", "pamphlet": "Pamphlet", "braille": "Braille", "large_print": "Large print",
    "audio": "Audio", "video": "Video", "manuscript": "Manuscript", "other": "Other",
}
DELETED_COPY = "A deleted copy"


def _local_day(column, tz: str):
    """The calendar day of a timestamp in the library's time zone."""
    return cast(func.timezone(tz, column), Date)


def _channel_label(via: str, machine_name: str | None) -> str:
    if via == "self_check":
        return f"Self-check: {machine_name}" if machine_name else "Self-check: a removed machine"
    return {"desk": "Desk", "catalog": "Catalog"}.get(via, via)


def statistics(db: Session, org_id: UUID, start: date, end: date, tz: str) -> dict:
    L, RN = LibraryLoan, LibraryLoanRenewal
    lent_day = _local_day(L.loaned_at, tz)
    renewed_day = _local_day(RN.renewed_at, tz)
    # Each borrower once, by their borrower key: stored on loans that no
    # longer name the patron, made for those that still do
    # (services/library_privacy.py).
    named = library_privacy.named_keys(org_id, (row[0] for row in db.execute(union(
        select(L.patron_id).where(L.organization_id == org_id, L.patron_id.isnot(None),
                                  lent_day >= start, lent_day <= end),
        select(L.patron_id).join(RN, RN.loan_id == L.loan_id).where(
            RN.organization_id == org_id, L.patron_id.isnot(None), renewed_day >= start, renewed_day <= end,
        ),
    ))))
    borrower = library_privacy.borrower(named)

    lent = library_privacy.with_named(select(
        literal("loan").label("kind"),
        lent_day.label("day"),
        L.loan_id.label("loan_id"),
        L.patron_category_id.label("category_id"),
        L.item_id.label("item_id"),
        borrower.label("borrower"),
        L.lent_via.label("via"),
        L.lent_at_self_check_id.label("machine_id"),
    ).select_from(L).where(L.organization_id == org_id, lent_day >= start, lent_day <= end), named)
    renewed = library_privacy.with_named(select(
        literal("renewal").label("kind"),
        renewed_day.label("day"),
        L.loan_id, L.patron_category_id, L.item_id, borrower.label("borrower"),
        RN.via.label("via"),
        RN.self_check_account_id.label("machine_id"),
    ).select_from(RN).join(L, L.loan_id == RN.loan_id).where(
        RN.organization_id == org_id, renewed_day >= start, renewed_day <= end,
    ), named)
    events = union_all(lent, renewed).cte("events")
    month = func.to_char(events.c.day, "YYYY-MM")

    returned_day = _local_day(L.returned_at, tz)
    returns = select(
        L.loan_id.label("loan_id"),
        func.coalesce(L.returned_via, "desk").label("via"),
        L.returned_at_self_check_id.label("machine_id"),
        (L.returned_at > L.due_at).label("late"),
    ).where(
        L.organization_id == org_id, L.lost_at.is_(None), L.returned_at.isnot(None),
        returned_day >= start, returned_day <= end,
    ).cte("returns")

    measures = [
        func.count().filter(events.c.kind == "loan").label("loans"),
        func.count().filter(events.c.kind == "renewal").label("renewals"),
        func.count(distinct(events.c.borrower)).label("borrowers"),
    ]

    def counts(r) -> dict:
        return {
            "loans": r.loans,
            "renewals": r.renewals,
            "circulation": r.loans + r.renewals,
            "active_borrowers": r.borrowers,
        }

    IT, H, B = BibItem, BibHolding, BibRecord

    def by_copy(*keys):
        """Loans and renewals grouped by something about the copy."""
        return db.execute(
            select(*keys, (events.c.item_id.is_(None)).label("copy_deleted"), *measures)
            .select_from(events)
            .outerjoin(IT, IT.item_id == events.c.item_id)
            .outerjoin(H, H.holding_id == IT.holding_id)
            .outerjoin(B, B.bib_record_id == H.bib_record_id)
            .group_by(*keys, events.c.item_id.is_(None))
        ).all()

    totals_row = db.execute(select(*measures).select_from(events)).one()

    by_month = [
        {"month": r.month, "label": r.month, **counts(r)}
        for r in db.execute(select(month.label("month"), *measures).select_from(events).group_by(month).order_by(month))
    ]

    by_record_type = sorted(
        (
            {
                "record_type": r.record_type,
                "label": DELETED_COPY if r.copy_deleted else RECORD_TYPE_LABELS.get(r.record_type, r.record_type),
                "copy_deleted": bool(r.copy_deleted),
                **counts(r),
            }
            for r in by_copy(B.record_type.label("record_type"))
        ),
        key=lambda g: (g["copy_deleted"], g["label"].lower()),
    )

    def typed(model, key, column, none_label: str) -> list[dict]:
        """Loans and renewals by the copy's material or loan type."""
        out = []
        for r in db.execute(
            select(column.label("type_id"), model.name.label("name"),
                   (events.c.item_id.is_(None)).label("copy_deleted"), *measures)
            .select_from(events)
            .outerjoin(IT, IT.item_id == events.c.item_id)
            .outerjoin(model, key == column)
            .group_by(column, model.name, events.c.item_id.is_(None))
        ):
            out.append({
                "id": str(r.type_id) if r.type_id else None,
                "label": DELETED_COPY if r.copy_deleted else (r.name or none_label),
                "copy_deleted": bool(r.copy_deleted),
                **counts(r),
            })
        return sorted(out, key=lambda g: (g["copy_deleted"], g["id"] is None, g["label"].lower()))

    by_material_type = typed(
        LibraryMaterialType, LibraryMaterialType.material_type_id, IT.material_type_id, "No material type",
    )
    by_loan_type = typed(LibraryLoanType, LibraryLoanType.loan_type_id, IT.loan_type_id, "No loan type")

    P, C = LibraryPatron, LibraryPatronCategory
    by_category = sorted(
        (
            {
                "id": str(r.category_id) if r.category_id else None,
                "label": r.name or "No category",
                "associated": bool(r.associated),
                **counts(r),
            }
            for r in db.execute(
                select(
                    C.patron_category_id.label("category_id"), C.name.label("name"),
                    func.coalesce(C.associated, False).label("associated"), *measures,
                )
                .select_from(events)
                .outerjoin(C, C.patron_category_id == events.c.category_id)
                .group_by(C.patron_category_id, C.name, C.associated)
            )
        ),
        key=lambda g: (g["id"] is None, g["label"].lower()),
    )

    shelved = func.coalesce(IT.location_id, H.location_id)
    paths = location_paths(db, org_id)
    by_location = sorted(
        (
            {
                "id": str(r.location_id) if r.location_id else None,
                "label": DELETED_COPY if r.copy_deleted else (
                    paths[r.location_id].path if r.location_id in paths else "No shelving location"
                ),
                "copy_deleted": bool(r.copy_deleted),
                **counts(r),
            }
            for r in by_copy(shelved.label("location_id"))
        ),
        key=lambda g: (g["copy_deleted"], g["id"] is None, g["label"].lower()),
    )

    # Where: loans and renewals, and returns, by the desk, each machine, the catalog.
    SC = LibrarySelfCheckAccount
    channels: dict[tuple, dict] = {}
    for r in db.execute(
        select(events.c.via, events.c.machine_id, SC.name, *measures)
        .select_from(events)
        .outerjoin(SC, SC.self_check_account_id == events.c.machine_id)
        .group_by(events.c.via, events.c.machine_id, SC.name)
    ):
        channels[(r.via, r.machine_id)] = {"name": r.name, **counts(r), "returns": 0}
    for r in db.execute(
        select(returns.c.via, returns.c.machine_id, SC.name, func.count().label("returns"))
        .select_from(returns)
        .outerjoin(SC, SC.self_check_account_id == returns.c.machine_id)
        .group_by(returns.c.via, returns.c.machine_id, SC.name)
    ):
        entry = channels.setdefault(
            (r.via, r.machine_id),
            {"name": r.name, "loans": 0, "renewals": 0, "circulation": 0, "active_borrowers": 0, "returns": 0},
        )
        entry["returns"] = r.returns
    order = {"desk": 0, "self_check": 1, "catalog": 2}
    by_channel = sorted(
        (
            {
                "via": via,
                "machine_id": str(machine_id) if machine_id else None,
                "label": _channel_label(via, entry.pop("name")),
                **entry,
            }
            for (via, machine_id), entry in channels.items()
        ),
        key=lambda g: (order.get(g["via"], 9), g["machine_id"] is None, g["label"].lower()),
    )

    most_borrowed = [
        {
            "bib_record_id": str(r.bib_record_id),
            "label": r.title,
            "title": r.title,
            "loans": r.loans,
            "renewals": r.renewals,
            "active_borrowers": r.borrowers,
        }
        for r in db.execute(
            select(B.bib_record_id, B.title, *measures)
            .select_from(events)
            .join(IT, IT.item_id == events.c.item_id)
            .join(H, H.holding_id == IT.holding_id)
            .join(B, B.bib_record_id == H.bib_record_id)
            .group_by(B.bib_record_id, B.title)
            .having(func.count().filter(events.c.kind == "loan") > 0)
            .order_by(func.count().filter(events.c.kind == "loan").desc(), func.lower(B.title), B.bib_record_id)
            .limit(MOST_BORROWED)
        )
    ]

    return_totals = db.execute(select(
        func.count().label("returns"), func.count().filter(returns.c.late).label("late"),
    ).select_from(returns)).one()
    lost_day, found_day = _local_day(L.lost_at, tz), _local_day(L.found_at, tz)
    lost = db.execute(select(
        func.count().filter(and_(lost_day >= start, lost_day <= end)).label("lost"),
        func.count().filter(and_(lost_day >= start, lost_day <= end, L.lost_automatically)).label("automatically"),
        func.count().filter(and_(found_day >= start, found_day <= end)).label("found"),
    ).where(L.organization_id == org_id, L.lost_at.isnot(None))).one()

    HD = LibraryHold
    placed_day, closed_day = _local_day(HD.placed_at, tz), _local_day(HD.closed_at, tz)
    in_period = and_(closed_day >= start, closed_day <= end)
    holds = db.execute(select(
        func.count().filter(and_(placed_day >= start, placed_day <= end)).label("placed"),
        func.count().filter(and_(HD.status == "fulfilled", in_period)).label("filled"),
        func.count().filter(and_(HD.status == "cancelled", in_period)).label("cancelled"),
        func.count().filter(and_(HD.status == "expired", in_period)).label("expired"),
    ).where(HD.organization_id == org_id)).one()

    new_registrations = db.execute(
        select(func.count()).where(P.organization_id == org_id, P.registered_on.between(start, end))
    ).scalar() or 0

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "timezone": tz,
        "totals": {
            **counts(totals_row),
            "returns": return_totals.returns,
            "returned_late": return_totals.late,
            "declared_lost": lost.lost,
            "declared_lost_automatically": lost.automatically,
            "found": lost.found,
            "holds_placed": holds.placed,
            "holds_filled": holds.filled,
            "holds_cancelled": holds.cancelled,
            "holds_expired": holds.expired,
            "new_registrations": new_registrations,
        },
        "by_month": by_month,
        "by_record_type": by_record_type,
        "by_material_type": by_material_type,
        "by_loan_type": by_loan_type,
        "by_category": by_category,
        "by_location": by_location,
        "by_channel": by_channel,
        "most_borrowed": most_borrowed,
    }


# ---------------------------------------------------------------------------
# As a file
# ---------------------------------------------------------------------------

_TOTALS = (
    ("loans", "Loans"),
    ("renewals", "Renewals"),
    ("circulation", "Circulation (loans and renewals)"),
    ("active_borrowers", "Active borrowers"),
    ("returns", "Returns"),
    ("returned_late", "Returned late"),
    ("declared_lost", "Declared lost"),
    ("declared_lost_automatically", "Declared lost automatically"),
    ("found", "Lost copies found"),
    ("holds_placed", "Holds placed"),
    ("holds_filled", "Holds filled"),
    ("holds_cancelled", "Holds cancelled"),
    ("holds_expired", "Holds expired"),
    ("new_registrations", "New registrations"),
)
_GROUP_MEASURES = (
    ("loans", "Loans"),
    ("renewals", "Renewals"),
    ("circulation", "Circulation"),
    ("active_borrowers", "Active borrowers"),
)
_SECTIONS = (
    ("by_month", "By month", _GROUP_MEASURES),
    ("by_record_type", "By record type", _GROUP_MEASURES),
    ("by_material_type", "By material type", _GROUP_MEASURES),
    ("by_loan_type", "By loan type", _GROUP_MEASURES),
    ("by_category", "By patron category", _GROUP_MEASURES),
    ("by_location", "By shelving location", _GROUP_MEASURES),
    ("by_channel", "By where", _GROUP_MEASURES + (("returns", "Returns"),)),
    ("most_borrowed", "Most borrowed", (("loans", "Loans"), ("renewals", "Renewals"),
                                         ("active_borrowers", "Active borrowers"))),
)


def figures(stats: dict):
    """``stats``, a figure at a time: (section, group, measure, value)."""
    yield "Period", "", "First day", stats["start"]
    yield "Period", "", "Last day", stats["end"]
    yield "Period", "", "Time zone", stats["timezone"]
    for key, label in _TOTALS:
        yield "Totals", "", label, stats["totals"][key]
    for key, section, measures in _SECTIONS:
        for group in stats[key]:
            for measure, measure_label in measures:
                yield section, group["label"], measure_label, group[measure]


def to_csv(stats: dict) -> str:
    """``stats`` as CSV, a row a figure: Section, Group, Measure, Value."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["Section", "Group", "Measure", "Value"])
    for section, group, measure, value in figures(stats):
        writer.writerow([section, library_csv.escape(group), measure, value])
    return buffer.getvalue()

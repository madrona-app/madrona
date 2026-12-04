"""The library's ready-made reports (services/library_reports.py,
routers/library_reports.py).

Invariants under test:
  * the list names every report with what it takes and the permission it
    needs, and each report's route takes that permission and the app;
  * overdue loans: what is out past due now, oldest due first, days overdue
    by the library's days, the fine if back now, at least some days, by a
    location and those within it;
  * patrons by category: patrons, registrations current and ended, blocked
    now, new in the period, and borrowers in the category they borrowed in;
  * missing and lost copies, or damaged and withdrawn, since when and why,
    in shelf order;
  * the collection by location (a copy's own, else its holding's) and by
    type, with what the copies are doing now, and an All row;
  * copies added in a period, by the library's days;
  * circulation: the statistics' figures;
  * every report as CSV (with its header even when empty, formula cells
    escaped), Excel, PDF and an accessible web page; on screen, the first
    rows and how many there are;
  * a period the wrong way round, or another library's location, is refused.
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import AuthenticatedClient, enable_app

ZONE = ZoneInfo("America/New_York")


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library in New York. Locations: Main, Main > Stacks (within it),
    Children. Types: Book and DVD material; Standard loan. Loans of three
    weeks fined 0.25 a day. Records: Field guide (book; G-1 in Stacks,
    Book, Standard; G-2 in Children, missing), Herbal (book; H-1 in Main,
    lost; H-2 withdrawn, damaged), River audio (audio; A-1 its holding in
    Children, DVD). Categories: Adult, Staff (associated). Ada (Adult,
    registered this month), Ben (Staff, ended), Cy (no category, blocked)."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryFinePolicy, LibraryLoanPolicy,
        LibraryLoanType, LibraryMaterialType, LibraryPatron, LibraryPatronBlock, LibraryPatronCategory, Organization,
        ShelvingLocation,
    )
    from app.services import library_time

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    db_session.flush()
    today = library_time.today(db_session, oid)
    main = ShelvingLocation(organization_id=oid, name="Main")
    kids = ShelvingLocation(organization_id=oid, name="Children")
    book = LibraryMaterialType(organization_id=oid, name="Book")
    dvd = LibraryMaterialType(organization_id=oid, name="DVD")
    standard = LibraryLoanType(organization_id=oid, name="Standard")
    adult = LibraryPatronCategory(organization_id=oid, name="Adult")
    staff_cat = LibraryPatronCategory(organization_id=oid, name="Staff", associated=True)
    fines = LibraryFinePolicy(organization_id=oid, name="Daily", overdue_fine=Decimal("0.25"))
    db_session.add_all([main, kids, book, dvd, standard, adult, staff_cat, fines])
    db_session.flush()
    stacks = ShelvingLocation(organization_id=oid, name="Stacks", parent_id=main.location_id)
    policy = LibraryLoanPolicy(organization_id=oid, name="Three weeks", loan_period=3, loan_period_unit="weeks",
                               max_renewals=2, fine_policy_id=fines.fine_policy_id)
    db_session.add_all([stacks, policy])
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=policy.loan_policy_id))

    def title(name, record_type="book", location=None):
        record = BibRecord(organization_id=oid, title=name, record_type=record_type)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id,
                             location_id=location.location_id if location else None, call_number=f"QH {name[:3]}")
        db_session.add(holding)
        db_session.flush()
        return record, holding

    guide, guide_h = title("Field guide")
    herbal, herbal_h = title("Herbal")
    audio, audio_h = title("River audio", "audio", kids)
    copies = NS(
        g1=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-1", location_id=stacks.location_id,
                   material_type_id=book.material_type_id, loan_type_id=standard.loan_type_id),
        g2=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-2", location_id=kids.location_id,
                   status="missing"),
        h1=BibItem(organization_id=oid, holding_id=herbal_h.holding_id, barcode="H-1", location_id=main.location_id,
                   status="lost"),
        h2=BibItem(organization_id=oid, holding_id=herbal_h.holding_id, barcode="H-2", location_id=main.location_id,
                   withdrawn=True, withdrawn_on=date(2026, 11, 2), withdrawn_reason="Worn out",
                   damaged=True, damaged_on=date(2026, 10, 1), damaged_reason="Water"),
        a1=BibItem(organization_id=oid, holding_id=audio_h.holding_id, barcode="A-1",
                   material_type_id=dvd.material_type_id),
    )
    db_session.add_all(vars(copies).values())
    people = NS(
        ada=LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                          category_id=adult.patron_category_id, registered_on=today.replace(day=1)),
        ben=LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2",
                          category_id=staff_cat.patron_category_id, registered_on=date(2024, 1, 1),
                          expires_on=date(2025, 1, 1)),
        cy=LibraryPatron(organization_id=oid, family_name="Cruz", given_names="Cy", card_number="P-3",
                         registered_on=date(2024, 1, 1)),
    )
    db_session.add_all(vars(people).values())
    db_session.flush()
    db_session.add(LibraryPatronBlock(organization_id=oid, patron_id=people.cy.patron_id, reason="Damage",
                                      message="Please see the desk", starts_on=date(2024, 1, 1)))
    db_session.commit()
    return NS(staff=staff, client=client, db=db_session, org=org, oid=oid, base=f"/api/organizations/{oid}/library",
              today=today, main=main, stacks=stacks, kids=kids, guide=guide, herbal=herbal, audio=audio,
              copies=copies, adult=adult, staff_cat=staff_cat, **vars(people))


def _report(lib, key, client=None, status=200, **params):
    query = "&".join(
        "&".join(f"{k}={x}" for x in v) if isinstance(v, list) else f"{k}={v}" for k, v in params.items()
    )
    r = (client or lib.staff).get(f"{lib.base}/reports/{key}" + (f"?{query}" if query else ""))
    assert r.status_code == status, (r.status_code, r.content[:400])
    return r


def _rows(lib, key, **params):
    return _report(lib, key, **params).get_json()


def _lend(lib, copy, patron, *, due_days_ago: int | None = None):
    from app.models import LibraryLoan

    r = lib.staff.post(f"{lib.base}/loans", data=json.dumps({"card_number": patron.card_number,
                                                             "barcode": copy.barcode}),
                       content_type="application/json")
    assert r.status_code == 201, r.get_json()
    loan_id = uuid.UUID(r.get_json()["loan_id"])
    if due_days_ago is not None:
        due = datetime.combine(lib.today - timedelta(days=due_days_ago), time(23, 59), tzinfo=ZONE)
        lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == loan_id).update(
            {"due_at": due.astimezone(timezone.utc), "loaned_at": (due - timedelta(weeks=3)).astimezone(timezone.utc)},
        )
        lib.db.commit()
    return loan_id


class TestTheList:
    def test_every_report_with_what_it_takes_and_needs(self, lib):
        items = lib.staff.get(f"{lib.base}/reports").get_json()["items"]
        assert [(r["key"], r["permission"], r["params"]) for r in items] == [
            ("overdue", "library.circulation.view", ["location", "min_days"]),
            ("patrons", "library.circulation.view", ["period"]),
            ("missing", "library.view", ["location", "kinds"]),
            ("collection-by-location", "library.view", ["location"]),
            ("collection-by-type", "library.view", ["location"]),
            ("copies-added", "library.view", ["period", "location"]),
            ("circulation", "library.circulation.view", ["period"]),
        ]

    def test_each_takes_its_own_permission_and_the_app(self, lib):
        from tests.test_library_requests import _member

        cataloguer = AuthenticatedClient(lib.client, _member(lib.db, lib.org, ["library.view"]))
        assert cataloguer.get(f"{lib.base}/reports").status_code == 200
        for key in ("missing", "collection-by-location", "collection-by-type", "copies-added"):
            _report(lib, key, client=cataloguer)
        for key in ("overdue", "patrons", "circulation"):
            _report(lib, key, client=cataloguer, status=403)
        desk = AuthenticatedClient(lib.client, _member(lib.db, lib.org, ["library.view", "library.circulation.view"]))
        for key in ("overdue", "patrons", "circulation"):
            _report(lib, key, client=desk)
        enable_app(lib.db, lib.oid, "library", enabled=False)
        lib.db.commit()
        _report(lib, "missing", status=403)


class TestOverdue:
    def test_whats_out_past_due_now(self, lib):
        _lend(lib, lib.copies.g1, lib.ada, due_days_ago=5)
        _lend(lib, lib.copies.a1, lib.ada, due_days_ago=1)
        out = _rows(lib, "overdue")
        assert out["title"] == "Overdue loans" and out["total"] == 2
        assert [(r["title"], r["patron"], r["card_number"], r["category"], r["location"], r["days_overdue"],
                 r["fine_now"]) for r in out["rows"]] == [
            ("Field guide", "Okafor, Ada", "P-1", "Adult", "Main, Stacks", 5, "$1.25"),
            ("River audio", "Okafor, Ada", "P-1", "Adult", "Children", 1, "$0.25"),
        ]
        assert out["rows"][0]["copy"] == "G-1" and out["rows"][0]["due"] == (lib.today - timedelta(days=5)).isoformat()
        assert [r["title"] for r in _rows(lib, "overdue", min_days=3)["rows"]] == ["Field guide"]
        # Main takes Stacks, within it.
        assert [r["title"] for r in _rows(lib, "overdue", location_id=lib.main.location_id)["rows"]] == ["Field guide"]
        assert [r["title"] for r in _rows(lib, "overdue", location_id=lib.kids.location_id)["rows"]] == ["River audio"]

    def test_not_yet_due_isnt_overdue(self, lib):
        _lend(lib, lib.copies.g1, lib.ada)
        assert _rows(lib, "overdue")["total"] == 0


class TestPatrons:
    def test_by_category(self, lib):
        _lend(lib, lib.copies.g1, lib.ada)
        out = _rows(lib, "patrons")
        assert [(r["category"], r["counted_as"], r["total"], r["current"], r["ended"], r["blocked"], r["new"],
                 r["borrowers"]) for r in out["rows"]] == [
            ("Adult", "External", 1, 1, 0, 0, 1, 1),
            ("Staff", "Internal", 1, 0, 1, 0, 0, 0),
            ("No category", "External", 1, 1, 0, 1, 0, 0),
            ("All categories", "", 3, 2, 1, 1, 1, 1),
        ]
        last_year = _rows(lib, "patrons", start="2024-01-01", end="2024-12-31")["rows"]
        assert [(r["category"], r["new"], r["borrowers"]) for r in last_year] == [
            ("Adult", 0, 0), ("Staff", 1, 0), ("No category", 1, 0), ("All categories", 2, 0),
        ]


class TestCopies:
    def test_missing_and_lost_then_damaged_and_withdrawn(self, lib):
        out = _rows(lib, "missing")
        assert [(r["location"], r["title"], r["barcode"], r["what"]) for r in out["rows"]] == [
            ("Children", "Field guide", "G-2", "Missing"), ("Main", "Herbal", "H-1", "Lost"),
        ]
        # The library's day it was marked so.
        assert out["rows"][0]["since"] == lib.copies.g2.status_changed_at.astimezone(ZONE).date().isoformat()
        out = _rows(lib, "missing", kinds=["damaged", "withdrawn"])
        assert [(r["barcode"], r["what"], r["since"], r["reason"]) for r in out["rows"]] == [
            ("H-2", "Damaged", "2026-10-01", "Water"), ("H-2", "Withdrawn", "2026-11-02", "Worn out"),
        ]
        assert [r["barcode"] for r in _rows(lib, "missing", location_id=lib.kids.location_id)["rows"]] == ["G-2"]
        _report(lib, "missing", status=422, kinds=["stolen"])

    def test_the_collection_by_location_and_by_type(self, lib):
        _lend(lib, lib.copies.g1, lib.ada)
        out = _rows(lib, "collection-by-location")
        keys = ("location", "records", "copies", "available", "on_loan", "missing", "withdrawn")
        assert [tuple(r[k] for k in keys) for r in out["rows"]] == [
            ("Children", 2, 2, 1, 0, 1, 0),
            ("Main", 1, 2, 0, 0, 1, 1),
            ("Main, Stacks", 1, 1, 0, 1, 0, 0),
            ("All", 3, 5, 1, 1, 2, 1),
        ]
        within = _rows(lib, "collection-by-location", location_id=lib.main.location_id)["rows"]
        assert [r["location"] for r in within] == ["Main", "Main, Stacks", "All"] and within[-1]["copies"] == 3
        by_type = _rows(lib, "collection-by-type")["rows"]
        assert [(r["record_type"], r["material_type"], r["loan_type"], r["copies"]) for r in by_type] == [
            ("Audio", "DVD", "None", 1), ("Book", "Book", "Standard", 1), ("Book", "None", "None", 3),
        ]

    def test_copies_added_in_a_period_by_the_librarys_days(self, lib):
        from app.models import BibItem

        # Added a minute before midnight in New York on the 1st: the 1st there, the 2nd in UTC.
        added = datetime.combine(date(2026, 11, 1), time(23, 59), tzinfo=ZONE).astimezone(timezone.utc)
        lib.db.query(BibItem).filter(BibItem.item_id == lib.copies.a1.item_id).update({"created_at": added})
        lib.db.commit()
        out = _rows(lib, "copies-added", start="2026-11-01", end="2026-11-01")
        assert [(r["added"], r["barcode"], r["location"], r["material_type"]) for r in out["rows"]] == [
            ("2026-11-01", "A-1", "Children", "DVD"),
        ]
        assert _rows(lib, "copies-added", start="2026-11-02", end="2026-11-02")["total"] == 0


class TestCirculation:
    def test_the_statistics_figures(self, lib):
        _lend(lib, lib.copies.g1, lib.ada)
        today = lib.today.isoformat()
        rows = _rows(lib, "circulation", start=today, end=today)["rows"]
        figures = {(r["section"], r["group"], r["measure"]): r["value"] for r in rows}
        assert figures[("Totals", "", "Loans")] == 1
        assert figures[("By patron category", "Adult", "Active borrowers")] == 1
        assert figures[("Period", "", "Time zone")] == "America/New_York"


class TestFiles:
    def test_each_format(self, lib):
        _lend(lib, lib.copies.g1, lib.ada, due_days_ago=2)
        r = _report(lib, "overdue", format="csv")
        assert r.headers["content-type"].startswith("text/csv")
        assert f'filename="overdue-{lib.today.isoformat()}.csv"' in r.headers["content-disposition"]
        text = r.content.decode("utf-8")
        assert text.startswith("\ufeff")
        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        assert rows[0] == ["Patron", "Card number", "Category", "Title", "Copy", "Location", "Due", "Days overdue",
                           "Fine if back now"]
        assert rows[1][:2] == ["Okafor, Ada", "P-1"] and rows[1][7] == "2"
        assert _report(lib, "overdue", format="pdf").content.startswith(b"%PDF")
        assert _report(lib, "overdue", format="excel").content.startswith(b"PK")
        page = _report(lib, "overdue", format="html").content.decode()
        assert "<table" in page and "Overdue loans" in page and "Okafor, Ada" in page

    def test_an_empty_report_still_has_its_header_and_formulas_are_escaped(self, lib):
        rows = list(csv.reader(io.StringIO(_report(lib, "copies-added", format="csv", start="2001-01-01",
                                                   end="2001-01-31").content.decode().lstrip("\ufeff"))))
        assert rows == [["Added", "Title", "Barcode", "Copy", "Location", "Material type", "Loan type"]]
        from app.models import BibRecord

        lib.db.query(BibRecord).filter(BibRecord.bib_record_id == lib.herbal.bib_record_id).update(
            {"title": "=HYPERLINK(\"x\")"},
        )
        lib.db.commit()
        rows = list(csv.reader(io.StringIO(_report(lib, "missing", format="csv").content.decode().lstrip("\ufeff"))))
        assert rows[2][2] == "'=HYPERLINK(\"x\")"

    def test_files_have_every_row_and_column(self):
        """The shared exporter stops a PDF at 500 rows and 8 columns, and a
        workbook at 10,000 rows; a library's report files don't."""
        import re

        from openpyxl import load_workbook

        from app.services import library_report_files
        from app.services.library_reports import Report

        columns = [{"field": f"c{i}", "label": f"Column {i}"} for i in range(10)]
        rows = [{**{f"c{i}": f"r{n}c{i}" for i in range(9)}, "c9": n} for n in range(600)]
        rows[0]["c0"] = "=SUM(A1)"
        report = Report(title="Wide", subtitle="Six hundred rows", columns=columns, rows=rows, note="A note.")
        data = library_report_files.table_data(report)
        assert len(data) == 601 and all(len(r) == 10 for r in data) and data[600][9] == "599"
        pdf = library_report_files.to_pdf(report, "Hillside Library")
        assert pdf.startswith(b"%PDF") and len(re.findall(rb"/Type /Page[^s]", pdf)) > 5
        sheet = load_workbook(io.BytesIO(library_report_files.to_xlsx(report, "Hillside Library")))["Report"]
        assert (sheet.max_row, sheet.max_column) == (601, 10)
        assert sheet["J601"].value == 599 and sheet["A2"].value == "'=SUM(A1)"
        about = load_workbook(io.BytesIO(library_report_files.to_xlsx(report, "Hillside Library")))["About"]
        assert [r[0].value for r in about.iter_rows()][:5] == ["Library", "Report", "What it is", "Note", "Rows"]
        empty = library_report_files.to_pdf(Report(title="None", subtitle="Nothing", columns=columns, rows=[]), "X")
        assert empty.startswith(b"%PDF")

    def test_on_screen_the_first_rows_and_how_many(self, lib, monkeypatch):
        from app.services import library_reports

        monkeypatch.setattr(library_reports, "SHOWN", 1)
        out = _rows(lib, "missing")
        assert (len(out["rows"]), out["total"]) == (1, 2)
        assert len(list(csv.reader(io.StringIO(_report(lib, "missing", format="csv").content.decode())))) == 3


class TestRefusals:
    def test_a_period_backwards_or_another_librarys_location(self, lib):
        _report(lib, "patrons", status=422, start="2026-12-31", end="2026-12-01")
        _report(lib, "copies-added", status=422, start="2010-01-01", end="2026-12-01")
        _report(lib, "missing", status=422, location_id=uuid.uuid4())
        _report(lib, "overdue", status=422, format="docx")
        _report(lib, "overdue", status=422, min_days=0)

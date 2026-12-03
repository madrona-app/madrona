"""Circulation statistics (services/library_circulation_stats.py, GET
/library/loans/statistics) and where loans are lent, renewed and returned.

Invariants under test:
  * each loan says where it was lent and returned (desk or self-check), and
    each renewal is recorded with where (desk, self-check, catalog), by whom
    or at which machine, and the due date it moved from and to;
  * loans, renewals, circulation, returns (late ones too), copies declared
    lost (automatically too) and found, holds placed, filled, cancelled and
    expired, active borrowers and new registrations are counted by the
    library's days, midnight to midnight in its own time zone;
  * a loan declared lost is not a return; borrowers are told apart by the
    code each loan keeps, so a loan that no longer names its patron still
    counts them once; one with no code and no patron counts as its own
    borrower; patrons count in their category when they borrowed; a deleted
    copy's loans are counted apart;
  * the breakdowns by month, record type, material type, loan type, shelving
    location, patron category and where (each machine by name, a removed one
    still a machine) add up, and the most borrowed titles are the ones lent
    most;
  * the same figures come as CSV, formula cells escaped;
  * the period is checked, and the statistics take library.circulation.view.
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import AuthenticatedClient, enable_app

ZONE = ZoneInfo("America/New_York")


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    """A moment in New York, as the database keeps it."""
    return datetime.combine(day, time(hour, minute), tzinfo=ZONE).astimezone(timezone.utc)


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library in New York. Field guide (a book: G-1, a Book on the
    Standard loan, shelved in Main stacks; G-2 with no types, its holding in
    Children), Braille reader (braille: B-1, a Book, shelved nowhere) and
    River audio (audio: A-1, a DVD on the Short loan, its holding in Main
    stacks). Ada (Adult), Ben (Staff, associated), Cy (no category). A
    self-check machine at the front door."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryLoanPolicy, LibraryLoanType,
        LibraryMaterialType, LibraryPatron, LibraryPatronCategory, LibrarySelfCheckAccount, Organization,
        ShelvingLocation,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    main = ShelvingLocation(organization_id=oid, name="Main stacks")
    children = ShelvingLocation(organization_id=oid, name="Children")
    book = LibraryMaterialType(organization_id=oid, name="Book")
    dvd = LibraryMaterialType(organization_id=oid, name="DVD")
    standard_type = LibraryLoanType(organization_id=oid, name="Standard")
    short = LibraryLoanType(organization_id=oid, name="Short")
    adult = LibraryPatronCategory(organization_id=oid, name="Adult")
    staff_cat = LibraryPatronCategory(organization_id=oid, name="Staff", associated=True)
    policy = LibraryLoanPolicy(organization_id=oid, name="Three weeks", loan_period=3, loan_period_unit="weeks",
                               max_renewals=5)
    machine = LibrarySelfCheckAccount(organization_id=oid, name="Front door", login="frontdoor01", password_hash="x")
    db_session.add_all([main, children, book, dvd, standard_type, short, adult, staff_cat, policy, machine])
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=policy.loan_policy_id))

    def title(name, record_type, location=None):
        record = BibRecord(organization_id=oid, title=name, record_type=record_type)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id,
                             location_id=location.location_id if location else None)
        db_session.add(holding)
        db_session.flush()
        return record, holding

    guide, guide_h = title("Field guide", "book")
    _guide2_h = BibHolding(organization_id=oid, bib_record_id=guide.bib_record_id, location_id=children.location_id)
    db_session.add(_guide2_h)
    braille, braille_h = title("Braille reader", "braille")
    audio, audio_h = title("River audio", "audio", main)
    db_session.flush()
    copies = NS(
        g1=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-1", location_id=main.location_id,
                   material_type_id=book.material_type_id, loan_type_id=standard_type.loan_type_id),
        g2=BibItem(organization_id=oid, holding_id=_guide2_h.holding_id, barcode="G-2"),
        b1=BibItem(organization_id=oid, holding_id=braille_h.holding_id, barcode="B-1",
                   material_type_id=book.material_type_id),
        a1=BibItem(organization_id=oid, holding_id=audio_h.holding_id, barcode="A-1",
                   material_type_id=dvd.material_type_id, loan_type_id=short.loan_type_id),
    )
    db_session.add_all(vars(copies).values())
    people = NS(
        ada=LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                          category_id=adult.patron_category_id, registered_on=date(2026, 3, 4)),
        ben=LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2",
                          category_id=staff_cat.patron_category_id, registered_on=date(2025, 1, 1)),
        cy=LibraryPatron(organization_id=oid, family_name="Cruz", given_names="Cy", card_number="P-3",
                         registered_on=date(2026, 2, 28)),
    )
    db_session.add_all(vars(people).values())
    db_session.commit()
    return NS(staff=staff, client=client, db=db_session, org=org, oid=oid, base=f"/api/organizations/{oid}/library",
              guide=guide, braille=braille, audio=audio, copies=copies, machine=machine, main=main,
              children=children, book=book, dvd=dvd, standard_type=standard_type, short=short, adult=adult,
              staff_cat=staff_cat, **vars(people))


def _loan(lib, item, patron, at, *, via="desk", machine=None, due=None, returned=None, returned_via="desk",
          returned_machine=None, lost=False, automatically=False, found=None):
    from app.models import LibraryLoan

    from app.services.library_privacy import borrower_key

    loan = LibraryLoan(
        organization_id=lib.oid, item_id=item.item_id if item is not None else None,
        patron_id=patron.patron_id if patron is not None else None,
        # As lending makes them.
        patron_category_id=patron.category_id if patron is not None else None,
        borrower_key=borrower_key(lib.oid, patron.patron_id) if patron is not None else None,
        loaned_at=at, due_at=due or at + timedelta(weeks=3), lent_via=via,
        lent_at_self_check_id=machine.self_check_account_id if machine is not None else None,
        returned_at=returned, lost_at=returned if lost else None, lost_automatically=automatically,
        found_at=found,
        returned_via=None if (returned is None or lost) else returned_via,
        returned_at_self_check_id=returned_machine.self_check_account_id if returned_machine is not None else None,
    )
    lib.db.add(loan)
    lib.db.flush()
    return loan


def _renew(lib, loan, at, via, machine=None):
    from app.models import LibraryLoanRenewal

    lib.db.add(LibraryLoanRenewal(
        organization_id=lib.oid, loan_id=loan.loan_id, renewed_at=at, via=via,
        self_check_account_id=machine.self_check_account_id if machine is not None else None,
        due_before=loan.due_at, due_after=loan.due_at + timedelta(weeks=3),
    ))


def _hold(lib, patron, placed, status="waiting", closed=None):
    from app.models import LibraryHold

    lib.db.add(LibraryHold(
        organization_id=lib.oid, patron_id=patron.patron_id, bib_record_id=lib.guide.bib_record_id,
        status=status, placed_at=placed, closed_at=closed,
    ))


def _stats(lib, client=None, status=200, **params):
    query = "&".join(f"{k}={v}" for k, v in {"start": "2026-03-01", "end": "2026-03-31", **params}.items())
    r = (client or lib.staff).get(f"{lib.base}/loans/statistics?{query}")
    assert r.status_code == status, (r.status_code, r.content[:300])
    return r


def _march(lib):
    """A March in New York (clocks go forward on the 8th)."""
    c, m = lib.copies, lib.machine
    d = date
    # Lent in February, renewed in the catalog in March's first half hour
    # (and at the desk just before it), back late on the 2nd.
    l1 = _loan(lib, c.g1, lib.ada, _at(d(2026, 2, 10), 10), due=_at(d(2026, 3, 1), 23, 59),
               returned=_at(d(2026, 3, 2), 10))
    _renew(lib, l1, _at(d(2026, 2, 28), 23), "desk")
    _renew(lib, l1, _at(d(2026, 3, 1), 0, 30), "catalog")
    # At the front door, renewed there and at the desk; still out.
    l2 = _loan(lib, c.b1, lib.ada, _at(d(2026, 3, 5), 12), via="self_check", machine=m)
    _renew(lib, l2, _at(d(2026, 3, 20), 15), "self_check", m)
    _renew(lib, l2, _at(d(2026, 3, 25), 15), "desk")
    # Lent at the desk, returned at the front door in time.
    _loan(lib, c.a1, lib.ben, _at(d(2026, 3, 10), 9), due=_at(d(2026, 3, 31), 23, 59),
          returned=_at(d(2026, 3, 12), 9), returned_via="self_check", returned_machine=m)
    # Lent in March's last half hour; still out.
    _loan(lib, c.g2, lib.cy, _at(d(2026, 3, 31), 23, 30))
    # A deleted patron's loan.
    _loan(lib, c.g1, None, _at(d(2026, 3, 15), 11), returned=_at(d(2026, 3, 16), 11))
    # Declared lost automatically, then found.
    _loan(lib, c.g1, lib.ben, _at(d(2026, 3, 17), 11), returned=_at(d(2026, 3, 28), 1), lost=True,
          automatically=True, found=_at(d(2026, 3, 30), 14))
    # A deleted copy's loan.
    _loan(lib, None, lib.ada, _at(d(2026, 3, 18), 11), returned=_at(d(2026, 3, 19), 11))
    # Lent at a machine since removed; back late at the desk.
    _loan(lib, c.a1, lib.cy, _at(d(2026, 3, 22), 11), via="self_check", due=_at(d(2026, 3, 22), 23),
          returned=_at(d(2026, 3, 23), 11))
    # April's first hour.
    _loan(lib, c.a1, lib.ben, _at(d(2026, 4, 1), 1))
    _hold(lib, lib.ada, _at(d(2026, 3, 3), 10))
    _hold(lib, lib.ben, _at(d(2026, 2, 20), 10), "fulfilled", _at(d(2026, 3, 5), 10))
    _hold(lib, lib.cy, _at(d(2026, 3, 6), 10), "cancelled", _at(d(2026, 3, 7), 10))
    _hold(lib, lib.cy, _at(d(2026, 3, 8), 10), "expired", _at(d(2026, 4, 2), 10))
    lib.db.commit()


def _counts(group, *keys):
    return tuple(group[k] for k in keys)


class TestWhere:
    def test_lent_renewed_and_returned_where(self, lib):
        from app.models import LibraryLoan, LibraryLoanRenewal
        from app.services import library_calendar, library_loans, library_time

        def desk(method, path, body=None, status=200):
            r = getattr(lib.staff, method)(f"{lib.base}{path}", data=json.dumps(body or {}),
                                           content_type="application/json")
            assert r.status_code == status, r.get_json()
            return r.get_json()

        loan = desk("post", "/loans", {"card_number": "P-1", "barcode": "G-1"}, 201)
        desk("post", f"/loans/{loan['loan_id']}/renew")
        row = lib.db.get(LibraryLoan, uuid.UUID(loan["loan_id"]))
        lib.db.refresh(row)
        assert row.lent_via == "desk" and row.returned_via is None
        renewal = lib.db.query(LibraryLoanRenewal).one()
        assert (renewal.via, renewal.self_check_account_id, renewal.renewed_by_id is not None) == ("desk", None, True)
        assert renewal.due_after == row.due_at and renewal.due_before <= renewal.due_after

        # By the patron, in the catalog.
        now = datetime.now(timezone.utc)
        library_loans.renew(
            lib.db, lib.oid, row, now=now, today=library_time.today(lib.db, lib.oid),
            zone=library_time.zone(lib.db, lib.oid), calendar=library_calendar.load(lib.db, lib.oid), online=True,
        )
        lib.db.commit()
        assert [r.via for r in lib.db.query(LibraryLoanRenewal).order_by(LibraryLoanRenewal.renewed_at)] == [
            "desk", "catalog",
        ]
        desk("post", "/loans/check-in", {"barcode": "G-1"})
        lib.db.refresh(row)
        assert row.returned_via == "desk"

    def test_the_database_keeps_where_straight(self, lib):
        from sqlalchemy.exc import IntegrityError

        from app.models import LibraryLoan, LibraryLoanRenewal

        now = datetime.now(timezone.utc)
        loan = _loan(lib, lib.copies.g1, lib.ada, now)
        lib.db.commit()
        bad = [
            LibraryLoan(organization_id=lib.oid, loaned_at=now, due_at=now + timedelta(days=1), lent_via="catalog"),
            # Returned where, while still out; or for a loan declared lost.
            LibraryLoan(organization_id=lib.oid, loaned_at=now, due_at=now + timedelta(days=1), returned_via="desk"),
            LibraryLoan(organization_id=lib.oid, loaned_at=now, due_at=now + timedelta(days=1), returned_at=now,
                        lost_at=now, returned_via="desk"),
            LibraryLoanRenewal(organization_id=lib.oid, loan_id=loan.loan_id, renewed_at=now, via="post",
                               due_before=now, due_after=now),
            LibraryLoanRenewal(organization_id=lib.oid, loan_id=loan.loan_id, renewed_at=now, via="desk",
                               self_check_account_id=lib.machine.self_check_account_id, due_before=now, due_after=now),
            LibraryLoanRenewal(organization_id=lib.oid, loan_id=loan.loan_id, renewed_at=now, via="desk",
                               due_before=now, due_after=now - timedelta(days=1)),
        ]
        for row in bad:
            with pytest.raises(IntegrityError):
                with lib.db.begin_nested():
                    lib.db.add(row)
                    lib.db.flush()


class TestStatistics:
    def test_a_month_by_the_librarys_days(self, lib):
        _march(lib)
        out = _stats(lib).get_json()
        assert (out["start"], out["end"], out["timezone"]) == ("2026-03-01", "2026-03-31", "America/New_York")
        assert out["totals"] == {
            "loans": 7, "renewals": 3, "circulation": 10, "active_borrowers": 4,
            "returns": 5, "returned_late": 2, "declared_lost": 1, "declared_lost_automatically": 1, "found": 1,
            "holds_placed": 3, "holds_filled": 1, "holds_cancelled": 1, "holds_expired": 0,
            "new_registrations": 1,
        }
        keys = ("label", "loans", "renewals", "circulation", "active_borrowers")
        assert [_counts(g, *keys) for g in out["by_month"]] == [("2026-03", 7, 3, 10, 4)]
        assert [_counts(g, *keys) for g in out["by_record_type"]] == [
            ("Audio", 2, 0, 2, 2), ("Book", 3, 1, 4, 4), ("Braille", 1, 2, 3, 1), ("A deleted copy", 1, 0, 1, 1),
        ]
        assert [_counts(g, *keys) for g in out["by_material_type"]] == [
            ("Book", 3, 3, 6, 3), ("DVD", 2, 0, 2, 2), ("No material type", 1, 0, 1, 1), ("A deleted copy", 1, 0, 1, 1),
        ]
        assert [_counts(g, *keys) for g in out["by_loan_type"]] == [
            ("Short", 2, 0, 2, 2), ("Standard", 2, 1, 3, 3), ("No loan type", 2, 2, 4, 2),
            ("A deleted copy", 1, 0, 1, 1),
        ]
        assert [_counts(g, *keys) for g in out["by_location"]] == [
            ("Children", 1, 0, 1, 1), ("Main stacks", 4, 1, 5, 4), ("No shelving location", 1, 2, 3, 1),
            ("A deleted copy", 1, 0, 1, 1),
        ]
        # By the category when lent: a deleted patron's loan from before
        # loans kept it has none.
        assert [_counts(g, *keys, "associated") for g in out["by_category"]] == [
            ("Adult", 2, 3, 5, 1, False), ("Staff", 2, 0, 2, 1, True), ("No category", 3, 0, 3, 2, False),
        ]
        assert [_counts(g, "via", "label", "loans", "renewals", "returns") for g in out["by_channel"]] == [
            ("desk", "Desk", 5, 1, 4),
            ("self_check", "Self-check: Front door", 1, 1, 1),
            ("self_check", "Self-check: a removed machine", 1, 0, 0),
            ("catalog", "Catalog", 0, 1, 0),
        ]
        assert out["by_channel"][1]["machine_id"] == str(lib.machine.self_check_account_id)
        # Every returned loan stops naming its patron: the figures stay.
        from app.services import library_privacy

        library_privacy.anonymize(lib.db, lib.oid, now=datetime.now(timezone.utc))
        again = _stats(lib).get_json()
        assert again == out
        assert [_counts(g, "title", "loans", "renewals", "active_borrowers") for g in out["most_borrowed"]] == [
            ("Field guide", 3, 1, 4), ("River audio", 2, 0, 2), ("Braille reader", 1, 2, 1),
        ]

    def test_a_single_day_and_an_empty_one(self, lib):
        _march(lib)
        last = _stats(lib, start="2026-03-31", end="2026-03-31").get_json()
        assert _counts(last["totals"], "loans", "renewals", "returns", "active_borrowers") == (1, 0, 0, 1)
        empty = _stats(lib, start="2025-01-01", end="2025-01-31").get_json()
        assert empty["totals"]["circulation"] == 0 and empty["by_channel"] == [] and empty["most_borrowed"] == []

    def test_as_a_file(self, lib):
        from app.models import BibHolding, BibItem, BibRecord

        _march(lib)
        record = BibRecord(organization_id=lib.oid, title="=SUM(A1)", record_type="book")
        lib.db.add(record)
        lib.db.flush()
        holding = BibHolding(organization_id=lib.oid, bib_record_id=record.bib_record_id)
        lib.db.add(holding)
        lib.db.flush()
        item = BibItem(organization_id=lib.oid, holding_id=holding.holding_id, barcode="F-1")
        lib.db.add(item)
        lib.db.flush()
        _loan(lib, item, lib.ben, _at(date(2026, 3, 20), 12))
        lib.db.commit()
        r = _stats(lib, format="csv")
        assert r.headers["content-type"].startswith("text/csv")
        assert 'filename="circulation-2026-03-01-to-2026-03-31.csv"' in r.headers["content-disposition"]
        text = r.content.decode("utf-8")
        assert text.startswith("\ufeff")
        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        assert rows[0] == ["Section", "Group", "Measure", "Value"]
        assert ["Period", "", "Time zone", "America/New_York"] in rows
        assert ["Totals", "", "Loans", "8"] in rows
        assert ["Totals", "", "Circulation (loans and renewals)", "11"] in rows
        assert ["By where", "Self-check: Front door", "Returns", "1"] in rows
        assert ["By month", "2026-03", "Active borrowers", "4"] in rows
        # A title a spreadsheet would take for a formula.
        assert ["Most borrowed", "'=SUM(A1)", "Loans", "1"] in rows

    @pytest.mark.parametrize("params", [
        {"start": "2026-03-31", "end": "2026-03-01"},
        {"start": "2016-01-01", "end": "2026-03-01"},
        {"start": "2026-03-01", "end": "2026-03-31", "format": "xml"},
        {"start": "nope", "end": "2026-03-31"},
    ])
    def test_the_period_is_checked(self, lib, params):
        _stats(lib, status=422, **params)

    def test_takes_the_permission_to_see_circulation(self, lib):
        from tests.test_library_requests import _member

        looker = AuthenticatedClient(lib.client, _member(lib.db, lib.org, ["library.view", "library.circulation.view"]))
        _stats(lib, client=looker)
        _stats(lib, client=looker, format="csv")
        others = AuthenticatedClient(lib.client, _member(lib.db, lib.org, [
            "library.view", "library.edit", "library.patrons.view",
        ]))
        _stats(lib, client=others, status=403)

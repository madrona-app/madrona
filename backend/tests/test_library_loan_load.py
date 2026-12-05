"""Loading open loans from another system's file
(services/library_loan_load.py, routers/library_loads.py /loans/load).

Invariants under test:
  * a preview changes nothing and says what loading would do: loans made,
    loans left alone (the copy is on loan here to that patron already),
    how many are overdue, and how many by policy;
  * patrons by card number and copies by barcode, whatever their case; the
    dates as written, a due date alone due at 23:59 in the library's time
    zone; renewals and when last;
  * a loan takes the policy the circulation rules give, keeps the patron's
    category and borrower key as the desk does, and the copy becomes
    checked out; where no rule lends the copy to the patron it still loads,
    without a policy, and the preview warns; the desk then checks it in as
    any loan;
  * any wrong row stops the whole load, each problem given by its line; a
    file without the columns needed is refused; loading the same file again
    lends nothing twice; a whole file previews at once, and loads in parts;
  * it takes library.circulation.manage.
"""
from __future__ import annotations

import io
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions

ZONE = ZoneInfo("America/New_York")


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library in New York's time zone, whose one rule lends to Adults for
    three weeks. Ada Okafor (P-1) and Cy Cruz (P-3) are Adults; Ben Lund
    (P-2) has no category. Copies on the shelf: R-1, B-1, E-1, F-1, G-1, H-1, J-1, K-1;
    L-1 is lost; C-1 is on loan to Ben, D-1 to Cy."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryLoan, LibraryLoanPolicy, LibraryPatron,
        LibraryPatronCategory, Organization,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    adult = LibraryPatronCategory(organization_id=oid, name="Adult", code="AD")
    policy = LibraryLoanPolicy(organization_id=oid, name="Three weeks", loan_period=3, loan_period_unit="weeks")
    db_session.add_all([adult, policy])
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=policy.loan_policy_id,
                                          patron_category_id=adult.patron_category_id))
    people = NS(
        ada=LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                          category_id=adult.patron_category_id),
        ben=LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2"),
        cy=LibraryPatron(organization_id=oid, family_name="Cruz", given_names="Cy", card_number="P-3",
                         category_id=adult.patron_category_id),
    )
    db_session.add_all(vars(people).values())
    record = BibRecord(organization_id=oid, title="The River at Night")
    db_session.add(record)
    db_session.flush()
    holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
    db_session.add(holding)
    db_session.flush()
    copies = {}
    for barcode, status in (("R-1", "available"), ("B-1", "available"), ("E-1", "available"),
                            ("F-1", "available"), ("G-1", "available"), ("H-1", "available"),
                            ("J-1", "available"), ("K-1", "available"), ("L-1", "lost"),
                            ("C-1", "checked_out"), ("D-1", "checked_out")):
        copies[barcode] = BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=barcode, status=status)
        db_session.add(copies[barcode])
    db_session.flush()
    now = datetime.now(ZONE)
    for barcode, patron in (("C-1", people.ben), ("D-1", people.cy)):
        db_session.add(LibraryLoan(organization_id=oid, patron_id=patron.patron_id, item_id=copies[barcode].item_id,
                                   loaned_at=now - timedelta(days=3), due_at=now + timedelta(days=18)))
    db_session.commit()
    return NS(staff=staff, client=client, db=db_session, org=org, oid=oid, people=people, adult=adult,
              policy=policy, copies=copies, url=f"/api/organizations/{oid}/library/loans/load",
              base=f"/api/organizations/{oid}/library")


def _post(client, lib, data: bytes, dry_run=True):
    body = {"file": (io.BytesIO(data), "loans.csv"), "dry_run": "true" if dry_run else "false"}
    return client.post(lib.url, data=body, content_type="multipart/form-data")


def _load(lib, text: str, status=200, dry_run=True) -> dict:
    r = _post(lib.staff, lib, text.encode("utf-8"), dry_run=dry_run)
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _said(r) -> str:
    body = r.get_json()
    return body.get("detail") or body.get("error", {}).get("message", "")


def _open_loan(lib, barcode):
    from app.models import LibraryLoan

    lib.db.expire_all()
    return lib.db.query(LibraryLoan).filter(
        LibraryLoan.item_id == lib.copies[barcode].item_id, LibraryLoan.returned_at.is_(None),
    ).one_or_none()


def _loans(lib) -> int:
    from app.models import LibraryLoan

    lib.db.expire_all()
    return lib.db.query(LibraryLoan).filter(LibraryLoan.organization_id == lib.oid).count()


def _day(days: int) -> date:
    return datetime.now(ZONE).date() + timedelta(days=days)


class TestKohaCheckouts:
    def text(self):
        return (
            "cardnumber,barcode,issuedate,date_due,renewals_count,lastreneweddate,branchcode\n"
            f"P-1,R-1,{_day(-23)} 14:05:00,{_day(-2)},1,{_day(-10)},MAIN\n"
            f"p-2,b-1,{_day(-8)},{_day(13)} 23:59:00,0,,MAIN\n"
            f"P-2,C-1,{_day(-3)},{_day(18)},,,MAIN\n"
        )

    def test_preview_then_load(self, lib):
        from app.services.library_circulation_rules import NO_RULE
        from app.services.library_loan_load import NO_POLICY

        got = _load(lib, self.text())
        assert got["dry_run"] is True
        assert (got["rows"], got["create"], got["skip"], got["overdue"], got["without_policy"]) == (3, 2, 1, 1, 1)
        assert got["ignored_columns"] == ["branchcode"] and got["problems"] == []
        assert got["warnings"] == [{"line": 3, "message": f"{NO_RULE} {NO_POLICY}"}] and got["warnings_total"] == 1
        assert got["by_policy"] == [{"policy": "Three weeks", "loans": 1}, {"policy": None, "loans": 1}]
        first = got["loans"][0]
        assert (first["line"], first["card_number"], first["patron"], first["barcode"], first["title"],
                first["policy"]) == (2, "P-1", "Okafor, Ada", "R-1", "The River at Night", "Three weeks")
        assert _loans(lib) == 2

        assert _load(lib, self.text(), dry_run=False)["create"] == 2
        ada = _open_loan(lib, "R-1")
        assert ada.patron_id == lib.people.ada.patron_id and ada.loan_policy_id == lib.policy.loan_policy_id
        assert ada.loaned_at == datetime.combine(_day(-23), time(14, 5), tzinfo=ZONE)
        # A due date alone: due at the end of that day, the library's time.
        assert ada.due_at == datetime.combine(_day(-2), time(23, 59), tzinfo=ZONE)
        assert (ada.renewals, ada.last_renewed_at) == (1, datetime.combine(_day(-10), time(0), tzinfo=ZONE))
        # Its borrower key comes when it stops naming her (services/library_privacy.py).
        assert ada.patron_category_id == lib.adult.patron_category_id and ada.borrower_key is None
        assert ada.item.status == "checked_out" and ada.item.last_seen_at == ada.loaned_at
        ben = _open_loan(lib, "B-1")
        assert ben.patron_id == lib.people.ben.patron_id and ben.loan_policy_id is None
        assert ben.renewals == 0 and ben.last_renewed_at is None and ben.item.status == "checked_out"

        again = _load(lib, self.text(), dry_run=False)
        assert (again["create"], again["skip"]) == (0, 3)
        assert _loans(lib) == 4

        # The desk checks a loaded loan in as any.
        r = lib.staff.post(f"{lib.base}/loans/check-in", json={"barcode": "R-1"})
        assert r.status_code == 200, r.get_json()
        assert _open_loan(lib, "R-1") is None and lib.copies["R-1"].status == "available"


    def test_a_copy_the_rules_dont_lend_says_why(self, lib):
        from app.services.library_loan_load import NO_POLICY

        lib.copies["E-1"].withdrawn = True
        lib.db.commit()
        got = _load(lib, f"Card number,Barcode,Lent on,Due\nP-1,E-1,{_day(-3)},{_day(18)}\n", dry_run=False)
        assert got["warnings"] == [{"line": 2, "message": f"This copy has been withdrawn. {NO_POLICY}"}]
        loan = _open_loan(lib, "E-1")
        assert loan.loan_policy_id is None and loan.item.status == "checked_out"


class TestParts:
    def test_previewed_whole_loaded_in_parts(self, lib, monkeypatch):
        from app.services import library_loan_load

        monkeypatch.setattr(library_loan_load, "MAX_LOAD", 1)
        lent, due = _day(-1), _day(20)
        text = f"Card number,Barcode,Lent on,Due\nP-1,R-1,{lent},{due}\nP-1,B-1,{lent},{due}\n"
        assert _load(lib, text)["create"] == 2
        r = _post(lib.staff, lib, text.encode(), dry_run=False)
        assert r.status_code == 422 and "at most 1 rows" in _said(r)
        assert _loans(lib) == 2
        assert _load(lib, f"Card number,Barcode,Lent on,Due\nP-1,R-1,{lent},{due}\n", dry_run=False)["create"] == 1
        assert _load(lib, f"Card number,Barcode,Lent on,Due\nP-1,B-1,{lent},{due}\n", dry_run=False)["create"] == 1
        assert _loans(lib) == 4


class TestProblems:
    def test_every_problem_by_line_and_nothing_loads(self, lib):
        lent, due = _day(-5), _day(16)
        rows = [
            f",R-1,{lent},{due}",
            f"P-9,H-1,{lent},{due}",
            f"P-1,,{lent},{due}",
            f"P-1,Z-1,{lent},{due}",
            f"P-1,B-1,{lent},{due}",
            f"P-3,b-1,{lent},{due}",
            f"P-1,L-1,{lent},{due}",
            f"P-1,D-1,{lent},{due}",
            f"P-1,E-1,{_day(1)},{_day(22)}",
            f"P-1,F-1,{lent},{_day(-6)}",
            f"P-1,G-1,11/01/2026,{due}",
            f"P-3,J-1,{lent},,",
            f"P-1,K-1,{lent},{due},lots",
        ]
        text = "Card number,Barcode,Lent on,Due,Renewals\n" + "\n".join(rows) + "\n"
        got = _load(lib, text)
        expected = [
            (2, "No card number: every loan needs the patron's."),
            (3, "No patron here has card number P-9."),
            (4, "No barcode: every loan needs the copy's."),
            (5, "No copy here has barcode Z-1: load the copies first."),
            (7, "Barcode b-1 is on line 6 too: a copy is lent once."),
            (8, "Copy L-1 is “Lost” here, so it can't be on loan"),
            (9, "Copy D-1 is on loan here to someone else already."),
            (10, "It was lent on a day still to come."),
            (11, "It would be due before it was lent."),
            (12, "Lent on “11/01/2026” isn't a date written YYYY-MM-DD."),
            (13, "No due date."),
            (14, "Renewals “lots” isn't a number of times."),
        ]
        problems = [(p["line"], p["message"]) for p in got["problems"]]
        assert len(problems) == len(expected), problems
        for (line, message), (want_line, want) in zip(problems, expected, strict=True):
            assert line == want_line and message.startswith(want), (line, message)
        # B-1 to Ada could load; nothing does while any row is wrong.
        assert (got["rows"], got["create"]) == (13, 1)
        r = _post(lib.staff, lib, text.encode(), dry_run=False)
        assert r.status_code == 422 and "nothing was loaded" in _said(r)
        assert _loans(lib) == 2 and _open_loan(lib, "B-1") is None

    def test_copies_whose_barcodes_differ_only_in_case(self, lib):
        """The database lets two copies have barcodes that differ only in
        case, and the file is matched whatever its case: which copy is meant
        can't be told, so neither is lent."""
        from app.models import BibItem

        lib.db.add(BibItem(organization_id=lib.oid, holding_id=lib.copies["R-1"].holding_id, barcode="r-1"))
        lib.db.commit()
        lent, due = _day(-5), _day(16)
        got = _load(lib, f"Card number,Barcode,Lent on,Due\nP-1,R-1,{lent},{due}\nP-3,e-1,{lent},{due}\n")
        assert [(p["line"], p["message"]) for p in got["problems"]] == [(2, (
            "Copies here have barcodes that differ from R-1 only in case (R-1, r-1), so which one is meant "
            "can't be told: give one of them another barcode first."
        ))]
        # One copy whatever the case is still found.
        assert got["loans"][0]["barcode"] == "e-1" and got["loans"][0]["title"] == "The River at Night"

    @pytest.mark.parametrize("data, said", [
        (b"Card number,Barcode\nP-1,R-1\n", "No column is the lent on or the due."),
        (b"Barcode,Lent on,Due\nR-1,2026-11-01,2026-11-22\n", "No column is the card number."),
        (b"", "The file is empty"),
    ])
    def test_files_refused(self, lib, data, said):
        r = _post(lib.staff, lib, data)
        assert r.status_code == 422 and said in _said(r)


class TestAccess:
    def test_takes_circulation_manage(self, lib, client, db_session):
        text = f"Card number,Barcode,Lent on,Due\nP-1,R-1,{_day(-1)},{_day(20)}\n".encode()
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view", "library.circulation.edit"])
        assert _post(AuthenticatedClient(client, token), lib, text).status_code == 403
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view", "library.circulation.manage"])
        r = _post(AuthenticatedClient(client, token), lib, text)
        assert r.status_code == 200 and r.get_json()["create"] == 1

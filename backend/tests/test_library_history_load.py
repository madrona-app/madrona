# ruff: noqa: F811
"""Loading past loans from another system's file
(services/library_history_load.py, routers/library_loads.py /loans/history/load).

Invariants under test:
  * a preview changes nothing and says what loading would do: loans added,
    those here already, those of copies not here (skipped and listed), by
    year and by category, and how many count a borrower;
  * past loans come in already anonymized: no patron, a borrower key only
    when the card number is a patron's here (the same key their own
    anonymized loans get, so the statistics count them once), the category
    given, else that patron's;
  * copies by barcode whatever their case; dates as written, in the
    library's time zone; due when it came back when no due date is given;
  * any wrong row stops the whole load, each problem by its line (a
    category not here, a loan returned before it was lent or still to
    come back, the same loan twice); a file without the columns needed is
    refused; loading the same file again adds nothing; copies are left as
    they are;
  * the circulation statistics count the loaded loans;
  * it takes library.circulation.manage.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta

from tests.conftest import AuthenticatedClient
from tests.test_api_library import TestPermissions as _Permissions

# The open-loans loader tests' library: Ada (P-1, Adult) and Cy (P-3, Adult),
# Ben (P-2, no category); copies R-1 ... K-1 on the shelf (the lib fixture,
# which every test here takes, hence F811 throughout).
from tests.test_library_loan_load import ZONE, _day, lib  # noqa: F401


def _load(lib, text: str, status=200, dry_run=True, client=None) -> dict:
    body = {"file": (io.BytesIO(text.encode("utf-8")), "history.csv"), "dry_run": "true" if dry_run else "false"}
    r = (client or lib.staff).post(f"{lib.base}/loans/history/load", data=body, content_type="multipart/form-data")
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _said(body) -> str:
    return body.get("detail") or body.get("error", {}).get("message", "")


def _past(lib):
    from app.models import LibraryLoan

    lib.db.expire_all()
    return lib.db.query(LibraryLoan).filter(
        LibraryLoan.organization_id == lib.oid, LibraryLoan.returned_at.isnot(None),
    ).order_by(LibraryLoan.loaned_at).all()


KOHA = (
    "cardnumber,barcode,issuedate,returndate,date_due,renewals_count,categorycode,branchcode\n"
    "P-1,R-1,2025-03-01 10:00:00,2025-03-20 15:30:00,2025-03-22,1,,MAIN\n"
    "p-3,r-1,2025-04-02,2025-04-10,,0,AD,MAIN\n"
    "P-9,B-1,2024-11-05,2024-11-30,,,,MAIN\n"
    ",E-1,2024-06-01,2024-06-21,,,,MAIN\n"
    "P-1,GONE-7,2023-01-01,2023-01-15,,,,MAIN\n"
)


class TestAKohaExport:
    def test_previewed_then_loaded_anonymized(self, lib):
        from app.services import library_privacy

        plan = _load(lib, KOHA)
        assert (plan["dry_run"], plan["rows"], plan["create"], plan["skip"], plan["unknown"], plan["with_borrower"]) == (
            True, 5, 4, 0, 1, 2)
        assert plan["ignored_columns"] == ["branchcode"]
        assert plan["by_year"] == [{"year": 2024, "loans": 2}, {"year": 2025, "loans": 2}]
        assert plan["by_category"] == [{"category": "Adult", "loans": 2}, {"category": None, "loans": 2}]
        assert [(w["line"], w["message"]) for w in plan["warnings"]] == [
            (4, "No patron here has card number P-9: it counts as a borrower of its own."),
            (6, "No copy here has barcode GONE-7, so this loan is skipped."),
        ]
        assert _past(lib) == []

        done = _load(lib, KOHA, dry_run=False)
        assert (done["dry_run"], done["create"]) == (False, 4)
        loans = _past(lib)
        assert len(loans) == 4 and all(loan.patron_id is None and loan.anonymized_at is not None for loan in loans)
        first = loans[2]  # 2025-03-01
        assert first.loaned_at == datetime(2025, 3, 1, 10, 0, tzinfo=ZONE)
        assert first.returned_at == datetime(2025, 3, 20, 15, 30, tzinfo=ZONE)
        assert first.due_at == datetime(2025, 3, 22, 23, 59, tzinfo=ZONE)
        assert first.renewals == 1 and first.patron_category_id == lib.adult.patron_category_id
        ada_key = library_privacy.borrower_key(lib.oid, lib.people.ada.patron_id)
        assert first.borrower_key == ada_key
        # Cy's category given by its code; due when it came back.
        second = loans[3]
        assert second.borrower_key == library_privacy.borrower_key(lib.oid, lib.people.cy.patron_id)
        assert second.due_at == second.returned_at
        # A card not here, and none: no key, no category.
        assert [(loan.borrower_key, loan.patron_category_id) for loan in loans[:2]] == [(None, None), (None, None)]

    def test_loading_again_adds_nothing_and_copies_stay_as_they_are(self, lib):
        _load(lib, KOHA, dry_run=False)
        again = _load(lib, KOHA, dry_run=False)
        assert (again["create"], again["skip"], again["unknown"]) == (0, 4, 1)
        assert len(_past(lib)) == 4
        lib.db.expire_all()
        assert lib.copies["R-1"].status == "available" and lib.copies["R-1"].last_seen_at is None


class TestWrongRows:
    def test_any_wrong_row_stops_the_load(self, lib):
        text = (
            "Barcode,Lent on,Returned on,Due,Category,Renewals\n"
            "R-1,2025-01-01,2025-01-10,,Visiting,\n"
            "B-1,2025-01-10,2025-01-01,,,\n"
            f"E-1,{_day(-3)},{_day(3)},,,\n"
            "F-1,2025-02-01,2025-02-10,2025-01-01,,\n"
            "G-1,yesterday,2025-02-10,,,\n"
            "H-1,2025-02-01,2025-02-10,,,many\n"
            "J-1,2025-02-01 09:00,2025-02-10,,,\n"
            "j-1,2025-02-01 09:00,2025-02-11,,,\n"
            ",2025-02-01,2025-02-10,,,\n"
        )
        plan = _load(lib, text)
        assert [(p["line"], p["message"]) for p in plan["problems"]] == [
            (2, "No patron category here is named or coded “Visiting”: make it, or change the file."),
            (3, "It was returned before it was lent."),
            (4, "It was returned on a day still to come: load loans still out as open loans."),
            (5, "It would be due before it was lent."),
            (6, "Lent on “yesterday” isn't a date written YYYY-MM-DD."),
            (7, "Renewals “many” isn't a number of times."),
            (9, "Line 8 is the same loan: copy j-1 lent at the same moment."),
            (10, "No barcode: every loan needs the copy's."),
        ]
        body = _load(lib, text, status=422, dry_run=False)
        assert _said(body).startswith("Some rows are wrong, so nothing was loaded")
        assert _past(lib) == []

    def test_the_columns_needed(self, lib):
        body = _load(lib, "barcode,issuedate\nR-1,2025-01-01\n", status=422)
        assert _said(body).startswith("No column is the returned on.")

    def test_a_whole_file_previews_and_loads_in_parts(self, lib, monkeypatch):
        from app.services import library_history_load

        monkeypatch.setattr(library_history_load, "MAX_LOAD", 2)
        text = "barcode,issuedate,returndate\n" + "".join(
            f"R-1,2025-01-{d:02d},2025-01-{d:02d} 18:00\n" for d in range(1, 4)
        )
        assert _load(lib, text)["create"] == 3
        body = _load(lib, text, status=422, dry_run=False)
        assert "at most 2 rows" in _said(body)


class TestCounted:
    def test_the_statistics_count_them(self, lib):
        _load(lib, KOHA, dry_run=False)
        r = lib.staff.get(f"{lib.base}/loans/statistics?start=2025-01-01&end=2025-12-31")
        assert r.status_code == 200, r.get_json()
        stats = r.get_json()
        totals = stats["totals"]
        assert (totals["loans"], totals["returns"], totals["returned_late"]) == (2, 2, 0)
        # Ada and Cy, by their keys.
        assert totals["active_borrowers"] == 2


class TestWho:
    def test_it_takes_circulation_manage(self, lib):
        token, _ = _Permissions()._member(lib.db, lib.org, ["library.view", "library.circulation.edit"])
        desk = AuthenticatedClient(lib.client, token)
        _load(lib, KOHA, status=403, client=desk)
        token, _ = _Permissions()._member(lib.db, lib.org, ["library.view", "library.circulation.manage"])
        _load(lib, KOHA, client=AuthenticatedClient(lib.client, token))


def test_due_is_never_before_lent_when_returned_at_once(lib):
    plan = _load(lib, "barcode,issuedate,returndate\nR-1,2025-01-01 10:00,2025-01-01 10:00\n", dry_run=False)
    assert plan["create"] == 1
    [loan] = _past(lib)
    assert loan.due_at == loan.loaned_at + timedelta(minutes=1)

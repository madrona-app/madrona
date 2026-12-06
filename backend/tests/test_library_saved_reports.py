# ruff: noqa: F811
"""Views of reports and saved reports (services/library_report_views.py,
routers/library_reports.py).

Invariants under test:
  * a report can be asked for with chosen columns in a chosen order, a sort
    (numbers and amounts as numbers, days in order, empty cells last) and
    filters every row must meet; files hold the same rows and columns;
  * a view the report can't have is refused;
  * patrons are shown, and logged, only when a patron column is shown;
  * a saved report keeps a report's options and view under a name unique
    in the library; its moving period is worked out on the library's day
    each time it runs; options a report doesn't take are refused;
  * saved reports are listed, run, changed and deleted with the permission
    their report takes, and are each library's own;
  * a location a saved report is about can't be deleted under it.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date, timedelta
from urllib.parse import quote

from tests.conftest import AuthenticatedClient

# The reports tests' library and helpers (the lib fixture, which every test
# here takes, hence F811 throughout).
from tests.test_library_reports import _lend, _report, lib  # noqa: F401


def _viewed(lib, key, view, status=200, **params):
    return _report(lib, key, status=status, view=quote(json.dumps(view)), **params)


def _save(lib, body, status=201, client=None):
    r = (client or lib.staff).post(f"{lib.base}/saved-reports", data=json.dumps(body), content_type="application/json")
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _said(r) -> str:
    body = r.get_json()
    detail = body.get("detail") or body.get("error", {}).get("message", "")
    return detail if isinstance(detail, str) else json.dumps(detail)


def _member(lib, keys):
    from tests.test_library_requests import _member as member

    return AuthenticatedClient(lib.client, member(lib.db, lib.org, keys))


def _reads(lib):
    from app.models import LibraryPatronRead

    lib.db.expire_all()
    return sorted((r.patron_id, r.what, r.times) for r in lib.db.query(LibraryPatronRead))


class TestViews:
    def test_columns_order_sort_and_filters(self, lib):
        _lend(lib, lib.copies.g1, lib.ada, due_days_ago=5)
        _lend(lib, lib.copies.a1, lib.ada, due_days_ago=12)
        out = _viewed(lib, "overdue", {"columns": ["days_overdue", "title", "fine_now"], "sort": "fine_now",
                                       "descending": True}).get_json()
        assert [c["field"] for c in out["columns"]] == ["days_overdue", "title", "fine_now"]
        assert [c["field"] for c in out["all_columns"]][:3] == ["patron", "card_number", "category"]
        # $3.00 before $1.25: amounts sort as numbers.
        assert out["rows"] == [
            {"days_overdue": 12, "title": "River audio", "fine_now": "$3.00"},
            {"days_overdue": 5, "title": "Field guide", "fine_now": "$1.25"},
        ]
        only = _viewed(lib, "overdue", {"filters": [{"field": "days_overdue", "op": "at_least", "value": "10"}]})
        assert [r["title"] for r in only.get_json()["rows"]] == ["River audio"]
        assert "Only rows where Days overdue is at least 10" in only.get_json()["subtitle"]
        words = _viewed(lib, "overdue", {"filters": [{"field": "title", "op": "contains", "value": "GUIDE"},
                                                     {"field": "category", "op": "is", "value": "adult"}]})
        assert [r["title"] for r in words.get_json()["rows"]] == ["Field guide"]
        days = _viewed(lib, "overdue", {"sort": "due"}).get_json()["rows"]
        assert [r["title"] for r in days] == ["River audio", "Field guide"]

    def test_empty_cells_sort_last_either_way(self, lib):
        rows = _viewed(lib, "missing", {"sort": "since", "descending": False}).get_json()["rows"]
        assert rows and all(r["since"] for r in rows[:1])
        assert [bool(r["since"]) for r in rows] == sorted([bool(r["since"]) for r in rows], reverse=True)
        down = _viewed(lib, "missing", {"sort": "since", "descending": True}).get_json()["rows"]
        assert [bool(r["since"]) for r in down] == sorted([bool(r["since"]) for r in down], reverse=True)

    def test_a_file_has_what_the_screen_shows(self, lib):
        _lend(lib, lib.copies.g1, lib.ada, due_days_ago=5)
        _lend(lib, lib.copies.a1, lib.ada, due_days_ago=12)
        r = _viewed(lib, "overdue", {"columns": ["title", "days_overdue"], "sort": "days_overdue"}, format="csv")
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        assert rows == [["Title", "Days overdue"], ["Field guide", "5"], ["River audio", "12"]]

    def test_a_view_the_report_cant_have(self, lib):
        cases = [
            ({"columns": ["nope"]}, "This report has no column 'nope'."),
            ({"columns": ["title", "title"]}, "Each column once."),
            ({"sort": "nope"}, "This report has no column 'nope' to sort by."),
            ({"filters": [{"field": "title", "op": "like", "value": "x"}]}, "A filter is contains, is, at least or at most."),
            ({"filters": [{"field": "title", "op": "is", "value": " "}]}, "Say what Title is."),
            ({"filters": [{"field": "title", "op": "is", "value": "x"}] * 11}, "At most 10 filters."),
        ]
        for view, said in cases:
            r = _viewed(lib, "overdue", view, status=422)
            assert _said(r) == said, view
        r = _report(lib, "overdue", status=422, view="not-json")
        assert _said(r) == "The view isn't JSON."


class TestPatronsShown:
    def test_logged_only_with_a_patron_column(self, lib):
        from app.models import LibraryDisclosure

        _lend(lib, lib.copies.g1, lib.ada, due_days_ago=5)
        _viewed(lib, "overdue", {"columns": ["title", "days_overdue"]})
        _viewed(lib, "overdue", {"columns": ["title", "days_overdue"]}, format="csv")
        assert _reads(lib) == []
        assert lib.db.query(LibraryDisclosure).count() == 0
        _viewed(lib, "overdue", {"columns": ["title", "card_number"]})
        assert _reads(lib) == [(lib.ada.patron_id, "reports", 1)]
        _viewed(lib, "overdue", {"columns": ["patron"]}, format="csv")
        lib.db.expire_all()
        [logged] = lib.db.query(LibraryDisclosure).all()
        assert (logged.what, logged.patrons) == ("Report: Overdue loans (CSV)", 1)


class TestSaved:
    def test_saved_listed_run_changed_and_deleted(self, lib):
        _lend(lib, lib.copies.g1, lib.ada, due_days_ago=5)
        _lend(lib, lib.copies.a1, lib.ada, due_days_ago=12)
        saved = _save(lib, {"name": "  Long overdue  ", "report_key": "overdue", "min_days": 10,
                            "view": {"columns": ["title", "patron", "days_overdue"], "sort": "days_overdue"}})
        assert (saved["name"], saved["report_title"], saved["min_days"], saved["view"]["columns"]) == (
            "Long overdue", "Overdue loans", 10, ["title", "patron", "days_overdue"])
        assert saved["created_by"] and saved["period"] is None
        listed = lib.staff.get(f"{lib.base}/saved-reports").get_json()["items"]
        assert [s["name"] for s in listed] == ["Long overdue"]
        url = f"{lib.base}/saved-reports/{saved['saved_report_id']}"
        ran = lib.staff.get(f"{url}/run").get_json()
        assert ran["title"] == "Long overdue" and ran["subtitle"].startswith("Overdue loans. ")
        assert ran["rows"] == [{"title": "River audio", "patron": "Okafor, Ada", "days_overdue": 12}]
        r = lib.staff.get(f"{url}/run?format=csv")
        assert r.headers["content-disposition"].startswith('attachment; filename="long-overdue-')
        changed = lib.staff.patch(url, data=json.dumps({"min_days": None, "name": "Everything overdue"}),
                                  content_type="application/json").get_json()
        assert changed["min_days"] is None and changed["name"] == "Everything overdue"
        assert len(lib.staff.get(f"{url}/run").get_json()["rows"]) == 2
        assert lib.staff.delete(url).status_code == 200
        assert lib.staff.get(f"{url}/run").status_code == 404

    def test_a_moving_period_is_worked_out_each_run(self, lib):
        saved = _save(lib, {"name": "Added last month", "report_key": "copies-added", "period": "last_month"})
        assert saved["period_label"] == "Last month" and saved["start"] is None
        ran = lib.staff.get(f"{lib.base}/saved-reports/{saved['saved_report_id']}/run").get_json()
        last = lib.today.replace(day=1) - timedelta(days=1)
        assert last.replace(day=1).isoformat() in ran["subtitle"] and last.isoformat() in ran["subtitle"]
        own = _save(lib, {"name": "Added in 2025", "report_key": "copies-added", "period": "dates",
                          "start": "2025-01-01", "end": "2025-12-31"})
        assert (own["start"], own["end"]) == ("2025-01-01", "2025-12-31")
        # A report over a period gets this month when none is said.
        default = _save(lib, {"name": "Circulation", "report_key": "circulation"})
        assert default["period"] == "this_month"

    def test_options_a_report_doesnt_take_and_names_taken(self, lib):
        cases = [
            ({"name": "x", "report_key": "nope"}, 422, "There is no such report."),
            ({"name": "x", "report_key": "overdue", "period": "this_month"}, 422, "Overdue loans isn't over a period."),
            ({"name": "x", "report_key": "patrons", "location_id": str(lib.main.location_id)}, 422,
             "Patrons by category isn't by location."),
            ({"name": "x", "report_key": "copies-added", "period": "dates", "start": "2026-02-01", "end": "2026-01-01"},
             422, "Choose a first day on or before the last day."),
            ({"name": "x", "report_key": "overdue", "view": {"columns": ["nope"]}}, 422,
             "This report has no column 'nope'."),
            ({"name": "x", "report_key": "overdue", "location_id": "not-a-uuid"}, 422,
             "That shelving location isn't this library's."),
        ]
        for body, status, said in cases:
            r = lib.staff.post(f"{lib.base}/saved-reports", data=json.dumps(body), content_type="application/json")
            assert r.status_code == status and _said(r) == said, (body, r.get_json())
        _save(lib, {"name": "Weekly", "report_key": "overdue"})
        r = lib.staff.post(f"{lib.base}/saved-reports", data=json.dumps({"name": "WEEKLY", "report_key": "missing"}),
                           content_type="application/json")
        assert r.status_code == 409

    def test_with_the_permission_their_report_takes(self, lib):
        overdue = _save(lib, {"name": "Overdue now", "report_key": "overdue"})
        missing = _save(lib, {"name": "Missing", "report_key": "missing", "kinds": ["missing"]})
        cataloguer = _member(lib, ["library.view"])
        assert [s["name"] for s in cataloguer.get(f"{lib.base}/saved-reports").get_json()["items"]] == ["Missing"]
        assert cataloguer.get(f"{lib.base}/saved-reports/{overdue['saved_report_id']}/run").status_code == 403
        assert cataloguer.get(f"{lib.base}/saved-reports/{missing['saved_report_id']}/run").status_code == 200
        assert cataloguer.delete(f"{lib.base}/saved-reports/{overdue['saved_report_id']}").status_code == 403
        _save(lib, {"name": "Mine", "report_key": "overdue"}, status=403, client=cataloguer)
        _save(lib, {"name": "Also mine", "report_key": "missing"}, client=cataloguer)

    def test_each_librarys_own(self, lib):
        from app.models import LibrarySavedReport, Organization

        other = Organization(name="Other", slug="other-org-saved", status="active", is_demo=False)
        lib.db.add(other)
        lib.db.flush()
        theirs = LibrarySavedReport(organization_id=other.organization_id, name="Theirs", report_key="missing")
        lib.db.add(theirs)
        lib.db.commit()
        assert lib.staff.get(f"{lib.base}/saved-reports").get_json()["items"] == []
        assert lib.staff.get(f"{lib.base}/saved-reports/{theirs.saved_report_id}/run").status_code == 404

    def test_a_location_a_saved_report_is_about_stays(self, lib):
        _save(lib, {"name": "Children's overdue", "report_key": "overdue", "location_id": str(lib.kids.location_id)})
        from app.models import BibHolding, BibItem

        # Clear what else keeps Children: its copies and holding.
        lib.db.query(BibItem).filter(BibItem.location_id == lib.kids.location_id).update({"location_id": None})
        lib.db.query(BibHolding).filter(BibHolding.location_id == lib.kids.location_id).update({"location_id": None})
        lib.db.commit()
        r = lib.staff.delete(f"{lib.base}/locations/{lib.kids.location_id}")
        assert r.status_code == 409 and "1 saved report is about it" in _said(r)


class TestPeriods:
    def test_a_report_asked_for_a_moving_period(self, lib):
        out = _report(lib, "copies-added", period="last_month").get_json()
        last = lib.today.replace(day=1) - timedelta(days=1)
        assert last.replace(day=1).isoformat() in out["subtitle"] and last.isoformat() in out["subtitle"]
        _report(lib, "copies-added", period="next_week", status=422)

    def test_each_moving_period(self):
        from app.services.library_report_views import period_dates

        today = date(2026, 3, 15)
        assert period_dates("this_month", today) == (date(2026, 3, 1), today)
        assert period_dates("last_month", today) == (date(2026, 2, 1), date(2026, 2, 28))
        assert period_dates("this_year", today) == (date(2026, 1, 1), today)
        assert period_dates("last_year", today) == (date(2025, 1, 1), date(2025, 12, 31))
        assert period_dates("last_30_days", today) == (date(2026, 2, 14), today)
        assert period_dates("last_12_months", today) == (date(2025, 4, 1), today)
        assert period_dates("last_month", date(2026, 1, 10)) == (date(2025, 12, 1), date(2025, 12, 31))
        assert period_dates("last_12_months", date(2026, 12, 5)) == (date(2026, 1, 1), date(2026, 12, 5))
        assert period_dates("dates", today, date(2020, 1, 1), date(2020, 2, 1)) == (date(2020, 1, 1), date(2020, 2, 1))

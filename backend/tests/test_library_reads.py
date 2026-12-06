# ruff: noqa: F811
"""Staff shown patrons' details: the log of who saw whose, and what
(services/library_reads.py, routers/library_reads.py, and every route that
shows a patron).

Invariants under test:
  * each route that shows staff a patron's details logs it: the member of
    staff, each patron it names, what, and the library's day; once a day
    for each, counting the times; every patron on a page of a list, and
    only those;
  * every GET route of the Library app whose answer can name a patron logs
    (a guard over the routes, so a new one can't forget);
  * acting for a patron (lending, taking back) isn't logged, nor are the
    library's own machines;
  * the day is the library's, and no moment is kept;
  * a patron's rows stay, without saying who, when they are deleted; one
    deleted while being read is left out, not an error;
  * the log can be read whole or by patron, member of staff, what or day,
    and as a file, by library.manage only; reading it is logged too, and
    the file as patron data downloaded;
  * the library chooses how long a day is kept (a year unless it says;
    empty for good) and the hourly privacy run forgets older ones.
"""
from __future__ import annotations

import csv
import inspect
import io
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from tests.conftest import AuthenticatedClient
from tests.test_api_library import TestPermissions as _Permissions

# The self-check tests' library, its machine and patrons (Ada, Ben, Cy):
# the lib fixture, which every test here takes (hence F811 throughout).
from tests.test_library_self_check import _checkout, _desk, _signed_in, lib  # noqa: F401


def _reads(lib, **filters):
    """The log's rows, as (patron, what, times), straight from the table."""
    from app.models import LibraryPatronRead

    lib.db.expire_all()
    query = lib.db.query(LibraryPatronRead).filter(LibraryPatronRead.organization_id == lib.oid)
    for key, value in filters.items():
        query = query.filter(getattr(LibraryPatronRead, key) == value)
    return sorted(
        ((r.patron_id, r.what, r.times) for r in query),
        key=lambda t: (str(t[0]), t[1]),
    )


def _member(lib, keys):
    from app.models import Organization

    token, _ = _Permissions()._member(lib.db, lib.db.get(Organization, lib.oid), keys)
    return AuthenticatedClient(lib.client, token)


def _staff_id(lib):
    from app.models import LibraryPatronRead

    lib.db.expire_all()
    return {r.user_id for r in lib.db.query(LibraryPatronRead)}


def _lend(lib, patron, copy):
    return _desk(lib, "post", "/loans", {"card_number": patron.card_number, "barcode": copy.barcode}, 201)


class TestWhatIsLogged:
    def test_opening_a_record_once_a_day_counting_the_times(self, lib):
        ada = lib.ada.patron_id
        _desk(lib, "get", f"/patrons/{ada}")
        assert _reads(lib) == [(ada, "record", 1)]
        _desk(lib, "get", f"/patrons/{ada}")
        assert _reads(lib) == [(ada, "record", 2)]
        [user] = _staff_id(lib)
        assert user is not None

    def test_every_patron_on_the_page_of_the_list_and_only_those(self, lib):
        page = _desk(lib, "get", "/patrons?limit=2")
        shown = {uuid.UUID(p["patron_id"]) for p in page["items"]}
        assert len(shown) == 2
        assert {p for p, _, _ in _reads(lib, what="list")} == shown
        _desk(lib, "get", "/patrons?q=Okafor")
        assert (lib.ada.patron_id, "list", 2 if lib.ada.patron_id in shown else 1) in _reads(lib)

    def test_each_part_of_a_patrons_record(self, lib):
        ada = lib.ada.patron_id
        _lend(lib, lib.ada, lib.copies.g1)
        assert _reads(lib) == []  # lending isn't reading
        for path in (
            f"/loans?patron_id={ada}", f"/holds?patron_id={ada}", f"/requests?patron_id={ada}",
            f"/fines/charges?patron_id={ada}&status=all", f"/notices?patron_id={ada}",
            f"/visits?patron_id={ada}", f"/patrons/{ada}/blocks", f"/patrons/{ada}/sharing",
        ):
            _desk(lib, "get", path)
        reader = _member(lib, ["library.view", "library.patrons.view", "data.view"])
        r = reader.get(f"/api/organizations/{lib.oid}/entity-history/library_patron/{ada}")
        assert r.status_code == 200
        # A patron who isn't there, or isn't this library's: nothing to log.
        assert reader.get(f"/api/organizations/{lib.oid}/entity-history/library_patron/{uuid.uuid4()}").status_code == 200
        # Lists that name nobody (no holds, requests, charges...) log nothing.
        assert {w for p, w, _ in _reads(lib) if p == ada} == {"loans", "blocks", "sharing", "history"}

    def test_lists_name_whoever_is_on_them(self, lib):
        _lend(lib, lib.ada, lib.copies.g1)
        _lend(lib, lib.ben, lib.copies.g2)
        _desk(lib, "get", "/loans")
        assert {p for p, w, _ in _reads(lib) if w == "loans"} == {lib.ada.patron_id, lib.ben.patron_id}
        loan = _desk(lib, "get", f"/loans?patron_id={lib.ben.patron_id}")["items"][0]
        _desk(lib, "get", f"/loans/{loan['loan_id']}")
        assert (lib.ben.patron_id, "loans", 3) in _reads(lib)

    def test_a_report_naming_patrons_on_screen_and_as_a_file(self, lib):
        from app.models import LibraryLoan

        _lend(lib, lib.ada, lib.copies.g1)
        lib.db.query(LibraryLoan).update({"due_at": datetime.now(timezone.utc) - timedelta(days=3),
                                          "loaned_at": datetime.now(timezone.utc) - timedelta(days=24)})
        lib.db.commit()
        report = _desk(lib, "get", "/reports/overdue")
        assert report["rows"] and all("_patron_id" not in row for row in report["rows"])
        assert _reads(lib) == [(lib.ada.patron_id, "reports", 1)]
        assert lib.staff.get(f"{lib.base}/reports/overdue?format=csv").status_code == 200
        assert _reads(lib) == [(lib.ada.patron_id, "reports", 2)]
        assert b"_patron_id" not in lib.staff.get(f"{lib.base}/reports/overdue?format=csv").content

    def test_the_patrons_file_names_each_patron_in_it(self, lib):
        assert lib.staff.get(f"{lib.base}/patrons/export").status_code == 200
        assert {p for p, w, _ in _reads(lib) if w == "list"} == {
            lib.ada.patron_id, lib.ben.patron_id, lib.cy.patron_id}

    def test_not_the_librarys_own_machines(self, lib):
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        assert _reads(lib) == []

    def test_the_rule_tester_names_the_patron_it_was_given(self, lib):
        _desk(lib, "get", "/circulation-rules/match?barcode=G-1&card_number=P-2")
        assert _reads(lib) == [(lib.ben.patron_id, "record", 1)]


class TestByTheDay:
    def test_the_librarys_day_and_no_moment(self, lib, monkeypatch):
        from app.models import LibraryPatronRead
        from app.services import library_time

        # 23:30 in New York is the next day in UTC.
        late = datetime(2026, 11, 30, 23, 30, tzinfo=library_time.zone(lib.db, lib.oid))
        monkeypatch.setattr(library_time, "now", lambda: late.astimezone(timezone.utc))
        _desk(lib, "get", f"/patrons/{lib.ada.patron_id}")
        lib.db.expire_all()
        [row] = lib.db.query(LibraryPatronRead).all()
        assert row.day == date(2026, 11, 30)
        assert {c.name for c in LibraryPatronRead.__table__.columns} == {
            "read_id", "organization_id", "patron_id", "user_id", "day", "what", "times"}
        # The next day of the library's is a row of its own.
        monkeypatch.setattr(library_time, "now", lambda: (late + timedelta(hours=1)).astimezone(timezone.utc))
        _desk(lib, "get", f"/patrons/{lib.ada.patron_id}")
        lib.db.expire_all()
        assert sorted(r.day for r in lib.db.query(LibraryPatronRead)) == [date(2026, 11, 30), date(2026, 12, 1)]


class TestPatronsGone:
    def test_rows_stay_without_saying_who(self, lib):
        _desk(lib, "get", f"/patrons/{lib.ben.patron_id}")
        _desk(lib, "delete", f"/patrons/{lib.ben.patron_id}")
        assert _reads(lib) == [(None, "record", 1)]
        [entry] = _desk(lib, "get", "/patron-reads?what=record")["items"]
        assert (entry["patron_id"], entry["patron"], entry["card_number"]) == (None, None, None)

    def test_one_deleted_while_being_read_is_left_out(self, lib):
        from app.services import library_reads

        user = next(iter(_member_ids(lib)))
        library_reads.log(lib.db, lib.oid, user, [lib.ada.patron_id, uuid.uuid4()], "list")
        lib.db.commit()
        assert _reads(lib) == [(lib.ada.patron_id, "list", 1)]

    def test_nothing_else_is_something_of_a_patrons(self, lib):
        from app.services import library_reads

        with pytest.raises(ValueError):
            library_reads.log(lib.db, lib.oid, next(iter(_member_ids(lib))), [lib.ada.patron_id], "gossip")


def _member_ids(lib):
    from app.models import User

    return {u.user_id for u in lib.db.query(User.user_id)}


class TestTheLog:
    def test_read_whole_or_filtered_newest_day_first(self, lib):
        from app.models import LibraryPatronRead

        _desk(lib, "get", f"/patrons/{lib.ada.patron_id}")
        _desk(lib, "get", f"/patrons/{lib.ben.patron_id}/blocks")
        # An older day.
        lib.db.query(LibraryPatronRead).filter(LibraryPatronRead.patron_id == lib.ben.patron_id).update(
            {"day": LibraryPatronRead.day - 3})
        lib.db.commit()
        log = _desk(lib, "get", "/patron-reads?what=record")
        [entry] = log["items"]
        assert (entry["patron"], entry["card_number"], entry["what"], entry["what_label"], entry["times"]) == (
            "Okafor, Ada", "P-1", "record", "Their record", 1)
        assert entry["by"] and log["kept_days"] == 365
        everything = _desk(lib, "get", "/patron-reads")
        assert [e["what"] for e in everything["items"]][-1] == "blocks"  # the oldest day last
        assert _desk(lib, "get", f"/patron-reads?patron_id={lib.ben.patron_id}&what=blocks")["total"] == 1
        today = date.fromisoformat(entry["day"])
        assert _desk(lib, "get", f"/patron-reads?start={today}&what=blocks")["total"] == 0
        assert _desk(lib, "get", f"/patron-reads?end={today - timedelta(days=1)}")["total"] == 1
        assert _desk(lib, "get", f"/patron-reads?user_id={entry['user_id']}&what=record")["total"] == 1
        assert _desk(lib, "get", f"/patron-reads?user_id={uuid.uuid4()}")["total"] == 0
        staff = _desk(lib, "get", "/patron-reads/staff")["items"]
        assert [s["user_id"] for s in staff] == [entry["user_id"]]

    def test_reading_it_is_logged_too(self, lib):
        _desk(lib, "get", f"/patrons/{lib.ada.patron_id}")
        _desk(lib, "get", "/patron-reads")
        assert (lib.ada.patron_id, "reads", 1) in _reads(lib)

    def test_bad_filters(self, lib):
        assert lib.staff.get(f"{lib.base}/patron-reads?what=gossip").status_code == 422
        assert lib.staff.get(f"{lib.base}/patron-reads?start=2026-12-02&end=2026-12-01").status_code == 422

    def test_as_a_file_logged_as_patron_data_downloaded(self, lib):
        from app.models import LibraryDisclosure

        _desk(lib, "get", f"/patrons/{lib.ada.patron_id}")
        r = lib.staff.get(f"{lib.base}/patron-reads?format=csv")
        assert r.status_code == 200 and r.headers["Content-Type"].startswith("text/csv")
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        assert rows[0] == ["Day", "Staff member", "Patron", "Card number", "What", "Times"]
        assert rows[1][2:] == ["Okafor, Ada", "P-1", "Their record", "1"]
        lib.db.expire_all()
        [logged] = lib.db.query(LibraryDisclosure).all()
        assert (logged.channel, logged.recipient_id, logged.patrons) == ("export", None, 1)
        assert (lib.ada.patron_id, "reads", 1) in _reads(lib)

    def test_for_the_librarys_administrators_only(self, lib):
        viewer = _member(lib, ["library.view", "library.patrons.view", "library.circulation.manage"])
        assert viewer.get(f"{lib.base}/patron-reads").status_code == 403
        assert viewer.get(f"{lib.base}/patron-reads/staff").status_code == 403
        admin = _member(lib, ["library.view", "library.manage"])
        assert admin.get(f"{lib.base}/patron-reads").status_code == 200


class TestKeeping:
    def test_a_year_unless_the_library_says(self, lib):
        settings = _desk(lib, "get", "/settings")
        assert settings["patron_reads_kept_days"] == 365
        assert _desk(lib, "put", "/settings", {"patron_reads_kept_days": 30})["patron_reads_kept_days"] == 30
        assert _desk(lib, "put", "/settings", {"patron_reads_kept_days": None})["patron_reads_kept_days"] is None
        for bad in (0, 3651):
            r = lib.staff.put(f"{lib.base}/settings", data=json.dumps({"patron_reads_kept_days": bad}),
                              content_type="application/json")
            assert r.status_code == 422

    def test_older_days_forgotten_by_the_hourly_run(self, lib, monkeypatch):
        from contextlib import contextmanager
        from unittest.mock import patch

        from app.models import LibraryPatronRead, LibrarySettings
        from app.services import library_time
        from app.tasks.library import anonymize_library_loans_task

        _desk(lib, "get", f"/patrons/{lib.ada.patron_id}")
        _desk(lib, "get", f"/patrons/{lib.ben.patron_id}")
        today = library_time.today(lib.db, lib.oid)
        R = LibraryPatronRead
        lib.db.query(R).filter(R.patron_id == lib.ada.patron_id).update({"day": today - timedelta(days=31)})
        lib.db.query(R).filter(R.patron_id == lib.ben.patron_id).update({"day": today - timedelta(days=30)})
        lib.db.query(LibrarySettings).update({"patron_reads_kept_days": 30})
        lib.db.commit()

        @contextmanager
        def _the_test_session():
            yield lib.db

        with patch("app.tasks.rls_helpers.admin_db_session", _the_test_session):
            totals = anonymize_library_loans_task.run()
        assert totals["reads_forgotten"] == 1 and totals["failed"] == 0
        assert _reads(lib) == [(lib.ben.patron_id, "record", 1)]

        # Kept for good.
        lib.db.query(LibrarySettings).update({"patron_reads_kept_days": None})
        lib.db.query(R).update({"day": today - timedelta(days=3000)})
        lib.db.commit()
        from app.services import library_reads

        assert library_reads.forget_old(lib.db) == 0

    def test_a_library_that_never_said_keeps_a_year(self, lib):
        from app.models import LibraryPatronRead, LibrarySettings
        from app.services import library_reads, library_time

        _desk(lib, "get", f"/patrons/{lib.ada.patron_id}")
        lib.db.query(LibrarySettings).delete()
        today = library_time.today(lib.db, lib.oid)
        lib.db.query(LibraryPatronRead).update({"day": today - timedelta(days=365)})
        lib.db.commit()
        assert library_reads.forget_old(lib.db) == 0
        lib.db.query(LibraryPatronRead).update({"day": today - timedelta(days=366)})
        lib.db.commit()
        assert library_reads.forget_old(lib.db) == 1


# =============================================================================
# The guard: a route that can show a patron logs it
# =============================================================================

# GET routes that answer with patron fields but show staff no patron:
# none so far. Each one added here says why.
_NOT_SHOWING_PATRONS: dict[str, str] = {}


def _names_patrons(schema: dict) -> bool:
    """Whether a response's JSON schema has a field that names a patron."""
    seen = json.dumps(schema)
    return any(f'"{field}"' in seen for field in ('patron_id', 'card_number', 'patron_name'))


def _library_get_routes():
    """The Library app's GET routes, from its routers' own modules (an app's
    included routers aren't flattened into its routes)."""
    import importlib
    import pkgutil

    from fastapi.routing import APIRoute

    from app.fastapi_app import routers

    for info in pkgutil.iter_modules(routers.__path__):
        if not info.name.startswith("library"):
            continue
        module = importlib.import_module(f"app.fastapi_app.routers.{info.name}")
        for route in module.router.routes:
            if isinstance(route, APIRoute) and "GET" in route.methods:
                yield route


def test_every_library_route_that_can_show_a_patron_logs_it():
    from pydantic import TypeAdapter

    unlogged = []
    checked = 0
    for route in _library_get_routes():
        model = route.response_model
        if model is None or not _names_patrons(TypeAdapter(model).json_schema()):
            continue
        checked += 1
        if route.path in _NOT_SHOWING_PATRONS:
            continue
        if "library_reads." not in inspect.getsource(route.endpoint):
            unlogged.append(route.path)
    assert checked >= 15, checked
    assert unlogged == [], f"These GET routes can show patrons but don't log it (services/library_reads.py): {unlogged}"

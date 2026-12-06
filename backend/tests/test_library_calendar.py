"""The library's calendar (services/library_calendar.py,
routers/library_calendar.py): the weekdays it always closes and its
closures, once or every year; loans due on a closed day moved as their
policy says; loans already out moved only when staff ask, and never sooner;
and no request from the public catalog for a closed day.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from app.services.library_calendar import Calendar, Closure, off_closed_days
from tests.conftest import AuthenticatedClient, enable_app
from tests.test_library_requests import _member

NY = ZoneInfo("America/New_York")
UTC = timezone.utc
# Wednesday 2 December 2026, 10:00 in New York.
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)


def _send(client, method, url, body=None):
    return getattr(client, method)(url, data=json.dumps(body or {}), content_type="application/json")


def _ok(r, status=200):
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _local(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(NY)


# =============================================================================
# The calendar itself
# =============================================================================

WINTER = Closure("Winter break", date(2026, 12, 24), date(2027, 1, 2), every_year=True)
STOCKTAKING = Closure("Stocktaking", date(2026, 12, 7), date(2026, 12, 11))
CALENDAR = Calendar(frozenset({7}), (WINTER, STOCKTAKING))


class TestClosedDays:
    def test_closures_and_weekdays(self):
        assert CALENDAR.is_open(date(2026, 12, 2))
        assert CALENDAR.closed_because(date(2026, 12, 6)) == "Closed on Sundays"
        assert CALENDAR.closed_because(date(2026, 12, 9)) == "Stocktaking"
        # A closure names the day even when it is a Sunday.
        assert CALENDAR.closed_because(date(2026, 12, 27)) == "Winter break"
        assert CALENDAR.closed_because(date(2027, 1, 2)) == "Winter break"
        assert CALENDAR.is_open(date(2027, 1, 4))

    def test_every_year_from_its_first_across_the_new_year(self):
        assert not CALENDAR.is_open(date(2027, 12, 24))
        assert not CALENDAR.is_open(date(2028, 1, 1))
        assert CALENDAR.is_open(date(2028, 1, 3))
        assert CALENDAR.is_open(date(2025, 12, 29)), "not before the first year"
        assert CALENDAR.is_open(date(2027, 12, 8)), "stocktaking was once"

    def test_29_february_falls_on_the_28th_in_other_years(self):
        leap = Closure("Leap day", date(2028, 2, 29), date(2028, 2, 29), every_year=True)
        assert leap.covers(date(2028, 2, 29)) and leap.covers(date(2029, 2, 28)) and leap.covers(date(2032, 2, 29))
        assert not leap.covers(date(2029, 3, 1)) and not leap.covers(date(2027, 2, 28))

    def test_open_days_either_side(self):
        # Winter break to 2 January, then Sunday 3 January.
        assert CALENDAR.open_day_after(date(2026, 12, 24)) == date(2027, 1, 4)
        assert CALENDAR.open_day_before(date(2026, 12, 24)) == date(2026, 12, 23)
        assert CALENDAR.open_day_before(date(2026, 12, 13)) == date(2026, 12, 12)

    def test_next_occurrence(self):
        assert WINTER.next_occurrence(date(2027, 1, 1)) == (date(2026, 12, 24), date(2027, 1, 2))
        assert WINTER.next_occurrence(date(2027, 1, 3)) == (date(2027, 12, 24), date(2028, 1, 2))
        assert STOCKTAKING.next_occurrence(date(2026, 12, 1)) == (date(2026, 12, 7), date(2026, 12, 11))
        assert STOCKTAKING.next_occurrence(date(2026, 12, 12)) is None


class TestDueDatesOffClosedDays:
    START = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
    DUE = datetime(2026, 12, 24, 23, 59, tzinfo=NY)

    def test_each_rule(self):
        assert off_closed_days(self.DUE, self.START, NY, CALENDAR, "next_open_day") == datetime(2027, 1, 4, 23, 59, tzinfo=NY)
        assert off_closed_days(self.DUE, self.START, NY, CALENDAR, "previous_open_day") == datetime(2026, 12, 23, 23, 59, tzinfo=NY)
        assert off_closed_days(self.DUE, self.START, NY, CALENDAR, "keep") == self.DUE

    def test_an_open_day_or_an_empty_calendar_changes_nothing(self):
        open_day = datetime(2026, 12, 23, 23, 59, tzinfo=NY)
        assert off_closed_days(open_day, self.START, NY, CALENDAR, "next_open_day") == open_day
        assert off_closed_days(self.DUE, self.START, NY, Calendar(), "next_open_day") == self.DUE

    def test_the_day_before_must_come_after_the_loan(self):
        # Lent for four hours on a closed day: the open day before is gone.
        start = datetime(2026, 12, 24, 15, 0, tzinfo=UTC)
        due = start + timedelta(hours=4)
        assert off_closed_days(due, start, NY, CALENDAR, "previous_open_day") == datetime(2027, 1, 4, 23, 59, tzinfo=NY)

    def test_no_open_day_in_two_years_keeps_the_date(self):
        shut = Calendar(closures=(Closure("Rebuilding", date(2026, 1, 1), date(2030, 1, 1)),))
        assert off_closed_days(self.DUE, self.START, NY, shut, "next_open_day") == self.DUE

    def test_due_at_with_the_calendar(self):
        from app.models import LibraryLoanPolicy
        from app.services.library_circulation_rules import due_at

        def policy(period, unit, rule="next_open_day"):
            return LibraryLoanPolicy(name="x", loanable=True, loan_period=period, loan_period_unit=unit, closed_day_due=rule)

        # Three weeks from Wednesday 2 December is Wednesday 23rd, open.
        assert due_at(policy(3, "weeks"), self.START, NY, CALENDAR) == datetime(2026, 12, 23, 23, 59, tzinfo=NY)
        assert due_at(policy(22, "days"), self.START, NY, CALENDAR) == datetime(2027, 1, 4, 23, 59, tzinfo=NY)
        assert due_at(policy(22, "days", "keep"), self.START, NY, CALENDAR) == self.DUE
        assert due_at(policy(22, "days"), self.START, NY) == self.DUE, "without the calendar, as it falls"


# =============================================================================
# The API
# =============================================================================


@pytest.fixture
def lib(auth_setup, db_session, monkeypatch):
    """A library in New York lending everything for three weeks, renewable
    once, at 10:00 on Wednesday 2 December 2026 (``clock.now`` moves it)."""
    from app.fastapi_app.routers import library_calendar as calendar_router
    from app.fastapi_app.routers import library_circulation, library_loans
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryLoanPolicy, LibraryPatron, Organization,
    )
    from app.services import library_time

    client, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    clock = NS(now=NOW)
    for module in (library_loans, library_circulation, calendar_router):
        monkeypatch.setattr(module, "_now", lambda: clock.now)
    monkeypatch.setattr(library_time, "now", lambda: clock.now)
    policy = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=3, loan_period_unit="weeks", max_renewals=1)
    db_session.add(policy)
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=policy.loan_policy_id))
    record = BibRecord(organization_id=oid, title="Almanac")
    db_session.add(record)
    db_session.flush()
    holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
    db_session.add(holding)
    db_session.flush()
    copies = [BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=f"C-{i}") for i in range(4)]
    ada = LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1")
    db_session.add_all([*copies, ada])
    db_session.commit()
    base = f"/api/organizations/{oid}/library"
    return NS(client=client, org=org, oid=oid, base=base, calendar=f"{base}/calendar",
              closures=f"{base}/calendar/closures", policy=policy, copies=copies, ada=ada, clock=clock)


def _closure(lib, name, starts_on, ends_on=None, every_year=False):
    body = {"name": name, "starts_on": starts_on, "every_year": every_year}
    if ends_on:
        body["ends_on"] = ends_on
    return _ok(_send(lib.client, "post", lib.closures, body), 201)


def _lend(lib, copy):
    return _ok(_send(lib.client, "post", f"{lib.base}/loans", {"card_number": "P-1", "barcode": copy.barcode}), 201)


def _policy_rule(lib, rule):
    _ok(_send(lib.client, "patch", f"{lib.base}/loan-policies/{lib.policy.loan_policy_id}", {"closed_day_due": rule}))


class TestTheCalendar:
    def test_starts_empty(self, lib):
        assert _ok(lib.client.get(lib.calendar)) == {
            "closed_weekdays": [], "closures": [], "loans_due_on_closed_days": 0,
            "today": "2026-12-02", "time_zone": "America/New_York",
        }

    def test_weekdays(self, lib):
        url = f"{lib.calendar}/weekdays"
        assert _ok(_send(lib.client, "put", url, {"closed_weekdays": [7, 6, 7]}))["closed_weekdays"] == [6, 7]
        assert lib.client.get(lib.calendar).get_json()["closed_weekdays"] == [6, 7]
        for bad in ([1, 2, 3, 4, 5, 6, 7], [0], [8], None):
            assert _send(lib.client, "put", url, {"closed_weekdays": bad}).status_code == 422, bad
        assert _ok(_send(lib.client, "put", url, {"closed_weekdays": []}))["closed_weekdays"] == []

    def test_closures(self, lib):
        day = _closure(lib, "Christmas Day", "2026-12-25", every_year=True)
        assert (day["starts_on"], day["ends_on"], day["every_year"], day["next_starts_on"]) == (
            "2026-12-25", "2026-12-25", True, "2026-12-25",
        )
        for bad in (
            {"name": "", "starts_on": "2026-12-25"},
            {"name": "Backwards", "starts_on": "2026-12-25", "ends_on": "2026-12-24"},
            {"name": "All year", "starts_on": "2026-01-01", "ends_on": "2027-01-01", "every_year": True},
            {"name": "No day"},
        ):
            assert _send(lib.client, "post", lib.closures, bad).status_code == 422, bad
        url = f"{lib.closures}/{day['closure_id']}"
        changed = _ok(_send(lib.client, "patch", url, {"name": "Christmas", "ends_on": "2026-12-26"}))
        assert (changed["name"], changed["ends_on"]) == ("Christmas", "2026-12-26")
        for bad in ({"ends_on": "2026-12-01"}, {"every_year": None}, {"name": None}):
            assert _send(lib.client, "patch", url, bad).status_code == 422, bad
        assert _ok(lib.client.delete(url))["message"] == "Closure deleted"
        assert lib.client.delete(url).status_code == 404
        assert _send(lib.client, "patch", url, {"name": "x"}).status_code == 404

    def test_coming_closures_first_then_past_ones(self, lib):
        _closure(lib, "Flood", "2026-06-01", "2026-06-03")
        _closure(lib, "New Year's Day", "2026-01-01", every_year=True)
        _closure(lib, "Stocktaking", "2026-12-07", "2026-12-11")
        _closure(lib, "Old flood", "2025-03-01")
        got = _ok(lib.client.get(lib.calendar))["closures"]
        assert [(c["name"], c["next_starts_on"]) for c in got] == [
            ("Stocktaking", "2026-12-07"), ("New Year's Day", "2027-01-01"), ("Flood", None), ("Old flood", None),
        ]

    def test_days(self, lib):
        _ok(_send(lib.client, "put", f"{lib.calendar}/weekdays", {"closed_weekdays": [7]}))
        _closure(lib, "Christmas Day", "2026-12-25", every_year=True)
        got = _ok(lib.client.get(f"{lib.calendar}/days?from=2026-12-24&to=2026-12-27"))["items"]
        assert [(d["date"], d["open"], d["closed_because"]) for d in got] == [
            ("2026-12-24", True, None), ("2026-12-25", False, "Christmas Day"),
            ("2026-12-26", True, None), ("2026-12-27", False, "Closed on Sundays"),
        ]
        # Up to 366 days at a time.
        assert len(_ok(lib.client.get(f"{lib.calendar}/days?from=2026-01-01&to=2027-01-01"))["items"]) == 366
        assert lib.client.get(f"{lib.calendar}/days?from=2026-01-01&to=2027-01-02").status_code == 422
        assert lib.client.get(f"{lib.calendar}/days?from=2026-12-02&to=2026-12-01").status_code == 422

    def test_closures_are_in_their_history(self, lib, db_session):
        from tests.test_entity_audit_child_rows import _diffs, _events

        c = _closure(lib, "Christmas Day", "2026-12-25")
        _ok(_send(lib.client, "patch", f"{lib.closures}/{c['closure_id']}", {"ends_on": "2026-12-26"}))
        (updated,) = _events(db_session, lib.oid, "library_closure", c["closure_id"], "updated")
        assert _diffs(updated)["ends_on"] == ("2026-12-25", "2026-12-26")


class TestLoansOnClosedDays:
    def test_a_loan_due_on_a_closed_day_moves_as_its_policy_says(self, lib):
        _ok(_send(lib.client, "put", f"{lib.calendar}/weekdays", {"closed_weekdays": [7]}))
        _closure(lib, "Winter break", "2026-12-23", "2026-12-27")
        # Three weeks from today is Wednesday 23rd, in the break; Monday 28th is open.
        assert _local(_lend(lib, lib.copies[0])["due_at"]) == datetime(2026, 12, 28, 23, 59, tzinfo=NY)
        _policy_rule(lib, "previous_open_day")
        assert _local(_lend(lib, lib.copies[1])["due_at"]) == datetime(2026, 12, 22, 23, 59, tzinfo=NY)
        _policy_rule(lib, "keep")
        assert _local(_lend(lib, lib.copies[2])["due_at"]) == datetime(2026, 12, 23, 23, 59, tzinfo=NY)
        match = _ok(lib.client.get(f"{lib.base}/circulation-rules/match?barcode=C-3"))
        assert _local(match["due_at"]) == datetime(2026, 12, 23, 23, 59, tzinfo=NY)
        _policy_rule(lib, "next_open_day")
        match = _ok(lib.client.get(f"{lib.base}/circulation-rules/match?barcode=C-3"))
        assert _local(match["due_at"]) == datetime(2026, 12, 28, 23, 59, tzinfo=NY)

    def test_renewing_moves_off_closed_days_too(self, lib):
        loan = _lend(lib, lib.copies[0])
        _ok(_send(lib.client, "put", f"{lib.calendar}/weekdays", {"closed_weekdays": [7]}))
        # Renewed on Sunday 20 December: three weeks is Sunday 10 January.
        lib.clock.now = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)
        renewed = _ok(_send(lib.client, "post", f"{lib.base}/loans/{loan['loan_id']}/renew"))
        assert _local(renewed["due_at"]) == datetime(2027, 1, 11, 23, 59, tzinfo=NY)

    def test_loans_out_move_only_when_asked_and_never_sooner(self, lib, db_session):
        from app.models import LibraryLoan

        _policy_rule(lib, "previous_open_day")
        first, second = _lend(lib, lib.copies[0]), _lend(lib, lib.copies[1])
        # Overdue since Tuesday 1 December, a day now closed too.
        overdue = LibraryLoan(organization_id=lib.oid, patron_id=lib.ada.patron_id, item_id=lib.copies[2].item_id,
                              loaned_at=datetime(2026, 11, 10, 15, 0, tzinfo=UTC),
                              due_at=datetime(2026, 12, 1, 23, 59, tzinfo=NY))
        db_session.add(overdue)
        db_session.commit()
        _closure(lib, "Burst pipe", "2026-12-23", "2026-12-24")
        _closure(lib, "Fire drill", "2026-12-01")
        # Saving a closure moves nothing; the calendar says what falls on it.
        assert _local(_ok(lib.client.get(f"{lib.base}/loans/{first['loan_id']}"))["due_at"]).date() == date(2026, 12, 23)
        assert _ok(lib.client.get(lib.calendar))["loans_due_on_closed_days"] == 2
        # Moved later, though the policy would have them due before.
        assert _ok(_send(lib.client, "post", f"{lib.calendar}/move-due-dates")) == {"moved": 2}
        for loan in (first, second):
            got = _ok(lib.client.get(f"{lib.base}/loans/{loan['loan_id']}"))
            assert _local(got["due_at"]) == datetime(2026, 12, 25, 23, 59, tzinfo=NY)
        assert _ok(_send(lib.client, "post", f"{lib.calendar}/move-due-dates")) == {"moved": 0}
        assert _ok(lib.client.get(lib.calendar))["loans_due_on_closed_days"] == 0
        db_session.expire_all()
        assert db_session.get(LibraryLoan, overdue.loan_id).due_at == datetime(2026, 12, 1, 23, 59, tzinfo=NY)

    def test_the_policy_rule(self, lib):
        url = f"{lib.base}/loan-policies"
        made = _ok(_send(lib.client, "post", url, {"name": "Short", "loan_period": 4, "loan_period_unit": "hours"}), 201)
        assert made["closed_day_due"] == "next_open_day"
        assert _ok(lib.client.get(f"{url}/{lib.policy.loan_policy_id}"))["closed_day_due"] == "next_open_day"
        assert _send(lib.client, "post", url, {"name": "Odd", "loan_period": 1, "loan_period_unit": "days",
                                               "closed_day_due": "skip"}).status_code == 422
        for bad in ("skip", None):
            assert _send(lib.client, "patch", f"{url}/{made['loan_policy_id']}", {"closed_day_due": bad}).status_code == 422
        kept = _ok(_send(lib.client, "patch", f"{url}/{made['loan_policy_id']}", {"closed_day_due": "keep"}))
        assert kept["closed_day_due"] == "keep"


def test_seeing_and_changing_take_their_permissions(lib, client, db_session):
    c = _closure(lib, "Christmas Day", "2026-12-25")
    changes = (
        ("put", f"{lib.calendar}/weekdays", {"closed_weekdays": [7]}),
        ("post", lib.closures, {"name": "x", "starts_on": "2026-12-26"}),
        ("patch", f"{lib.closures}/{c['closure_id']}", {"name": "y"}),
        ("delete", f"{lib.closures}/{c['closure_id']}", None),
        ("post", f"{lib.calendar}/move-due-dates", None),
    )
    cataloguer = AuthenticatedClient(client, _member(db_session, lib.org, ["library.view", "library.edit", "library.delete"]))
    assert cataloguer.get(lib.calendar).status_code == 403
    looker = AuthenticatedClient(client, _member(db_session, lib.org, ["library.view", "library.circulation.view"]))
    assert looker.get(lib.calendar).status_code == 200
    assert looker.get(f"{lib.calendar}/days?from=2026-12-01&to=2026-12-31").status_code == 200
    desk = AuthenticatedClient(client, _member(db_session, lib.org, [
        "library.view", "library.circulation.view", "library.circulation.edit",
    ]))
    for method, url, body in changes:
        assert _send(looker, method, url, body).status_code == 403, (method, url)
        assert _send(desk, method, url, body).status_code == 403, (method, url)
    manager = AuthenticatedClient(client, _member(db_session, lib.org, [
        "library.view", "library.circulation.view", "library.circulation.manage",
    ]))
    for method, url, body in changes:
        assert _send(manager, method, url, body).status_code in (200, 201), (method, url)


# =============================================================================
# The public catalog
# =============================================================================


class TestThePublicCatalog:
    def test_patrons_see_when_it_is_closed_and_cannot_ask_for_those_days(self, client, db_session):
        from app.models import LibraryClosure, LibrarySettings
        from app.services import library_time
        from tests.test_library_catalog_requests import _base, _place, _seed, _sign_in

        lib = _seed(db_session)
        today = library_time.today(db_session, lib.oid)
        db_session.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update({"closed_weekdays": [7]})
        db_session.add_all([
            LibraryClosure(organization_id=lib.oid, name="Stocktaking",
                           starts_on=today + timedelta(days=7), ends_on=today + timedelta(days=9)),
            LibraryClosure(organization_id=lib.oid, name="Far off", starts_on=today + timedelta(days=200),
                           ends_on=today + timedelta(days=200)),
            LibraryClosure(organization_id=lib.oid, name="Over", starts_on=today - timedelta(days=10),
                           ends_on=today - timedelta(days=5)),
        ])
        db_session.commit()
        closed = client.get(f"{_base(lib.slug)}/session").json["closed"]
        assert closed == {"weekdays": [7], "closures": [{
            "name": "Stocktaking",
            "starts_on": (today + timedelta(days=7)).isoformat(),
            "ends_on": (today + timedelta(days=9)).isoformat(),
        }]}

        _sign_in(client, db_session, lib, lib.ada)
        res = _place(client, lib, lib.items.free, needed_on=(today + timedelta(days=8)).isoformat())
        assert res.status_code == 422 and res.json["error"]["code"] == "closed"
        assert "(Stocktaking). Choose another day." in res.json["error"]["message"]
        # A Sunday outside the stocktaking days, whichever day today is.
        sunday = next(
            today + timedelta(days=n) for n in range(1, 30)
            if (today + timedelta(days=n)).isoweekday() == 7 and not 7 <= n <= 9
        )
        res = _place(client, lib, lib.items.free, needed_on=sunday.isoformat())
        assert res.status_code == 422 and res.json["error"]["message"] == "The library is closed on Sundays. Choose another day."
        open_day = next(
            today + timedelta(days=n) for n in range(1, 30)
            if (today + timedelta(days=n)).isoweekday() != 7 and not 7 <= n <= 9
        )
        assert _place(client, lib, lib.items.free, needed_on=open_day.isoformat()).status_code == 201

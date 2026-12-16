"""The interlibrary loan demo data (services/sandbox_seeder/interlibrary_loan.py):
a group of libraries for someone trying it out to search, borrow from and lend
to.

Invariants under test:
  * every title can be found, in or out, with nobody asked for it: no server
    is ever connected to;
  * the demo library has something to do at every stage, and its staff do it
    as they would anything else;
  * each request's history is in order, in the past, and agrees with what it
    says; nothing is already late for an answer, for the hourly task to take
    away;
  * the reports are of something;
  * nothing in it can reach a real person, and nothing is sent;
  * it never lands on a group in use.
"""
from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from datetime import date, datetime, timedelta

import pytest

from app.connectors.core import library_system
from app.connectors.core.library_system import CatalogSearch
from app.models import (
    ConnectorDefinition,
    ConnectorInstance,
    IllAttempt,
    IllClosure,
    IllEvent,
    IllHarvest,
    IllLibrary,
    IllMessage,
    IllRequest,
    IllSettings,
    IllSystemMessage,
)
from app.services import ill_harvest, ill_libraries, ill_mail, ill_requests, ill_search, ill_shared, library_time
from tests.conftest import enable_app


@pytest.fixture(autouse=True)
def nobody_is_reached(monkeypatch):
    """No email is sent, and no server connected to."""
    def never(*args, **kwargs):
        raise AssertionError("something was sent")

    monkeypatch.setattr(ill_mail, "send", lambda mails: never() if mails else 0)
    for name in ("search_catalog", "find_in_catalog"):
        monkeypatch.setattr(library_system, name, never)
    ill_search.forget()


@pytest.fixture
def org(db_session):
    from app.models import Organization, User

    org = Organization(name="Demo Library", slug=f"demo-ill-{uuid.uuid4().hex[:8]}", is_demo=True, status="active",
                       timezone="America/New_York")
    admin = User(email=f"admin-{uuid.uuid4().hex[:6]}@example.org", display_name="Demo Admin", status="active")
    db_session.add_all([org, admin])
    if db_session.query(ConnectorDefinition).filter_by(key=library_system.LIBRARY_SYSTEM_KEY).first() is None:
        db_session.add(ConnectorDefinition(**library_system.DEFINITION))
    db_session.flush()
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    org.admin_id = admin.user_id
    return org


def _seed(db, org) -> dict:
    from app.services.sandbox_seeder import seed_interlibrary_loan

    result = seed_interlibrary_loan(db, org_id=org.organization_id, admin_user_id=org.admin_id)
    db.commit()
    return result


@pytest.fixture
def seeded(db_session, org):
    from app.services.sandbox_seeder import seed_library

    seed_library(db_session, org_id=org.organization_id, admin_user_id=org.admin_id)
    return _seed(db_session, org)


def _library(db, org, code) -> IllLibrary:
    return db.query(IllLibrary).filter_by(organization_id=org.organization_id, code=code).one()


def _requests(db, org, **by) -> list[IllRequest]:
    return db.query(IllRequest).filter_by(organization_id=org.organization_id, **by).order_by(IllRequest.number).all()


def _search(db, org, **what) -> dict:
    oid = org.organization_id
    search = CatalogSearch(**what)
    catalogs = ill_search.catalogs(db, oid)
    shared, more = ill_shared.find(db, oid, catalogs, search)

    async def last():
        out = {}
        async for out in ill_search.run(catalogs, search, shared=shared, more=more):
            pass
        return out

    return asyncio.run(last())


def _held(found: dict, title: str, format_: str = "book") -> dict[str, str]:
    title = next(t for t in found["titles"] if t["title"] == title and t["format"] == format_)
    return {h["code"]: h["status"] for h in title["holdings"]}


class TestTheCatalogs:
    def test_every_title_is_found(self, db_session, org, seeded):
        from app.services.sandbox_seeder import interlibrary_loan as demo

        titles = demo._titles()
        assert len(titles) == 69 and seeded["records"] > 69
        for (title, format_), held in titles.items():
            found = _search(db_session, org, title=title)
            assert set(_held(found, held.about["title"], format_)) == set(held.holders), title
            assert found["searching"] == 0 and all(c["state"] == "found" for c in found["catalogs"])

    def test_what_is_in_and_what_is_not(self, db_session, org, seeded):
        # Out to a reader of Larkmere's.
        assert _held(_search(db_session, org, anywhere="frankenstein"), "Frankenstein, or, The modern Prometheus") == {
            "RIV": "available", "LARK": "out", "OTT": "available", "STONE": "available", "WEX": "available"}
        # As the demo library's own desk has it: both are out, and one is kept for someone.
        assert _held(_search(db_session, org, title="gatsby"), "The great Gatsby")["RIV"] == "out"
        assert _held(_search(db_session, org, title="little women"), "Little women")["RIV"] == "out"
        dictionary = _search(db_session, org, title="american dictionary")["titles"][0]
        assert [h["status"] for h in dictionary["holdings"]] == ["not_lent"]
        # Lent to another library.
        assert _held(_search(db_session, org, title="maine woods"), "The Maine woods") == {"WEX": "out", "QUILL": "available"}
        # What a copy is when it was copied, and when that was.
        holding = _search(db_session, org, title="emma")["titles"][0]["holdings"][0]
        assert holding["as_of"] and holding["checked"]

    def test_by_name_subject_and_format(self, db_session, org, seeded):
        assert {t["title"] for t in _search(db_session, org, author="wharton")["titles"]} == {
            "The house of mirth", "The age of innocence", "Ethan Frome"}
        assert "Nosferatu" in {t["title"] for t in _search(db_session, org, subject="silent films")["titles"]}
        formats = Counter(t["format"] for t in _search(db_session, org, anywhere="a")["titles"]) + Counter(
            t["format"] for x in ("pride", "treasure", "sherlock", "general", "geographic")
            for t in _search(db_session, org, title=x)["titles"])
        assert set(formats) == {"book", "large_print", "audiobook", "dvd", "periodical"}

    def test_the_nightly_work_leaves_them_be(self, db_session, org, seeded, monkeypatch):
        was = {h.connector_instance_id: h.records for h in db_session.query(IllHarvest)}
        assert len(was) == 5 and sum(was.values()) == seeded["records"]
        ill_harvest.run(db_session)
        db_session.expire_all()
        for harvest in db_session.query(IllHarvest):
            assert (harvest.status, harvest.records, harvest.works) == ("done", was[harvest.connector_instance_id], True)

    def test_a_catalog_can_be_uploaded_over_one(self, db_session, org, seeded):
        from tests.z3950_library import koha, marc

        connection = db_session.query(ConnectorInstance).filter_by(
            organization_id=org.organization_id, name="Quillhaven Museum").one()
        ill_harvest.add_file(db_session, connection, "ours.mrc", marc("Mosses", fields=[koha("QUILL")]).as_marc(), whole=True)
        db_session.commit()
        ill_harvest.run(db_session)
        assert _held(_search(db_session, org, title="mosses"), "Mosses") == {"QUILL": "available"}
        assert "QUILL" not in _held(_search(db_session, org, title="maine woods"), "The Maine woods")


class TestTheLoans:
    def test_something_at_every_stage(self, db_session, org, seeded):
        home = _library(db_session, org, "RIV").library_id
        borrowing, lending = _requests(db_session, org, borrower_id=home), _requests(db_session, org, lender_id=home)
        assert {r.status for r in borrowing} >= {
            "review", "unfilled", "asking", "sending", "shipped", "received", "returned", "done"}
        assert {r.status for r in lending} >= {"asking", "sending", "shipped", "received", "returned", "done"}
        everything = Counter(r.status for r in _requests(db_session, org))
        assert set(everything) == set(ill_requests.STATUS_LABELS)
        over = everything["done"] + everything["cancelled"] + everything["lost"]
        assert (seeded["requests_over"], seeded["requests_open"]) == (over, sum(everything.values()) - over)
        assert seeded["requests_over"] > 60 and seeded["requests_open"] > 20

    def test_what_waits_for_the_demo_librarys_staff(self, db_session, org, seeded):
        today, home = library_time.today(db_session, org.organization_id), _library(db_session, org, "RIV").library_id

        def waiting(side, column):
            return {r.title: r.status for r in db_session.query(IllRequest).filter(
                IllRequest.organization_id == org.organization_id, column == home, ill_requests.needs(side, today))}

        assert waiting(ill_requests.BORROWER, IllRequest.borrower_id) == {
            "Middlemarch": "review", "Peter and Wendy": "unfilled", "O pioneers!": "received", "Black Beauty": "received",
            "The descent of man, and selection in relation to sex": "sending"}
        assert waiting(ill_requests.LENDER, IllRequest.lender_id) == {
            "My first summer in the Sierra": "asking", "The souls of black folk": "asking", "The secret garden": "sending",
            "The awakening": "shipped", "Wuthering Heights": "received", "The jungle book": "returned"}

    def test_its_staff_carry_on_with_them(self, db_session, org, seeded):
        db, oid = db_session, org.organization_id
        access = ill_libraries.access(db, oid, org.admin_id)
        home = _library(db, org, "RIV").library_id
        assert access.works_for == {home} == access.manages
        steps = {"Middlemarch": ("approve", "asking"), "The souls of black folk": ("ship", "shipped"),
                 "The Maine woods": ("receive", "received"), "The jungle book": ("complete", "done"),
                 "My first summer in the Sierra": ("cannot", "unfilled")}
        for title, (action, status) in steps.items():
            request, = (r for r in _requests(db, org, title=title) if r.status not in ("done", "cancelled", "lost"))
            work = ill_requests.Work(db, oid, org.admin_id)
            work.do(request, action, access, {})
            assert request.status == status and work.mail == []

    def test_each_history_is_in_order_and_over(self, db_session, org, seeded):
        now = library_time.now()
        for request in _requests(db_session, org):
            events = db_session.query(IllEvent).filter_by(request_id=request.request_id).order_by(IllEvent.at).all()
            said = [e.what for e in events]
            assert said[0] == "placed" and request.created_at <= events[0].at and events[-1].at < now, request.title
            assert [e.to_status for e in events if e.to_status][-1:] in ([request.status], []), (request.title, said)
            times = [t for t in (request.created_at, request.shipped_at, request.received_at, request.collected_at,
                                 request.returned_at, request.closed_at) if t]
            assert times == sorted(times), (request.title, said)
            assert len({e.at for e in events}) == len(events)
            for attempt in request.attempts:
                assert attempt.asked_at is None or attempt.answered_at is None or attempt.asked_at < attempt.answered_at
        # Over as many months as the reports show.
        first = min(r.created_at for r in _requests(db_session, org))
        assert timedelta(days=170) < now - first < timedelta(days=195)

    def test_the_hourly_work_takes_nothing_away(self, db_session, org, seeded):
        was = {r.request_id: (r.status, r.lender_id) for r in _requests(db_session, org)}
        totals = ill_requests.run_scheduled(db_session)
        assert totals == {**dict.fromkeys(totals, 0), "forgotten": totals["forgotten"]}
        db_session.expire_all()
        assert {r.request_id: (r.status, r.lender_id) for r in _requests(db_session, org)} == was

    def test_what_is_lost_is_gone(self, db_session, org, seeded):
        lost, = _requests(db_session, org, status="lost")
        assert (lost.title, lost.lender.code, lost.borrower.code) == ("The great Gatsby", "LARK", "OTT")
        larkmere, = (h for t in _search(db_session, org, title="gatsby")["titles"] for h in t["holdings"] if h["code"] == "LARK")
        assert (larkmere["copies"], larkmere["available"]) == (2, 1)

    def test_nobody_borrows_what_they_have(self, db_session, org, seeded):
        """Nor does anyone lend what they don't."""
        from app.services.sandbox_seeder import interlibrary_loan as demo

        holders = {key: held.holders for key, held in demo._titles().items()}
        for r in _requests(db_session, org):
            asked = {a.library.code for a in r.attempts}
            who = holders.get((r.title, r.format), ["EAST"])
            assert asked <= set(who), (r.title, asked)
            assert r.borrower.code not in who, (r.title, r.borrower.code)

    def test_no_copy_is_in_two_places(self, db_session, org, seeded):
        """Nor out from here and at the demo library's own desk as well."""
        from app.services.sandbox_seeder import interlibrary_loan as demo

        codes = {lib.library_id: lib.code for lib in db_session.query(IllLibrary)}
        away = demo._away(db_session, org.organization_id, library_time.today(db_session, org.organization_id), codes)
        titles = demo._titles()
        assert len(away) > 25
        for (title, format_, code), out in away.items():
            if code == "EAST":
                continue
            held = titles[(title, format_)]
            copies = sum(n for _, _, n in held.title.shelves) if code == "RIV" else held.held.split().count(code)
            assert len(out) <= copies, (title, code, out)

    def test_one_waits_for_a_library_to_open(self, db_session, org, seeded):
        waiting, = (r for r in _requests(db_session, org, status="asking") if r.lender_id is None)
        assert waiting.title == "Cape Cod"
        closed = {c.library and c.library.code: c.reason for c in db_session.query(IllClosure).filter_by(
            organization_id=org.organization_id)}
        assert set(closed) == {"OTT", "STONE", None}

    def test_the_reports_are_of_something(self, db_session, org, seeded):
        requests = _requests(db_session, org)
        assert len({(r.created_at.year, r.created_at.month) for r in requests}) >= 6
        assert len({(r.borrower_id, r.lender_id) for r in requests if r.lender_id}) >= 15
        reasons = {r for (r,) in db_session.query(IllAttempt.reason).filter(IllAttempt.reason.isnot(None))}
        assert reasons >= {"in_use", "not_on_shelf"}
        assert db_session.query(IllAttempt).filter_by(status="expired").count() > 0
        assert any(r.renewals for r in requests)

    @pytest.mark.parametrize("day", [date(2026, 12, 31), date(2027, 1, 1), date(2027, 2, 28), date(2027, 3, 6), date(2027, 3, 8),
                                     date(2027, 7, 4)])
    def test_whatever_the_day(self, db_session, org, monkeypatch, day):
        """Seeded on a holiday, at a weekend, or just after one."""
        at = datetime(day.year, day.month, day.day, 13, 5, tzinfo=library_time.zone(db_session, org.organization_id))
        monkeypatch.setattr(library_time, "now", lambda: at)
        _seed(db_session, org)
        assert all(r.updated_at <= at for r in _requests(db_session, org))
        self.test_each_history_is_in_order_and_over.__func__(self, db_session, org, None)
        self.test_the_hourly_work_takes_nothing_away.__func__(self, db_session, org, None)


class TestNobodyIsReached:
    def test_no_addresses(self, db_session, org, seeded):
        oid = org.organization_id
        libraries = db_session.query(IllLibrary).filter_by(organization_id=oid).all()
        assert len(libraries) == seeded["libraries"] == 8
        assert all(lib.email is None and lib.phone.startswith("555-01") for lib in libraries)
        assert all(r.patron_email is None for r in _requests(db_session, org))
        assert db_session.query(IllSystemMessage).count() == 0
        for connection in db_session.query(ConnectorInstance).filter_by(organization_id=oid):
            library_system.check_config(connection.config)
            assert not library_system.is_asked(connection.config) and "host" not in connection.config

    def test_the_readers_pages_stay_off(self, db_session, org, seeded):
        assert db_session.query(IllSettings).filter_by(organization_id=org.organization_id).one().reader_pages is False

    def test_readers_are_the_demo_librarys_patrons(self, db_session, org, seeded):
        from app.models import LibraryPatron

        patrons = {p.card_number: f"{p.given_names} {p.family_name}" for p in db_session.query(LibraryPatron)}
        named = [r for r in _requests(db_session, org) if r.patron_name]
        assert len(named) >= 10
        assert all(patrons[r.patron_barcode] == r.patron_name for r in named)
        assert db_session.query(IllMessage).count() == 2


class TestOnlyOnAFreshGroup:
    def test_seeding_twice_adds_nothing(self, db_session, org, seeded):
        was = len(_requests(db_session, org))
        assert _seed(db_session, org) == {
            "skipped": True, "reason": "interlibrary loan has libraries or requests already"}
        assert len(_requests(db_session, org)) == was

    def test_a_group_in_use_is_left_alone(self, db_session, org):
        db_session.add(IllLibrary(organization_id=org.organization_id, name="Ours", code="OURS"))
        db_session.commit()
        assert _seed(db_session, org)["skipped"] is True
        assert db_session.query(ConnectorInstance).filter_by(organization_id=org.organization_id).count() == 0

    def test_not_without_the_library_app(self, db_session, org):
        enable_app(db_session, org.organization_id, "library", enabled=False)
        db_session.commit()
        assert _seed(db_session, org) == {"skipped": True, "reason": "the Library app is off"}
        assert db_session.query(IllLibrary).filter_by(organization_id=org.organization_id).count() == 0

    def test_without_the_demo_library(self, db_session, org):
        """Its catalog is searched all the same, with everything in but what is lent to others."""
        assert _seed(db_session, org)["skipped"] is False
        assert _held(_search(db_session, org, title="gatsby"), "The great Gatsby")["RIV"] == "available"
        assert _held(_search(db_session, org, title="awakening"), "The awakening")["RIV"] == "out"


def test_the_install_seeds_it_last():
    from seeds.seed_demo_collection import STEPS

    assert [s[2] for s in STEPS[-2:]] == ["seed_library", "seed_interlibrary_loan"]

"""Interlibrary loan's pages for readers (routers/ill_readers.py,
services/ill_readers.py, ill_links.py; their email, ill_mail.py).

Invariants under test:
  * the pages are there only where they are turned on, for an active
    organization with the Library app on; they say nothing of what is for staff;
  * a reader asks their own library, if it lets them; whoever its system
    doesn't vouch for waits for its staff to look, and so does everyone unless
    the library says otherwise; only so much at once, and nothing twice;
  * a request is seen by whoever has its key, or is signed in with the card it
    was asked for with, and nobody else; not once it is forgotten;
  * readers sign in with a card and PIN their library's system knows, for half
    an hour after they last did something; PINs can't be guessed at length;
  * readers are emailed what is theirs to know, if their library emails them;
  * it all works with the database roles production has.
"""
from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.fastapi_app.routers import ill_readers as routes
from app.services import ill_links, ill_readers, ill_search
from app.services.rate_limiter import RateLimiter
from tests.conftest import without_ids_and_times
from tests.sip2_library import Cards
from tests.test_ill_libraries import TODAY, call, ill  # noqa: F401 - fixtures
from tests.test_ill_requests import act, four, has, hourly, lid, listed, look, mail, place, tell_time  # noqa: F401
from tests.z3950_library import Library, koha, marc, serving

ADA = {"29999": ("1234", {"name": "Reader, Ada", "email": "ada@example.org"}),
       "28888": ("4321", {"name": "Blocked, Bo", "email": "bo@example.org", "blocked": True}),
       "27777": ("1111", {"name": "Other, Olu"})}


@pytest.fixture(autouse=True)
def _limits(monkeypatch):
    monkeypatch.setenv("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES", "true")
    # Tests have none otherwise (conftest).
    for limiter in vars(routes).values():
        if isinstance(limiter, RateLimiter):
            limiter._requests.clear()
            monkeypatch.setattr(limiter, "allow", limiter._allow_memory)


@pytest.fixture
def pages(four):
    """Four libraries with pages for readers."""
    from app.models import Organization

    four.slug = four.db.query(Organization.slug).filter_by(organization_id=four.org.organization_id).scalar()
    four.pages = f"/api/borrow/{four.slug}"
    settings(four, reader_pages=True)
    return four


def settings(four, **what):
    return call(four.admin, "patch", f"{four.base}/settings", what)


def library(four, name, **what):
    return call(four.admin, "patch", f"{four.base}/libraries/{lid(four, name)}", what)


def ask(pages, method, path="", body=None, status=200, *, key=None, who=None):
    """As a reader: nobody to Madrona."""
    kwargs = {"headers": {"X-Request-Key": key}} if key else {}
    if body is not None:
        kwargs |= {"data": json.dumps(body), "content_type": "application/json"}
    r = getattr(who or pages.client, method)(pages.pages + path, **kwargs)
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def want(pages, *lenders, status=201, at="Maple", **more):
    """Ask a library for something."""
    body = {"library_id": lid(pages, at), "title": "The Overstory", "author": "Powers, Richard", "lenders": has(pages, *lenders),
            "name": "Ada Reader", "card": "29999", "email": "ada@example.org", **more}
    return ask(pages, "post", "/requests", {k: v for k, v in body.items() if v is not None}, status)


def why(refused) -> str:
    return json.dumps(refused, ensure_ascii=False)


@contextmanager
def checking(pages, name="Maple", cards=None, **config):
    """A library's cards are checked with its system."""
    cards = cards or Cards(ADA)
    with serving(cards):
        pages.connection.config = {**pages.connection.config, "sip_host": "127.0.0.1", "sip_port": cards.port, **config}
        pages.db.commit()
        library(pages, name, connector_instance_id=str(pages.connection.connector_instance_id))
        yield cards


def sign_in(pages, card="29999", pin="1234", status=200, at="Maple"):
    return ask(pages, "post", "/session", {"library_id": lid(pages, at), "card": card, "pin": pin}, status)


class TestThePages:
    def test_only_where_they_are_turned_on(self, pages, db_session):
        from app.models import Organization
        from tests.conftest import enable_app

        made = want(pages, "Oak")
        everywhere = [("get", "", None), ("get", "/search/stream?q=x", None), ("get", "/session", None), ("get", "/mine", None),
                      ("post", "/links", {"email": "a@example.org"}), ("delete", "/session", None),
                      ("post", "/requests", {"library_id": lid(pages, "Maple"), "title": "X"}),
                      ("post", "/session", {"library_id": lid(pages, "Maple"), "card": "1", "pin": "1"}),
                      *(("post" if x else "get", f"/requests/{made['request']['request_id']}{x}", None)
                        for x in ("", "/cancel", "/renew"))]

        def gone():
            for method, path, body in everywhere:
                ask(pages, method, path, body, 404, key=made["key"])

        settings(pages, reader_pages=False)
        gone()
        settings(pages, reader_pages=True)
        ask(pages, "get")
        enable_app(db_session, pages.org.organization_id, "library", enabled=False)
        db_session.commit()
        gone()
        enable_app(db_session, pages.org.organization_id, "library")
        db_session.query(Organization).filter_by(organization_id=pages.org.organization_id).update({"status": "suspended"})
        db_session.commit()
        gone()
        pages.pages = "/api/borrow/no-such-place"
        gone()

    def test_the_public_site_and_they_know_of_each_other(self, pages, db_session, monkeypatch):
        from app.fastapi_app.routers import discover_public
        from app.fastapi_app.routers import ill_requests as staff_routes
        from app.models import DiscoverConfig
        from tests.conftest import enable_app

        org = pages.org.organization_id
        config = DiscoverConfig(organization_id=org, library_catalog_enabled=False)
        db_session.add(config)
        for app in ("discover", "library"):
            enable_app(db_session, org, app)
        db_session.commit()

        def site():
            r = pages.client.get(f"/api/discover/{pages.slug}/info")
            assert r.status_code == 200, r.get_json()
            return r.get_json()["borrow_pages"]

        # The site, which is cached, is told of it being turned on or off.
        told = []
        monkeypatch.setattr(discover_public, "pub_cache_get", lambda key: None)
        monkeypatch.setattr(staff_routes, "invalidate_org_cache_by_id", lambda org_id, section=None: told.append((org_id, section)))
        assert site() is True and ask(pages, "get")["library_catalog"] is False
        settings(pages, reader_note="Hello")
        assert told == []
        settings(pages, reader_pages=False)
        assert told == [(org, "info")] and site() is False
        settings(pages, reader_pages=True)
        config.library_catalog_enabled = True
        db_session.commit()
        assert site() is True and ask(pages, "get")["library_catalog"] is True
        enable_app(db_session, org, "library", enabled=False)
        db_session.commit()
        assert site() is False

    def test_what_they_say_of_libraries(self, pages):
        library(pages, "Oak", is_active=False)
        library(pages, "Elm", borrows=False, admin_note="They never answer", lending_policy="One at a time")
        library(pages, "Birch", reader_requests="off", city="Birchville", phone="555-0100")
        settings(pages, reader_note="Books come on Tuesdays.")
        said = ask(pages, "get")
        assert said["note"] == "Books come on Tuesdays." and said["name"]
        assert [(x["name"], x["requests"], x["checks_cards"]) for x in said["libraries"]] == [
            ("Birch Library", False, False), ("Elm Library", False, False), ("Maple Library", True, False)]
        assert set(said["libraries"][0]) == {"library_id", "name", "city", "state", "phone", "email", "website",
                                             "closed_until", "requests", "checks_cards"}
        with checking(pages):
            assert ask(pages, "get")["libraries"][2]["checks_cards"] is True
            pages.connection.status = "disabled"
            pages.db.commit()
            assert ask(pages, "get")["libraries"][2]["checks_cards"] is False

    def test_staff_are_nobody_here(self, pages):
        made = want(pages, "Oak")["request"]
        for who in (pages.admin, pages.at["Maple"]):
            assert ask(pages, "get", "/session", who=who) == {"reader": None}
            ask(pages, "get", "/mine", status=401, who=who)
            ask(pages, "get", f"/requests/{made['request_id']}", status=404, who=who)

    def test_nobody_elses_page_asks_for_them(self, pages):
        body = json.dumps({"library_id": lid(pages, "Maple"), "title": "X"})
        for headers in ({"X-CSRF-Token": ""}, {"X-CSRF-Token": "wrong"}, {"X-CSRF-Token": "", "X-API-Key": "x"}):
            r = pages.client.post(f"{pages.pages}/requests", data=body, content_type="application/json", headers=headers)
            assert r.status_code == 403 and "CSRF" in why(r.get_json())

    def test_searching(self, pages):
        catalog, broken = Library([marc("The Overstory", "Powers, Richard", fields=[koha("OAK")])]), Library([], refuse=True)
        ill_search.forget()
        with serving(catalog, broken):
            from app.models import ConnectorInstance

            other = ConnectorInstance(organization_id=pages.org.organization_id, name="Broken", config={},
                                      connector_definition_id=pages.definition.connector_definition_id)
            pages.db.add(other)
            for connection, at in ((pages.connection, catalog), (other, broken)):
                connection.config = {"host": "127.0.0.1", "port": at.port, "database": "Default", "copies": "koha"}
            pages.db.commit()
            library(pages, "Oak", connector_instance_id=str(pages.connection.connector_instance_id))
            library(pages, "Elm", connector_instance_id=str(other.connector_instance_id))
            r = pages.client.get(f"{pages.pages}/search/stream?q=overstory")
            last = json.loads(r.text.splitlines()[-1])
        ill_search.forget()
        assert [(t["title"], [x["code"] for x in t["holdings"]]) for t in last["titles"]] == [("The Overstory", ["OAK"])]
        # What is wrong with a library's system isn't said.
        assert {c["message"] for c in last["catalogs"]} == {None} and "accept" not in r.text
        assert {c["state"] for c in last["catalogs"]} == {"found", "failed"}
        ask(pages, "get", "/search/stream?q=", status=422)

    def test_not_too_often(self, pages, monkeypatch):
        monkeypatch.setattr(routes._search_limit, "max_requests", 1)
        assert pages.client.get(f"{pages.pages}/search/stream?q=x").status_code == 200
        ask(pages, "get", "/search/stream?q=x", status=429)
        monkeypatch.setattr(routes._place_limit, "max_requests", 1)
        want(pages, "Oak")
        want(pages, "Oak", title="Y", status=429)


class TestAsking:
    def test_the_library_looks_first(self, pages):
        out = want(pages, "Oak", note="For my mother", needed_by="2027-01-31")
        made = out["request"]
        assert (made["status"], made["title"], made["library"]["name"], made["lender"], made["may"], out["emailed"]) == (
            "review", "The Overstory", "Maple Library", None, ["cancel"], True)
        assert [(m.to, m.subject.split(" (")[0]) for m in pages.mail] == [
            ("loans@maple.example.org", "A reader would like “The Overstory”"), ("ada@example.org", "You asked for “The Overstory”")]
        seen = look(pages, "Maple", made)
        assert (seen["placed_by"], seen["reader_checked"], seen["patron_name"], seen["patron_barcode"], seen["staff_note"],
                seen["note"]) == ("patron", False, "Ada Reader", "29999", "For my mother", None)
        assert seen["events"][0]["detail"].get("by") == "reader"
        assert [x["title"] for x in listed(pages, "Maple", "borrowing", todo=True)] == ["The Overstory"]
        # Nobody else's, until they are asked.
        assert listed(pages, "Oak", "lending") == []
        act(pages, "Maple", made, "approve")
        assert look(pages, "Oak", made)["status"] == "asking"

    @pytest.mark.parametrize("body, what", [
        ({"name": None}, "name and library card"), ({"card": None}, "name and library card"), ({"card": " "}, "name and library card"),
        ({"email": None}, "email address or phone"), ({"email": "ada"}, "whole email"), ({"title": " "}, "title"),
        ({"needed_by": "2026-12-08"}, "has passed"), ({"format": "ebook"}, "format"), ({"patron_name": "X"}, "patron_name"),
        ({"title": "Win at https://example.com"}, "without web addresses"), ({"name": "www.example.com"}, "without web addresses"),
        ({"author": "Http://x"}, "without web addresses"), ({"reader_checked": True}, "reader_checked"),
    ])
    def test_refused(self, pages, body, what):
        assert what in why(want(pages, "Oak", status=422, **body))
        assert pages.mail == []

    def test_a_phone_will_do(self, pages):
        out = want(pages, "Oak", email=None, phone="555-0100")
        assert out["emailed"] is False and [m.to for m in pages.mail] == ["loans@maple.example.org"]

    def test_if_their_library_lets_them(self, pages):
        library(pages, "Maple", reader_requests="off")
        assert "doesn’t take requests" in why(want(pages, "Oak", status=409))
        library(pages, "Maple", reader_requests=None)
        settings(pages, reader_requests="off")
        want(pages, "Oak", status=409)
        library(pages, "Maple", reader_requests="review")
        want(pages, "Oak")
        library(pages, "Maple", is_active=False)
        want(pages, "Oak", title="Y", status=404)
        want(pages, status=404, library_id=str(uuid.uuid4()))

    def test_only_so_much(self, pages):
        settings(pages, reader_limit=2)
        first = want(pages, "Oak")["request"]
        assert "asked for that already" in why(want(pages, "Oak", title="the overstory", status=409))
        want(pages, "Oak", title="Barkskins")
        # Whether it is the card or the address that is theirs.
        for same in ({"card": "29999", "email": "x@example.org"}, {"card": "1", "email": "ADA@example.org"}):
            assert "2 things at once" in why(want(pages, "Oak", title="Greenwood", status=409, **same))
        want(pages, "Oak", title="Greenwood", card="1", email="x@example.org")
        want(pages, "Oak", title="Greenwood", at="Elm")
        act(pages, "Maple", first, "cancel")
        want(pages, "Oak", title="Greenwood")
        # As their own library says, if it does.
        library(pages, "Maple", reader_limit=3)
        want(pages, "Oak", title="Annihilation")
        library(pages, "Maple", reader_limit=1)
        assert "1 thing at once" in why(want(pages, "Oak", title="Prodigal Summer", status=409))

    def test_an_inbox_cannot_be_filled(self, pages, monkeypatch):
        monkeypatch.setattr(routes._inbox_place_limit, "max_requests", 1)
        want(pages, "Oak")
        want(pages, "Oak", title="Y", card="2", email="Ada@example.org", status=429)
        want(pages, "Oak", title="Y", card="3", email="other@example.org")


class TestTheirCard:
    def test_is_checked(self, pages):
        with checking(pages) as cards:
            assert "PIN" in why(want(pages, "Oak", status=422))
            assert "don’t match" in why(want(pages, "Oak", pin="9", status=422))
            assert "don’t match" in why(want(pages, "Oak", card="1", pin="1234", status=422))
            assert "can’t be used to borrow" in why(want(pages, "Oak", card="28888", pin="4321", status=409))
            assert listed(pages, "Maple", "borrowing") == []
            # Its own system's name for them is the one used.
            made = want(pages, "Oak", pin="1234", email=None)["request"]
            assert len(cards.told("63")) == 4
        seen = look(pages, "Maple", made)
        assert (seen["status"], seen["reader_checked"], seen["patron_name"], seen["patron_email"]) == (
            "review", True, "Reader, Ada", "ada@example.org")
        assert "1234" not in without_ids_and_times(why(seen))

    def test_and_then_others_may_be_asked_at_once(self, pages):
        library(pages, "Maple", reader_requests="direct")
        with checking(pages):
            made = want(pages, pin="1234", lenders=[*has(pages, "Maple", status="out"), *has(pages, "Oak")])["request"]
            assert (made["status"], look(pages, "Oak", made)["status"]) == ("asking", "asking")
            # Which one isn't the reader's business until it says yes.
            assert made["lender"] is None
            # What is in at their library, what nobody else has, and what was typed in, are looked at.
            assert want(pages, "Maple", "Oak", title="A", pin="1234")["request"]["status"] == "review"
            assert want(pages, "Maple", title="B", pin="1234")["request"]["status"] == "review"
            assert want(pages, title="C", pin="1234")["request"]["status"] == "review"

    def test_unless_it_is_not_known(self, pages):
        settings(pages, reader_requests="direct")
        assert want(pages, "Oak")["request"]["status"] == "review"
        for how in ({"hang_up": True}, {"leaves_out": ("CQ",)}):
            with checking(pages, cards=Cards(ADA, **how)):
                made = want(pages, "Oak", title=str(how), pin="1234")["request"]
                assert made["status"] == "review" and look(pages, "Maple", made)["reader_checked"] is False

    def test_no_pin_is_guessed_at_length(self, pages):
        with checking(pages) as cards:
            for n in range(4):
                want(pages, "Oak", pin=str(n), status=422)
                sign_in(pages, pin=str(n), status=422)
            want(pages, "Oak", pin="1234", status=429)
            sign_in(pages, status=429)
            assert len(cards.told("63")) == 8
            sign_in(pages, "27777", "1111")


class TestFollowing:
    def test_with_its_key(self, pages):
        out = want(pages, "Oak")
        made, key = out["request"], out["key"]
        path = f"/requests/{made['request_id']}"
        assert ask(pages, "get", path, key=key) == made
        other = want(pages, "Oak", title="Y")
        for wrong in (None, "x", other["key"]):
            for method, more in (("get", ""), ("post", "/cancel"), ("post", "/renew")):
                ask(pages, method, path + more, status=404, key=wrong)
        # The link in the email is to it.
        link = ill_links.to_request(pages.slug, pages.db.get(_Request(), uuid.UUID(made["request_id"])))
        assert link.endswith(f"/borrow/{pages.slug}/requests/{made['request_id']}#{key}") and link in pages.mail[1].text
        assert look(pages, "Maple", made)["status"] == "review"

    def test_not_from_another_groups_pages(self, pages):
        from app.models import IllSettings, Organization
        from tests.conftest import enable_app

        out = want(pages, "Oak")
        other = Organization(name="Other", slug="other-ill-readers", status="active")
        pages.db.add(other)
        pages.db.flush()
        pages.db.add(IllSettings(organization_id=other.organization_id, reader_pages=True))
        enable_app(pages.db, other.organization_id, "library")
        pages.db.commit()
        pages.pages = "/api/borrow/other-ill-readers"
        assert ask(pages, "get")["libraries"] == []
        ask(pages, "get", f"/requests/{out['request']['request_id']}", status=404, key=out["key"])
        want(pages, "Oak", title="Y", status=404)

    def test_what_is_seen(self, pages):
        out = want(pages, "Oak", note="Secret")
        made, key, path = out["request"], out["key"], f"/requests/{out['request']['request_id']}"
        assert set(made) == {"request_id", "number", "status", "title", "author", "format_label", "year", "library", "lender",
                             "needed_by", "due_on", "overdue", "collected", "renewal", "asked_at", "closed_at", "may"}

        def now(*what):
            said = ask(pages, "get", path, key=key)
            return tuple(said[w] for w in what)

        act(pages, "Maple", made, "approve")
        assert now("status", "lender", "may") == ("asking", None, ["cancel"])
        act(pages, "Oak", made, "will_send")
        assert now("status", "lender", "may") == ("sending", "Oak Library", [])
        act(pages, "Oak", made, "ship", due_on="2026-12-30")
        act(pages, "Maple", made, "receive")
        assert now("status", "due_on", "collected", "overdue", "may") == ("received", "2026-12-30", False, False, ["renew"])

    def test_changing_ones_mind(self, pages):
        out = want(pages, "Oak")
        path = f"/requests/{out['request']['request_id']}/cancel"
        act(pages, "Maple", out["request"], "approve")
        pages.mail.clear()
        assert ask(pages, "post", path, key=out["key"])["status"] == "cancelled"
        # Whoever was asked is told; the reader knows.
        assert [m.to for m in pages.mail] == ["loans@oak.example.org"]
        assert look(pages, "Maple", out["request"])["events"][-1]["detail"]["by"] == "reader"
        assert "over already" in why(ask(pages, "post", path, status=409, key=out["key"]))
        sent = want(pages, "Oak", title="Y")
        act(pages, "Maple", sent["request"], "approve")
        act(pages, "Oak", sent["request"], "will_send")
        assert "too late" in why(ask(pages, "post", f"/requests/{sent['request']['request_id']}/cancel", status=409, key=sent["key"]))

    def test_keeping_it_for_longer(self, pages):
        out = want(pages, "Oak")
        made, path = out["request"], f"/requests/{out['request']['request_id']}/renew"
        act(pages, "Maple", made, "approve")
        ask(pages, "post", path, status=409, key=out["key"])
        act(pages, "Oak", made, "ship")
        act(pages, "Maple", made, "receive")
        pages.mail.clear()
        asked = ask(pages, "post", path, key=out["key"])
        assert (asked["renewal"], asked["may"]) == ("asked", []) and [m.to for m in pages.mail] == ["loans@oak.example.org"]
        ask(pages, "post", path, status=409, key=out["key"])
        act(pages, "Oak", made, "renew")
        assert ask(pages, "get", path.removesuffix("/renew"), key=out["key"])["renewal"] == "yes"
        # Once is all it may be, unless its lender says otherwise.
        ask(pages, "post", path, status=409, key=out["key"])
        library(pages, "Oak", max_renewals=2)
        assert "renew" in ask(pages, "get", path.removesuffix("/renew"), key=out["key"])["may"]
        ask(pages, "post", path, key=out["key"])

    def test_not_once_it_is_forgotten(self, pages, monkeypatch):
        out = want(pages, "Oak", note="Secret")
        path = f"/requests/{out['request']['request_id']}"
        tell_time(monkeypatch, TODAY)
        ask(pages, "post", path + "/cancel", key=out["key"])
        tell_time(monkeypatch, TODAY + timedelta(days=29))
        hourly(pages)
        ask(pages, "get", path, key=out["key"])
        tell_time(monkeypatch, TODAY + timedelta(days=31))
        hourly(pages)
        ask(pages, "get", path, status=404, key=out["key"])
        assert look(pages, "Maple", out["request"])["staff_note"] is None

    def test_being_emailed_the_links(self, pages):
        first, over = want(pages, "Oak"), want(pages, "Oak", title="Over")
        place(pages, "Oak", title="From the desk")
        ask(pages, "post", f"/requests/{over['request']['request_id']}/cancel", key=over["key"])
        pages.mail.clear()
        answers = {why(ask(pages, "post", "/links", {"email": e})) for e in ("ADA@example.org", "nobody@example.org")}
        assert len(answers) == 1
        (sent,) = pages.mail
        assert sent.to == "ada@example.org" and [words for words, _ in sent.links] == [
            "From the desk (Maple Library)", "The Overstory (Maple Library)"]
        assert sent.links[1][1].endswith("#" + first["key"]) and "Over\n" not in sent.text
        for status in (200, 200, 429):
            ask(pages, "post", "/links", {"email": "ada@example.org"}, status)
        ask(pages, "post", "/links", {"email": "x"}, 422)


def _Request():
    from app.models import IllRequest

    return IllRequest


class TestSigningIn:
    def test_with_a_card(self, pages):
        with checking(pages):
            mine = want(pages, "Oak", pin="1234")["request"]
            want(pages, "Oak", title="Olu's", card="27777", pin="1111", email="olu@example.org")
            place(pages, "Oak", title="Elsewhere", who="Elm")
            ask(pages, "get", "/mine", status=401)
            assert "don’t match" in why(sign_in(pages, pin="9", status=422))
            said = sign_in(pages)
            assert said["reader"] == {"library_id": lid(pages, "Maple"), "library": "Maple Library", "card": "29999",
                                      "name": "Reader, Ada", "email": "ada@example.org", "phone": None}
        # Its system isn't asked again.
        assert ask(pages, "get", "/session") == said
        assert [x["title"] for x in ask(pages, "get", "/mine")["items"]] == ["The Overstory"]
        path = f"/requests/{mine['request_id']}"
        assert ask(pages, "get", path)["status"] == "review"
        # Whoever is signed in needn't say who they are.
        more = ask(pages, "post", "/requests", {"library_id": lid(pages, "Maple"), "title": "Barkskins"}, 201)["request"]
        seen = look(pages, "Maple", more)
        assert (seen["patron_name"], seen["patron_barcode"], seen["patron_email"], seen["reader_checked"]) == (
            "Reader, Ada", "29999", "ada@example.org", True)
        ask(pages, "post", "/requests", {"library_id": lid(pages, "Elm"), "title": "Barkskins"}, 422)
        assert ask(pages, "post", path + "/cancel")["status"] == "cancelled"
        assert ask(pages, "delete", "/session") == {"reader": None} and ask(pages, "get", "/session") == {"reader": None}
        ask(pages, "get", path, status=404)

    def test_one_that_is_blocked_still_sees(self, pages):
        with checking(pages):
            assert sign_in(pages, "28888", "4321")["reader"]["name"] == "Blocked, Bo"

    def test_someone_elses_are_not_seen(self, pages):
        with checking(pages):
            theirs = want(pages, "Oak", pin="1234")["request"]
            sign_in(pages, "27777", "1111")
        assert ask(pages, "get", "/mine")["items"] == []
        for method, more in (("get", ""), ("post", "/cancel"), ("post", "/renew")):
            ask(pages, method, f"/requests/{theirs['request_id']}{more}", status=404)
        # The same number at another library is someone else's card.
        place(pages, "Oak", who="Elm", patron_barcode="27777")
        assert ask(pages, "get", "/mine")["items"] == []

    def test_if_their_library_can_be_asked(self, pages):
        assert "Use the link" in why(sign_in(pages, status=422))
        for how, status in (({"hang_up": True}, 503), ({"leaves_out": ("CQ",)}, 422)):
            with checking(pages, cards=Cards(ADA, **how)):
                sign_in(pages, status=status)
        assert ask(pages, "get", "/session") == {"reader": None}

    def test_for_how_long(self, pages, monkeypatch):
        with checking(pages):
            r = pages.client.post(f"{pages.pages}/session", content_type="application/json", data=json.dumps(
                {"library_id": lid(pages, "Maple"), "card": "29999", "pin": "1234"}))
        cookie = r.headers["set-cookie"]
        assert all(x in cookie for x in ("HttpOnly", f"Path={pages.pages}", "SameSite=lax", "Max-Age=1800"))
        assert "29999" not in cookie and r.headers["cache-control"] == "no-store"
        now = time.time()

        def later(seconds):
            monkeypatch.setattr(time, "time", lambda: now + seconds)
            r = pages.client.get(f"{pages.pages}/session")
            return r.get_json()["reader"] is not None, "set-cookie" in r.headers

        assert later(60) == (True, False)
        assert later(20 * 60) == (True, True)
        # Half an hour from then, not from the start.
        assert later(45 * 60)[0] is True
        token = ill_readers.seal(uuid.UUID(int=1), ill_readers.Reader(uuid.UUID(int=2), "29999"), int(now - 5 * 3600))
        assert ill_readers.unseal(uuid.UUID(int=1), token) is None

    def test_a_cookie_is_for_one_group(self):
        org, reader = uuid.uuid4(), ill_readers.Reader(uuid.uuid4(), "29999", "Ada")
        token = ill_readers.seal(org, reader)
        assert ill_readers.unseal(org, token)[0] == reader
        for bad in (None, "", "x", token[:-4] + "AAA=", "é"):
            assert ill_readers.unseal(org, bad) is None
        assert ill_readers.unseal(uuid.uuid4(), token) is None


class TestEmail:
    @pytest.fixture
    def loan(self, pages):
        self.four = pages
        made = place(pages, "Oak")
        act(pages, "Oak", made, "ship", due_on="2026-12-30")
        pages.mail.clear()
        return made

    def told(self):
        out = [m.subject for m in self.four.mail if m.to == "ada@example.org"]
        self.four.mail.clear()
        return out

    def test_what_they_are_told(self, loan):
        four = self.four
        act(four, "Maple", loan, "receive")
        sent = next(m for m in four.mail if m.to == "ada@example.org")
        assert (sent.subject, sent.reply_to) == ("Here for you: “The Overstory”", "loans@maple.example.org")
        assert "December 30" in sent.text and f"/borrow/{four.slug}/requests/{loan['request_id']}#" in sent.text
        four.mail.clear()
        act(four, "Maple", loan, "ask_renewal")
        act(four, "Oak", loan, "refuse_renewal")
        assert self.told() == ["Please bring back “The Overstory”"]
        act(four, "Maple", loan, "ask_renewal")
        act(four, "Oak", loan, "renew")
        assert self.told() == ["You can keep “The Overstory” for longer"]
        other = place(four, "Oak", title="Never mind")
        act(four, "Maple", other, "cancel")
        # Nor is it said that their library asked: they asked it.
        assert self.told() == ["Your request for “Never mind”"]

    def test_if_their_library_emails_them(self, loan):
        four = self.four
        library(four, "Maple", email_readers=False)
        act(four, "Maple", loan, "receive")
        assert self.told() == []
        act(four, "Maple", loan, "undo")
        settings(four, email_readers=False)
        library(four, "Maple", email_readers=True)
        act(four, "Maple", loan, "receive")
        assert len(self.told()) == 1
        act(four, "Maple", loan, "undo")
        library(four, "Maple", email_readers=None)
        act(four, "Maple", loan, "receive")
        assert self.told() == []

    def test_no_link_without_the_pages(self, loan):
        settings(self.four, reader_pages=False)
        act(self.four, "Maple", loan, "receive")
        sent = next(m for m in self.four.mail if m.to == "ada@example.org")
        assert "http" not in sent.text and "<a " not in sent.html

    def test_reminded(self, loan, monkeypatch):
        four = self.four
        place(four, "Oak", title="Nowhere near")
        # Not theirs to bring back until it is here.
        tell_time(monkeypatch, date(2026, 12, 28))
        assert hourly(four)["reminded"] == 0
        tell_time(monkeypatch, date(2026, 12, 20))
        act(four, "Maple", loan, "receive")
        four.mail.clear()
        for day, said in ((date(2026, 12, 26), []), (date(2026, 12, 27), ["Due back soon: “The Overstory”"]),
                          (date(2026, 12, 28), []), (date(2026, 12, 30), []), (date(2026, 12, 31), ["Overdue: “The Overstory”"]),
                          (date(2027, 1, 1), []), (date(2027, 1, 20), [])):
            tell_time(monkeypatch, day, hour=6)
            # Not in the night.
            assert hourly(four)["reminded"] == 0, day
            tell_time(monkeypatch, day, hour=16)
            assert (hourly(four)["reminded"], self.told()) == (len(said), said), day
            assert hourly(four)["reminded"] == 0, day

    def test_reminded_again_once_renewed(self, loan, monkeypatch):
        four = self.four
        tell_time(monkeypatch, date(2026, 12, 28), hour=16)
        act(four, "Maple", loan, "receive")
        assert hourly(four)["reminded"] == 1
        act(four, "Maple", loan, "ask_renewal")
        act(four, "Oak", loan, "renew", due_on="2027-01-13")
        four.mail.clear()
        tell_time(monkeypatch, date(2027, 1, 9), hour=16)
        assert hourly(four)["reminded"] == 0
        tell_time(monkeypatch, date(2027, 1, 10), hour=16)
        assert hourly(four)["reminded"] == 1 and self.told() == ["Due back soon: “The Overstory”"]


def test_with_the_roles_production_has(rls_client, rls_db_session, monkeypatch):
    from app.models import IllLibrary, IllSettings, Organization
    from tests.conftest import _RLS_TEST_ROLE, enable_app

    connection = rls_db_session.connection()
    connection.execute(text("RESET ROLE"))
    org = Organization(name="Roles", slug=f"roles-{uuid.uuid4().hex[:8]}", status="active")
    rls_db_session.add(org)
    rls_db_session.flush()
    enable_app(rls_db_session, org.organization_id, "library")
    maple = IllLibrary(organization_id=org.organization_id, name="Maple", code="MAPLE")
    rls_db_session.add_all([maple, IllSettings(organization_id=org.organization_id, reader_pages=True)])
    rls_db_session.commit()
    library_id, base = str(maple.library_id), f"/api/borrow/{org.slug}"
    connection.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))

    assert [x["name"] for x in rls_client.get(base).get_json()["libraries"]] == ["Maple"]
    r = rls_client.post(f"{base}/requests", content_type="application/json", data=json.dumps(
        {"library_id": library_id, "title": "X", "name": "Ada", "card": "1", "phone": "555-0100"}))
    assert r.status_code == 201, r.get_json()
    path = f"{base}/requests/{r.get_json()['request']['request_id']}"
    for method, more in (("get", ""), ("post", "/cancel")):
        r2 = getattr(rls_client, method)(path + more, headers={"X-Request-Key": r.get_json()["key"]})
        assert r2.status_code == 200, r2.get_json()

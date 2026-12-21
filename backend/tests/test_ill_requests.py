"""Interlibrary loan's requests (routers/ill_requests.py,
services/ill_requests.py, ill_routing.py, ill_mail.py).

Invariants under test:
  * who is asked, in what order, and who isn't;
  * one library is asked at a time: if it can't, doesn't say in time, or has
    closed, the next is; when none is left its library is told, and may ask
    others, or the same again;
  * a loan's way there and back, each step by the library whose it is, and
    the wrong ones refused; undoing the last;
  * a library sees the requests it makes and those it is asked, and nothing
    of the others; the one lending never learns who a request is for, what
    its library noted, or who else was asked; and whoever runs interlibrary
    loan sees and does everything but who a request is for, unless they are
    on the borrowing library's staff: they can't find it by its reader, nor
    change them;
  * emails to the right library, saying nothing of who a request is for, to
    those that want them;
  * who it was for is forgotten when it is over;
  * one organization sees nothing of another's.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.config import get_settings
from app.services import ill_mail, ill_requests, ill_routing, library_time
from tests.conftest import without_ids_and_times
from tests.test_ill_libraries import (  # noqa: F401 - ill is a fixture
    TODAY,
    add_library,
    call,
    ill,
    person,
    said,
    staff_of,
)


@pytest.fixture
def mail(monkeypatch):
    sent: list = []
    monkeypatch.setattr(ill_mail, "send", lambda mails: sent.extend(mails) or len(mails))
    return sent


@pytest.fixture
def four(ill, mail, monkeypatch):
    """Four libraries with someone at each; asked in the order given unless
    something says otherwise."""
    monkeypatch.setattr(ill_routing.random, "random", iter(range(10_000)).__next__)
    ill.mail = mail
    ill.lib, ill.at = {}, {}
    for name in ("Maple", "Oak", "Elm", "Birch"):
        ill.lib[name] = add_library(ill, f"{name} Library", name.upper(), email=f"loans@{name.lower()}.example.org")
        ill.at[name] = staff_of(ill, ill.lib[name])
    return ill


def lid(four, name):
    return four.lib[name]["library_id"]


def has(four, *names, **kwargs):
    return [{"library_id": lid(four, n), "status": "available", "call_number": f"FIC {n}", **kwargs} for n in names]


def place(four, *lenders, who="Maple", code=201, **more):
    return call(four.at[who], "post", f"{four.base}/requests", {
        "borrower_id": lid(four, who), "title": "The Overstory", "author": "Powers, Richard",
        "lenders": has(four, *lenders), "patron_name": "Ada Reader", "patron_email": "ada@example.org",
        "patron_barcode": "29999", "staff_note": "Ada likes trees", **more}, code)


def act(four, who, request, action, code=200, **body):
    client = who if not isinstance(who, str) else four.at[who]
    return call(client, "post", f"{four.base}/requests/{request['request_id']}/{action}", body, code)


def look(four, who, request, status=200):
    client = who if not isinstance(who, str) else four.at[who]
    return call(client, "get", f"{four.base}/requests/{request['request_id']}", status=status)


def listed(four, who, side, **params):
    from urllib.parse import urlencode

    client = who if not isinstance(who, str) else four.at[who]
    return call(client, "get", f"{four.base}/requests?{urlencode({'side': side, **params})}")["items"]


def lender(request):
    return (request["lender"] or {}).get("code")


def tell_time(monkeypatch, day: date, hour: int = 15):
    """Move the library's clock to a day."""
    at = datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)
    monkeypatch.setattr(library_time, "today", lambda db, org_id: day)
    monkeypatch.setattr(library_time, "now", lambda: at)


def hourly(four):
    out = ill_requests.run_scheduled(four.db)
    four.db.expire_all()
    return out


class TestWhoIsAsked:
    def route(self, four, lenders, who="Maple", **more):
        out = call(four.at[who], "post", f"{four.base}/route",
                   {"borrower_id": lid(four, who), "lenders": lenders, **more})
        return [x["code"] for x in out["lenders"]], {x["code"]: x["why"] for x in out["left_out"]}

    def test_not_itself_nor_those_who_cannot(self, four):
        gone = add_library(four, "Gone Library", "GONE")
        call(four.admin, "patch", f"{four.base}/libraries/{gone['library_id']}", {"is_active": False})
        call(four.admin, "patch", f"{four.base}/libraries/{lid(four, 'Elm')}", {"formats_not_lent": ["dvd"]})
        call(four.admin, "put", f"{four.base}/libraries/{lid(four, 'Maple')}/lenders",
             {"preferred": [], "blocked": [lid(four, "Birch")]})
        lenders = [*has(four, "Maple", "Oak", "Elm", "Birch"), {"library_id": gone["library_id"]}]
        assert self.route(four, lenders, format="dvd") == (
            ["OAK"], {"MAPLE": "own", "GONE": "not_lending", "ELM": "format", "BIRCH": "blocked"})
        lenders[1]["status"] = "not_lent"
        assert self.route(four, lenders, format="book") == (
            ["ELM"], {"MAPLE": "own", "GONE": "not_lending", "OAK": "not_lent", "BIRCH": "blocked"})
        call(four.admin, "patch", f"{four.base}/libraries/{lid(four, 'Elm')}", {"lends": False})
        assert self.route(four, lenders)[0] == []

    def test_preferred_then_in_then_open(self, four):
        call(four.admin, "put", f"{four.base}/libraries/{lid(four, 'Maple')}/lenders",
             {"preferred": [lid(four, "Birch"), lid(four, "Elm")], "blocked": []})
        lenders = has(four, "Oak", "Elm", "Birch")
        assert self.route(four, lenders)[0] == ["BIRCH", "ELM", "OAK"]
        # One preferred that doesn't say is still asked before one that isn't.
        lenders[2]["status"] = "unknown"
        assert self.route(four, lenders)[0] == ["BIRCH", "ELM", "OAK"]
        # But not one whose copies are all out, or that is closed a while.
        lenders[2]["status"] = "out"
        call(four.admin, "post", f"{four.base}/libraries/{lid(four, 'Elm')}/closures",
             {"starts_on": "2026-12-08", "ends_on": "2026-12-20"}, 201)
        assert self.route(four, lenders)[0] == ["OAK", "ELM", "BIRCH"]

    def test_one_that_has_it_in_before_one_that_does_not_say(self, four):
        lenders = has(four, "Oak", "Elm")
        lenders[0]["status"] = "unknown"
        assert self.route(four, lenders)[0] == ["ELM", "OAK"]

    def test_the_work_is_spread(self, four):
        assert lender(place(four, "Oak")) == "OAK"
        assert self.route(four, has(four, "Oak", "Elm"))[0] == ["ELM", "OAK"]
        call(four.admin, "patch", f"{four.base}/settings", {"spread_requests": False})
        assert self.route(four, has(four, "Oak", "Elm"))[0] == ["OAK", "ELM"]

    def test_one_with_as_much_as_it_sees_to_comes_after(self, four):
        call(four.admin, "put", f"{four.base}/libraries/{lid(four, 'Maple')}/lenders",
             {"preferred": [lid(four, "Oak")], "blocked": []})
        call(four.admin, "patch", f"{four.base}/libraries/{lid(four, 'Oak')}", {"lend_at_once": 2})
        lenders = has(four, "Oak", "Elm")
        first, second = place(four, "Oak"), place(four, "Oak")
        # Though it is preferred; but not after one whose copies are out.
        assert self.route(four, lenders)[0] == ["ELM", "OAK"]
        assert self.route(four, [lenders[0], {**lenders[1], "status": "out"}])[0] == ["OAK", "ELM"]
        # What it has said it will send is still to see to; what it has sent isn't.
        act(four, "Oak", first, "will_send")
        assert self.route(four, lenders)[0] == ["ELM", "OAK"]
        act(four, "Oak", first, "ship")
        assert self.route(four, lenders)[0] == ["OAK", "ELM"]
        assert lender(second) == "OAK"

    def test_at_most_so_many(self, four):
        call(four.admin, "patch", f"{four.base}/settings", {"max_lenders": 2})
        assert self.route(four, has(four, "Oak", "Elm", "Birch")) == (["OAK", "ELM"], {"BIRCH": "limit"})
        assert len(place(four, "Oak", "Elm", "Birch")["attempts"]) == 2

    def test_in_the_order_someone_put_them_in(self, four):
        call(four.admin, "put", f"{four.base}/libraries/{lid(four, 'Maple')}/lenders",
             {"preferred": [lid(four, "Birch")], "blocked": []})
        made = place(four, "Elm", "Birch", "Oak", keep_order=True)
        assert [a["library"]["code"] for a in made["attempts"]] == ["ELM", "BIRCH", "OAK"]

    def test_a_library_not_in_the_directory(self, four):
        for path, body in (("route", {}), ("requests", {"title": "X"})):
            assert "isn't in the directory" in said(call(four.at["Maple"], "post", f"{four.base}/{path}", {
                "borrower_id": lid(four, "Maple"), "lenders": [{"library_id": str(uuid.uuid4())}], **body}, 422))
        assert listed(four, four.admin, "borrowing", show="all") == []

    def test_preferences(self, four):
        url = f"{four.base}/libraries/{lid(four, 'Maple')}/lenders"
        manager = staff_of(four, four.lib["Maple"], manager=True)
        body = {"preferred": [lid(four, "Oak"), lid(four, "Elm"), lid(four, "Oak")], "blocked": [lid(four, "Birch")]}
        call(manager, "put", url, body)
        found = call(four.at["Maple"], "get", url)
        assert ([x["code"] for x in found["preferred"]], [x["code"] for x in found["blocked"]], found["may_edit"]) == (
            ["OAK", "ELM"], ["BIRCH"], False)
        call(four.at["Maple"], "put", url, body, 403)
        call(four.at["Oak"], "get", url, status=403)
        for bad in ({"preferred": [lid(four, "Oak")], "blocked": [lid(four, "Oak")]},
                    {"preferred": [lid(four, "Maple")], "blocked": []},
                    {"preferred": [], "blocked": [str(uuid.uuid4())]}):
            call(manager, "put", url, bad, 422)
        assert len(call(manager, "get", url)["preferred"]) == 2
        assert call(manager, "put", url, {"preferred": [], "blocked": []})["blocked"] == []


class TestThereAndBack:
    def test_a_loan(self, four):
        made = place(four, "Oak", "Elm", needed_by="2027-01-15", note="Any edition")
        assert (made["number"], made["status"], lender(made), made["respond_by"]) == (1, "asking", "OAK", "2026-12-14")
        assert (made["patron_name"], made["call_number"], made["sides"]) == ("Ada Reader", "FIC Oak", ["borrower"])
        assert made["may"] == ["lenders", "cancel", "receive", "message"]

        seen = look(four, "Oak", made)
        assert seen["may"] == ["will_send", "cannot", "ship", "message"]
        assert (seen["usual_due_on"], seen["note"]) == ("2027-01-06", "Any edition")
        assert act(four, "Oak", made, "will_send")["status"] == "sending"
        sent = act(four, "Oak", made, "ship", item_barcode="3000")
        assert (sent["status"], sent["due_on"], sent["item_barcode"]) == ("shipped", "2027-01-06", "3000")
        assert act(four, "Maple", made, "receive")["status"] == "received"
        got = act(four, "Maple", made, "collect")
        assert got["collected_at"] and got["status"] == "received" and "collect" not in got["may"]
        assert "renewal_asked" in [e["what"] for e in act(four, "Maple", made, "ask_renewal", note="A week?")["events"]]
        assert look(four, "Oak", made)["usual_due_on"] == "2027-01-20"
        assert act(four, "Oak", made, "renew")["due_on"] == "2027-01-20"
        assert "ask_renewal" not in look(four, "Maple", made)["may"]
        assert act(four, "Maple", made, "return")["status"] == "returned"
        done = act(four, "Oak", made, "complete")
        assert (done["status"], bool(done["closed_at"]), done["may"]) == ("done", True, ["undo"])
        assert [e["what"] for e in look(four, "Maple", made)["events"]] == [
            "placed", "asked", "will_send", "shipped", "received", "collected", "renewal_asked", "renewed", "returned",
            "done"]

    def test_numbers_run_on(self, four):
        assert [place(four, "Oak")["number"] for _ in range(3)] == [1, 2, 3]

    def test_the_next_is_asked(self, four):
        made = place(four, "Oak", "Elm", "Birch")
        assert "isn't one of your" in said(act(four, "Elm", made, "cannot", 404))
        act(four, "Oak", made, "cannot", reason="in_use", note="Due in March")
        look(four, "Oak", made, 404)
        assert look(four, "Elm", made)["status"] == "asking"
        act(four, "Elm", made, "will_send")
        # It said it would; now it can't.
        act(four, "Elm", made, "cannot", reason="poor_condition")
        act(four, "Birch", made, "cannot")
        now = look(four, "Maple", made)
        assert (now["status"], now["lender"], now["may"]) == ("unfilled", None, ["lenders", "cancel"])
        assert [(a["library"]["code"], a["status"], a["reason"], a["note"]) for a in now["attempts"]] == [
            ("OAK", "no", "in_use", "Due in March"), ("ELM", "no", "poor_condition", None),
            ("BIRCH", "no", "other", None)]

    def test_nobody_to_ask(self, four):
        assert place(four)["status"] == "unfilled"

    def test_others_asked_or_the_same_again(self, four):
        made = place(four, "Oak")
        act(four, "Oak", made, "cannot", reason="in_use")
        again = act(four, "Maple", made, "lenders", lenders=has(four, "Elm", "Oak"), keep_order=True)
        assert (again["status"], lender(again)) == ("asking", "ELM")
        assert [(a["library"]["code"], a["status"]) for a in again["attempts"]] == [("ELM", "asked"), ("OAK", "queued")]
        act(four, "Elm", made, "cannot")
        assert lender(look(four, "Maple", made)) == "OAK"
        act(four, "Oak", made, "ship")

    def test_whom_to_ask_next_changed_while_one_is_being(self, four):
        made = place(four, "Oak", "Elm")
        now = act(four, "Maple", made, "lenders", lenders=has(four, "Oak", "Birch"))
        assert [(a["library"]["code"], a["status"]) for a in now["attempts"]] == [("OAK", "asked"), ("BIRCH", "queued")]
        assert lender(now) == "OAK"
        now = act(four, "Maple", made, "lenders", lenders=[])
        assert [a["library"]["code"] for a in now["attempts"]] == ["OAK"]
        call(four.at["Maple"], "post", f"{four.base}/requests/{made['request_id']}/lenders", {}, 422)

    def test_cancelled(self, four):
        made = place(four, "Oak", "Elm")
        act(four, "Maple", made, "cancel", note="Found a copy")
        seen = look(four, "Oak", made)
        assert (seen["status"], seen["may"]) == ("cancelled", [])
        sent = place(four, "Oak")
        act(four, "Oak", sent, "ship")
        assert "on its way" in said(act(four, "Maple", sent, "cancel", 409))

    def test_lost(self, four):
        made = place(four, "Oak")
        act(four, "Oak", made, "ship")
        act(four, "Maple", made, "lost", note="Never came")
        assert look(four, "Oak", made)["status"] == "lost"
        act(four, "Oak", made, "undo")
        assert look(four, "Maple", made)["status"] == "shipped"

    def test_each_step_is_one_librarys(self, four):
        made = place(four, "Oak")
        for action in ("will_send", "cannot", "ship", "renew", "complete"):
            act(four, "Maple", made, action, 403)
        for action in ("approve", "lenders", "cancel", "receive", "return", "collect"):
            act(four, "Oak", made, action, 403, **({"lenders": []} if action == "lenders" else {}))
        for action in ("return", "collect", "ask_renewal", "approve", "undo"):
            act(four, "Maple", made, action, 409)
        act(four, "Maple", made, "burn", 422)
        viewer = staff_of(four, four.lib["Maple"], keys=("ill.view",))
        look(four, viewer, made)
        act(four, viewer, made, "cancel", 403)

    def test_what_someone_saw_must_still_be_so(self, four):
        made = place(four, "Oak", "Elm")
        seen = look(four, four.admin, made)
        act(four, "Oak", made, "cannot")
        # Whoever runs it all, with the old page open, would refuse for Elm.
        assert "changed since" in said(act(four, four.admin, made, "cannot", 409, status="asking",
                                           lender_id=seen["lender"]["library_id"]))
        act(four, four.admin, made, "cannot", status="asking", lender_id=lid(four, "Elm"))

    def test_undone(self, four):
        made = place(four, "Oak")
        act(four, "Oak", made, "ship")
        act(four, "Maple", made, "undo", 403)
        back = act(four, "Oak", made, "undo")
        assert (back["status"], back["shipped_at"], back["due_on"]) == ("asking", None, None)
        assert "undo" not in back["may"]
        act(four, "Oak", made, "ship")
        act(four, "Maple", made, "receive")
        act(four, "Maple", made, "return")
        for status in ("received",):
            assert act(four, "Maple", made, "undo")["status"] == status
        act(four, "Oak", made, "complete")
        assert act(four, "Oak", made, "undo")["status"] == "received"

    def test_sent_without_saying_so(self, four):
        made = place(four, "Oak", "Elm")
        got = act(four, "Maple", made, "receive")
        assert (got["status"], got["due_on"], got["attempts"][0]["status"]) == ("received", "2027-01-06", "yes")

    def test_how_long_for(self, four):
        call(four.admin, "patch", f"{four.base}/libraries/{lid(four, 'Oak')}", {"loan_days": 10})
        made = place(four, "Oak")
        assert act(four, "Oak", made, "ship")["due_on"] == "2026-12-19"
        act(four, "Oak", made, "undo")
        act(four, "Oak", made, "ship", 422, due_on="2026-12-01")
        assert act(four, "Oak", made, "ship", due_on="2026-12-30")["due_on"] == "2026-12-30"

    def test_renewals_refused_and_run_out(self, four):
        made = place(four, "Oak")
        act(four, "Oak", made, "ship")
        act(four, "Maple", made, "receive")
        act(four, "Oak", made, "renew", 409)
        act(four, "Maple", made, "ask_renewal")
        assert "already" in said(act(four, "Maple", made, "ask_renewal", 409))
        assert act(four, "Oak", made, "refuse_renewal", note="Someone else wants it")["renewal"] == "no"
        act(four, "Maple", made, "ask_renewal")
        act(four, "Oak", made, "renew", due_on="2027-02-01")
        assert "as often as" in said(act(four, "Maple", made, "ask_renewal", 409))
        call(four.admin, "patch", f"{four.base}/settings", {"max_renewals": 2})
        act(four, "Maple", made, "ask_renewal")
        assert act(four, "Maple", made, "return")["renewal"] is None

    def test_renewed_as_the_lender_says(self, four):
        url = f"{four.base}/libraries/{lid(four, 'Oak')}"
        call(four.admin, "patch", url, {"max_renewals": 0, "renewal_days": 5})
        made = place(four, "Oak")
        act(four, "Oak", made, "ship", due_on="2026-12-30")
        act(four, "Maple", made, "receive")
        assert "as often as" in said(act(four, "Maple", made, "ask_renewal", 409))
        call(four.admin, "patch", url, {"max_renewals": 2})
        for due in ("2027-01-04", "2027-01-09"):
            act(four, "Maple", made, "ask_renewal")
            assert look(four, "Oak", made)["usual_due_on"] == due
            assert act(four, "Oak", made, "renew")["due_on"] == due
        assert "ask_renewal" not in look(four, "Maple", made)["may"]

    def test_changed(self, four):
        made = place(four, "Oak")
        url = f"{four.base}/requests/{made['request_id']}"
        now = call(four.at["Maple"], "patch", url, {"patron_phone": "555 0100", "needed_by": "2027-03-01", "staff_note": ""})
        assert (now["patron_phone"], now["needed_by"], now["staff_note"], now["patron_name"]) == (
            "555 0100", "2027-03-01", None, "Ada Reader")
        # The history says what changed, never to what.
        assert [e["detail"] for e in now["events"] if e["what"] == "changed"] == [
            {"fields": ["needed_by", "patron_phone", "staff_note"]}]
        assert "555 0100" not in said(now["events"])
        call(four.at["Oak"], "patch", url, {"note": "x"}, 403)
        call(four.at["Maple"], "patch", url, {"due_on": "2027-03-01"}, 403)
        call(four.at["Oak"], "patch", url, {"due_on": "2027-03-01"}, 422)
        act(four, "Oak", made, "ship")
        assert call(four.at["Oak"], "patch", url, {"due_on": "2027-03-01", "item_barcode": "77"})["due_on"] == "2027-03-01"
        call(four.at["Maple"], "patch", url, {"needed_by": "2026-01-01"}, 422)
        # A day that has passed since stays as it was.
        act(four, "Oak", made, "complete")
        call(four.at["Maple"], "patch", url, {"note": "x"}, 409)

    @pytest.mark.parametrize("body, what", [
        ({"title": "  "}, "title"), ({"format": "ebook"}, "send each other"), ({"format": "scroll"}, "send each other"),
        ({"needed_by": "2026-12-01"}, "has passed"), ({"patron_email": "ada"}, "email"), ({"status": "done"}, "status"),
    ])
    def test_refused(self, four, body, what):
        assert what in said(place(four, "Oak", code=422, **body))

    def test_for_a_library_that_borrows_and_is_theirs(self, four):
        call(four.at["Maple"], "post", f"{four.base}/requests", {"borrower_id": lid(four, "Oak"), "title": "X"}, 403)
        call(four.at["Maple"], "post", f"{four.base}/requests", {"borrower_id": str(uuid.uuid4()), "title": "X"}, 404)
        call(four.admin, "patch", f"{four.base}/libraries/{lid(four, 'Maple')}", {"borrows": False})
        assert "doesn't borrow" in said(place(four, "Oak", code=409))
        viewer = staff_of(four, four.lib["Elm"], keys=("ill.view",))
        call(viewer, "post", f"{four.base}/requests", {"borrower_id": lid(four, "Elm"), "title": "X"}, 403)

    def test_a_library_with_requests_is_kept(self, four):
        place(four, "Oak", "Elm")
        for name in ("Maple", "Oak", "Elm"):
            assert "out of the group" in said(
                call(four.admin, "delete", f"{four.base}/libraries/{lid(four, name)}", status=409))
        call(four.admin, "delete", f"{four.base}/libraries/{lid(four, 'Birch')}")


class TestTime:
    def test_one_that_does_not_say(self, four, monkeypatch):
        made = place(four, "Oak", "Elm")
        tell_time(monkeypatch, date(2026, 12, 14))
        assert hourly(four)["expired"] == 0
        tell_time(monkeypatch, date(2026, 12, 15))
        assert hourly(four) == {"expired": 1, "asked": 0, "forgotten": 0, "emailed": 0, "reminded": 0, "told": 0,
                                "seen": 0, "failed": 0}
        now = look(four, "Maple", made)
        assert (lender(now), now["respond_by"], now["attempts"][0]["status"]) == ("ELM", "2026-12-18", "expired")
        assert hourly(four)["expired"] == 0
        tell_time(monkeypatch, date(2026, 12, 21))
        hourly(four)
        assert look(four, "Maple", made)["status"] == "unfilled"

    def test_days_it_is_open_to_answer(self, four):
        call(four.admin, "patch", f"{four.base}/libraries/{lid(four, 'Oak')}", {"hours": {"tue": "9-5", "sat": "9-1"}})
        call(four.admin, "post", f"{four.base}/libraries/{lid(four, 'Oak')}/closures", {"starts_on": "2026-12-15"}, 201)
        # Saturday the 12th, (Tuesday the 15th it's closed), Saturday, Tuesday.
        assert place(four, "Oak")["respond_by"] == "2026-12-22"

    def test_one_that_is_closed_is_asked_when_it_opens(self, four, monkeypatch):
        call(four.admin, "post", f"{four.base}/libraries/{lid(four, 'Oak')}/closures",
             {"starts_on": "2026-12-05", "ends_on": "2026-12-20"}, 201)
        made = place(four, "Oak", "Elm")
        assert lender(made) == "ELM"
        act(four, "Elm", made, "cannot")
        now = look(four, "Maple", made)
        assert (now["status"], now["lender"]) == ("asking", None)
        assert [e["what"] for e in now["events"]].count("waiting") == 1
        assert hourly(four)["asked"] == 0
        tell_time(monkeypatch, date(2026, 12, 21))
        assert hourly(four)["asked"] == 1
        now = look(four, "Maple", made)
        assert (lender(now), [e["what"] for e in now["events"]].count("waiting")) == ("OAK", 1)

    def test_closed_for_a_day_is_asked_anyway(self, four):
        call(four.admin, "post", f"{four.base}/libraries/{lid(four, 'Oak')}/closures", {"starts_on": "2026-12-09"}, 201)
        assert lender(place(four, "Oak")) == "OAK"

    def test_one_that_has_left_is_passed_over(self, four):
        made = place(four, "Oak", "Elm", "Birch")
        call(four.admin, "patch", f"{four.base}/libraries/{lid(four, 'Elm')}", {"lends": False})
        act(four, "Oak", made, "cannot")
        assert lender(look(four, "Maple", made)) == "BIRCH"

    def test_too_late_to_ask_another(self, four, monkeypatch):
        # Placed on TODAY: what is done later must come after it, whenever the test runs.
        tell_time(monkeypatch, TODAY)
        made = place(four, "Oak", "Elm", needed_by="2026-12-12")
        tell_time(monkeypatch, date(2026, 12, 13))
        act(four, "Oak", made, "cannot")
        now = look(four, "Maple", made)
        assert (now["status"], now["events"][-1]["detail"]) == ("unfilled", {"why": "too_late"})
        call(four.at["Maple"], "patch", f"{four.base}/requests/{made['request_id']}", {"needed_by": None})
        assert lender(act(four, "Maple", made, "lenders", lenders=has(four, "Elm"))) == "ELM"

    def test_who_it_was_for_is_forgotten(self, four, monkeypatch):
        made, open_ = place(four, "Oak"), place(four, "Oak")
        tell_time(monkeypatch, TODAY)
        act(four, "Maple", made, "cancel")
        tell_time(monkeypatch, TODAY + timedelta(days=29))
        assert hourly(four)["forgotten"] == 0
        tell_time(monkeypatch, TODAY + timedelta(days=31))
        assert hourly(four)["forgotten"] == 1
        gone, kept = look(four, "Maple", made), look(four, "Maple", open_)
        assert [gone[k] for k in ("patron_name", "patron_email", "patron_barcode", "staff_note")] == [None] * 4
        assert (gone["title"], kept["patron_name"]) == ("The Overstory", "Ada Reader")

    def test_an_organization_that_fails_does_not_stop_the_rest(self, four, monkeypatch):
        place(four, "Oak", "Elm")

        def broken(db, org_id):
            raise RuntimeError("no")

        monkeypatch.setattr(ill_requests, "forget_patrons", broken)
        tell_time(monkeypatch, date(2026, 12, 16))
        assert hourly(four) == {"expired": 1, "asked": 0, "forgotten": 0, "emailed": 0, "reminded": 0, "told": 0,
                                "seen": 0, "failed": 1}

    def test_the_task_is_on_the_schedule(self):
        from app.celery_app import celery_app
        from app.tasks import ill as tasks

        assert tasks.see_to_ill_requests_task.name in {x["task"] for x in celery_app.conf.beat_schedule.values()}
        assert "app.tasks.ill" in celery_app.conf.include


class TestWhoSees:
    def test_the_lender_never_learns_who_it_is_for(self, four):
        made = place(four, "Oak", "Elm", note="Large type if you have it")
        call(four.at["Maple"], "patch", f"{four.base}/requests/{made['request_id']}", {"patron_phone": "555 0199"})
        for step in (None, "will_send", "ship"):
            if step:
                act(four, "Oak", made, step)
            seen = look(four, "Oak", made)
            rows = listed(four, "Oak", "lending")
            told = without_ids_and_times(said(seen) + said(rows))
            for secret in ("Ada", "29999", "555 0199", "likes trees", "ELM", "Elm"):
                assert secret not in told
            assert seen["note"] == "Large type if you have it"
            assert [seen["sees_reader"], *(r["sees_reader"] for r in rows)] == [False, False]
        assert listed(four, "Oak", "lending", q="Ada") == []
        assert listed(four, "Oak", "lending", q="29999") == []
        assert all(secret not in without_ids_and_times(m.text + m.html + m.subject) for m in four.mail
                   for secret in ("Ada", "29999", "ada@", "likes trees"))

    def test_nor_what_was_said_to_another(self, four):
        made = place(four, "Oak", "Elm")
        act(four, "Maple", made, "message", note="Hello Oak")
        act(four, "Oak", made, "message", note="Sorry")
        act(four, "Oak", made, "cannot")
        seen = look(four, "Elm", made)
        assert (seen["messages"], [e["what"] for e in seen["events"]], len(seen["attempts"])) == ([], ["asked"], 1)
        assert [m["body"] for m in look(four, "Maple", made)["messages"]] == ["Hello Oak", "Sorry"]

    def test_only_its_libraries(self, four):
        made = place(four, "Oak")
        nobody, _ = person(four, ["ill.view", "ill.request"])
        for who in ("Elm", nobody):
            look(four, who, made, 404)
            act(four, who, made, "message", 404, note="x")
            for side in ("borrowing", "lending"):
                assert listed(four, who, side, show="all") == []
            call(four.at["Elm"] if who == "Elm" else who, "patch", f"{four.base}/requests/{made['request_id']}", {}, 404)
        call(four.at["Elm"], "get", f"{four.base}/requests?side=lending&library={lid(four, 'Oak')}", status=403)
        outsider, _ = person(four, ["connectors.view"])
        call(outsider, "get", f"{four.base}/requests?side=lending", status=403)
        call(outsider, "get", f"{four.base}/requests/{made['request_id']}", status=403)

    def test_who_runs_it_sees_and_may_do_everything(self, four):
        made = place(four, "Oak")
        seen = look(four, four.admin, made)
        assert seen["sides"] == ["borrower", "lender"]
        assert {"cancel", "ship", "message"} <= set(seen["may"])
        assert [r["number"] for r in listed(four, four.admin, "lending")] == [1]

    def test_but_not_who_it_is_for(self, four):
        made = place(four, "Oak", note="Large type if you have it", needed_by="2027-02-01")
        url = f"{four.base}/requests/{made['request_id']}"
        call(four.at["Maple"], "patch", url, {"patron_phone": "555 0199"})
        runs_it, _ = person(four, ["ill.view", "ill.request", "ill.manage"])
        for who, needed in ((four.admin, "2027-03-01"), (runs_it, "2027-03-02")):
            seen = look(four, who, made)
            assert (seen["sides"], seen["sees_reader"]) == (["borrower", "lender"], False)
            assert {name: seen[name] for name in ill_requests.READER_FIELDS} == dict.fromkeys(ill_requests.READER_FIELDS)
            [row] = listed(four, who, "borrowing")
            assert (row["patron_name"], row["sees_reader"]) == (None, False)
            told = without_ids_and_times(said(seen) + said(row))
            for secret in ("Ada", "29999", "ada@", "555 0199", "likes trees"):
                assert secret not in told
            # The rest is as the library sees it, and theirs to do.
            assert (seen["note"], seen["placed_by"], bool(seen["needed_by"])) == ("Large type if you have it", "staff", True)
            assert {"cancel", "ship", "message"} <= set(seen["may"])
            # They can't find it by who it is for: only by what it is.
            for q in ("Ada", "29999"):
                assert listed(four, who, "borrowing", q=q) == [], q
            assert [r["number"] for r in listed(four, who, "borrowing", q="Overstory")] == [1]
            # Nor change who it is for, even to nothing; what else the library may, they may.
            for body in ({"patron_name": "Bo"}, {"patron_name": None}, {"staff_note": "x"}, {"patron_barcode": ""},
                         {"patron_email": "bo@example.org", "needed_by": needed}):
                assert "Only the staff of the library borrowing it" in said(call(who, "patch", url, body, 403)), body
            changed = call(who, "patch", url, {"needed_by": needed})
            assert (changed["needed_by"], changed["patron_name"], changed["sees_reader"]) == (needed, None, False)
        seen = look(four, "Maple", made)
        assert [seen[name] for name in (*ill_requests.READER_FIELDS, "sees_reader")] == [
            "Ada Reader", "29999", "ada@example.org", "555 0199", "Ada likes trees", True]
        assert [r["patron_name"] for r in listed(four, "Maple", "borrowing", q="29999")] == ["Ada Reader"]

    def test_who_runs_it_says_who_it_is_for_and_is_not_told_again(self, four):
        made = call(four.admin, "post", f"{four.base}/requests", {
            "borrower_id": lid(four, "Maple"), "title": "Barkskins", "lenders": has(four, "Oak"),
            "patron_name": "Bo Reader", "patron_barcode": "31111", "staff_note": "Bo asked twice"}, 201)
        assert (made["sees_reader"], made["patron_name"], made["patron_barcode"], made["staff_note"]) == (
            False, None, None, None)
        assert "31111" not in without_ids_and_times(said(made)) and "Bo Reader" not in said(made)
        seen = look(four, "Maple", made)
        assert (seen["patron_name"], seen["patron_barcode"], seen["staff_note"]) == ("Bo Reader", "31111", "Bo asked twice")

    def test_who_runs_it_and_works_there_sees_who_it_is_for_there(self, four):
        made = place(four, "Oak")
        theirs = place(four, "Elm", who="Oak", title="Barkskins")
        both = staff_of(four, four.lib["Maple"], keys=("ill.view", "ill.request", "ill.manage"))
        seen = look(four, both, made)
        assert [seen[name] for name in (*ill_requests.READER_FIELDS, "sees_reader")] == [
            "Ada Reader", "29999", "ada@example.org", None, "Ada likes trees", True]
        url = f"{four.base}/requests/{made['request_id']}"
        assert call(both, "patch", url, {"patron_phone": "555 0100"})["patron_phone"] == "555 0100"
        # Not at the other library, whose requests they still see and see to.
        other = look(four, both, theirs)
        assert (other["sees_reader"], other["patron_name"], other["staff_note"]) == (False, None, None)
        assert "cancel" in other["may"]
        assert [(r["title"], r["patron_name"]) for r in listed(four, both, "borrowing", q="Ada")] == [
            ("The Overstory", "Ada Reader")]
        assert [(r["title"], r["sees_reader"]) for r in listed(four, both, "borrowing")] == [
            ("Barkskins", False), ("The Overstory", True)]
        call(both, "patch", f"{four.base}/requests/{theirs['request_id']}", {"patron_name": "Bo"}, 403)

    def test_listed_and_counted(self, four):
        a, b, c = place(four, "Oak"), place(four, "Oak", title="Barkskins"), place(four, title="Nowhere")
        act(four, "Oak", a, "ship")
        call(four.at["Maple"], "patch", f"{four.base}/requests/{b['request_id']}", {"patron_name": "Bo"})
        assert [r["title"] for r in listed(four, "Maple", "borrowing")] == ["Nowhere", "Barkskins", "The Overstory"]
        assert [r["title"] for r in listed(four, "Maple", "borrowing", show="todo")] == ["Nowhere"]
        assert [r["title"] for r in listed(four, "Oak", "lending", show="todo")] == ["Barkskins"]
        # Among the rest, those are marked.
        for who, side, mine in (("Maple", "borrowing", "borrower"), ("Oak", "lending", "lender")):
            assert [r["title"] for r in listed(four, who, side, show="all") if mine in r["to_do"]] == [
                r["title"] for r in listed(four, who, side, show="todo")]
        assert [r["title"] for r in listed(four, "Maple", "borrowing", status="shipped")] == ["The Overstory"]
        for q, found in (("bark", ["Barkskins"]), ("Bo", ["Barkskins"]), ("1", ["The Overstory"]),
                         ("ILL-2", ["Barkskins"]), ("ill 3", ["Nowhere"]), ("100%", []), ("_", [])):
            assert [r["title"] for r in listed(four, "Maple", "borrowing", q=q)] == found, q
        act(four, "Maple", c, "cancel")
        assert [r["title"] for r in listed(four, "Maple", "borrowing", show="closed")] == ["Nowhere"]
        assert len(listed(four, "Maple", "borrowing", show="all", limit=2)) == 2
        assert call(four.at["Maple"], "get", f"{four.base}/requests/counts") == {
            "borrowing": {"todo": 0, "by_status": {"asking": 1, "shipped": 1, "cancelled": 1}},
            "lending": {"todo": 0, "by_status": {}}}
        assert call(four.at["Oak"], "get", f"{four.base}/requests/counts?library={lid(four, 'Oak')}")["lending"] == {
            "todo": 1, "by_status": {"asking": 1, "shipped": 1}}

    def test_overdue_and_soon_to_be(self, four, monkeypatch):
        made = place(four, "Oak")
        act(four, "Oak", made, "ship", due_on="2026-12-20")
        act(four, "Maple", made, "receive")
        assert listed(four, "Maple", "borrowing", show="todo") == []
        tell_time(monkeypatch, date(2026, 12, 18))
        assert [r["overdue"] for r in listed(four, "Maple", "borrowing", show="todo")] == [False]
        tell_time(monkeypatch, date(2026, 12, 21))
        assert [r["overdue"] for r in listed(four, "Oak", "lending")] == [True]

    def test_messages_read_and_not(self, four):
        made = place(four, "Oak")
        act(four, "Oak", made, "message", note="Is paperback all right?")
        assert [r["unread"] for r in listed(four, "Maple", "borrowing", show="todo")] == [True]
        assert [r["unread"] for r in listed(four, "Oak", "lending")] == [False]
        # Whoever runs it all looking doesn't count.
        call(four.admin, "post", f"{four.base}/requests/{made['request_id']}/read")
        assert look(four, "Maple", made)["unread"] is True
        call(four.at["Maple"], "post", f"{four.base}/requests/{made['request_id']}/read")
        assert listed(four, "Maple", "borrowing", show="todo") == []
        act(four, "Maple", made, "message", note="Yes")
        assert look(four, "Oak", made)["unread"] is True
        act(four, four.admin, made, "message", note="Keep it up")
        seen = look(four, "Maple", made)
        assert [(m["side"], m["library"], m["body"]) for m in seen["messages"]] == [
            ("lender", "Oak Library", "Is paperback all right?"), ("borrower", "Maple Library", "Yes"),
            (None, None, "Keep it up")]
        assert seen["unread"] is True
        # Each library's own people are named to it, not the other's.
        assert [bool(m["who"]) for m in seen["messages"]] == [False, True, False]
        act(four, "Maple", made, "message", 422, note="  ")

    def test_another_organization(self, four, db_session):
        made = place(four, "Oak")
        from app.models import Organization

        other = Organization(name="Other", slug="other-ill-requests", status="active")
        db_session.add(other)
        db_session.commit()
        base = f"/api/organizations/{other.organization_id}/ill"
        for url in (f"{base}/requests/{made['request_id']}", f"{base}/requests?side=lending", f"{base}/settings"):
            assert four.at["Maple"].get(url).status_code in (403, 404)


class TestEmail:
    def told(self, four):
        # What readers are told is in test_ill_readers.py.
        out = [(m.to.split("@")[1].split(".")[0], m.subject.split(" (")[0]) for m in four.mail if m.to.startswith("loans@")]
        four.mail.clear()
        return out

    def test_the_right_library_is_told(self, four):
        made = place(four, "Oak", "Elm")
        assert self.told(four) == [("oak", "Can you lend “The Overstory”?")]
        act(four, "Oak", made, "cannot")
        assert self.told(four) == [("elm", "Can you lend “The Overstory”?")]
        act(four, "Elm", made, "cannot")
        assert self.told(four) == [("maple", "Nobody could lend “The Overstory”")]
        act(four, "Maple", made, "lenders", lenders=has(four, "Birch"))
        act(four, "Birch", made, "message", note="Which edition?")
        act(four, "Birch", made, "ship", note="Mind the spine")
        assert self.told(four) == [("birch", "Can you lend “The Overstory”?"),
                                   ("maple", "A message about “The Overstory”"), ("maple", "On its way: “The Overstory”")]
        act(four, "Maple", made, "receive")
        act(four, "Maple", made, "ask_renewal")
        act(four, "Birch", made, "refuse_renewal")
        act(four, "Maple", made, "ask_renewal")
        act(four, "Birch", made, "renew")
        act(four, "Maple", made, "lost")
        assert self.told(four) == [
            ("birch", "Can Maple Library keep “The Overstory” for longer?"), ("maple", "Not renewed: “The Overstory”"),
            ("birch", "Can Maple Library keep “The Overstory” for longer?"), ("maple", "Renewed: “The Overstory”"),
            ("birch", "Lost: “The Overstory”")]
        other = place(four, "Oak")
        act(four, "Maple", other, "cancel")
        act_by = place(four, "Oak")
        act(four, four.admin, act_by, "message", note="Both of you")
        assert self.told(four) == [
            ("oak", "Can you lend “The Overstory”?"), ("oak", "No longer wanted: “The Overstory”"),
            ("oak", "Can you lend “The Overstory”?"), ("oak", "A message about “The Overstory”"),
            ("maple", "A message about “The Overstory”")]

    def test_what_it_says(self, four):
        made = place(four, "Oak", title="Trees & <b>shrubs</b>", note="Any\nedition <i>", needed_by="2027-01-15")
        (m,) = four.mail
        assert (m.to, m.reply_to) == ("loans@oak.example.org", "loans@maple.example.org")
        assert m.subject == "Can you lend “Trees & <b>shrubs</b>”? (interlibrary loan 1)"
        assert "Maple Library would like to borrow “Trees & <b>shrubs</b>” (Powers, Richard). " \
               "It is needed by Friday, January 15, 2027." in m.text
        assert "by Monday, December 14, 2026" in m.text and "> Any\n> edition <i>" in m.text
        assert f"/organizations/{four.org.organization_id}/library/ill/requests/{made['request_id']}" in m.text
        assert "<b>shrubs" not in m.html and "Any<br>edition &lt;i&gt;" in m.html

    def test_only_those_that_want_it(self, four, monkeypatch):
        url = f"{four.base}/libraries/{lid(four, 'Oak')}"
        manager = staff_of(four, four.lib["Oak"], manager=True)
        assert call(manager, "patch", url, {"notify": "never"})["notify"] == "never"
        place(four, "Oak")
        assert call(manager, "patch", url, {"notify": "daily"})["notify"] == "daily"
        place(four, "Oak")
        call(manager, "patch", url, {"notify": "hourly"}, 422)
        assert call(manager, "patch", url, {"notify": None})["notify"] == "daily"
        assert four.mail == []
        tell_time(monkeypatch, TODAY, hour=5)
        assert hourly(four)["emailed"] == 0
        tell_time(monkeypatch, TODAY, hour=12)
        assert hourly(four)["emailed"] == 1
        (m,) = four.mail
        assert (m.to, m.subject) == ("loans@oak.example.org", "2 interlibrary loans for Oak Library to see to")
        assert hourly(four)["emailed"] == 0
        # Not on a day it's closed; nor with nothing to say.
        tell_time(monkeypatch, date(2026, 12, 12), hour=12)
        assert hourly(four)["emailed"] == 0

    def test_not_when_it_could_not_be_done(self, four):
        made = place(four, "Oak")
        four.mail.clear()
        act(four, "Maple", made, "ask_renewal", 409)
        act(four, "Oak", made, "ship", 422, due_on="2020-01-01")
        assert four.mail == []

    def test_a_failure_to_send_is_not_anyones_problem(self, ill, monkeypatch):
        from app.services import email_service

        class Broken:
            def send_email(self, **kwargs):
                raise RuntimeError("no")

        monkeypatch.setattr(email_service, "get_email_service", Broken)
        maple = add_library(ill)
        oak = add_library(ill, "Oak", "OAK", email="oak@example.org")
        made = call(ill.admin, "post", f"{ill.base}/requests", {
            "borrower_id": maple["library_id"], "title": "X", "lenders": [{"library_id": oak["library_id"]}]}, 201)
        assert made["status"] == "asking"


class TestSettings:
    def test_seen_by_all_and_changed_by_those_who_run_it(self, four):
        from app.models import Organization

        url = f"{four.base}/settings"
        slug = four.db.query(Organization.slug).filter_by(organization_id=four.org.organization_id).scalar()
        assert call(four.at["Maple"], "get", url) == {
            "respond_days": 3, "outside_days": 10, "loan_days": 28, "renewal_days": 14, "max_renewals": 1, "max_lenders": 10,
            "spread_requests": True, "editions_apart": False, "forget_patron_days": 30, "reader_pages": False, "reader_requests": "review",
            "reader_limit": 10, "reader_note": None, "email_readers": True,
            "reader_address": f"{get_settings().app_base_url}/borrow/{slug}"}
        call(four.at["Maple"], "patch", url, {"loan_days": 5}, 403)
        assert call(four.admin, "patch", url, {"loan_days": 21, "respond_days": None})["loan_days"] == 21
        assert call(four.admin, "get", url)["respond_days"] == 3
        assert call(four.admin, "patch", url, {"reader_note": "Ask us"})["reader_note"] == "Ask us"
        assert call(four.admin, "patch", url, {"reader_note": None})["reader_note"] is None
        for bad in ({"respond_days": 0}, {"max_lenders": 51}, {"next_number": 9}, {"reader_requests": "always"},
                    {"reader_limit": 0}, {"reader_address": "https://example.org"}):
            call(four.admin, "patch", url, bad, 422)
        assert place(four, "Oak")["number"] == 1


def test_off_with_library(four, db_session):
    from tests.conftest import enable_app

    made = place(four, "Oak")
    enable_app(db_session, four.org.organization_id, "library", enabled=False)
    db_session.commit()
    assert four.at["Maple"].get(f"{four.base}/requests/{made['request_id']}").status_code == 403

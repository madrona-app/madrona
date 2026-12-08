"""Reading-room requests (routers/library_requests.py,
services/library_requests.py): a patron asks for a copy, staff fetch it, keep
it at the desk, hand it out and take it back, then return it to the shelf,
with the copy's status following the request and each hand-out kept for the
statistics.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import AuthenticatedClient, enable_app


def _lib(org):
    return f"/api/organizations/{org.organization_id}/library"


def _send(client, method, url, body=None):
    return getattr(client, method)(url, data=json.dumps(body or {}), content_type="application/json")


def _detail(r) -> str:
    return json.dumps(r.get_json())


def _ok(r, status=200):
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


class _Library:
    """A library with shelving locations, records with copies, and patrons,
    made through the API."""

    def __init__(self, client, org):
        self.client, self.org = client, org
        base = _lib(org)
        self.records, self.locations = f"{base}/records", f"{base}/locations"
        self.patrons, self.requests = f"{base}/patrons", f"{base}/requests"

    def location(self, name, parent=None):
        body = {"name": name, **({"parent_id": parent} if parent else {})}
        return _ok(_send(self.client, "post", self.locations, body), 201)["location_id"]

    def copy(self, title, barcode, *, location=None, call_number=None, **item):
        record = _ok(_send(self.client, "post", self.records, {"title": title}), 201)
        rid = record["bib_record_id"]
        holding = _ok(_send(self.client, "post", f"{self.records}/{rid}/holdings", {
            "location_id": location, "call_number": call_number,
        }), 201)
        hid = holding["holding_id"]
        made = _ok(_send(self.client, "post", f"{self.records}/{rid}/holdings/{hid}/items", {
            "barcode": barcode, **item,
        }), 201)
        url = f"{self.records}/{rid}/holdings/{hid}/items/{made['item_id']}"
        return NS(record_id=rid, holding_id=hid, item_id=made["item_id"], barcode=barcode, url=url,
                  record_url=f"{self.records}/{rid}", holding_url=f"{self.records}/{rid}/holdings/{hid}")

    def item(self, copy):
        record = _ok(self.client.get(copy.record_url))
        return next(i for h in record["holdings"] for i in h["items"] if i["item_id"] == copy.item_id)

    def patron(self, family_name, **body):
        return _ok(_send(self.client, "post", self.patrons, {"family_name": family_name, **body}), 201)

    def request(self, patron, copy, **body):
        return _ok(_send(self.client, "post", self.requests, {
            "patron_id": patron["patron_id"], "item_id": copy.item_id, **body,
        }), 201)

    def step(self, request, action, body=None, status=200):
        r = _send(self.client, "post", f"{self.requests}/{request['request_id']}/{action}", body)
        assert r.status_code == status, (action, r.status_code, r.get_json())
        return r.get_json()


@pytest.fixture
def lib(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    return _Library(client, org)


# ============================================================================
# A request's course, and the copy's status
# ============================================================================

class TestCourse:
    def test_fetched_handed_out_taken_back_and_returned_to_the_shelf(self, lib):
        copy = lib.copy("Letters home", "B-1")
        patron = lib.patron("Okafor", given_names="Ada", card_number="R-100")
        placed = _ok(_send(lib.client, "post", lib.requests, {
            "card_number": "r-100", "barcode": "B-1", "notes": " Box 3, folder 2 ",
        }), 201)
        assert (placed["status"], placed["status_label"], placed["notes"]) == ("pending", "To fetch", "Box 3, folder 2")
        assert placed["patron"] == {
            "patron_id": patron["patron_id"], "display_name": "Okafor, Ada", "card_number": "R-100",
            "expires_on": None, "status": "current", "blocked": False,
        }
        assert (placed["item"]["title"], placed["item"]["barcode"], placed["item"]["status"]) == (
            "Letters home", "B-1", "paged",
        )
        assert placed["created_by"] and placed["use_count"] == 0 and placed["uses"] == []
        assert placed["placed_online"] is False
        assert lib.item(copy)["status"] == "paged"

        at_desk = lib.step(placed, "deliver")
        assert (at_desk["status"], at_desk["item"]["status"]) == ("on_hold", "awaiting_pickup")
        assert at_desk["delivered_at"]

        out = lib.step(placed, "issue")
        assert (out["status"], out["item"]["status"], out["use_count"]) == ("in_use", "in_use", 1)
        assert out["in_use_since"] == out["uses"][0]["issued_at"] and out["uses"][0]["returned_at"] is None
        assert out["uses"][0]["issued_by"]

        back = lib.step(placed, "return")
        assert (back["status"], back["item"]["status"], back["in_use_since"]) == ("on_hold", "awaiting_pickup", None)
        assert back["uses"][0]["returned_at"] and back["uses"][0]["returned_by"]

        # After lunch: handed out again, a second use.
        again = lib.step(placed, "issue")
        assert again["use_count"] == 2
        done = lib.step(placed, "complete")
        assert (done["status"], done["status_label"], done["item"]["status"]) == ("completed", "Finished", "available")
        assert done["closed_at"] and done["closed_by"]
        assert all(u["returned_at"] for u in done["uses"]) and len(done["uses"]) == 2
        assert lib.item(copy)["status"] == "available"

    def test_handed_straight_out_then_cancelled_once_taken_back(self, lib):
        copy = lib.copy("Ledger", "B-2")
        request = lib.request(lib.patron("Mendes"), copy)
        out = lib.step(request, "issue")
        assert out["delivered_at"] and out["status"] == "in_use"
        r = lib.step(request, "cancel", {"reason": "Wrong volume"}, status=409)
        assert "take it back before cancelling" in json.dumps(r)
        lib.step(request, "return")
        cancelled = lib.step(request, "cancel", {"reason": " Wrong volume "})
        assert (cancelled["status"], cancelled["cancel_reason"], cancelled["item"]["status"]) == (
            "cancelled", "Wrong volume", "available",
        )
        assert cancelled["use_count"] == 1

    def test_a_copy_not_on_the_shelf_is_marked_missing(self, lib):
        copy = lib.copy("Atlas", "B-3")
        patron = lib.patron("Ng")
        request = lib.request(patron, copy)
        cancelled = lib.step(request, "cancel", {"not_on_shelf": True})
        assert (cancelled["status"], cancelled["item"]["status"]) == ("cancelled", "missing")
        assert lib.item(copy)["status"] == "missing"
        # Only while it was still to be fetched: at the desk it was found.
        other = lib.copy("Gazetteer", "B-4")
        request = lib.request(patron, other)
        lib.step(request, "deliver")
        r = lib.step(request, "cancel", {"not_on_shelf": True}, status=409)
        assert "still to be fetched" in json.dumps(r)
        assert lib.step(request, "cancel")["item"]["status"] == "available"

    def test_steps_out_of_order_are_refused(self, lib):
        request = lib.request(lib.patron("Haddad"), lib.copy("Map", "B-5"))
        assert "hasn't been fetched yet" in json.dumps(lib.step(request, "complete", status=409))
        assert "Only a copy that is in use" in json.dumps(lib.step(request, "return", status=409))
        lib.step(request, "deliver")
        assert "at the desk already" in json.dumps(lib.step(request, "deliver", status=409))
        lib.step(request, "issue")
        assert "with the researcher already" in json.dumps(lib.step(request, "issue", status=409))
        assert "take it back to keep it" in json.dumps(lib.step(request, "deliver", status=409))
        lib.step(request, "complete")
        for action in ("deliver", "issue", "return", "complete", "cancel"):
            assert "finished already" in json.dumps(lib.step(request, action, status=409)), action
        r = _send(lib.client, "patch", f"{lib.requests}/{request['request_id']}", {"notes": "x"})
        assert r.status_code == 409 and "closed" in _detail(r)
        cancelled = lib.request(lib.patron("Ito"), lib.copy("Chart", "B-6"))
        lib.step(cancelled, "cancel")
        assert "was cancelled" in json.dumps(lib.step(cancelled, "issue", status=409))

    def test_change_the_day_and_the_notes(self, lib):
        request = lib.request(lib.patron("Silva"), lib.copy("Diary", "B-7"), needed_on="2027-03-01")
        url = f"{lib.requests}/{request['request_id']}"
        changed = _ok(_send(lib.client, "patch", url, {"notes": "Volume 2 only"}))
        assert (changed["needed_on"], changed["notes"]) == ("2027-03-01", "Volume 2 only")
        changed = _ok(_send(lib.client, "patch", url, {"needed_on": None, "notes": "  "}))
        assert (changed["needed_on"], changed["notes"]) == (None, None)
        assert _send(lib.client, "patch", url, {"status": "completed"}).status_code == 422


# ============================================================================
# What may be requested
# ============================================================================

class TestWhatMayBeRequested:
    def test_the_patron_must_be_registered_now(self, lib):
        lapsed = lib.patron("Brandt", given_names="Eva", registered_on="2020-01-01", expires_on="2021-01-01")
        copy = lib.copy("Census", "B-10")
        r = _send(lib.client, "post", lib.requests, {"patron_id": lapsed["patron_id"], "item_id": copy.item_id})
        assert r.status_code == 409 and "Brandt, Eva\\u2019s registration ended on January 1, 2021" in _detail(r)
        assert lib.item(copy)["status"] == "available"

    def test_a_registration_that_ends_before_the_visit_stops_the_hand_out(self, lib):
        patron = lib.patron("Kowalski", registered_on="2020-01-01", expires_on=str(date.today() + timedelta(days=30)))
        request = lib.request(patron, lib.copy("Minutes", "B-11"))
        lib.step(request, "deliver")
        _ok(_send(lib.client, "patch", f"{lib.patrons}/{patron['patron_id']}", {"expires_on": "2021-06-30"}))
        r = lib.step(request, "issue", status=409)
        assert "renew it before handing the copy out" in json.dumps(r)
        _ok(_send(lib.client, "patch", f"{lib.patrons}/{patron['patron_id']}", {"expires_on": None}))
        assert lib.step(request, "issue")["status"] == "in_use"

    def test_the_copy_must_be_on_the_shelf_and_in_the_collection(self, lib):
        patron = lib.patron("Rossi")
        withdrawn = lib.copy("Old guide", "B-12", withdrawn=True)
        r = _send(lib.client, "post", lib.requests, {"patron_id": patron["patron_id"], "item_id": withdrawn.item_id})
        assert r.status_code == 409 and "withdrawn" in _detail(r)
        missing = lib.copy("Lost atlas", "B-13", status="missing")
        r = _send(lib.client, "post", lib.requests, {"patron_id": patron["patron_id"], "barcode": "B-13"})
        assert r.status_code == 409 and "Missing\\u201d, so it can't be requested now" in _detail(r)
        assert lib.item(missing)["status"] == "missing"

    def test_one_open_request_holds_a_copy(self, lib):
        copy = lib.copy("Score", "B-14")
        first = lib.request(lib.patron("Abe"), copy)
        r = _send(lib.client, "post", lib.requests, {"patron_id": lib.patron("Berg")["patron_id"], "barcode": "B-14"})
        assert r.status_code == 409 and "already requested" in _detail(r)
        lib.step(first, "cancel")
        assert lib.request(lib.patron("Cruz"), copy)["status"] == "pending"

    def test_restricted_and_library_use_only_copies_may_be_requested(self, lib):
        copy = lib.copy("Manuscript", "B-15", restricted=True, not_for_loan=True)
        placed = lib.request(lib.patron("Diaz"), copy)
        assert (placed["item"]["restricted"], placed["item"]["not_for_loan"]) == (True, True)

    def test_naming_the_patron_and_the_copy(self, lib):
        patron = lib.patron("Eze", card_number="C-1")
        copy = lib.copy("Pamphlet", "B-16")
        for body, message in (
            ({"barcode": "B-16"}, "Give the patron or their card number"),
            ({"patron_id": patron["patron_id"], "card_number": "C-1", "barcode": "B-16"}, "Give the patron or"),
            ({"card_number": "C-1"}, "Give the copy or its barcode"),
            ({"card_number": "C-1", "barcode": "B-16", "item_id": copy.item_id}, "Give the copy or"),
        ):
            r = _send(lib.client, "post", lib.requests, body)
            assert r.status_code == 422 and message in _detail(r), body
        for body, message in (
            ({"card_number": "NOPE", "barcode": "B-16"}, "No patron in this library has that card number"),
            ({"card_number": "C-1", "barcode": "b-16"}, "No copy in this library has that barcode"),
            ({"patron_id": str(uuid4()), "barcode": "B-16"}, "Patron not found"),
            ({"card_number": "C-1", "item_id": str(uuid4())}, "Copy not found"),
            ({"patron_id": "not-an-id", "barcode": "B-16"}, "patron_id"),
        ):
            r = _send(lib.client, "post", lib.requests, body)
            assert r.status_code in (400, 422) and message in _detail(r), body

    def test_another_librarys_patrons_copies_and_requests_are_not_found(self, lib, db_session):
        from app.models import (
            BibHolding, BibItem, BibRecord, LibraryPatron, LibraryRequest, Organization,
        )

        other = Organization(name="Elsewhere", slug=f"else-{uuid4().hex[:8]}", status="active", is_demo=False)
        db_session.add(other)
        db_session.flush()
        oid = other.organization_id
        record = BibRecord(organization_id=oid, title="Their book")
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
        db_session.add(holding)
        db_session.flush()
        item = BibItem(organization_id=oid, holding_id=holding.holding_id, barcode="SHARED")
        patron = LibraryPatron(organization_id=oid, family_name="Theirs", card_number="SHARED")
        db_session.add_all([item, patron])
        db_session.flush()
        theirs = LibraryRequest(organization_id=oid, patron_id=patron.patron_id, item_id=item.item_id)
        db_session.add(theirs)
        db_session.commit()

        mine = lib.patron("Mine", card_number="SHARED")
        lib.copy("My book", "SHARED")
        r = _send(lib.client, "post", lib.requests, {"patron_id": str(patron.patron_id), "barcode": "SHARED"})
        assert r.status_code == 400
        r = _send(lib.client, "post", lib.requests, {"card_number": "SHARED", "item_id": str(item.item_id)})
        assert r.status_code == 400
        placed = _ok(_send(lib.client, "post", lib.requests, {"card_number": "shared", "barcode": "SHARED"}), 201)
        assert (placed["patron"]["patron_id"], placed["item"]["title"]) == (mine["patron_id"], "My book")
        url = f"{lib.requests}/{theirs.request_id}"
        assert lib.client.get(url).status_code == 404
        assert _send(lib.client, "patch", url, {"notes": "x"}).status_code == 404
        assert _send(lib.client, "post", f"{url}/cancel").status_code == 404
        assert [r["request_id"] for r in _ok(lib.client.get(lib.requests))["items"]] == [placed["request_id"]]


# ============================================================================
# What an open request holds
# ============================================================================

class TestHeld:
    def test_the_copy_keeps_the_requests_status_and_stays_in_the_collection(self, lib):
        copy = lib.copy("Herbarium notes", "B-20")
        request = lib.request(lib.patron("Fox"), copy)
        r = _send(lib.client, "patch", copy.url, {"status": "available"})
        assert r.status_code == 409 and "its status follows the request" in _detail(r)
        assert _send(lib.client, "patch", copy.url, {"status": "missing"}).status_code == 409
        r = _send(lib.client, "patch", copy.url, {"withdrawn": True})
        assert r.status_code == 409
        # Sending the status back unchanged, and other changes, are fine.
        changed = _ok(_send(lib.client, "patch", copy.url, {
            "status": "paged", "damaged": True, "condition_note": "Spine loose", "copy_number": "c.2",
        }))
        assert (changed["status"], changed["damaged"], changed["copy_number"]) == ("paged", True, "c.2")
        for url, what in ((copy.url, "This copy is requested"), (copy.holding_url, "A copy of this holding"),
                          (copy.record_url, "A copy of this record")):
            r = lib.client.delete(url)
            assert r.status_code == 409 and what in _detail(r), url
        lib.step(request, "cancel")
        assert _ok(_send(lib.client, "patch", copy.url, {"status": "in_processing"}))["status"] == "in_processing"
        assert lib.client.delete(copy.url).status_code == 200

    def test_with_nothing_holding_it_staff_may_move_a_copy_out_of_a_circulation_status(self, lib, db_session):
        from app.models import BibItem

        copy = lib.copy("Migrated as on loan", "B-21")
        # Migrated from another system as on loan: no request holds it.
        db_session.query(BibItem).filter(BibItem.item_id == copy.item_id).update({"status": "checked_out"})
        db_session.commit()
        assert _ok(_send(lib.client, "patch", copy.url, {"status": "available"}))["status"] == "available"

    def test_a_patron_with_open_requests_is_not_deleted_and_past_ones_stay_without_them(self, lib):
        patron = lib.patron("Hale", card_number="H-1")
        copy = lib.copy("Sermons", "B-22")
        request = lib.request(patron, copy)
        r = lib.client.delete(f"{lib.patrons}/{patron['patron_id']}")
        assert r.status_code == 409 and "This patron has 1 open request;" in _detail(r)
        lib.step(request, "issue")
        lib.step(request, "complete")
        _ok(lib.client.delete(f"{lib.patrons}/{patron['patron_id']}"))
        kept = _ok(lib.client.get(f"{lib.requests}/{request['request_id']}"))
        assert kept["patron"] is None and kept["use_count"] == 1 and kept["item"]["barcode"] == "B-22"

    def test_deleting_a_copy_keeps_its_closed_requests(self, lib):
        copy = lib.copy("Broadside", "B-23")
        request = lib.request(lib.patron("Iqbal"), copy)
        lib.step(request, "issue")
        lib.step(request, "complete")
        _ok(lib.client.delete(copy.record_url))
        kept = _ok(lib.client.get(f"{lib.requests}/{request['request_id']}"))
        assert kept["item"] is None and kept["patron"]["display_name"] == "Iqbal" and kept["use_count"] == 1


# ============================================================================
# Lists
# ============================================================================

@pytest.fixture
def desk(lib):
    """Requests in every state, oldest first."""
    stacks = lib.location("Stacks")
    ada = lib.patron("Okafor", given_names="Ada", card_number="R-1")
    ben = lib.patron("Lund", given_names="Ben", card_number="R-2")
    copies = [lib.copy(title, f"D-{n}", location=stacks, call_number=f"A{n}")
              for n, title in enumerate(["Herbal", "Bestiary", "Psalter", "Missal", "Atlas"])]
    pending = lib.request(ada, copies[0])
    on_hold = lib.request(ben, copies[1])
    lib.step(on_hold, "deliver")
    in_use = lib.request(ada, copies[2])
    lib.step(in_use, "issue")
    completed = lib.request(ben, copies[3])
    lib.step(completed, "issue")
    lib.step(completed, "complete")
    cancelled = lib.request(ada, copies[4])
    lib.step(cancelled, "cancel")
    return NS(lib=lib, ada=ada, ben=ben, copies=copies, pending=pending, on_hold=on_hold, in_use=in_use,
              completed=completed, cancelled=cancelled)


def _titles(lib, query=""):
    got = _ok(lib.client.get(f"{lib.requests}{query}"))
    return [r["item"]["title"] for r in got["items"]], got["total"]


class TestLists:
    def test_by_status(self, desk):
        lib = desk.lib
        assert _titles(lib, "?status=open") == (["Herbal", "Bestiary", "Psalter"], 3)
        assert _titles(lib, "?status=closed") == (["Atlas", "Missal"], 2)
        assert _titles(lib, "?status=on_hold") == (["Bestiary"], 1)
        assert _titles(lib) == (["Atlas", "Missal", "Psalter", "Bestiary", "Herbal"], 5)
        assert lib.client.get(f"{lib.requests}?status=lost").status_code == 422

    def test_by_patron_copy_and_search(self, desk):
        lib = desk.lib
        assert _titles(lib, f"?patron_id={desk.ben['patron_id']}") == (["Missal", "Bestiary"], 2)
        assert _titles(lib, f"?item_id={desk.copies[2].item_id}") == (["Psalter"], 1)
        assert _titles(lib, "?status=open&q=Ada Okafor")[0] == ["Herbal", "Psalter"]
        assert _titles(lib, "?status=open&q=lund, ben")[0] == ["Bestiary"]
        assert _titles(lib, "?q=r-2")[0] == ["Missal", "Bestiary"]
        assert _titles(lib, "?q=D-4")[0] == ["Atlas"]
        assert _titles(lib, "?q=psal")[0] == ["Psalter"]
        assert _titles(lib, "?q=%25")[0] == []

    def test_pages(self, desk):
        lib = desk.lib
        got = _ok(lib.client.get(f"{lib.requests}?limit=2&offset=2"))
        assert ([r["item"]["title"] for r in got["items"]], got["total"], got["limit"], got["offset"]) == (
            ["Psalter", "Bestiary"], 5, 2, 2,
        )


class TestPagingList:
    def test_in_shelf_order_for_today_and_by_location(self, lib):
        main = lib.location("Main")
        vault = lib.location("Vault", parent=main)
        annex = lib.location("Annex")
        patron = lib.patron("Page")
        later = lib.copy("Later", "P-1", location=vault, call_number="A 1")
        b = lib.copy("Second shelf", "P-2", location=vault, call_number="B 2")
        a = lib.copy("First shelf", "P-3", location=vault, call_number="A 9")
        annexed = lib.copy("Annexed", "P-4", location=annex, call_number="Z 1")
        moved = lib.copy("On display", "P-5", location=annex, call_number="A 1", temporary_location_id=main)
        fetched = lib.copy("Fetched", "P-6", location=vault, call_number="A 0")
        tomorrow = date.today() + timedelta(days=1)
        lib.request(patron, later, needed_on=str(tomorrow))
        for copy in (b, a, annexed, moved):
            lib.request(patron, copy, needed_on=str(date.today()) if copy is a else None)
        lib.step(lib.request(patron, fetched), "deliver")

        paging = _ok(lib.client.get(f"{lib.requests}/paging"))
        assert [(r["item"]["title"], r["item"]["location_path"]) for r in paging["items"]] == [
            ("Annexed", "Annex"),
            ("On display", "Main"),
            ("First shelf", "Main, Vault"),
            ("Second shelf", "Main, Vault"),
        ]
        assert (paging["total"], paging["through"]) == (4, date.today().isoformat())
        ahead = _ok(lib.client.get(f"{lib.requests}/paging?through={tomorrow}"))
        assert [r["item"]["title"] for r in ahead["items"]][2:] == ["Later", "First shelf", "Second shelf"]
        at_main = _ok(lib.client.get(f"{lib.requests}/paging?location_id={main}"))
        assert [r["item"]["title"] for r in at_main["items"]] == ["On display", "First shelf", "Second shelf"]
        at_vault = _ok(lib.client.get(f"{lib.requests}/paging?location_id={vault}&through={tomorrow}"))
        assert [r["item"]["title"] for r in at_vault["items"]] == ["Later", "First shelf", "Second shelf"]


# ============================================================================
# The database
# ============================================================================

class TestDatabase:
    @pytest.fixture
    def held(self, db_session):
        from app.models import BibHolding, BibItem, BibRecord, LibraryPatron, Organization

        org = Organization(name="Db", slug=f"db-{uuid4().hex[:8]}", status="active", is_demo=False)
        db_session.add(org)
        db_session.flush()
        oid = org.organization_id
        record = BibRecord(organization_id=oid, title="Book")
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
        db_session.add(holding)
        db_session.flush()
        item = BibItem(organization_id=oid, holding_id=holding.holding_id)
        patron = LibraryPatron(organization_id=oid, family_name="Reader")
        db_session.add_all([item, patron])
        db_session.flush()
        return NS(org=org, oid=oid, item=item, patron=patron)

    def _insert(self, db_session, held, **values):
        from app.models import LibraryRequest

        request = LibraryRequest(organization_id=held.oid, patron_id=held.patron.patron_id,
                                 item_id=held.item.item_id, **values)
        db_session.add(request)
        db_session.flush()
        return request

    def _refused(self, db_session, held, **values):
        nested = db_session.begin_nested()
        with pytest.raises(IntegrityError):
            self._insert(db_session, held, **values)
        nested.rollback()

    def test_one_open_request_per_copy_and_closing_is_consistent(self, db_session, held):
        now = datetime.now(timezone.utc)
        self._insert(db_session, held, status="completed", closed_at=now)
        self._insert(db_session, held, status="cancelled", closed_at=now, cancel_reason="Not needed")
        self._insert(db_session, held, status="on_hold")
        self._refused(db_session, held, status="pending")
        self._refused(db_session, held, status="completed")  # closed with no closing time
        self._refused(db_session, held, status="in_use", closed_at=now)
        self._refused(db_session, held, status="completed", closed_at=now, cancel_reason="x")
        self._refused(db_session, held, status="lent", closed_at=now)

    def test_one_open_use_per_request_returned_after_issued(self, db_session, held):
        from app.models import LibraryRequestUse

        request = self._insert(db_session, held, status="in_use")
        now = datetime.now(timezone.utc)
        db_session.add(LibraryRequestUse(organization_id=held.oid, request_id=request.request_id,
                                         issued_at=now - timedelta(hours=2), returned_at=now - timedelta(hours=1)))
        db_session.add(LibraryRequestUse(organization_id=held.oid, request_id=request.request_id, issued_at=now))
        db_session.flush()
        for values in ({"issued_at": now}, {"issued_at": now, "returned_at": now - timedelta(minutes=1)}):
            nested = db_session.begin_nested()
            with pytest.raises(IntegrityError):
                db_session.add(LibraryRequestUse(organization_id=held.oid, request_id=request.request_id, **values))
                db_session.flush()
            nested.rollback()

    def test_deleting_the_organization_takes_requests_and_uses(self, db_session, held):
        from app.models import LibraryRequest, LibraryRequestUse, Organization

        request = self._insert(db_session, held, status="in_use")
        db_session.add(LibraryRequestUse(organization_id=held.oid, request_id=request.request_id))
        db_session.flush()
        db_session.expunge_all()
        db_session.execute(Organization.__table__.delete().where(Organization.organization_id == held.oid))
        db_session.flush()
        assert db_session.query(LibraryRequest).filter(LibraryRequest.organization_id == held.oid).count() == 0
        assert db_session.query(LibraryRequestUse).filter(LibraryRequestUse.organization_id == held.oid).count() == 0


# ============================================================================
# Permissions and the app
# ============================================================================

def _member(db_session, org, permissions):
    from tests.test_api_library_authorities import TestPermissionsAndAppGate

    return TestPermissionsAndAppGate()._member(db_session, org, permissions)


def test_requests_take_their_own_permissions(auth_setup, client, db_session):
    admin, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    lib = _Library(admin, org)
    copy = lib.copy("Charter", "X-1")
    lib.copy("Cartulary", "X-2")
    patron = lib.patron("Private", card_number="P-1")
    request = lib.request(patron, copy)
    url = f"{lib.requests}/{request['request_id']}"
    place = {"card_number": "P-1", "barcode": "X-2"}

    # Cataloguing and patrons, however much of them, show no request.
    others = AuthenticatedClient(client, _member(db_session, org, [
        "library.view", "library.create", "library.edit", "library.delete",
        "library.patrons.view", "library.patrons.edit", "library.patrons.delete",
    ]))
    for path in (lib.requests, f"{lib.requests}/paging", url):
        assert others.get(path).status_code == 403, path
    assert _send(others, "post", lib.requests, place).status_code == 403

    looker = AuthenticatedClient(client, _member(db_session, org, ["library.view", "library.circulation.view"]))
    assert looker.get(lib.requests).get_json()["total"] == 1
    assert looker.get(f"{lib.requests}/paging").status_code == 200
    assert looker.get(url).get_json()["patron"]["display_name"] == "Private"
    assert _send(looker, "post", lib.requests, place).status_code == 403
    assert _send(looker, "patch", url, {"notes": "x"}).status_code == 403
    for action in ("deliver", "issue", "return", "complete", "cancel"):
        assert _send(looker, "post", f"{url}/{action}").status_code == 403, action

    # A desk that scans a card and a barcode needs no patron permissions.
    desk = AuthenticatedClient(client, _member(db_session, org, [
        "library.view", "library.circulation.view", "library.circulation.edit",
    ]))
    assert _send(desk, "post", lib.requests, place).status_code == 201
    assert _send(desk, "post", f"{url}/issue").status_code == 200
    assert desk.get(lib.patrons).status_code == 403


def test_the_system_roles_that_hold_requests():
    from seeds.seed_roles_and_permissions import ROLE_PERMISSIONS

    keys = {"library.circulation.view", "library.circulation.edit"}
    for role in ("admin", "registrar"):
        assert keys <= set(ROLE_PERMISSIONS[role]), role
    for role in ("viewer", "publisher", "curator"):
        assert not keys & set(ROLE_PERMISSIONS[role]), role


def test_the_app_must_be_on(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library", enabled=False)
    db_session.commit()
    for path in ("requests", "requests/paging"):
        r = client.get(f"{_lib(org)}/{path}")
        assert r.status_code == 403 and "app_not_enabled" in _detail(r), path

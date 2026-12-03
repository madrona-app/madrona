"""Inventories of the Library's shelves (services/library_inventory.py,
services/library_call_numbers.py, routers/library_inventory.py).

Invariants under test:
  * shelf order: LC and Dewey call numbers sort as shelved, local schemes
    sensibly; a call-number range takes in what files under its end;
  * starting: a location of this library, a range the right way round;
  * a scan says what the copy is doing (on the shelf, on loan, another
    status, found, lost, withdrawn, unknown, scanned again), whether it is
    shelved elsewhere and where (a copy kept somewhere for now belongs
    there), and whether it is out of shelf order; a missing copy scanned is
    available again; a scanned copy was seen;
  * what wasn't seen: copies that belong here (locations inside the one
    taken, and the range), on the shelf by their status, not withdrawn,
    neither scanned nor handled since the inventory began (lent and taken
    back, put on the hold shelf, handed out in the reading room); in shelf
    order; marking them missing marks only those still unseen;
  * results as lists and as one CSV, formula cells escaped;
  * closed, nothing more is scanned or marked; an inventory that marked
    copies missing can't be deleted, and a location with inventories can't;
  * library staff only: viewers read, editors scan and mark.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from app.services.library_call_numbers import in_range, shelf_key
from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions


# ---------------------------------------------------------------------------
# Shelf order
# ---------------------------------------------------------------------------

class TestShelfOrder:
    def test_library_of_congress(self):
        shelf = ["QA76 .P98", "QA76.73.J38 S5", "QA76.73.P75", "QA76.73.P8", "QA76.73.P98 2019",
                 "QA76.73.P98 L88 2019", "QA76.9 .D3", "QA761 .A1", "QB1 .A2"]
        assert sorted(reversed(shelf), key=shelf_key) == shelf

    def test_dewey_and_local_schemes(self):
        shelf = ["92 B", "641 SMI", "641.47 ZZZ", "641.5 ABC", "1000 A", "B WASHINGTON", "FIC SMITH", "FIC SMITH 2",
                 "REF 973.2 A"]
        assert sorted(reversed(shelf), key=shelf_key) == shelf

    def test_case_spacing_and_punctuation_dont_matter(self):
        assert shelf_key("qa76.73 .p98") == shelf_key("QA 76.73.P98") == shelf_key("QA76.73-P98")
        assert shelf_key(None) == shelf_key("") == shelf_key(" - ") == ()

    def test_ranges(self):
        qa76 = shelf_key("QA76")
        assert in_range(shelf_key("QA76.73.P98"), qa76, qa76)
        assert in_range(shelf_key("QA76 .P98"), qa76, qa76)
        assert not in_range(shelf_key("QA761"), qa76, qa76)
        assert not in_range(shelf_key("QA75.5"), qa76, None)
        assert in_range(shelf_key("QZ1"), shelf_key("QA"), None) and in_range(shelf_key("A1"), None, None)


# ---------------------------------------------------------------------------
# A library
# ---------------------------------------------------------------------------

@pytest.fixture
def lib(auth_setup, client, db_session):
    """Stacks (with Oversize inside it) and the Reading Room. In the Stacks:
    A1 QA76.73 .P98, A2 QA76.9 .D3, A3 QA761 .B2 missing, A5 QA76.73 .J38 on
    loan, L1 lost, W1 withdrawn, P1 paged, S1 last seen in a week's time,
    T1 kept in the Reading Room for now. In Oversize: A4 QB1 .C1. In the
    Reading Room: R1 QA80 .R1. Another library has X1. A loan policy and a
    patron, Ada, for lending."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryLoanPolicy, LibraryPatron,
        LibraryPatronCategory, Organization, ShelvingLocation,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    stacks = ShelvingLocation(organization_id=oid, name="Stacks")
    room = ShelvingLocation(organization_id=oid, name="Reading Room")
    adult = LibraryPatronCategory(organization_id=oid, name="Adult")
    policy = LibraryLoanPolicy(organization_id=oid, name="Three weeks", loan_period=3, loan_period_unit="weeks",
                               holds_allowed=True)
    db_session.add_all([stacks, room, adult, policy])
    db_session.flush()
    oversize = ShelvingLocation(organization_id=oid, name="Oversize", parent_id=stacks.location_id)
    db_session.add_all([oversize, LibraryCirculationRule(organization_id=oid, loan_policy_id=policy.loan_policy_id)])
    db_session.flush()
    ada = LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                        category_id=adult.patron_category_id)
    db_session.add(ada)

    def copy(barcode, title, call_number, location, **extra):
        record = BibRecord(organization_id=oid, title=title)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id,
                             location_id=location.location_id, call_number=call_number)
        db_session.add(holding)
        db_session.flush()
        item = BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=barcode, **extra)
        db_session.add(item)
        return item

    later = datetime.now(timezone.utc) + timedelta(days=7)
    copies = NS(
        a1=copy("A1", "Programming Python", "QA76.73 .P98", stacks),
        a2=copy("A2", "Data structures", "QA76.9 .D3", stacks),
        a3=copy("A3", "Algebra", "QA761 .B2", stacks, status="missing"),
        a5=copy("A5", "Java", "QA76.73 .J38", stacks, status="checked_out"),
        l1=copy("L1", "Lost one", "QA77 .L1", stacks, status="lost"),
        w1=copy("W1", "Withdrawn one", "QA78 .W1", stacks, withdrawn=True),
        p1=copy("P1", "Paged one", "QA79 .P1", stacks, status="paged"),
        s1=copy("S1", "Seen one", "QA79.5 .S1", stacks, last_seen_at=later),
        t1=copy("T1", "On display", "QA79.7 .T1", stacks, temporary_location_id=room.location_id),
        a4=copy("A4", "Atlas", "QB1 .C1", oversize),
        r1=copy("R1", "Reading room one", "QA80 .R1", room),
    )
    other = Organization(name="Other library", slug=f"other-{oid.hex[:6]}", status="active", is_demo=False)
    db_session.add(other)
    db_session.flush()
    elsewhere = ShelvingLocation(organization_id=other.organization_id, name="Elsewhere")
    db_session.add(elsewhere)
    db_session.flush()
    other_record = BibRecord(organization_id=other.organization_id, title="Theirs")
    db_session.add(other_record)
    db_session.flush()
    other_holding = BibHolding(organization_id=other.organization_id, bib_record_id=other_record.bib_record_id,
                               location_id=elsewhere.location_id)
    db_session.add(other_holding)
    db_session.flush()
    db_session.add(BibItem(organization_id=other.organization_id, holding_id=other_holding.holding_id, barcode="X1"))
    db_session.commit()
    return NS(client=staff, org=org, db=db_session, stacks=stacks, room=room, oversize=oversize, copies=copies,
              ada=ada, elsewhere=elsewhere, base=f"/api/organizations/{oid}/library")


def _start(lib, status=201, **body):
    r = lib.client.post(f"{lib.base}/inventories", json={"name": "Stacks, spring",
                                                         "location_id": str(lib.stacks.location_id), **body})
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _scan(lib, inventory, *barcodes, status=200):
    r = lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/scans", json={"barcodes": list(barcodes)})
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _results(lib, inventory) -> dict:
    r = lib.client.get(f"{lib.base}/inventories/{inventory['inventory_id']}/results")
    assert r.status_code == 200, r.get_json()
    return {each["key"]: each for each in r.get_json()["lists"]}


def _said(r) -> str:
    """What a refusal says, however the API wrapped it."""
    body = r.get_json()
    return body.get("detail") or body.get("error", {}).get("message", "")


def _barcodes(rows) -> list[str]:
    return [row["barcode"] for row in rows]


# ---------------------------------------------------------------------------
# Starting
# ---------------------------------------------------------------------------

class TestStarting:
    def test_started_and_listed(self, lib):
        first = _start(lib, notes="Before the move")
        assert (first["name"], first["location"], first["status"], first["notes"]) == (
            "Stacks, spring", "Stacks", "open", "Before the move")
        assert first["counts"]["scanned"] == 0 and first["recent"] == [] and first["started_by"]
        # A1, A2, A4 (inside the Stacks); not R1, T1 (elsewhere), S1 (seen
        # since), or what isn't on the shelf by its status.
        assert first["not_seen"] == 3
        lib.client.post(f"{lib.base}/inventories/{first['inventory_id']}/close")
        second = _start(lib, name="Reading Room", location_id=str(lib.room.location_id))
        listed = lib.client.get(f"{lib.base}/inventories").get_json()["items"]
        assert [i["inventory_id"] for i in listed] == [second["inventory_id"], first["inventory_id"]]

    @pytest.mark.parametrize("body, said", [
        ({"name": "  "}, "Give the inventory a name"),
        ({"call_number_from": "QB1", "call_number_to": "QA76"}, "QB1 files after QA76"),
        ({"call_number_from": "--"}, "needs letters or numbers"),
        ({"location_id": "not-an-id"}, "Choose a shelving location"),
    ])
    def test_refused(self, lib, body, said):
        r = lib.client.post(f"{lib.base}/inventories", json={"name": "x", "location_id": str(lib.stacks.location_id),
                                                             **body})
        assert r.status_code == 422 and said in str(r.get_json())

    def test_another_librarys_location(self, lib):
        r = lib.client.post(f"{lib.base}/inventories",
                            json={"name": "x", "location_id": str(lib.elsewhere.location_id)})
        assert r.status_code == 422 and "isn't this library's" in _said(r)


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------

class TestScanning:
    def test_what_each_scan_found(self, lib):
        from app.models import BibItem

        inventory = _start(lib)
        before = datetime.now(timezone.utc)
        got = _scan(lib, inventory, "A1", " A2 ", "R1", "A3", "A5", "L1", "W1", "P1", "NOPE", "X1", "A1", "T1", "")
        scans = {(s["barcode"], i): s for i, s in enumerate(got["scans"])}
        summary = [(s["barcode"], s["outcome"], s["misplaced"]) for s in got["scans"]]
        assert summary == [
            ("A1", "shelf", False), ("A2", "shelf", False), ("R1", "shelf", True), ("A3", "found", False),
            ("A5", "on_loan", False), ("L1", "lost", False), ("W1", "withdrawn", False), ("P1", "status", False),
            ("NOPE", "unknown", False), ("X1", "unknown", False), ("A1", "again", False), ("T1", "shelf", True),
        ]
        assert scans[("R1", 2)]["belongs_at"] == "Reading Room (QA80 .R1)"
        assert scans[("T1", 11)]["belongs_at"] == "Reading Room (QA79.7 .T1)"
        assert scans[("A5", 4)]["item_status"] == "Checked out" and scans[("P1", 7)]["item_status"] == "Paged"
        assert scans[("A1", 0)]["title"] == "Programming Python" and scans[("NOPE", 8)]["title"] is None
        # Another library's copy is no copy here.
        assert scans[("X1", 9)]["item_id"] is None
        assert got["counts"]["scanned"] == 12 and got["counts"]["copies"] == 9
        assert got["counts"]["by_outcome"] == {"shelf": 4, "on_loan": 1, "status": 1, "found": 1, "lost": 1,
                                               "withdrawn": 1, "unknown": 2, "again": 1}
        assert got["counts"]["misplaced"] == 2
        lib.db.expire_all()
        a3 = lib.db.get(BibItem, lib.copies.a3.item_id)
        assert a3.status == "available" and a3.status_changed_at >= before
        # The lost copy waits for the desk: its charges are settled there.
        assert lib.db.get(BibItem, lib.copies.l1.item_id).status == "lost"
        for scanned in ("a1", "a2", "r1", "a3", "a5", "l1", "w1", "p1", "t1"):
            assert lib.db.get(BibItem, getattr(lib.copies, scanned).item_id).last_seen_at >= before
        assert lib.db.get(BibItem, lib.copies.a4.item_id).last_seen_at is None

        detail = lib.client.get(f"{lib.base}/inventories/{inventory['inventory_id']}").get_json()
        assert [s["barcode"] for s in detail["recent"]][:3] == ["T1", "A1", "X1"]
        # Only A4, in Oversize, wasn't seen.
        assert detail["not_seen"] == 1

    def test_out_of_shelf_order(self, lib):
        inventory = _start(lib)
        got = _scan(lib, inventory, "A2", "A1", "A4")
        assert [(s["barcode"], s["out_of_order"]) for s in got["scans"]] == [
            ("A2", False), ("A1", True), ("A4", False)]
        assert got["counts"]["out_of_order"] == 1
        # A copy shelved elsewhere isn't in this shelf's order.
        assert _scan(lib, inventory, "R1")["scans"][0]["out_of_order"] is False
        # Compared with the last copy in place (A4, QB1), across scans sent apart.
        assert _scan(lib, inventory, "S1")["scans"][0]["out_of_order"] is True
        assert _barcodes(_results(lib, inventory)["out_of_order"]["rows"]) == ["A1", "S1"]

    def test_a_call_number_range(self, lib):
        inventory = _start(lib, call_number_from="QA76", call_number_to="QA76")
        got = _scan(lib, inventory, "A1", "A4", "A3")
        assert [(s["barcode"], s["misplaced"], s["belongs_at"]) for s in got["scans"]] == [
            ("A1", False, None), ("A4", True, "Stacks, Oversize (QB1 .C1)"),
            ("A3", True, "Stacks (QA761 .B2)")]
        assert _barcodes(_results(lib, inventory)["not_seen"]["rows"]) == ["A2"]

    @pytest.mark.parametrize("barcodes, said", [
        ([], "at least 1"), (["  ", ""], "Scan a barcode"), (["x" * 101], "at most 100 characters"),
    ])
    def test_refused(self, lib, barcodes, said):
        inventory = _start(lib)
        r = lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/scans", json={"barcodes": barcodes})
        assert r.status_code == 422 and said in str(r.get_json())

    def test_a_handheld_scanners_file(self, lib):
        inventory = _start(lib)
        r = lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/scans",
                            json={"barcodes": ["A1"] * 1001})
        assert r.status_code == 422
        got = _scan(lib, inventory, *(["A1"] * 1000))
        assert got["counts"]["by_outcome"]["again"] == 999
        times = [s["scanned_at"] for s in got["scans"]]
        assert times == sorted(times) and len(set(times)) == 1000


# ---------------------------------------------------------------------------
# What wasn't seen
# ---------------------------------------------------------------------------

class TestNotSeen:
    def test_in_shelf_order_then_marked_missing(self, lib):
        from app.models import BibItem, LibraryInventory

        inventory = _start(lib)
        _scan(lib, inventory, "A2")
        unseen = _results(lib, inventory)["not_seen"]
        assert _barcodes(unseen["rows"]) == ["A1", "A4"] and unseen["total"] == 2
        assert unseen["rows"][1]["location"] == "Stacks, Oversize" and unseen["rows"][0]["status"] == "Available"
        a1, r1 = lib.copies.a1.item_id, lib.copies.r1.item_id
        r = lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/mark-missing",
                            json={"item_ids": [str(a1), str(r1)]})
        assert r.status_code == 200 and r.get_json() == {"marked": 1, "skipped": 1, "not_seen": 1}
        lib.db.expire_all()
        assert lib.db.get(BibItem, a1).status == "missing" and lib.db.get(BibItem, r1).status == "available"
        assert lib.db.get(LibraryInventory, inventory["inventory_id"]).marked_missing == 1
        # Found again later in the same inventory.
        assert _scan(lib, inventory, "A1")["scans"][0]["outcome"] == "found"
        assert _results(lib, inventory)["found"]["rows"][0]["barcode"] == "A1"

    def test_handled_since_it_began_was_seen(self, lib):
        """Lent and taken back at the desk, or put on the hold shelf: in
        hand, so seen."""
        from app.models import BibItem

        inventory = _start(lib)
        started = datetime.fromisoformat(inventory["started_at"])
        lent = lib.client.post(f"{lib.base}/loans", json={"card_number": "P-1", "barcode": "A1"})
        assert lent.status_code == 201, lent.get_json()
        lib.db.expire_all()
        assert lib.db.get(BibItem, lib.copies.a1.item_id).last_seen_at >= started
        # Taking it back sees it too, on its own.
        lib.db.query(BibItem).filter_by(item_id=lib.copies.a1.item_id).update({"last_seen_at": None})
        lib.db.commit()
        assert lib.client.post(f"{lib.base}/loans/check-in", json={"barcode": "A1"}).status_code == 200
        lib.db.expire_all()
        assert lib.db.get(BibItem, lib.copies.a1.item_id).last_seen_at >= started
        assert _barcodes(_results(lib, inventory)["not_seen"]["rows"]) == ["A2", "A4"]

        held = lib.client.post(f"{lib.base}/holds", json={"card_number": "P-1",
                                                          "bib_record_id": str(lib.copies.a4.holding.bib_record_id)})
        assert held.status_code == 201, held.get_json()
        assert lib.client.post(f"{lib.base}/holds/put-aside", json={"barcode": "A4"}).status_code == 200
        lib.db.expire_all()
        assert lib.db.get(BibItem, lib.copies.a4.item_id).last_seen_at >= started

    def test_in_hand_in_the_reading_room(self):
        """A request's copy brought to the desk, handed out, taken back or
        put back: in hand. Withdrawn before it was fetched: not."""
        from app.models import BibItem, LibraryRequest
        from app.services import library_requests

        now = datetime.now(timezone.utc)

        def request(status="pending"):
            r = LibraryRequest(status=status)
            r.item = BibItem(status="paged" if status == "pending" else "in_use")
            return r

        untouched = request()
        library_requests.cancel(untouched, None, now, reason=None, not_on_shelf=False)
        assert untouched.item.last_seen_at is None and untouched.item.status == "available"
        fetched = request()
        library_requests.deliver(fetched, None, now)
        assert fetched.item.last_seen_at == now
        later = now + timedelta(minutes=5)
        library_requests.cancel(fetched, None, later, reason=None, not_on_shelf=False)
        assert fetched.item.last_seen_at == later

    def test_mark_only_what_is_asked(self, lib):
        inventory = _start(lib)
        r = lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/mark-missing", json={"item_ids": []})
        assert r.status_code == 422
        r = lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/mark-missing",
                            json={"item_ids": ["nope"]})
        assert r.status_code == 422


# ---------------------------------------------------------------------------
# Results, closing, deleting
# ---------------------------------------------------------------------------

class TestResults:
    def test_every_list_and_the_csv(self, lib):
        inventory = _start(lib)
        _scan(lib, inventory, "A2", "A1", "R1", "A3", "A5", "L1", "W1", "P1", "=SUM(1)")
        lists = _results(lib, inventory)
        assert list(lists) == ["not_seen", "misplaced", "out_of_order", "on_loan", "status", "found", "lost",
                               "withdrawn", "unknown"]
        assert {k: _barcodes(v["rows"]) for k, v in lists.items()} == {
            "not_seen": ["A4"], "misplaced": ["R1"], "out_of_order": ["A1"], "on_loan": ["A5"], "status": ["P1"],
            "found": ["A3"], "lost": ["L1"], "withdrawn": ["W1"], "unknown": ["=SUM(1)"],
        }
        assert lists["misplaced"]["rows"][0]["belongs_at"] == "Reading Room (QA80 .R1)"

        r = lib.client.get(f"{lib.base}/inventories/{inventory['inventory_id']}/results", params={"format": "csv"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        assert r.headers["content-disposition"].startswith('attachment; filename="inventory-')
        text = r.content.decode("utf-8")
        assert text.startswith("\ufeff")
        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        assert rows[0] == ["List", "Barcode", "Title", "Call number", "Copy", "Location", "Status now", "Scan found",
                           "Status when scanned", "Belongs at", "Scanned"]
        assert [(row[0], row[1]) for row in rows[1:]] == [
            ("Not seen", "A4"), ("Shelved elsewhere", "R1"), ("Out of shelf order", "A1"), ("On loan", "A5"),
            ("Not expected on the shelf", "P1"), ("Was missing, now found", "A3"), ("Declared lost", "L1"),
            ("Withdrawn", "W1"), ("Unknown barcodes", "'=SUM(1)"),
        ]
        misplaced = rows[2]
        assert misplaced[6] == "Available" and misplaced[9] == "Reading Room (QA80 .R1)" and misplaced[10]


class TestClosing:
    def test_closed_takes_nothing_more(self, lib):
        inventory = _start(lib)
        _scan(lib, inventory, "A1")
        closed = lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/close")
        assert closed.status_code == 200 and closed.get_json()["status"] == "closed" and closed.get_json()["closed_by"]
        r = lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/scans", json={"barcodes": ["A2"]})
        assert r.status_code == 409 and _said(r) == "This inventory is closed."
        r = lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/mark-missing",
                            json={"item_ids": [str(lib.copies.a2.item_id)]})
        assert r.status_code == 409
        assert lib.client.post(f"{lib.base}/inventories/{inventory['inventory_id']}/close").status_code == 409
        assert _barcodes(_results(lib, inventory)["not_seen"]["rows"]) == ["A2", "A4"]

    def test_deleting(self, lib):
        mistaken = _start(lib)
        _scan(lib, mistaken, "A1")
        assert lib.client.delete(f"{lib.base}/inventories/{mistaken['inventory_id']}").status_code == 204
        assert lib.client.get(f"{lib.base}/inventories/{mistaken['inventory_id']}").status_code == 404
        kept = _start(lib)
        lib.client.post(f"{lib.base}/inventories/{kept['inventory_id']}/mark-missing",
                        json={"item_ids": [str(lib.copies.a1.item_id)]})
        r = lib.client.delete(f"{lib.base}/inventories/{kept['inventory_id']}")
        assert r.status_code == 409 and "Close it instead" in _said(r)

    def test_a_location_with_inventories_stays(self, lib):
        from app.models import ShelvingLocation

        bindery = ShelvingLocation(organization_id=lib.org.organization_id, name="Bindery")
        lib.db.add(bindery)
        lib.db.commit()
        _start(lib, name="Bindery", location_id=str(bindery.location_id))
        r = lib.client.delete(f"{lib.base}/locations/{bindery.location_id}")
        assert r.status_code == 409
        assert _said(r) == "Bindery cannot be deleted: 1 inventory was taken there. " \
            "Move them first, or mark it inactive."


class TestAccess:
    def test_viewers_read_editors_scan(self, lib, client, db_session):
        inventory = _start(lib)
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view"])
        viewer = AuthenticatedClient(client, token)
        url = f"{lib.base}/inventories/{inventory['inventory_id']}"
        assert viewer.get(f"{lib.base}/inventories").status_code == 200
        assert viewer.get(url).status_code == 200 and viewer.get(f"{url}/results").status_code == 200
        assert viewer.post(f"{url}/scans", json={"barcodes": ["A1"]}).status_code == 403
        assert viewer.post(f"{url}/close").status_code == 403
        assert viewer.post(f"{lib.base}/inventories",
                           json={"name": "x", "location_id": str(lib.stacks.location_id)}).status_code == 403
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view", "library.edit"])
        editor = AuthenticatedClient(client, token)
        assert editor.post(f"{url}/scans", json={"barcodes": ["A1"]}).status_code == 200
        assert editor.delete(url).status_code == 403

    def test_app_gate_and_another_librarys_inventory(self, lib, db_session):
        inventory = _start(lib)
        other = f"/api/organizations/{lib.elsewhere.organization_id}/library/inventories/{inventory['inventory_id']}"
        assert lib.client.get(other).status_code in (403, 404)
        enable_app(db_session, lib.org.organization_id, "library", enabled=False)
        db_session.commit()
        assert lib.client.get(f"{lib.base}/inventories").status_code == 403

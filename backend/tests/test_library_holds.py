"""Holds (routers/library_holds.py, services/library_holds.py): patrons
waiting to borrow a title or one copy, in the order they asked; copies put
aside for them on the hold shelf when they come back, or are pulled from
the shelf; lent to that patron only, until collected, cancelled or past
their day; and loans not renewed while others wait.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

from tests.conftest import enable_app


def _send(client, method, url, body=None):
    return getattr(client, method)(url, data=json.dumps(body or {}), content_type="application/json")


def _ok(r, status=200):
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _detail(r) -> str:
    return json.dumps(r if isinstance(r, dict) else r.get_json())


@pytest.fixture
def lib(auth_setup, db_session):
    """A library in New York, closed on Sundays, lending everything for 3
    weeks, renewable twice; a title with two copies, another with none to
    lend; three patrons."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryLoanPolicy, LibraryPatron, LibrarySettings,
        Organization,
    )

    client, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    db_session.add(LibrarySettings(organization_id=oid, closed_weekdays=[7]))
    standard = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=3, loan_period_unit="weeks",
                                 max_renewals=2)
    db_session.add(standard)
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=standard.loan_policy_id))

    def title(name, call_number):
        record = BibRecord(organization_id=oid, title=name)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id, call_number=call_number)
        db_session.add(holding)
        db_session.flush()
        return record, holding

    record, holding = title("Field guide", "QH1")
    reference, ref_holding = title("Atlas", "G1")

    def copy(on, barcode, **kw):
        item = BibItem(organization_id=oid, holding_id=on.holding_id, barcode=barcode, **kw)
        db_session.add(item)
        return item

    copies = NS(a=copy(holding, "H-1", copy_number="1"), b=copy(holding, "H-2", copy_number="2"),
                atlas=copy(ref_holding, "R-1", not_for_loan=True))
    people = [
        LibraryPatron(organization_id=oid, family_name=family, given_names=given, card_number=card)
        for family, given, card in (("Okafor", "Ada", "P-1"), ("Lund", "Ben", "P-2"), ("Cruz", "Cy", "P-3"))
    ]
    db_session.add_all(people)
    db_session.commit()
    base = f"/api/organizations/{oid}/library"
    return NS(client=client, oid=oid, base=base, holds=f"{base}/holds", loans=f"{base}/loans", standard=standard,
              record=record, holding=holding, reference=reference, copies=copies,
              ada=people[0], ben=people[1], cy=people[2])


def _hold(lib, patron, *, status=201, **target):
    body = {"card_number": patron.card_number, **target}
    if not target:
        body["bib_record_id"] = str(lib.record.bib_record_id)
    r = _send(lib.client, "post", lib.holds, body)
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _lend(lib, copy, patron, status=201):
    r = _send(lib.client, "post", lib.loans, {"card_number": patron.card_number, "barcode": copy.barcode})
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _check_in(lib, copy):
    return _ok(_send(lib.client, "post", f"{lib.loans}/check-in", {"barcode": copy.barcode}))


def _get(lib, hold):
    return _ok(lib.client.get(f"{lib.holds}/{hold['hold_id']}"))


def _status(db_session, copy) -> str:
    from app.models import BibItem

    db_session.expire_all()
    return db_session.get(BibItem, copy.item_id).status


def _today(db_session, lib) -> date:
    from app.services import library_time

    return library_time.today(db_session, lib.oid)


def _open_days_after(today: date, n: int, closed=(7,)) -> date:
    day, counted = today, 0
    while counted < n:
        day += timedelta(days=1)
        if day.isoweekday() not in closed:
            counted += 1
    return day


class TestPlacing:
    def test_on_a_title_by_its_record_or_a_copy_and_on_one_copy(self, lib):
        on_title = _hold(lib, lib.ada)
        assert (on_title["status"], on_title["record"]["title"], on_title["item"], on_title["item_level"]) == (
            "waiting", "Field guide", None, False,
        )
        assert (on_title["queue_position"], on_title["patron"]["display_name"], bool(on_title["placed_by"])) == (
            1, "Okafor, Ada", True,
        )
        # A copy's barcode, without item_level, holds the title it is a copy of.
        by_copy = _hold(lib, lib.ben, barcode="H-2")
        assert (by_copy["item"], by_copy["item_level"], by_copy["queue_position"]) == (None, False, 2)
        one_copy = _hold(lib, lib.cy, barcode="H-2", item_level=True)
        assert (one_copy["item"]["barcode"], one_copy["item_level"]) == ("H-2", True)

    def test_a_patron_holds_a_title_once_and_each_copy_once(self, lib):
        _hold(lib, lib.ada, barcode="H-1", item_level=True)
        # Another copy of the same record (another volume) is its own hold.
        _hold(lib, lib.ada, barcode="H-2", item_level=True)
        r = _hold(lib, lib.ada, barcode="H-2", item_level=True, status=409)
        assert "a hold on this copy already" in _detail(r)
        _hold(lib, lib.ben)
        r = _hold(lib, lib.ben, status=409)
        assert "a hold on this title already" in _detail(r)
        # What they hold is said, not what was asked for.
        r = _hold(lib, lib.ben, barcode="H-1", item_level=True, status=409)
        assert "a hold on this title already" in _detail(r)
        r = _hold(lib, lib.ada, status=409)
        assert "a hold on a copy of this title already" in _detail(r)

    def test_not_what_the_patron_has_out(self, lib):
        _lend(lib, lib.copies.a, lib.ada)
        r = _hold(lib, lib.ada, status=409)
        assert "a copy of this title on loan already" in _detail(r)
        r = _hold(lib, lib.ada, barcode="H-1", item_level=True, status=409)
        assert "this copy on loan already" in _detail(r)
        # The other copy, by itself, may be.
        _hold(lib, lib.ada, barcode="H-2", item_level=True)

    def test_no_more_than_the_category_allows(self, lib, db_session):
        from app.models import LibraryPatron, LibraryPatronCategory

        visitors = LibraryPatronCategory(organization_id=lib.oid, name="Visitor", max_holds=1)
        db_session.add(visitors)
        db_session.flush()
        db_session.query(LibraryPatron).filter(LibraryPatron.patron_id == lib.ada.patron_id).update(
            {"category_id": visitors.patron_category_id},
        )
        db_session.commit()
        _hold(lib, lib.ada, barcode="H-1", item_level=True)
        r = _hold(lib, lib.ada, barcode="H-2", item_level=True, status=409)
        assert "1 hold already, the most their category allows" in _detail(r)

    def test_the_patron_must_be_registered_and_not_blocked(self, lib, db_session):
        from app.models import LibraryPatron, LibraryPatronBlock

        today = _today(db_session, lib)
        db_session.query(LibraryPatron).filter(LibraryPatron.patron_id == lib.ada.patron_id).update(
            {"registered_on": today - timedelta(days=400), "expires_on": today - timedelta(days=1)},
        )
        db_session.add(LibraryPatronBlock(organization_id=lib.oid, patron_id=lib.ben.patron_id,
                                          reason="Lost three books", message="Please see the librarian"))
        db_session.commit()
        assert "renew it before placing holds" in _detail(_hold(lib, lib.ada, status=409))
        r = _hold(lib, lib.ben, status=409)
        assert "Please see the librarian" in _detail(r) and "Lost three books" not in _detail(r)

    def test_only_what_the_rules_lend_under_a_policy_with_holds(self, lib, db_session):
        from app.models import LibraryLoanPolicy

        r = _hold(lib, lib.ada, bib_record_id=str(lib.reference.bib_record_id), status=409)
        assert "No copy of this title can be held for Okafor, Ada: This copy is for use in the library only." in (
            _detail(r)
        )
        assert "for use in the library only" in _detail(_hold(lib, lib.ada, barcode="R-1", item_level=True, status=409))
        db_session.query(LibraryLoanPolicy).update({"holds_allowed": False})
        db_session.commit()
        assert "Copies lent under \\u201cStandard\\u201d can't be held" in _detail(_hold(lib, lib.ada, status=409))

    def test_a_title_with_no_copies(self, lib, db_session):
        from app.models import BibRecord

        empty = BibRecord(organization_id=lib.oid, title="On order")
        db_session.add(empty)
        db_session.commit()
        r = _hold(lib, lib.ada, bib_record_id=str(empty.bib_record_id), status=409)
        assert "no copies to hold" in _detail(r)

    def test_dates_and_what_is_asked(self, lib, db_session):
        today = _today(db_session, lib)
        r = _hold(lib, lib.ada, expires_on=(today - timedelta(days=1)).isoformat(),
                  bib_record_id=str(lib.record.bib_record_id), status=422)
        assert "can't be in the past" in _detail(r)
        r = _hold(lib, lib.ada, bib_record_id=str(lib.record.bib_record_id),
                  suspended_until=(today + timedelta(days=9)).isoformat(),
                  expires_on=(today + timedelta(days=5)).isoformat(), status=422)
        assert "suspended past the day" in _detail(r)
        assert _send(lib.client, "post", lib.holds, {"card_number": "P-1"}).status_code == 422
        assert _send(lib.client, "post", lib.holds, {"card_number": "P-1", "barcode": "H-1",
                                                     "bib_record_id": str(lib.record.bib_record_id)}).status_code == 422
        assert _send(lib.client, "post", lib.holds, {"card_number": "P-1", "item_level": True,
                                                     "bib_record_id": str(lib.record.bib_record_id)}).status_code == 422
        assert _send(lib.client, "post", lib.holds, {"card_number": "NOPE", "barcode": "H-1"}).status_code == 400
        assert _send(lib.client, "post", lib.holds, {"card_number": "P-1", "barcode": "NOPE"}).status_code == 400
        assert _send(lib.client, "post", lib.holds, {"card_number": "P-1",
                                                     "bib_record_id": "00000000-0000-0000-0000-000000000000"}).status_code == 400


class TestTheQueue:
    def test_a_copy_checked_in_goes_to_the_first_hold_on_the_hold_shelf(self, lib, db_session):
        _lend(lib, lib.copies.a, lib.ada)
        _lend(lib, lib.copies.b, lib.ada)
        first, second = _hold(lib, lib.ben), _hold(lib, lib.cy)
        assert (first["queue_position"], second["queue_position"]) == (1, 2)
        back = _check_in(lib, lib.copies.a)
        aside = back["put_aside_for"]
        today = _today(db_session, lib)
        assert (aside["hold_id"], aside["status"], aside["item"]["barcode"]) == (first["hold_id"], "ready", "H-1")
        # Kept for seven days the library is open, Sundays not counted.
        assert aside["pickup_by"] == _open_days_after(today, 7).isoformat() and not aside["past_pickup"]
        assert _status(db_session, lib.copies.a) == "awaiting_pickup"
        assert _get(lib, second)["queue_position"] == 1
        # Lent to that patron only.
        r = _lend(lib, lib.copies.a, lib.cy, status=409)
        assert "on the hold shelf for Lund, Ben" in _detail(r)
        loan = _lend(lib, lib.copies.a, lib.ben)
        filled = _get(lib, first)
        assert (filled["status"], filled["loan_id"], bool(filled["closed_at"])) == ("fulfilled", loan["loan_id"], True)
        # The next copy back goes to the next hold.
        assert _check_in(lib, lib.copies.b)["put_aside_for"]["hold_id"] == second["hold_id"]

    def test_a_copy_no_hold_wants_goes_back_on_the_shelf(self, lib, db_session):
        _lend(lib, lib.copies.a, lib.ada)
        assert _check_in(lib, lib.copies.a)["put_aside_for"] is None
        assert _status(db_session, lib.copies.a) == "available"

    def test_holds_passed_over(self, lib, db_session):
        """Suspended, past the day it was needed by, on another copy, or for
        a patron the rules would not lend it to: passed over, keeping their place."""
        from app.models import (
            LibraryCirculationRule, LibraryHold, LibraryLoanPolicy, LibraryPatron, LibraryPatronCategory,
        )

        _lend(lib, lib.copies.a, lib.ada)
        today = _today(db_session, lib)
        suspended = _hold(lib, lib.ben, suspended_until=(today + timedelta(days=3)).isoformat(),
                          bib_record_id=str(lib.record.bib_record_id))
        other_copy = _hold(lib, lib.cy, barcode="H-2", item_level=True)
        assert suspended["suspended"] is True
        children = LibraryPatronCategory(organization_id=lib.oid, name="Child")
        reading_room = LibraryLoanPolicy(organization_id=lib.oid, name="Reading room", loanable=False)
        db_session.add_all([children, reading_room])
        db_session.flush()
        db_session.add(LibraryCirculationRule(organization_id=lib.oid, patron_category_id=children.patron_category_id,
                                              loan_policy_id=reading_room.loan_policy_id))
        dee = LibraryPatron(organization_id=lib.oid, family_name="Diaz", given_names="Dee", card_number="P-4")
        eve = LibraryPatron(organization_id=lib.oid, family_name="Ek", given_names="Eve", card_number="P-5")
        db_session.add_all([dee, eve])
        db_session.commit()
        lapsing = _hold(lib, dee, expires_on=today.isoformat(), bib_record_id=str(lib.record.bib_record_id))
        db_session.query(LibraryHold).filter(LibraryHold.hold_id == lapsing["hold_id"]).update(
            {"expires_on": today - timedelta(days=1)},
        )
        db_session.query(LibraryPatron).filter(LibraryPatron.patron_id == dee.patron_id).update(
            {"category_id": children.patron_category_id},
        )
        db_session.commit()
        wanted = _hold(lib, eve)
        assert _check_in(lib, lib.copies.a)["put_aside_for"]["hold_id"] == wanted["hold_id"]
        assert (_get(lib, suspended)["status"], _get(lib, other_copy)["status"]) == ("waiting", "waiting")
        assert _get(lib, suspended)["queue_position"] == 1

    def test_lending_a_shelf_copy_fills_the_patrons_hold(self, lib, db_session):
        hold = _hold(lib, lib.ada)
        loan = _lend(lib, lib.copies.b, lib.ada)
        assert loan["other_copy_now"] is None
        got = _get(lib, hold)
        assert (got["status"], got["loan_id"], got["item"]["barcode"]) == ("fulfilled", loan["loan_id"], "H-2")

    def test_lending_another_copy_frees_the_one_put_aside(self, lib, db_session):
        ada_hold = _hold(lib, lib.ada)
        aside = _ok(_send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-1"}))
        assert aside["hold_id"] == ada_hold["hold_id"]
        ben_hold = _hold(lib, lib.ben)
        # Ada finds the other copy on the shelf and borrows it.
        loan = _lend(lib, lib.copies.b, lib.ada)
        assert _get(lib, ada_hold)["status"] == "fulfilled"
        moved = loan["other_copy_now"]
        assert (moved["item"]["barcode"], moved["hold"]["hold_id"], moved["hold"]["status"]) == (
            "H-1", ben_hold["hold_id"], "ready",
        )
        assert _status(db_session, lib.copies.a) == "awaiting_pickup"


class TestPulling:
    def test_copies_on_the_shelf_for_waiting_holds_one_to_one(self, lib, db_session):
        assert _ok(lib.client.get(f"{lib.holds}/to-pull"))["items"] == []
        first, second, third = _hold(lib, lib.ada), _hold(lib, lib.ben), _hold(lib, lib.cy)
        pulls = _ok(lib.client.get(f"{lib.holds}/to-pull"))["items"]
        assert sorted((p["item"]["barcode"], p["hold"]["hold_id"]) for p in pulls) == [
            ("H-1", first["hold_id"]), ("H-2", second["hold_id"]),
        ]
        _lend(lib, lib.copies.b, lib.ada)
        pulls = _ok(lib.client.get(f"{lib.holds}/to-pull"))["items"]
        assert [(p["item"]["barcode"], p["hold"]["hold_id"]) for p in pulls] == [("H-1", second["hold_id"])]
        assert third["hold_id"] not in {p["hold"]["hold_id"] for p in pulls}

    def test_a_copy_pulled_is_put_aside_for_its_hold(self, lib, db_session):
        hold = _hold(lib, lib.ada, barcode="H-2", item_level=True)
        r = _send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-1"})
        assert r.status_code == 409 and "No hold is waiting that this copy can fill" in _detail(r)
        assert _status(db_session, lib.copies.a) == "available"
        aside = _ok(_send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-2"}))
        assert (aside["hold_id"], aside["status"]) == (hold["hold_id"], "ready")
        assert _ok(lib.client.get(f"{lib.holds}/to-pull"))["items"] == []
        r = _send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-2"})
        assert r.status_code == 409 and "put aside for a hold already" in _detail(r)
        _lend(lib, lib.copies.a, lib.ben)
        r = _send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-1"})
        assert r.status_code == 409 and "check it in" in _detail(r)


class TestCancellingAndClearing:
    def test_cancelling_a_waiting_hold(self, lib):
        hold = _hold(lib, lib.ada)
        out = _ok(_send(lib.client, "post", f"{lib.holds}/{hold['hold_id']}/cancel", {"reason": "  Bought a copy "}))
        assert (out["hold"]["status"], out["hold"]["cancel_reason"], out["copy_now"]) == (
            "cancelled", "Bought a copy", None,
        )
        r = _send(lib.client, "post", f"{lib.holds}/{hold['hold_id']}/cancel", {})
        assert r.status_code == 409

    def test_a_copy_put_aside_goes_to_the_next_hold_or_the_shelf(self, lib, db_session):
        ada_hold, ben_hold = _hold(lib, lib.ada), _hold(lib, lib.ben, barcode="H-1", item_level=True)
        _ok(_send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-1"}))
        out = _ok(_send(lib.client, "post", f"{lib.holds}/{ada_hold['hold_id']}/cancel", {}))
        assert (out["copy_now"]["item"]["barcode"], out["copy_now"]["hold"]["hold_id"]) == ("H-1", ben_hold["hold_id"])
        assert _status(db_session, lib.copies.a) == "awaiting_pickup"
        out = _ok(_send(lib.client, "post", f"{lib.holds}/{ben_hold['hold_id']}/cancel", {}))
        assert (out["copy_now"]["hold"], out["copy_now"]["item"]["status"]) == (None, "available")

    def test_clearing_the_shelf(self, lib, db_session):
        from app.models import LibraryHold

        today = _today(db_session, lib)
        ada_hold, ben_hold = _hold(lib, lib.ada), _hold(lib, lib.ben)
        _ok(_send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-1"}))
        no_longer = _hold(lib, lib.cy, barcode="H-2", item_level=True, expires_on=today.isoformat())
        assert _ok(_send(lib.client, "post", f"{lib.holds}/clear-shelf")) == {"expired": 0, "copies": [], "lapsed": 0}
        db_session.query(LibraryHold).filter(LibraryHold.hold_id == ada_hold["hold_id"]).update(
            {"pickup_by": today - timedelta(days=1)},
        )
        db_session.query(LibraryHold).filter(LibraryHold.hold_id == no_longer["hold_id"]).update(
            {"expires_on": today - timedelta(days=1)},
        )
        db_session.commit()
        assert _get(lib, ada_hold)["past_pickup"] is True
        out = _ok(_send(lib.client, "post", f"{lib.holds}/clear-shelf"))
        assert (out["expired"], out["lapsed"]) == (1, 1)
        assert [(c["item"]["barcode"], c["hold"]["hold_id"]) for c in out["copies"]] == [("H-1", ben_hold["hold_id"])]
        assert (_get(lib, ada_hold)["status"], _get(lib, no_longer)["status"]) == ("expired", "expired")


class TestRenewing:
    def test_not_while_another_patron_waits(self, lib, db_session):
        from app.models import LibraryHold

        loan = _lend(lib, lib.copies.a, lib.ada)
        _lend(lib, lib.copies.b, lib.cy)
        renew = f"{lib.loans}/{loan['loan_id']}/renew"
        # Ada's own hold on the other copy doesn't stop her.
        _hold(lib, lib.ada, barcode="H-2", item_level=True)
        assert _send(lib.client, "post", renew).status_code == 200
        ben = _hold(lib, lib.ben)
        r = _send(lib.client, "post", renew)
        assert r.status_code == 409 and "Another patron has a hold on this title" in _detail(r)
        # Suspended, it waits without stopping her.
        db_session.query(LibraryHold).filter(LibraryHold.hold_id == ben["hold_id"]).update(
            {"suspended_until": _today(db_session, lib) + timedelta(days=30)},
        )
        db_session.commit()
        assert _send(lib.client, "post", renew).status_code == 200


class TestChanging:
    def test_suspending_ending_and_notes(self, lib, db_session):
        today = _today(db_session, lib)
        hold = _hold(lib, lib.ada)
        url = f"{lib.holds}/{hold['hold_id']}"
        got = _ok(_send(lib.client, "patch", url, {"suspended_until": (today + timedelta(days=5)).isoformat(),
                                                    "notes": " Away "}))
        assert (got["suspended"], got["notes"], got["queue_position"]) == (True, "Away", 1)
        r = _send(lib.client, "patch", url, {"expires_on": (today + timedelta(days=2)).isoformat()})
        assert r.status_code == 422 and "suspended past the day" in _detail(r)
        r = _send(lib.client, "patch", url, {"expires_on": (today - timedelta(days=1)).isoformat()})
        assert r.status_code == 422
        got = _ok(_send(lib.client, "patch", url, {"suspended_until": None}))
        assert got["suspended"] is False and got["suspended_until"] is None
        _ok(_send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-1"}))
        r = _send(lib.client, "patch", url, {"suspended_until": (today + timedelta(days=5)).isoformat()})
        assert r.status_code == 409
        assert _ok(_send(lib.client, "patch", url, {"notes": "Collect after 5"}))["notes"] == "Collect after 5"
        _send(lib.client, "post", f"{url}/cancel")
        assert _send(lib.client, "patch", url, {"notes": "x"}).status_code == 409


class TestListing:
    def test_ready_first_then_the_queue_then_closed(self, lib):
        ready = _hold(lib, lib.ben, barcode="H-2", item_level=True)
        _ok(_send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-2"}))
        waiting = _hold(lib, lib.ada)
        gone = _hold(lib, lib.cy, barcode="H-1", item_level=True)
        _send(lib.client, "post", f"{lib.holds}/{gone['hold_id']}/cancel")
        ids = lambda q: [h["hold_id"] for h in _ok(lib.client.get(f"{lib.holds}{q}"))["items"]]  # noqa: E731
        assert ids("") == [ready["hold_id"], waiting["hold_id"]]
        assert ids("?status=waiting") == [waiting["hold_id"]]
        assert ids("?status=ready") == [ready["hold_id"]]
        assert ids("?status=closed") == [gone["hold_id"]]
        assert ids("?status=all") == [ready["hold_id"], waiting["hold_id"], gone["hold_id"]]
        assert ids(f"?patron_id={lib.ada.patron_id}") == [waiting["hold_id"]]
        assert ids(f"?bib_record_id={lib.record.bib_record_id}&status=all") == ids("?status=all")
        assert ids("?q=lund") == [ready["hold_id"]]
        assert ids("?q=field%20guide") == [ready["hold_id"], waiting["hold_id"]]


class TestWhatAHoldKeeps:
    def test_records_copies_and_patrons_under_holds_stay(self, lib, db_session):
        hold = _hold(lib, lib.ada)
        record, holding, item = lib.record.bib_record_id, lib.holding.holding_id, lib.copies.a.item_id
        base = f"{lib.base}/records/{record}"
        r = lib.client.delete(base)
        assert r.status_code == 409 and "A hold is waiting on this record" in _detail(r)
        assert lib.client.delete(f"/api/organizations/{lib.oid}/library/patrons/{lib.ada.patron_id}").status_code == 409
        # A copy a hold waits for can still be found missing.
        r = _send(lib.client, "patch", f"{base}/holdings/{holding}/items/{lib.copies.b.item_id}", {"status": "missing"})
        assert r.status_code == 200, r.get_json()
        _ok(_send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-1"}))
        r = _send(lib.client, "patch", f"{base}/holdings/{holding}/items/{item}", {"status": "missing"})
        assert r.status_code == 409 and "follows the hold" in _detail(r)
        assert lib.client.delete(f"{base}/holdings/{holding}/items/{item}").status_code == 409
        assert lib.client.delete(f"{base}/holdings/{holding}").status_code == 409
        _send(lib.client, "post", f"{lib.holds}/{hold['hold_id']}/cancel")
        # A copy held by itself is not withdrawn under the hold.
        one = _hold(lib, lib.ben, barcode="H-1", item_level=True)
        r = _send(lib.client, "patch", f"{base}/holdings/{holding}/items/{item}", {"withdrawn": True})
        assert r.status_code == 409
        _send(lib.client, "post", f"{lib.holds}/{one['hold_id']}/cancel")
        assert lib.client.delete(base).status_code == 200


class TestSettings:
    def test_the_hold_shelf_period_policies_and_categories(self, lib, db_session):
        settings = f"{lib.base}/settings"
        assert _ok(lib.client.get(settings))["hold_pickup_days"] == 7
        assert _send(lib.client, "put", settings, {"hold_pickup_days": 0}).status_code == 422
        assert _send(lib.client, "put", settings, {"hold_pickup_days": None}).status_code == 422
        assert _ok(_send(lib.client, "put", settings, {"hold_pickup_days": 3}))["hold_pickup_days"] == 3
        _hold(lib, lib.ada)
        aside = _ok(_send(lib.client, "post", f"{lib.holds}/put-aside", {"barcode": "H-1"}))
        assert aside["pickup_by"] == _open_days_after(_today(db_session, lib), 3).isoformat()
        policy = f"{lib.base}/loan-policies/{lib.standard.loan_policy_id}"
        assert _ok(_send(lib.client, "patch", policy, {"holds_allowed": False}))["holds_allowed"] is False
        assert _send(lib.client, "patch", policy, {"holds_allowed": None}).status_code == 422
        made = _ok(_send(lib.client, "post", f"{lib.base}/loan-policies",
                         {"name": "Short", "loan_period": 4, "loan_period_unit": "hours"}), 201)
        assert made["holds_allowed"] is True
        category = _ok(_send(lib.client, "post", f"{lib.base}/patron-categories", {"name": "Student", "max_holds": 5}), 201)
        assert category["max_holds"] == 5
        url = f"{lib.base}/patron-categories/{category['patron_category_id']}"
        assert _ok(_send(lib.client, "patch", url, {"max_holds": None}))["max_holds"] is None
        assert _send(lib.client, "patch", url, {"max_holds": 0}).status_code == 422


class TestPickupBy:
    def test_counts_the_days_the_library_is_open(self):
        from app.services.library_calendar import Calendar, Closure
        from app.services.library_holds import pickup_by

        friday = date(2026, 12, 18)
        week = Calendar(closed_weekdays=frozenset({7}))
        assert pickup_by(friday, week, 2) == date(2026, 12, 21)  # Saturday, then Monday
        holidays = Calendar(closed_weekdays=frozenset({7}), closures=(
            Closure("Holidays", date(2026, 12, 24), date(2026, 12, 26)),
        ))
        assert pickup_by(date(2026, 12, 23), holidays, 1) == date(2026, 12, 28)
        assert pickup_by(friday, Calendar(), 7) == date(2026, 12, 25)

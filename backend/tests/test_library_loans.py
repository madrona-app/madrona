"""Loans (routers/library_loans.py, services/library_loans.py): lending a
copy under the policy the circulation rules choose, renewing it by the
rules as they are now, and checking it in; the copy checked out meanwhile,
and kept in the collection.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_library_requests import _member


def _send(client, method, url, body=None):
    return getattr(client, method)(url, data=json.dumps(body or {}), content_type="application/json")


def _ok(r, status=200):
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _detail(r) -> str:
    return json.dumps(r.get_json())


@pytest.fixture
def desk(auth_setup, db_session):
    """A library in New York lending everything for 3 weeks, renewable
    twice, at most two at once; patrons and copies."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryLoanPolicy, LibraryPatron, Organization,
    )

    client, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    standard = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=3, loan_period_unit="weeks",
                                 max_renewals=2, max_loans=2)
    db_session.add(standard)
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=standard.loan_policy_id))
    record = BibRecord(organization_id=oid, title="Field guide")
    db_session.add(record)
    db_session.flush()
    holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id, call_number="QH1")
    db_session.add(holding)
    db_session.flush()

    def copy(barcode, **kw):
        item = BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=barcode, **kw)
        db_session.add(item)
        return item

    copies = NS(a=copy("L-1", enumeration="v.1"), b=copy("L-2", enumeration="v.2"), c=copy("L-3", enumeration="v.3"),
                missing=copy("L-MISS", status="missing"), library_use=copy("L-NFL", not_for_loan=True))
    ada = LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1")
    ben = LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2")
    db_session.add_all([ada, ben])
    db_session.commit()
    base = f"/api/organizations/{oid}/library"
    return NS(client=client, org=org, oid=oid, base=base, loans=f"{base}/loans", standard=standard, record=record,
              holding=holding, copies=copies, ada=ada, ben=ben)


def _lend(desk, copy, patron=None, status=201):
    patron = patron or desk.ada
    r = _send(desk.client, "post", desk.loans, {"card_number": patron.card_number, "barcode": copy.barcode})
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _expire(db_session, patron) -> None:
    """The patron's registration ended yesterday, in the library."""
    from app.models import LibraryPatron
    from app.services import library_time

    today = library_time.today(db_session, patron.organization_id)
    db_session.query(LibraryPatron).filter(LibraryPatron.patron_id == patron.patron_id).update({
        "registered_on": today - timedelta(days=400), "expires_on": today - timedelta(days=1),
    })
    db_session.commit()


def _item_status(db_session, copy) -> str:
    from app.models import BibItem

    db_session.expire_all()
    return db_session.get(BibItem, copy.item_id).status


class TestWhoIsAtTheDesk:
    """POST /loans/patron: whose card was scanned, and how they stand."""

    def _scan(self, desk, card, status=200):
        return _ok(_send(desk.client, "post", f"{desk.loans}/patron", {"card_number": card}), status)

    def test_whose_card_it_is(self, desk):
        got = self._scan(desk, " p-1 ")
        assert (got["patron_id"], got["display_name"], got["card_number"]) == (str(desk.ada.patron_id), "Okafor, Ada", "P-1")
        assert (got["cannot_borrow"], got["on_loan"], got["overdue"], got["owed"], got["holds_ready"], got["holds_waiting"]) == (
            None, 0, 0, "0.00", [], 0,
        )
        assert _ok(desk.client.get(f"{desk.loans}/patron/{desk.ada.patron_id}")) == got

    def test_what_they_have_owe_and_have_waiting(self, desk, db_session):
        from decimal import Decimal

        from app.models import BibRecord, LibraryCharge, LibraryHold, LibraryLoan, LibraryPatronCategory

        adult = LibraryPatronCategory(organization_id=desk.oid, name="Adult")
        db_session.add(adult)
        db_session.flush()
        desk.ada.category_id = adult.patron_category_id
        db_session.commit()
        late = _lend(desk, desk.copies.a)
        _lend(desk, desk.copies.b)
        _lend(desk, desk.copies.c, desk.ben)
        now = datetime.now(timezone.utc)
        db_session.query(LibraryLoan).filter(LibraryLoan.loan_id == late["loan_id"]).update({
            "loaned_at": now - timedelta(days=30), "due_at": now - timedelta(days=9),
        })
        db_session.add(LibraryCharge(organization_id=desk.oid, patron_id=desk.ada.patron_id, kind="manual",
                                     amount=Decimal("2.50"), outstanding=Decimal("1.50")))
        today = now.date()
        atlas = BibRecord(organization_id=desk.oid, title="Atlas")
        db_session.add(atlas)
        db_session.flush()
        for status, who, record, extra in (
            ("ready", desk.ada, desk.record, {"item_id": desk.copies.missing.item_id, "ready_at": now, "pickup_by": today}),
            ("waiting", desk.ada, atlas, {}), ("waiting", desk.ben, atlas, {}),
        ):
            db_session.add(LibraryHold(organization_id=desk.oid, patron_id=who.patron_id, status=status,
                                       bib_record_id=record.bib_record_id, **extra))
        db_session.commit()
        got = self._scan(desk, "P-1")
        assert (got["category_name"], got["on_loan"], got["overdue"], got["owed"]) == ("Adult", 2, 1, "1.50")
        assert [(h["record"]["title"], h["pickup_by"]) for h in got["holds_ready"]] == [("Field guide", today.isoformat())]
        assert got["holds_waiting"] == 1

    def test_why_they_cannot_borrow(self, desk, db_session):
        _expire(db_session, desk.ada)
        assert "registration ended on" in self._scan(desk, "P-1")["cannot_borrow"]
        _ok(_send(desk.client, "post", f"{desk.base}/patrons/{desk.ben.patron_id}/blocks", {
            "reason": "Books not brought back", "message": "Please see Mo",
        }), 201)
        ben = self._scan(desk, "P-2")
        assert ben["blocked"] and "Please see Mo" in ben["cannot_borrow"] and "not brought back" not in ben["cannot_borrow"]

    def test_a_card_no_one_has(self, desk):
        assert "No patron in this library has that card number" in json.dumps(self._scan(desk, "P-9", 404))
        self._scan(desk, " ", 422)

    def test_logged_as_seeing_their_record(self, desk, db_session):
        from app.models import LibraryPatronRead

        self._scan(desk, "P-1")
        _ok(desk.client.get(f"{desk.loans}/patron/{desk.ada.patron_id}"))
        rows = db_session.query(LibraryPatronRead).filter(LibraryPatronRead.organization_id == desk.oid).all()
        assert [(r.patron_id, r.what, r.times) for r in rows] == [(desk.ada.patron_id, "record", 2)]

    def test_only_this_librarys_patrons(self, desk, db_session):
        import uuid

        from app.models import LibraryPatron, Organization

        other = Organization(name="Elsewhere", slug=f"elsewhere-{uuid.uuid4().hex[:8]}")
        db_session.add(other)
        db_session.flush()
        theirs = LibraryPatron(organization_id=other.organization_id, family_name="Stranger", card_number="X-1")
        db_session.add(theirs)
        db_session.commit()
        self._scan(desk, "X-1", 404)
        assert desk.client.get(f"{desk.loans}/patron/{theirs.patron_id}").status_code == 404


class TestWhenItIsDue:
    """In the library's own time, whoever asks and from wherever."""

    def test_by_the_day(self, desk):
        loan = _lend(desk, desk.copies.a)
        day = datetime.fromisoformat(loan["loaned_at"]).astimezone(ZoneInfo("America/New_York")).date()
        assert (loan["due_on"], loan["due_time"]) == ((day + timedelta(weeks=3)).isoformat(), None)

    def test_by_the_day_still_when_the_time_zone_changes(self, desk, db_session):
        from app.models import LibraryLoan, Organization

        db_session.query(Organization).filter(Organization.organization_id == desk.oid).update({"timezone": "UTC"})
        db_session.commit()
        loan, hourly, back = _lend(desk, desk.copies.a), _lend(desk, desk.copies.b), _lend(desk, desk.copies.c, desk.ben)
        at = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=2)
        at = at.replace(minute=30)
        db_session.query(LibraryLoan).filter(LibraryLoan.loan_id == hourly["loan_id"]).update({"due_at": at})
        db_session.commit()
        _ok(_send(desk.client, "post", f"{desk.loans}/check-in", {"barcode": "L-3"}))
        _ok(_send(desk.client, "patch", f"/api/organizations/{desk.oid}", {"timezone": "America/New_York"}))

        def due(x):
            db_session.expire_all()
            return db_session.get(LibraryLoan, x["loan_id"]).due_at

        now = _ok(desk.client.get(f"{desk.loans}/{loan['loan_id']}"))
        assert (now["due_on"], now["due_time"]) == (loan["due_on"], None)
        assert due(loan).astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M") == f"{loan['due_on']} 23:59"
        # The moment, for one due at a time; and what is back is as it was.
        assert due(hourly) == at
        assert due(back) == datetime.fromisoformat(back["due_at"])

    def test_by_the_hour(self, desk, db_session):
        desk.standard.loan_period, desk.standard.loan_period_unit = 2, "hours"
        db_session.commit()
        loan = _lend(desk, desk.copies.a)
        due = datetime.fromisoformat(loan["due_at"]).astimezone(ZoneInfo("America/New_York"))
        assert loan["due_on"] == due.date().isoformat()
        # Due at 23:59 by chance, it is due by the close of the day.
        assert loan["due_time"] == (None if (due.hour, due.minute) == (23, 59) else f"{due:%H:%M}")


class TestCheckingOut:
    def test_lent_under_the_rules_policy_due_at_the_close_of_the_last_day(self, desk, db_session):
        loan = _lend(desk, desk.copies.a)
        assert (loan["patron"]["display_name"], loan["item"]["barcode"], loan["item"]["status"]) == (
            "Okafor, Ada", "L-1", "checked_out",
        )
        assert loan["loan_policy"] == {"id": str(desk.standard.loan_policy_id), "name": "Standard", "max_renewals": 2}
        assert (loan["renewals"], loan["overdue"], loan["returned_at"], bool(loan["loaned_by"])) == (0, False, None, True)
        due = datetime.fromisoformat(loan["due_at"]).astimezone(ZoneInfo("America/New_York"))
        loaned = datetime.fromisoformat(loan["loaned_at"]).astimezone(ZoneInfo("America/New_York"))
        assert (due.date() - loaned.date(), due.hour, due.minute) == (timedelta(weeks=3), 23, 59)
        assert _item_status(db_session, desk.copies.a) == "checked_out"

    def test_only_a_copy_on_the_shelf(self, desk):
        _lend(desk, desk.copies.a)
        r = _send(desk.client, "post", desk.loans, {"card_number": "P-2", "barcode": "L-1"})
        assert r.status_code == 409 and "on loan already" in _detail(r)
        r = _send(desk.client, "post", desk.loans, {"card_number": "P-1", "barcode": "L-MISS"})
        assert r.status_code == 409 and "\\u201cMissing\\u201d" in _detail(r)
        r = _send(desk.client, "post", desk.loans, {"card_number": "P-1", "barcode": "L-NFL"})
        assert r.status_code == 409 and "for use in the library only" in _detail(r)

    def test_a_copy_requested_in_the_reading_room_is_not_lent(self, desk):
        placed = _send(desk.client, "post", f"{desk.base}/requests", {"card_number": "P-2", "barcode": "L-2"})
        assert placed.status_code == 201
        r = _send(desk.client, "post", desk.loans, {"card_number": "P-1", "barcode": "L-2"})
        assert r.status_code == 409 and "\\u201cPaged\\u201d" in _detail(r)

    def test_with_no_rule_nothing_is_lent(self, desk, db_session):
        from app.models import LibraryCirculationRule

        db_session.query(LibraryCirculationRule).delete()
        db_session.commit()
        r = _send(desk.client, "post", desk.loans, {"card_number": "P-1", "barcode": "L-1"})
        assert r.status_code == 409 and "No circulation rule covers this copy" in _detail(r)

    def test_the_patron_must_be_registered_and_not_blocked(self, desk, db_session):
        from app.models import LibraryPatronBlock

        _expire(db_session, desk.ada)
        db_session.add(LibraryPatronBlock(organization_id=desk.oid, patron_id=desk.ben.patron_id,
                                          reason="Damaged a map", message="Please see the librarian"))
        db_session.commit()
        r = _send(desk.client, "post", desk.loans, {"card_number": "P-1", "barcode": "L-1"})
        assert r.status_code == 409 and "renew it before borrowing" in _detail(r)
        r = _send(desk.client, "post", desk.loans, {"card_number": "P-2", "barcode": "L-1"})
        assert r.status_code == 409 and "so they can\\u2019t borrow" in _detail(r)
        assert "Please see the librarian" in _detail(r) and "Damaged a map" not in _detail(r)

    def test_no_more_at_once_than_the_policy_allows(self, desk):
        _lend(desk, desk.copies.a)
        _lend(desk, desk.copies.b)
        r = _send(desk.client, "post", desk.loans, {"card_number": "P-1", "barcode": "L-3"})
        assert r.status_code == 409 and "has 2 loans under \\u201cStandard\\u201d already" in _detail(r)
        # Someone else may still borrow it.
        _lend(desk, desk.copies.c, desk.ben)

    def test_naming_the_patron_and_the_copy(self, desk):
        for body, status in (
            ({"card_number": "NOPE", "barcode": "L-1"}, 400),
            ({"card_number": "P-1", "barcode": "NOPE"}, 400),
            ({"card_number": "P-1"}, 422),
            ({"barcode": "L-1"}, 422),
            ({"card_number": "P-1", "patron_id": str(desk.ada.patron_id), "barcode": "L-1"}, 422),
        ):
            assert _send(desk.client, "post", desk.loans, body).status_code == status, body
        assert _send(desk.client, "post", desk.loans, {"patron_id": str(desk.ada.patron_id), "item_id": str(desk.copies.a.item_id)}).status_code == 201


class TestRenewing:
    def test_renewed_by_the_policy_until_it_allows_no_more(self, desk, db_session):
        from app.models import LibraryLoan

        loan = _lend(desk, desk.copies.a)
        # Lent a week ago, due in two weeks.
        db_session.query(LibraryLoan).filter(LibraryLoan.loan_id == loan["loan_id"]).update({
            "loaned_at": datetime.now(timezone.utc) - timedelta(days=7),
            "due_at": datetime.now(timezone.utc) + timedelta(days=14),
        })
        db_session.commit()
        url = f"{desk.loans}/{loan['loan_id']}"
        first = _ok(_send(desk.client, "post", f"{url}/renew"))
        assert first["renewals"] == 1 and first["last_renewed_at"]
        due = datetime.fromisoformat(first["due_at"]).astimezone(ZoneInfo("America/New_York"))
        assert due.date() - datetime.now(ZoneInfo("America/New_York")).date() == timedelta(weeks=3)
        assert _ok(_send(desk.client, "post", f"{url}/renew"))["renewals"] == 2
        r = _send(desk.client, "post", f"{url}/renew")
        assert r.status_code == 409 and "renewed 2 times, the most \\u201cStandard\\u201d allows" in _detail(r)

    def test_by_the_rules_as_they_are_now(self, desk, db_session):
        from app.models import LibraryCirculationRule, LibraryLoanPolicy

        loan = _lend(desk, desk.copies.a)
        url = f"{desk.loans}/{loan['loan_id']}/renew"
        # A shorter policy now: the due date never moves earlier.
        short = LibraryLoanPolicy(organization_id=desk.oid, name="Short", loan_period=1, loan_period_unit="days", max_renewals=5)
        db_session.add(short)
        db_session.flush()
        db_session.query(LibraryCirculationRule).update({"loan_policy_id": short.loan_policy_id})
        db_session.commit()
        renewed = _ok(_send(desk.client, "post", url))
        assert (renewed["loan_policy"]["name"], renewed["due_at"]) == ("Short", loan["due_at"])
        # A policy that no longer lends refuses.
        never = LibraryLoanPolicy(organization_id=desk.oid, name="Reading room only", loanable=False)
        db_session.add(never)
        db_session.flush()
        db_session.query(LibraryCirculationRule).update({"loan_policy_id": never.loan_policy_id})
        db_session.commit()
        r = _send(desk.client, "post", url)
        assert r.status_code == 409 and "can't be renewed" in _detail(r) and "Reading room only" in _detail(r)

    def test_not_renewable_policy_blocked_patron_and_closed_loan(self, desk, db_session):
        from app.models import LibraryLoanPolicy, LibraryPatronBlock

        loan = _lend(desk, desk.copies.a)
        url = f"{desk.loans}/{loan['loan_id']}"
        db_session.query(LibraryLoanPolicy).update({"max_renewals": 0})
        db_session.commit()
        r = _send(desk.client, "post", f"{url}/renew")
        assert r.status_code == 409 and "Loans under \\u201cStandard\\u201d can't be renewed" in _detail(r)
        db_session.query(LibraryLoanPolicy).update({"max_renewals": 2})
        db_session.add(LibraryPatronBlock(organization_id=desk.oid, patron_id=desk.ada.patron_id, reason="x"))
        db_session.commit()
        r = _send(desk.client, "post", f"{url}/renew")
        assert r.status_code == 409 and "renew loans" in _detail(r)
        # Checking in is always allowed.
        _ok(_send(desk.client, "post", f"{url}/check-in"))
        r = _send(desk.client, "post", f"{url}/renew")
        assert r.status_code == 409 and "closed" in _detail(r)


class TestCheckingIn:
    def test_by_barcode_back_on_the_shelf(self, desk, db_session):
        loan = _lend(desk, desk.copies.a)
        back = _ok(_send(desk.client, "post", f"{desk.loans}/check-in", {"barcode": " L-1 "}))
        assert back["loan_id"] == loan["loan_id"] and back["returned_at"] and back["returned_by"]
        assert back["item"]["status"] == "available" and _item_status(db_session, desk.copies.a) == "available"
        r = _send(desk.client, "post", f"{desk.loans}/check-in", {"barcode": "L-1"})
        assert r.status_code == 409 and "isn't on loan" in _detail(r)
        r = _send(desk.client, "post", f"{desk.loans}/{loan['loan_id']}/check-in")
        assert r.status_code == 409 and "checked in already" in _detail(r)
        # Lent again.
        assert _lend(desk, desk.copies.a, desk.ben)["loan_id"] != loan["loan_id"]

    def test_whatever_the_patrons_state(self, desk, db_session):
        loan = _lend(desk, desk.copies.a)
        _expire(db_session, desk.ada)
        assert _ok(_send(desk.client, "post", f"{desk.loans}/{loan['loan_id']}/check-in"))["returned_at"]


class TestLists:
    def test_open_overdue_and_returned(self, desk, db_session):
        from app.models import LibraryLoan

        first = _lend(desk, desk.copies.a)
        second = _lend(desk, desk.copies.b)
        late = _lend(desk, desk.copies.c, desk.ben)
        db_session.query(LibraryLoan).filter(LibraryLoan.loan_id == late["loan_id"]).update({
            "loaned_at": datetime.now(timezone.utc) - timedelta(days=30),
            "due_at": datetime.now(timezone.utc) - timedelta(days=2),
        })
        db_session.commit()
        _ok(_send(desk.client, "post", f"{desk.loans}/{second['loan_id']}/check-in"))

        def ids(query=""):
            return [x["loan_id"] for x in _ok(desk.client.get(f"{desk.loans}{query}"))["items"]]

        assert ids() == [late["loan_id"], first["loan_id"]]
        overdue = _ok(desk.client.get(f"{desk.loans}?status=overdue"))["items"]
        assert [(x["loan_id"], x["overdue"]) for x in overdue] == [(late["loan_id"], True)]
        assert ids("?status=returned") == [second["loan_id"]]
        assert set(ids("?status=all")) == {first["loan_id"], second["loan_id"], late["loan_id"]}
        assert ids(f"?patron_id={desk.ben.patron_id}") == [late["loan_id"]]
        assert ids(f"?item_id={desk.copies.a.item_id}") == [first["loan_id"]]
        assert ids("?q=lund") == [late["loan_id"]]
        assert ids("?q=L-1") == [first["loan_id"]]
        assert ids("?q=field&status=all&limit=1&offset=1") and _ok(desk.client.get(f"{desk.loans}?q=field&status=all"))["total"] == 3
        assert _ok(desk.client.get(f"{desk.loans}/{first['loan_id']}"))["loan_id"] == first["loan_id"]


class TestTheCopyStaysInTheCollection:
    def test_a_copy_on_loan_keeps_its_status_and_is_not_deleted(self, desk):
        _lend(desk, desk.copies.a)
        item_url = f"{desk.base}/records/{desk.record.bib_record_id}/holdings/{desk.holding.holding_id}/items/{desk.copies.a.item_id}"
        for body in ({"status": "missing"}, {"withdrawn": True}):
            r = _send(desk.client, "patch", item_url, body)
            assert r.status_code == 409 and "on loan" in _detail(r), body
        for url in (item_url, f"{desk.base}/records/{desk.record.bib_record_id}/holdings/{desk.holding.holding_id}",
                    f"{desk.base}/records/{desk.record.bib_record_id}"):
            r = _send(desk.client, "delete", url)
            assert r.status_code == 409 and "on loan" in _detail(r), url
        r = _send(desk.client, "delete", f"{desk.base}/patrons/{desk.ada.patron_id}")
        assert r.status_code == 409 and "has 1 copy on loan" in _detail(r)

    def test_closed_loans_outlive_the_copy_and_the_patron(self, desk):
        loan = _lend(desk, desk.copies.a)
        _ok(_send(desk.client, "post", f"{desk.loans}/{loan['loan_id']}/check-in"))
        item_url = f"{desk.base}/records/{desk.record.bib_record_id}/holdings/{desk.holding.holding_id}/items/{desk.copies.a.item_id}"
        _ok(_send(desk.client, "delete", item_url))
        _ok(_send(desk.client, "delete", f"{desk.base}/patrons/{desk.ada.patron_id}"))
        kept = _ok(desk.client.get(f"{desk.loans}/{loan['loan_id']}"))
        assert (kept["patron"], kept["item"], kept["loan_policy"]["name"]) == (None, None, "Standard")


class TestDatabase:
    def test_one_open_loan_per_copy_and_dates_in_order(self, desk, db_session):
        from app.models import LibraryLoan

        now = datetime.now(timezone.utc)
        db_session.add(LibraryLoan(organization_id=desk.oid, item_id=desk.copies.a.item_id, loaned_at=now, due_at=now + timedelta(days=1)))
        db_session.flush()
        for bad in (
            dict(item_id=desk.copies.a.item_id, due_at=now + timedelta(days=1)),
            dict(item_id=desk.copies.b.item_id, due_at=now - timedelta(days=1)),
            dict(item_id=desk.copies.b.item_id, due_at=now + timedelta(days=1), returned_at=now - timedelta(days=1)),
            dict(item_id=desk.copies.b.item_id, due_at=now + timedelta(days=1), renewals=-1),
        ):
            with pytest.raises(IntegrityError):
                with db_session.begin_nested():
                    db_session.add(LibraryLoan(organization_id=desk.oid, loaned_at=now, **bad))
                    db_session.flush()


def test_loans_take_the_circulation_permissions(desk, client, db_session):
    loan = _lend(desk, desk.copies.a)
    looker = AuthenticatedClient(client, _member(db_session, desk.org, ["library.view", "library.circulation.view"]))
    assert looker.get(desk.loans).get_json()["total"] == 1
    assert looker.get(f"{desk.loans}/patron/{desk.ada.patron_id}").status_code == 200
    for url, body in ((desk.loans, {"card_number": "P-2", "barcode": "L-2"}), (f"{desk.loans}/check-in", {"barcode": "L-1"}),
                      (f"{desk.loans}/patron", {"card_number": "P-2"}),
                      (f"{desk.loans}/{loan['loan_id']}/renew", None), (f"{desk.loans}/{loan['loan_id']}/check-in", None)):
        assert _send(looker, "post", url, body).status_code == 403, url
    others = AuthenticatedClient(client, _member(db_session, desk.org, ["library.view", "library.edit", "library.patrons.view"]))
    assert others.get(desk.loans).status_code == 403
    assert others.get(f"{desk.loans}/patron/{desk.ada.patron_id}").status_code == 403
    # A desk that scans a card and a barcode needs no patron permissions.
    desk_staff = AuthenticatedClient(client, _member(db_session, desk.org, [
        "library.view", "library.circulation.view", "library.circulation.edit",
    ]))
    assert _send(desk_staff, "post", f"{desk.loans}/patron", {"card_number": "P-2"}).status_code == 200
    assert _send(desk_staff, "post", desk.loans, {"card_number": "P-2", "barcode": "L-2"}).status_code == 201
    assert _send(desk_staff, "post", f"{desk.loans}/check-in", {"barcode": "L-1"}).status_code == 200


def test_the_app_must_be_on(desk, db_session):
    enable_app(db_session, desk.oid, "library", enabled=False)
    db_session.commit()
    r = desk.client.get(desk.loans)
    assert r.status_code == 403 and "app_not_enabled" in _detail(r)

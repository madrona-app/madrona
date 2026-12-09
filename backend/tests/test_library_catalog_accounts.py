"""Patron accounts in the public library catalog
(routers/discover_library_patron.py): a signed-in patron's loans, renewing
them, their holds, placing and cancelling them.

Invariants under test:
  * accounts are their own switch; renewals, holds and requests each need
    it and their own, and are 404 without them, while what the patron has
    stays theirs to see;
  * a patron sees, renews and cancels only their own loans and holds;
  * renewing and holding follow the desk's rules, said to the patron in
    their own terms (never a policy's name, never a block's staff reason);
  * holds are placed only on titles, and filled only by copies, the public
    catalog shows;
  * a cancelled hold's copy goes to the next hold, as at the desk;
  * the writes are CSRF-checked.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from app.services import library_patron_sessions as sessions
from app.services import library_time
from tests.conftest import enable_app

ZONE = ZoneInfo("America/New_York")


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library in New York with its catalog open to patron accounts, with
    renewals and holds on; lending everything for 3 weeks, renewable twice.
    A title with two copies and a hidden holding; a reference title; a
    hidden title; a title lent only from a hidden holding. Three patrons."""
    from app.models import (
        BibHolding, BibItem, BibRecord, DiscoverConfig, LibraryCirculationRule, LibraryLoanPolicy, LibraryPatron,
        LibraryPatronCategory, LibrarySettings, Organization,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    enable_app(db_session, oid, "discover")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    db_session.add(DiscoverConfig(organization_id=oid, library_catalog_enabled=True))
    db_session.add(LibrarySettings(
        organization_id=oid, catalog_accounts_enabled=True, catalog_renewals_enabled=True, catalog_holds_enabled=True,
    ))
    standard = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=3, loan_period_unit="weeks",
                                 max_renewals=2)
    db_session.add(standard)
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=standard.loan_policy_id))

    def title(name, **kw):
        record = BibRecord(organization_id=oid, title=name, **kw)
        db_session.add(record)
        db_session.flush()
        return record

    def holding(record, **kw):
        h = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id, **kw)
        db_session.add(h)
        db_session.flush()
        return h

    def copy(on, barcode, **kw):
        item = BibItem(organization_id=oid, holding_id=on.holding_id, barcode=barcode, **kw)
        db_session.add(item)
        return item

    guide = title("Field guide")
    shelf, hidden_shelf = holding(guide), holding(guide, suppressed=True)
    atlas = title("Atlas")
    secret = title("Secret papers", suppressed=True)
    store = title("Store copy")
    copies = NS(
        a=copy(shelf, "H-1", copy_number="1"), b=copy(shelf, "H-2", copy_number="2"),
        in_hidden=copy(hidden_shelf, "H-9"),
        atlas=copy(holding(atlas), "R-1", not_for_loan=True),
        secret=copy(holding(secret), "S-1"),
        stored=copy(holding(store, suppressed=True), "X-1"),
    )
    one_hold = LibraryPatronCategory(organization_id=oid, name="Visitor", max_holds=1)
    db_session.add(one_hold)
    db_session.flush()
    people = [
        LibraryPatron(organization_id=oid, family_name=family, given_names=given, card_number=card,
                      email=f"{given.lower()}@example.com")
        for family, given, card in (("Okafor", "Ada", "P-1"), ("Lund", "Ben", "P-2"), ("Cruz", "Cy", "P-3"))
    ]
    people[2].category_id = one_hold.patron_category_id
    db_session.add_all(people)
    db_session.commit()
    desk = f"/api/organizations/{oid}/library"
    slug = db_session.query(Organization.slug).filter(Organization.organization_id == oid).scalar()
    return NS(staff=staff, client=client, db=db_session, oid=oid, slug=slug, desk=desk,
              base=f"/api/discover/{slug}/library/patron", standard=standard,
              guide=guide, atlas=atlas, secret=secret, store=store, copies=copies,
              ada=people[0], ben=people[1], cy=people[2])


def _desk(lib, method, path, body=None, status=None):
    r = getattr(lib.staff, method)(f"{lib.desk}{path}", data=json.dumps(body or {}), content_type="application/json")
    if status is not None:
        assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _lend(lib, copy, patron):
    return _desk(lib, "post", "/loans", {"card_number": patron.card_number, "barcode": copy.barcode}, 201)


def _check_in(lib, copy):
    return _desk(lib, "post", "/loans/check-in", {"barcode": copy.barcode}, 200)


def _desk_hold(lib, patron, record):
    return _desk(lib, "post", "/holds", {"card_number": patron.card_number, "bib_record_id": str(record.bib_record_id)}, 201)


def _sign_in(lib, patron):
    """Sign ``patron`` in; a later sign-in replaces the session cookie."""
    token = sessions.issue_login_token(lib.db, patron)
    lib.db.commit()
    res = lib.client.post(f"{lib.base}/sign-in/exchange", json={"token": token})
    assert res.status_code == 200, res.json


def _get(lib, path):
    res = lib.client.get(f"{lib.base}{path}")
    assert res.status_code == 200, (res.status_code, res.json)
    return res.json


def _post(lib, path, body=None):
    return lib.client.post(f"{lib.base}{path}", json=body or {})


def _message(res) -> str:
    return res.json["error"]["message"]


def _set(lib, **flags):
    from app.models import LibrarySettings

    lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(flags)
    lib.db.commit()


def _hold(lib, record=None, **body):
    return _post(lib, "/holds", {"bib_record_id": str((record or lib.guide).bib_record_id), **body})


def _block(lib, patron, **kw):
    from app.models import LibraryPatronBlock

    lib.db.add(LibraryPatronBlock(organization_id=lib.oid, patron_id=patron.patron_id, **kw))
    lib.db.commit()


# =============================================================================
# Switches
# =============================================================================


class TestSwitches:
    def test_the_session_says_what_patrons_may_do(self, lib):
        assert _get(lib, "/session")["features"] == {"pins": False, "renewals": True, "holds": True, "requests": False}
        _set(lib, catalog_renewals_enabled=False, catalog_requests_enabled=True)
        assert _get(lib, "/session")["features"] == {"pins": False, "renewals": False, "holds": True, "requests": True}

    def test_nothing_without_accounts_whatever_else_is_on(self, lib):
        _set(lib, catalog_accounts_enabled=False, catalog_requests_enabled=True)
        assert lib.client.get(f"{lib.base}/session").status_code == 404
        for path in ("/loans", "/holds", "/requests"):
            assert lib.client.get(f"{lib.base}{path}").status_code == 404, path

    def test_with_accounts_only_the_patron_sees_but_does_nothing(self, lib):
        loan = _lend(lib, lib.copies.a, lib.ada)
        _desk_hold(lib, lib.ben, lib.guide)
        _set(lib, catalog_renewals_enabled=False, catalog_holds_enabled=False)
        _sign_in(lib, lib.ada)
        loans = _get(lib, "/loans")
        assert [(x["loan_id"], x["can_renew"], x["renew_problem"]) for x in loans["loans"]] == [
            (loan["loan_id"], False, None),
        ]
        assert loans["cannot_renew"] is None
        res = _post(lib, f"/loans/{loan['loan_id']}/renew")
        assert res.status_code == 404 and _message(res) == "This library doesn't take renewals from its online catalog."
        holds = _get(lib, "/holds")
        assert (holds["open"], holds["cannot_hold"]) == ([], None)
        assert _hold(lib).status_code == 404
        assert _get(lib, "/requests")["open"] == []
        assert _post(lib, "/requests", {"item_id": str(lib.copies.b.item_id)}).status_code == 404

    def test_the_public_record_offers_copies_for_holds(self, lib):
        url = f"/api/discover/{lib.slug}/library/records/{lib.guide.bib_record_id}"
        record = lib.client.get(url).json
        assert (record["holds_enabled"], record["requests_enabled"]) == (True, False)
        items = [i for h in record["holdings"] for i in h["items"]]
        assert {i["item_id"] for i in items} == {str(lib.copies.a.item_id), str(lib.copies.b.item_id)}
        assert all("requestable" not in i for i in items)
        _set(lib, catalog_holds_enabled=False)
        record = lib.client.get(url).json
        assert record["holds_enabled"] is False
        assert all("item_id" not in i for h in record["holdings"] for i in h["items"])

    def test_the_writes_are_csrf_checked(self, lib):
        from app.models import LibraryHold

        loan = _lend(lib, lib.copies.a, lib.ada)
        _sign_in(lib, lib.ben)
        hold = _hold(lib, lib.guide).json
        _sign_in(lib, lib.ada)
        for path, body in ((f"/loans/{loan['loan_id']}/renew", {}),
                           ("/holds", {"bib_record_id": str(lib.guide.bib_record_id)}),
                           (f"/holds/{hold['hold_id']}/cancel", {})):
            res = lib.client.post(f"{lib.base}{path}", json=body, headers={"X-CSRF-Token": ""})
            assert res.status_code == 403 and res.json["error"]["code"] == "csrf_error", path
        lib.db.expire_all()
        assert lib.db.query(LibraryHold).filter(LibraryHold.status == "waiting").count() == 1


# =============================================================================
# Loans
# =============================================================================


class TestLoans:
    def test_open_loans_soonest_due_first_in_the_librarys_time(self, lib):
        from app.models import LibraryLoan

        later = _lend(lib, lib.copies.a, lib.ada)
        sooner = _lend(lib, lib.copies.b, lib.ada)
        _lend(lib, lib.copies.in_hidden, lib.ben)
        back = _lend(lib, lib.copies.stored, lib.ada)
        _check_in(lib, lib.copies.stored)
        # One due at 3 pm (an hourly loan), sooner than the other.
        due = datetime.combine(date.today() + timedelta(days=2), time(15, 0), tzinfo=ZONE)
        lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(sooner["loan_id"])).update({"due_at": due})
        lib.db.commit()
        _sign_in(lib, lib.ada)
        loans = _get(lib, "/loans")["loans"]
        assert [x["loan_id"] for x in loans] == [sooner["loan_id"], later["loan_id"]]
        assert back["loan_id"] not in {x["loan_id"] for x in loans}
        first, second = loans
        assert (first["due_on"], first["due_time"], first["title"], first["copy"]) == (
            due.date().isoformat(), "15:00", "Field guide", "copy 2",
        )
        local_due = datetime.fromisoformat(later["due_at"]).astimezone(ZONE)
        assert (second["due_time"], second["due_on"]) == (None, local_due.date().isoformat())
        assert (second["overdue"], second["renewals"], second["can_renew"], second["bib_record_id"]) == (
            False, 0, True, str(lib.guide.bib_record_id),
        )

    def test_renewing_until_the_policy_allows_no_more(self, lib):
        loan = _lend(lib, lib.copies.a, lib.ada)
        _sign_in(lib, lib.ada)
        for n in (1, 2):
            res = _post(lib, f"/loans/{loan['loan_id']}/renew")
            assert res.status_code == 200, res.json
            assert res.json["renewals"] == n
        assert res.json["can_renew"] is False
        assert res.json["renew_problem"] == "You've renewed this loan 2 times, as often as the library allows."
        refused = _post(lib, f"/loans/{loan['loan_id']}/renew")
        assert refused.status_code == 409 and "Standard" not in _message(refused)
        assert _message(refused) == "You've renewed this loan 2 times, as often as the library allows."

    def test_not_while_someone_else_waits(self, lib):
        loan = _lend(lib, lib.copies.a, lib.ada)
        _lend(lib, lib.copies.b, lib.cy)
        _desk_hold(lib, lib.ben, lib.guide)
        _sign_in(lib, lib.ada)
        listed = _get(lib, "/loans")["loans"][0]
        said = "Someone else is waiting for this title, so it can't be renewed."
        assert (listed["can_renew"], listed["renew_problem"]) == (False, said)
        res = _post(lib, f"/loans/{loan['loan_id']}/renew")
        assert res.status_code == 409 and _message(res) == said

    def test_a_block_says_the_librarys_message_never_its_reason(self, lib):
        loan = _lend(lib, lib.copies.a, lib.ada)
        _block(lib, lib.ada, reason="Owes for a lost atlas", message="Please see the circulation desk.")
        _sign_in(lib, lib.ada)
        listed = _get(lib, "/loans")
        said = "You can't renew loans. Please see the circulation desk."
        assert listed["cannot_renew"] == said
        assert (listed["loans"][0]["can_renew"], listed["loans"][0]["renew_problem"]) == (False, None)
        res = _post(lib, f"/loans/{loan['loan_id']}/renew")
        assert res.status_code == 409 and _message(res) == said
        assert "lost atlas" not in json.dumps(listed) + json.dumps(res.json)

    def test_only_ones_own(self, lib):
        bens = _lend(lib, lib.copies.a, lib.ben)
        _sign_in(lib, lib.ada)
        assert _get(lib, "/loans")["loans"] == []
        assert _post(lib, f"/loans/{bens['loan_id']}/renew").status_code == 404

    def test_a_hidden_title_is_listed_without_a_link(self, lib):
        _lend(lib, lib.copies.secret, lib.ada)
        _sign_in(lib, lib.ada)
        listed = _get(lib, "/loans")["loans"][0]
        assert (listed["title"], listed["bib_record_id"]) == ("Secret papers", None)


# =============================================================================
# Holds
# =============================================================================


class TestPlacingHolds:
    def test_on_a_title_in_the_queue(self, lib):
        from app.models import LibraryHold

        _desk_hold(lib, lib.ben, lib.guide)
        _sign_in(lib, lib.ada)
        res = _hold(lib)
        assert res.status_code == 201, res.json
        hold = res.json
        assert (hold["status"], hold["status_label"], hold["title"], hold["queue_position"], hold["item_level"]) == (
            "waiting", "Waiting", "Field guide", 2, False,
        )
        assert hold["suspended"] is False
        assert hold["copy"] is None and hold["can_cancel"] is True
        row = lib.db.get(LibraryHold, uuid.UUID(hold["hold_id"]))
        assert (row.placed_online, row.placed_by_id) == (True, None)

    def test_on_one_copy_with_a_last_day(self, lib):
        _sign_in(lib, lib.ada)
        last = (date.today() + timedelta(days=30)).isoformat()
        hold = _hold(lib, item_id=str(lib.copies.b.item_id), expires_on=last).json
        assert (hold["item_level"], hold["copy"], hold["expires_on"]) == (True, "copy 2", last)

    def test_what_the_patron_is_told(self, lib):
        _sign_in(lib, lib.ada)
        assert _hold(lib).status_code == 201
        again = _hold(lib)
        assert again.status_code == 409 and _message(again) == "You have a hold on this title already."
        # A volume of a title they hold already: said as what they hold.
        volume = _hold(lib, item_id=str(lib.copies.b.item_id))
        assert volume.status_code == 409 and _message(volume) == "You have a hold on this title already."
        atlas = _hold(lib, lib.atlas)
        assert atlas.status_code == 409
        assert _message(atlas) == "No copy of this title can be held for you. Ask the library if you need it."
        past = _hold(lib, lib.atlas, expires_on=(date.today() - timedelta(days=3)).isoformat())
        assert past.status_code == 422

    def test_not_a_title_on_loan_to_them(self, lib):
        _lend(lib, lib.copies.a, lib.ada)
        _sign_in(lib, lib.ada)
        res = _hold(lib)
        assert res.status_code == 409 and _message(res) == "You have a copy of this title on loan already."

    def test_the_categorys_limit(self, lib):
        _sign_in(lib, lib.cy)
        assert _hold(lib).status_code == 201
        from app.models import BibHolding, BibItem, BibRecord

        record = BibRecord(organization_id=lib.oid, title="Second title")
        lib.db.add(record)
        lib.db.flush()
        h = BibHolding(organization_id=lib.oid, bib_record_id=record.bib_record_id)
        lib.db.add(h)
        lib.db.flush()
        lib.db.add(BibItem(organization_id=lib.oid, holding_id=h.holding_id, barcode="T-1"))
        lib.db.commit()
        res = _hold(lib, record)
        assert res.status_code == 409
        assert _message(res) == "You have 1 hold already, as many as the library allows you. Cancel one to place another."

    def test_only_what_the_catalog_shows(self, lib):
        _sign_in(lib, lib.ada)
        assert _hold(lib, lib.secret).status_code == 404
        hidden_copy = _hold(lib, item_id=str(lib.copies.in_hidden.item_id))
        assert hidden_copy.status_code == 404
        not_this_title = _hold(lib, item_id=str(lib.copies.atlas.item_id))
        assert not_this_title.status_code == 404
        # Its only copy to lend is in a holding the catalog hides.
        stored = _hold(lib, lib.store)
        assert stored.status_code == 409 and _message(stored) == "This title has no copies to hold."
        assert _hold(lib, bib_record_id=str(uuid.uuid4())).status_code == 404

    def test_a_patron_stopped_is_told_why(self, lib):
        from app.models import LibraryPatron

        _block(lib, lib.ada, reason="Staff only", message=None, ends_on=date.today() + timedelta(days=5))
        _sign_in(lib, lib.ada)
        res = _hold(lib)
        until = library_time.day_text(date.today() + timedelta(days=5))
        assert res.status_code == 409
        assert _message(res) == f"You can't place holds until {until}. Please contact the library."
        assert _get(lib, "/holds")["cannot_hold"] == _message(res)
        lib.db.query(LibraryPatron).filter(LibraryPatron.patron_id == lib.ben.patron_id).update(
            {"expires_on": date.today() - timedelta(days=400), "registered_on": date.today() - timedelta(days=800)})
        lib.db.commit()
        _sign_in(lib, lib.ben)
        res = _hold(lib)
        assert res.status_code == 409 and _message(res).startswith("Your registration ended on ")
        assert _message(res).endswith("then you can place holds again.")


class TestMyHolds:
    def test_ready_first_then_waiting_then_the_last_month(self, lib):
        from app.models import LibraryHold

        _lend(lib, lib.copies.a, lib.ben)
        _lend(lib, lib.copies.b, lib.cy)
        _sign_in(lib, lib.ada)
        waiting = _hold(lib).json
        other_record = _hold(lib, lib.store)  # refused: not counted
        assert other_record.status_code == 409
        _check_in(lib, lib.copies.b)  # put aside for Ada
        listed = _get(lib, "/holds")
        assert [h["hold_id"] for h in listed["open"]] == [waiting["hold_id"]]
        ready = listed["open"][0]
        assert (ready["status"], ready["status_label"], ready["copy"], ready["queue_position"]) == (
            "ready", "Ready to collect", "copy 2", None,
        )
        assert ready["pickup_by"] and listed["pickup_days"] == 7
        # Closed: shown for 30 days.
        old = LibraryHold(organization_id=lib.oid, patron_id=lib.ada.patron_id, bib_record_id=lib.atlas.bib_record_id,
                          status="expired", closed_at=datetime.now(timezone.utc) - timedelta(days=31))
        recent = LibraryHold(organization_id=lib.oid, patron_id=lib.ada.patron_id, bib_record_id=lib.atlas.bib_record_id,
                             status="expired", ready_at=datetime.now(timezone.utc) - timedelta(days=9),
                             closed_at=datetime.now(timezone.utc) - timedelta(days=2))
        lib.db.add_all([old, recent])
        lib.db.commit()
        closed = _get(lib, "/holds")["closed"]
        assert [(h["hold_id"], h["status_label"], h["can_cancel"]) for h in closed] == [
            (str(recent.hold_id), "Not collected in time", False),
        ]

    def test_a_suspended_hold_says_so(self, lib):
        from app.models import LibraryHold

        _sign_in(lib, lib.ada)
        hold = _hold(lib).json
        until = date.today() + timedelta(days=10)
        lib.db.query(LibraryHold).filter(LibraryHold.hold_id == uuid.UUID(hold["hold_id"])).update({"suspended_until": until})
        lib.db.commit()
        listed = _get(lib, "/holds")["open"][0]
        assert (listed["status_label"], listed["suspended"], listed["suspended_until"]) == (
            "Suspended", True, until.isoformat(),
        )

    def test_collecting_fills_it(self, lib):
        _lend(lib, lib.copies.a, lib.ben)
        _lend(lib, lib.copies.b, lib.cy)
        _sign_in(lib, lib.ada)
        hold = _hold(lib).json
        _check_in(lib, lib.copies.a)
        _lend(lib, lib.copies.a, lib.ada)
        listed = _get(lib, "/holds")
        assert listed["open"] == []
        assert [(h["hold_id"], h["status_label"]) for h in listed["closed"]] == [(hold["hold_id"], "Checked out to you")]

    def test_only_ones_own(self, lib):
        bens = _desk_hold(lib, lib.ben, lib.guide)
        _sign_in(lib, lib.ada)
        assert _get(lib, "/holds")["open"] == []
        assert _post(lib, f"/holds/{bens['hold_id']}/cancel").status_code == 404


class TestCancelling:
    def test_a_waiting_hold(self, lib):
        _sign_in(lib, lib.ada)
        hold = _hold(lib).json
        res = _post(lib, f"/holds/{hold['hold_id']}/cancel")
        assert res.status_code == 200, res.json
        assert (res.json["status"], res.json["status_label"], res.json["can_cancel"]) == ("cancelled", "Cancelled", False)
        again = _post(lib, f"/holds/{hold['hold_id']}/cancel")
        assert again.status_code == 409 and _message(again) == "This hold is closed already."

    def test_a_ready_hold_passes_its_copy_on(self, lib):
        from app.models import BibItem, LibraryHold

        _lend(lib, lib.copies.a, lib.cy)
        _sign_in(lib, lib.ada)
        mine = _hold(lib).json
        bens = _desk_hold(lib, lib.ben, lib.guide)
        # Copy 2 is on the shelf: staff pull it, and it is put aside for Ada.
        _desk(lib, "post", "/holds/put-aside", {"barcode": lib.copies.b.barcode}, 200)
        assert _get(lib, "/holds")["open"][0]["status"] == "ready"
        res = _post(lib, f"/holds/{mine['hold_id']}/cancel")
        assert res.status_code == 200 and res.json["status"] == "cancelled"
        lib.db.expire_all()
        ben = lib.db.get(LibraryHold, uuid.UUID(bens["hold_id"]))
        assert (ben.status, ben.item_id) == ("ready", lib.copies.b.item_id)
        assert lib.db.get(BibItem, lib.copies.b.item_id).status == "awaiting_pickup"
        # Ben no longer wants it either: the copy goes back on the shelf.
        _sign_in(lib, lib.ben)
        assert _post(lib, f"/holds/{bens['hold_id']}/cancel").status_code == 200
        lib.db.expire_all()
        assert lib.db.get(BibItem, lib.copies.b.item_id).status == "available"

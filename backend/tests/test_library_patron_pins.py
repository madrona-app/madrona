"""Patron PINs (services/library_patron_pins.py): staff setting, removing
and unlocking them (routers/library_patrons.py), and patrons signing in to
the public catalog with one and choosing their own
(routers/discover_library_patron.py).

Invariants under test:
  * only a hash is kept, and no response or change history carries the PIN
    or its hash;
  * a PIN is 4 to 32 letters, digits and punctuation, without spaces or |;
  * five wrong PINs in a row lock it for 15 minutes, wherever typed; while
    locked the right PIN is refused too; the right PIN, staff unlocking it,
    or a new PIN start the count again;
  * a card that is no patron's and a wrong PIN get the same answer;
  * PIN sign-in, and choosing a PIN, need the library's own switch, and
    accounts on;
  * changing a PIN when signed in with one needs the current one; signed in
    with a link it doesn't;
  * setting or removing a PIN ends the patron's other sessions in the
    catalog; the session that chose it carries on.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from app.services import library_patron_pins as pins
from app.services import library_patron_sessions as sessions
from tests.conftest import enable_app, without_ids_and_times


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library whose public catalog lets patrons sign in, with PINs; two
    patrons, Ada with the PIN 2468 and Ben with none."""
    from app.models import DiscoverConfig, LibraryPatron, LibrarySettings, Organization

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    enable_app(db_session, oid, "discover")
    db_session.add(DiscoverConfig(organization_id=oid, library_catalog_enabled=True))
    db_session.add(LibrarySettings(organization_id=oid, catalog_accounts_enabled=True, catalog_pins_enabled=True))
    ada = LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                        email="ada@example.com")
    ben = LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2",
                        email="ben@example.com")
    db_session.add_all([ada, ben])
    db_session.flush()
    pins.set_pin(ada, "2468", datetime.now(timezone.utc))
    db_session.commit()
    slug = db_session.query(Organization.slug).filter(Organization.organization_id == oid).scalar()
    return NS(staff=staff, client=client, db=db_session, oid=oid, org=org, slug=slug,
              desk=f"/api/organizations/{oid}/library/patrons", base=f"/api/discover/{slug}/library/patron",
              ada=ada, ben=ben)


def _desk(lib, method, path, body=None):
    kwargs = {"data": json.dumps(body), "content_type": "application/json"} if body is not None else {}
    return getattr(lib.staff, method)(f"{lib.desk}{path}", **kwargs)


def _pin_sign_in(lib, card, pin):
    return lib.client.post(f"{lib.base}/sign-in/pin", json={"card_number": card, "pin": pin})


def _link_sign_in(lib, patron):
    token = sessions.issue_login_token(lib.db, patron)
    lib.db.commit()
    res = lib.client.post(f"{lib.base}/sign-in/exchange", json={"token": token})
    assert res.status_code == 200, res.json


def _session(lib):
    res = lib.client.get(f"{lib.base}/session")
    assert res.status_code == 200, res.json
    return res.json


def _choose(lib, new_pin, current_pin=None):
    body = {"new_pin": new_pin}
    if current_pin is not None:
        body["current_pin"] = current_pin
    return lib.client.put(f"{lib.base}/pin", json=body)


def _settings(lib, **flags):
    from app.models import LibrarySettings

    lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(flags)
    lib.db.commit()


def _patron(lib, patron):
    from app.models import LibraryPatron

    lib.db.expire_all()
    return lib.db.query(LibraryPatron).filter(LibraryPatron.patron_id == patron.patron_id).one()


def _error(res) -> tuple[str, str]:
    return res.json["error"]["code"], res.json["error"]["message"]


def _session_token(lib) -> str:
    return lib.client.cookies.get(sessions.PATRON_SESSION_COOKIE)


# =============================================================================
# What a PIN may be
# =============================================================================


class TestRules:
    @pytest.mark.parametrize("pin", ["2468", "0000", "Ab!9~{}", "x" * 32])
    def test_allowed(self, pin):
        assert pins.pin_problem(pin) is None

    @pytest.mark.parametrize("pin,said", [
        ("", "Enter a PIN."),
        ("246", "A PIN has at least 4 characters."),
        ("x" * 33, "A PIN has at most 32 characters."),
        ("24 68", "A PIN can have letters, digits and punctuation, but no spaces, accented letters or |."),
        ("24|68", "A PIN can have letters, digits and punctuation, but no spaces, accented letters or |."),
        ("café1", "A PIN can have letters, digits and punctuation, but no spaces, accented letters or |."),
    ])
    def test_refused(self, pin, said):
        assert pins.pin_problem(pin) == said

    def test_only_a_hash_is_kept(self, lib):
        ada = _patron(lib, lib.ada)
        assert ada.pin_hash and "2468" not in ada.pin_hash
        assert pins.check(lib.db, ada, "2468", datetime.now(timezone.utc)).ok


# =============================================================================
# Staff
# =============================================================================


class TestStaff:
    def test_setting_a_pin(self, lib):
        before = datetime.now(timezone.utc)
        res = _desk(lib, "put", f"/{lib.ben.patron_id}/pin", {"pin": "1357"})
        assert res.status_code == 200, res.get_json()
        body = res.get_json()
        assert body["pin_set"] is True and body["pin_locked_until"] is None
        assert datetime.fromisoformat(body["pin_set_at"]) >= before
        assert "1357" not in without_ids_and_times(json.dumps(body)) and "pin_hash" not in body
        assert _pin_sign_in(lib, "P-2", "1357").status_code == 200

    def test_the_patron_page_says_who_has_one(self, lib):
        ada = _desk(lib, "get", f"/{lib.ada.patron_id}").get_json()
        ben = _desk(lib, "get", f"/{lib.ben.patron_id}").get_json()
        assert (ada["pin_set"], ben["pin_set"], ben["pin_set_at"]) == (True, False, None)

    def test_a_pin_that_cant_be(self, lib):
        res = _desk(lib, "put", f"/{lib.ben.patron_id}/pin", {"pin": "12"})
        assert res.status_code == 422
        assert "at least 4" in json.dumps(res.get_json())
        assert _patron(lib, lib.ben).pin_hash is None

    def test_removing_it(self, lib):
        res = _desk(lib, "delete", f"/{lib.ada.patron_id}/pin")
        assert res.status_code == 200 and res.get_json()["pin_set"] is False
        assert _error(_pin_sign_in(lib, "P-1", "2468"))[0] == "wrong_pin"
        assert _desk(lib, "delete", f"/{lib.ada.patron_id}/pin").status_code == 409

    def test_setting_or_removing_signs_them_out_of_the_catalog(self, lib):
        for change in (lambda: _desk(lib, "put", f"/{lib.ada.patron_id}/pin", {"pin": "9999"}),
                       lambda: _desk(lib, "delete", f"/{lib.ada.patron_id}/pin")):
            _link_sign_in(lib, lib.ada)
            assert _session(lib)["patron"] is not None
            assert change().status_code == 200
            assert _session(lib)["patron"] is None

    def test_unlocking(self, lib):
        for _ in range(pins.MAX_FAILURES):
            _pin_sign_in(lib, "P-1", "0000")
        locked = _desk(lib, "get", f"/{lib.ada.patron_id}").get_json()["pin_locked_until"]
        assert locked is not None
        res = _desk(lib, "post", f"/{lib.ada.patron_id}/pin/unlock")
        assert res.status_code == 200 and res.get_json()["pin_locked_until"] is None
        assert _pin_sign_in(lib, "P-1", "2468").status_code == 200

    def test_history_says_it_changed_never_what_it_is(self, lib):
        from app.models import EntityAuditEvent

        def events():
            lib.db.expire_all()
            return lib.db.query(EntityAuditEvent).filter(
                EntityAuditEvent.entity_type == "library_patron",
                EntityAuditEvent.entity_id == lib.ada.patron_id,
            ).all()

        before = {e.event_id for e in events()}
        _desk(lib, "put", f"/{lib.ada.patron_id}/pin", {"pin": "8642"})
        _desk(lib, "delete", f"/{lib.ada.patron_id}/pin")
        new = [e for e in events() if e.event_id not in before]
        fields = [d.field_name for e in new for d in e.field_diffs]
        assert fields.count("pin_hash") == 2
        assert {e.summary for e in new} == {"Updated PIN"}
        assert not {"pin_set_at", "pin_failures", "pin_locked_until"} & set(fields)
        stored = json.dumps([[d.old_value, d.new_value] for e in events() for d in e.field_diffs], default=str)
        assert "8642" not in stored and "$2b$" not in stored

    def test_another_librarys_patron(self, lib, db_session):
        from app.models import LibraryPatron, Organization

        other = Organization(name="Elsewhere", slug="elsewhere-pins", status="active", is_demo=False)
        db_session.add(other)
        db_session.flush()
        theirs = LibraryPatron(organization_id=other.organization_id, family_name="Far", card_number="P-1")
        db_session.add(theirs)
        db_session.commit()
        assert _desk(lib, "put", f"/{theirs.patron_id}/pin", {"pin": "1111"}).status_code == 404
        assert _patron(lib, theirs).pin_hash is None


# =============================================================================
# Signing in to the catalog
# =============================================================================


class TestSignIn:
    def test_only_where_the_library_lets_patrons(self, lib):
        assert _session(lib)["features"]["pins"] is True
        _settings(lib, catalog_pins_enabled=False)
        assert _session(lib)["features"]["pins"] is False
        assert _pin_sign_in(lib, "P-1", "2468").status_code == 404
        _settings(lib, catalog_pins_enabled=True, catalog_accounts_enabled=False)
        assert _pin_sign_in(lib, "P-1", "2468").status_code == 404

    def test_card_number_whatever_its_case_and_pin(self, lib):
        res = _pin_sign_in(lib, " p-1 ", "2468")
        assert res.status_code == 200, res.json
        assert res.json["patron"]["display_name"] == "Ada Okafor" and res.json["patron"]["has_pin"] is True
        session = _session(lib)
        assert session["patron"]["card_number"] == "P-1" and session["signed_in_with"] == "pin"
        assert _patron(lib, lib.ada).last_signed_in_at is not None

    def test_a_link_session_says_so(self, lib):
        _link_sign_in(lib, lib.ben)
        session = _session(lib)
        assert (session["signed_in_with"], session["patron"]["has_pin"]) == ("link", False)

    def test_wrong_pin_unknown_card_and_no_pin_are_one_answer(self, lib):
        answers = {_error(_pin_sign_in(lib, card, pin)) for card, pin in
                   (("P-1", "1111"), ("NOBODY", "2468"), ("P-2", "2468"), ("", "2468"))}
        assert answers == {("wrong_pin", "That card number and PIN don't match. Check them and try again.")}
        assert _session(lib)["patron"] is None

    def test_five_wrong_lock_it_even_against_the_right_one(self, lib):
        for _ in range(pins.MAX_FAILURES - 1):
            assert _error(_pin_sign_in(lib, "P-1", "1111"))[0] == "wrong_pin"
        code, message = _error(_pin_sign_in(lib, "P-1", "1111"))
        assert code == "pin_locked"
        assert message == ("Too many wrong PINs for this card. Try again in 15 minutes, "
                           "or sign in with a link sent to your email.")
        assert _error(_pin_sign_in(lib, "P-1", "2468"))[0] == "pin_locked"
        assert _session(lib)["patron"] is None

    def test_the_lock_ends(self, lib):
        from app.models import LibraryPatron

        for _ in range(pins.MAX_FAILURES):
            _pin_sign_in(lib, "P-1", "1111")
        lib.db.query(LibraryPatron).filter(LibraryPatron.patron_id == lib.ada.patron_id).update(
            {"pin_locked_until": datetime.now(timezone.utc) - timedelta(seconds=1)})
        lib.db.commit()
        assert _pin_sign_in(lib, "P-1", "2468").status_code == 200
        ada = _patron(lib, lib.ada)
        assert (ada.pin_failures, ada.pin_locked_until) == (0, None)

    def test_the_right_pin_starts_the_count_again(self, lib):
        for _ in range(pins.MAX_FAILURES - 1):
            _pin_sign_in(lib, "P-1", "1111")
        assert _pin_sign_in(lib, "P-1", "2468").status_code == 200
        for _ in range(pins.MAX_FAILURES - 1):
            assert _error(_pin_sign_in(lib, "P-1", "1111"))[0] == "wrong_pin"
        assert _patron(lib, lib.ada).pin_locked_until is None

    def test_minutes_left_are_rounded_up(self):
        now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
        assert pins.minutes_left(now + timedelta(seconds=61), now) == 2
        assert pins.minutes_left(now + timedelta(seconds=5), now) == 1

    def test_a_pin_session_ends_when_the_patron_signs_out(self, lib):
        assert _pin_sign_in(lib, "P-1", "2468").status_code == 200
        assert lib.client.post(f"{lib.base}/sign-out").status_code == 200
        assert _session(lib)["patron"] is None


# =============================================================================
# Choosing a PIN in the catalog
# =============================================================================


class TestChoosing:
    def test_signed_in_by_link_a_patron_chooses_one(self, lib):
        _link_sign_in(lib, lib.ben)
        res = _choose(lib, "1357")
        assert res.status_code == 200, res.json
        assert res.json["patron"]["has_pin"] is True
        # This session carries on; the PIN now signs in.
        assert _session(lib)["patron"]["card_number"] == "P-2"
        lib.client.post(f"{lib.base}/sign-out")
        assert _pin_sign_in(lib, "P-2", "1357").status_code == 200

    def test_a_link_replaces_a_forgotten_one(self, lib):
        _link_sign_in(lib, lib.ada)
        assert _choose(lib, "1122").status_code == 200
        assert _error(_pin_sign_in(lib, "P-1", "2468"))[0] == "wrong_pin"
        assert _pin_sign_in(lib, "P-1", "1122").status_code == 200

    def test_signed_in_with_a_pin_the_current_one_is_needed(self, lib):
        _pin_sign_in(lib, "P-1", "2468")
        res = _choose(lib, "1122")
        assert res.status_code == 422 and _error(res) == ("current_pin_required", "Enter your current PIN.")
        res = _choose(lib, "1122", current_pin="0000")
        assert res.status_code == 400 and _error(res) == ("wrong_pin", "That is not your current PIN.")
        assert _patron(lib, lib.ada).pin_failures == 1
        res = _choose(lib, "1122", current_pin="2468")
        assert res.status_code == 200, res.json
        assert _session(lib)["signed_in_with"] == "pin"
        assert _patron(lib, lib.ada).pin_failures == 0

    def test_wrong_current_pins_lock_it_too(self, lib):
        _pin_sign_in(lib, "P-1", "2468")
        for _ in range(pins.MAX_FAILURES - 1):
            _choose(lib, "1122", current_pin="0000")
        res = _choose(lib, "1122", current_pin="0000")
        assert _error(res)[0] == "pin_locked"
        assert _error(_choose(lib, "1122", current_pin="2468"))[0] == "pin_locked"

    def test_other_sessions_end(self, lib):
        _pin_sign_in(lib, "P-1", "2468")
        earlier = _session_token(lib)
        assert sessions.resolve_session(lib.db, lib.org, earlier) is not None
        assert _choose(lib, "1122", current_pin="2468").status_code == 200
        lib.db.expire_all()
        assert sessions.resolve_session(lib.db, lib.org, earlier) is None
        assert _session(lib)["patron"] is not None

    def test_a_pin_that_cant_be(self, lib):
        _link_sign_in(lib, lib.ben)
        res = _choose(lib, "12 34")
        assert res.status_code == 422 and _error(res)[0] == "invalid_pin"
        assert _patron(lib, lib.ben).pin_hash is None

    def test_only_where_the_library_lets_patrons(self, lib):
        _link_sign_in(lib, lib.ben)
        _settings(lib, catalog_pins_enabled=False)
        assert _choose(lib, "1357").status_code == 404
        assert _patron(lib, lib.ben).pin_hash is None

    def test_signed_in_only(self, lib):
        assert _choose(lib, "1357").status_code == 401

    def test_csrf_checked(self, lib):
        _link_sign_in(lib, lib.ben)
        res = lib.client.put(f"{lib.base}/pin", json={"new_pin": "1357"}, headers={"X-CSRF-Token": ""})
        assert res.status_code == 403 and res.json["error"]["code"] == "csrf_error"
        assert _patron(lib, lib.ben).pin_hash is None

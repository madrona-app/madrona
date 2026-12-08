"""Patron blocks (routers/library_patrons.py, services/library_patrons.py): a
block stops a patron placing reading-room requests or being handed anything
while it is in force, from its first day to its last or until it is lifted,
and never stops staff taking back what the patron already has.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from app.services import library_time
from tests.conftest import AuthenticatedClient, enable_app
from tests.test_library_requests import _detail, _Library, _member, _ok, _send

TODAY = date.today()
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()
TOMORROW = (TODAY + timedelta(days=1)).isoformat()


class _Blocks(_Library):
    def blocks_url(self, patron):
        return f"{self.patrons}/{patron['patron_id']}/blocks"

    def block(self, patron, status=201, **body):
        r = _send(self.client, "post", self.blocks_url(patron), {"reason": "Damaged a map", **body})
        assert r.status_code == status, (r.status_code, r.get_json())
        return r.get_json()

    def blocks(self, patron):
        return _ok(self.client.get(self.blocks_url(patron)))["items"]

    def get_patron(self, patron):
        return _ok(self.client.get(f"{self.patrons}/{patron['patron_id']}"))

    def place(self, patron, copy, status=201):
        r = _send(self.client, "post", self.requests, {"patron_id": patron["patron_id"], "item_id": copy.item_id})
        assert r.status_code == status, (r.status_code, r.get_json())
        return r


@pytest.fixture
def lib(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    return _Blocks(client, org)


class TestWhatABlockStops:
    def test_no_new_requests_or_hand_outs_but_what_they_have_comes_back(self, lib):
        patron = lib.patron("Okafor", given_names="Ada")
        first, second = lib.copy("Atlas", "B-1"), lib.copy("Gazetteer", "B-2")
        request = lib.request(patron, first)
        lib.step(request, "issue")

        block = lib.block(patron, message="Please speak to the librarian")
        assert (block["state"], block["starts_on"], block["ends_on"]) == ("in_force", TODAY.isoformat(), None)
        assert block["created_by"] and block["lifted_at"] is None
        assert lib.get_patron(patron)["blocked"] is True

        r = lib.place(patron, second, status=409)
        detail = _detail(r)
        assert "Okafor, Ada is blocked until the block is lifted, so they can\\u2019t place requests" in detail
        assert "Please speak to the librarian" in detail
        # The reason is for staff; the refusal is read out at the desk.
        assert "Damaged a map" not in detail

        # What they have is taken back; it is not handed out again.
        assert lib.step(request, "return")["status"] == "on_hold"
        r = _send(lib.client, "post", f"{lib.requests}/{request['request_id']}/issue")
        assert r.status_code == 409 and "be handed anything" in _detail(r)
        assert lib.step(request, "complete")["status"] == "completed"
        listed = _ok(lib.client.get(f"{lib.requests}?patron_id={patron['patron_id']}"))["items"]
        assert listed[0]["patron"]["blocked"] is True

    def test_a_block_runs_from_its_first_day_to_its_last(self, lib):
        copy = lib.copy("Atlas", "B-1")
        later = lib.patron("Later")
        upcoming = lib.block(later, starts_on=TOMORROW)
        assert upcoming["state"] == "upcoming" and lib.get_patron(later)["blocked"] is False
        lib.request(later, copy)

        past = lib.patron("Past")
        ended = lib.block(past, starts_on=(TODAY - timedelta(days=10)).isoformat(), ends_on=YESTERDAY)
        assert ended["state"] == "ended" and lib.get_patron(past)["blocked"] is False

        last_day = lib.patron("Last day")
        block = lib.block(last_day, ends_on=TODAY.isoformat())
        assert block["state"] == "in_force"
        r = lib.place(last_day, lib.copy("Gazetteer", "B-2"), status=409)
        assert f"blocked until {library_time.day_text(TODAY)}" in _detail(r)

    def test_of_several_blocks_the_longest_is_given(self, lib):
        patron = lib.patron("Twice")
        lib.block(patron, ends_on=TOMORROW, message="Short")
        lib.block(patron, ends_on=(TODAY + timedelta(days=30)).isoformat(), message="Long")
        r = lib.place(patron, lib.copy("Atlas", "B-1"), status=409)
        assert "Long" in _detail(r) and "Short" not in _detail(r)

    def test_blocked_patrons_are_listed_and_still_current(self, lib):
        blocked, free = lib.patron("Blocked"), lib.patron("Free")
        lib.block(blocked)
        lifted = lib.patron("Lifted")
        _ok(_send(lib.client, "post", f"{lib.blocks_url(lifted)}/{lib.block(lifted)['block_id']}/lift"))
        names = lambda status: [p["family_name"] for p in _ok(lib.client.get(f"{lib.patrons}?status={status}"))["items"]]  # noqa: E731
        assert names("blocked") == ["Blocked"]
        assert names("current") == ["Blocked", "Free", "Lifted"]
        rows = {p["family_name"]: p["blocked"] for p in _ok(lib.client.get(lib.patrons))["items"]}
        assert rows == {"Blocked": True, "Free": False, "Lifted": False}
        assert free["blocked"] is False


class TestLiftingAndChanging:
    def test_lifting_ends_it_at_once_and_keeps_it(self, lib):
        patron = lib.patron("Mendes")
        block = lib.block(patron)
        url = f"{lib.blocks_url(patron)}/{block['block_id']}"
        lifted = _ok(_send(lib.client, "post", f"{url}/lift", {"reason": " Paid for the repair "}))
        assert (lifted["state"], lifted["lift_reason"]) == ("lifted", "Paid for the repair")
        assert lifted["lifted_at"] and lifted["lifted_by"]
        assert lib.get_patron(patron)["blocked"] is False
        lib.request(patron, lib.copy("Atlas", "B-1"))

        r = _send(lib.client, "post", f"{url}/lift")
        assert r.status_code == 409 and "lifted already" in _detail(r)
        r = _send(lib.client, "patch", url, {"message": "x"})
        assert r.status_code == 409 and "can't be changed" in _detail(r)
        assert [b["state"] for b in lib.blocks(patron)] == ["lifted"]

    def test_one_to_come_can_be_called_off_but_an_ended_one_has_nothing_to_lift(self, lib):
        patron = lib.patron("Mendes")
        upcoming = lib.block(patron, starts_on=TOMORROW)
        r = _send(lib.client, "post", f"{lib.blocks_url(patron)}/{upcoming['block_id']}/lift")
        assert r.status_code == 200 and r.get_json()["state"] == "lifted"
        ended = lib.block(patron, starts_on=YESTERDAY, ends_on=YESTERDAY)
        r = _send(lib.client, "post", f"{lib.blocks_url(patron)}/{ended['block_id']}/lift")
        assert r.status_code == 409 and f"ended on {library_time.day_text(TODAY - timedelta(days=1))}" in _detail(r)

    def test_change_the_days_reason_and_message(self, lib):
        patron = lib.patron("Mendes")
        block = lib.block(patron, message="Old")
        url = f"{lib.blocks_url(patron)}/{block['block_id']}"
        changed = _ok(_send(lib.client, "patch", url, {"ends_on": YESTERDAY, "starts_on": YESTERDAY, "message": " "}))
        assert (changed["state"], changed["message"], changed["reason"]) == ("ended", None, "Damaged a map")
        assert lib.get_patron(patron)["blocked"] is False
        # Extended again: in force.
        assert _ok(_send(lib.client, "patch", url, {"ends_on": None}))["state"] == "in_force"

    def test_what_a_block_must_say(self, lib):
        patron = lib.patron("Mendes")
        for body, words in (
            ({"reason": "  "}, "Say why the patron is blocked"),
            ({"reason": "x", "starts_on": TOMORROW, "ends_on": YESTERDAY}, "cannot end before it starts"),
            ({"reason": "x", "colour": "red"}, "colour"),
            ({"reason": "x" * 2001}, "reason"),
        ):
            r = _send(lib.client, "post", lib.blocks_url(patron), body)
            assert r.status_code == 422 and words in _detail(r), (body, r.get_json())
        url = f"{lib.blocks_url(patron)}/{lib.block(patron)['block_id']}"
        for body, words in (
            ({"reason": None}, "The reason is required"),
            ({"starts_on": None}, "The first day is required"),
            ({"ends_on": YESTERDAY}, "cannot end before it starts"),
        ):
            r = _send(lib.client, "patch", url, body)
            assert r.status_code == 422 and words in _detail(r), (body, r.get_json())

    def test_in_force_and_to_come_first_newest_first(self, lib):
        patron = lib.patron("Mendes")
        old = lib.block(patron, starts_on=(TODAY - timedelta(days=30)).isoformat(),
                        ends_on=(TODAY - timedelta(days=20)).isoformat(), reason="Old")
        lib.block(patron, reason="Now")
        lib.block(patron, starts_on=TOMORROW, reason="Next")
        lifted = lib.block(patron, starts_on=YESTERDAY, reason="Lifted")
        _ok(_send(lib.client, "post", f"{lib.blocks_url(patron)}/{lifted['block_id']}/lift"))
        assert [b["reason"] for b in lib.blocks(patron)] == ["Next", "Now", "Lifted", "Old"]
        assert old["state"] == "ended"

    def test_a_block_put_on_by_mistake_is_deleted(self, lib):
        patron = lib.patron("Mendes")
        block = lib.block(patron)
        url = f"{lib.blocks_url(patron)}/{block['block_id']}"
        assert _ok(_send(lib.client, "delete", url))["message"] == "Block deleted"
        assert lib.blocks(patron) == [] and lib.get_patron(patron)["blocked"] is False
        assert _send(lib.client, "delete", url).status_code == 404

    def test_a_block_is_found_only_under_its_patron(self, lib):
        one, other = lib.patron("One"), lib.patron("Other")
        block = lib.block(one)
        wrong = f"{lib.blocks_url(other)}/{block['block_id']}"
        assert _send(lib.client, "patch", wrong, {"reason": "x"}).status_code == 404
        assert _send(lib.client, "post", f"{wrong}/lift").status_code == 404
        assert _send(lib.client, "delete", wrong).status_code == 404
        assert lib.client.get(f"{lib.patrons}/00000000-0000-0000-0000-000000000000/blocks").status_code == 404

    def test_deleting_the_patron_takes_their_blocks(self, lib, db_session):
        from app.models import LibraryPatronBlock

        patron = lib.patron("Gone")
        lib.block(patron)
        assert _send(lib.client, "delete", f"{lib.patrons}/{patron['patron_id']}").status_code == 200
        assert db_session.query(LibraryPatronBlock).filter(
            LibraryPatronBlock.patron_id == patron["patron_id"],
        ).count() == 0


class TestHistory:
    def test_the_patrons_history_shows_a_block_but_not_what_it_said(self, lib, db_session):
        from app.models import EntityAuditFieldDiff
        from tests.test_entity_audit_child_rows import _events

        patron = lib.patron("Private")
        block = lib.block(patron, message="Come and see us")
        url = f"{lib.blocks_url(patron)}/{block['block_id']}"
        _ok(_send(lib.client, "patch", url, {"reason": "Tore a page"}))
        _ok(_send(lib.client, "post", f"{url}/lift", {"reason": "Repaired"}))
        _ok(_send(lib.client, "delete", url))

        events = _events(db_session, lib.org.organization_id, "library_patron", patron["patron_id"],
                         child_type="library_patron_block")
        assert [e.change_type for e in events] == ["link_added", "link_updated", "link_updated", "link_removed"]
        diffs = db_session.query(EntityAuditFieldDiff).filter(
            EntityAuditFieldDiff.event_id.in_([e.event_id for e in events]),
        ).all()
        kept = json.dumps([[e.summary, e.entity_display_key] for e in events]
                          + [[d.field_name, d.old_value, d.new_value] for d in diffs], default=str)
        for said in ("Damaged a map", "Come and see us", "Tore a page", "Repaired"):
            assert said not in kept, said
        changed = {d.field_name: (d.old_value, d.new_value) for d in events[1].field_diffs}
        assert changed == {"reason": ("(hidden)", "(hidden)")}
        lifted = {d.field_name for d in events[2].field_diffs}
        assert {"lifted_at", "lift_reason"} <= lifted


class TestPermissions:
    def test_blocks_take_the_patron_permissions(self, auth_setup, client, db_session):
        admin, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "library")
        db_session.commit()
        lib = _Blocks(admin, org)
        patron = lib.patron("Private", card_number="P-1")
        lib.copy("Charter", "X-1")
        block = lib.block(patron, message="Please see the librarian")
        url = f"{lib.blocks_url(patron)}/{block['block_id']}"

        looker = AuthenticatedClient(client, _member(db_session, org, ["library.view", "library.patrons.view"]))
        assert [b["reason"] for b in _ok(looker.get(lib.blocks_url(patron)))["items"]] == ["Damaged a map"]
        assert _send(looker, "post", lib.blocks_url(patron), {"reason": "x"}).status_code == 403
        assert _send(looker, "patch", url, {"reason": "x"}).status_code == 403
        assert _send(looker, "post", f"{url}/lift").status_code == 403
        assert _send(looker, "delete", url).status_code == 403

        # The desk, without patron permissions, sees no block, but is told
        # the patron's message when one stops a request.
        desk = AuthenticatedClient(client, _member(db_session, org, [
            "library.view", "library.circulation.view", "library.circulation.edit",
        ]))
        assert desk.get(lib.blocks_url(patron)).status_code == 403
        r = _send(desk, "post", lib.requests, {"card_number": "P-1", "barcode": "X-1"})
        assert r.status_code == 409
        assert "Please see the librarian" in _detail(r) and "Damaged a map" not in _detail(r)

    def test_the_app_must_be_on(self, auth_setup, db_session):
        client, org, _ = auth_setup
        lib = _Blocks(client, org)
        enable_app(db_session, org.organization_id, "library")
        db_session.commit()
        patron = lib.patron("Private")
        enable_app(db_session, org.organization_id, "library", enabled=False)
        db_session.commit()
        r = client.get(lib.blocks_url(patron))
        assert r.status_code == 403 and "app_not_enabled" in _detail(r)

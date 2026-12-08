"""The reading-room sign-in register (routers/library_visits.py,
services/library_visits.py): patrons sign in as they arrive and out as they
leave, once at a time, while their registration is current and no block
stops them.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_library_requests import _detail, _Library, _member, _ok, _send


class _Register(_Library):
    @property
    def visits(self):
        return f"/api/organizations/{self.org.organization_id}/library/visits"

    def sign_in(self, status=201, **body):
        r = _send(self.client, "post", self.visits, body)
        assert r.status_code == status, (r.status_code, r.get_json())
        return r.get_json()

    def sign_out(self, visit, status=200, **body):
        r = _send(self.client, "post", f"{self.visits}/{visit['visit_id']}/sign-out", body)
        assert r.status_code == status, (r.status_code, r.get_json())
        return r.get_json()

    def listed(self, query=""):
        return _ok(self.client.get(f"{self.visits}{query}"))


@pytest.fixture
def reg(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    return _Register(client, org)


class TestSigningInAndOut:
    def test_in_by_card_and_out(self, reg):
        patron = reg.patron("Okafor", given_names="Ada", card_number="R-100")
        visit = reg.sign_in(card_number=" r-100 ")
        assert visit["patron"]["patron_id"] == patron["patron_id"]
        assert visit["patron"]["display_name"] == "Okafor, Ada"
        assert visit["signed_in_at"] and visit["signed_in_by"] and visit["signed_out_at"] is None
        assert visit["left_open"] is False
        listed = reg.listed()
        assert (listed["total"], listed["signed_in_now"]) == (1, 1)

        out = reg.sign_out(visit)
        assert out["signed_out_at"] and out["signed_out_by"]
        assert reg.listed()["signed_in_now"] == 0
        r = _send(reg.client, "post", f"{reg.visits}/{visit['visit_id']}/sign-out")
        assert r.status_code == 409 and "signed out already" in _detail(r)
        # Back after lunch: a second visit.
        again = reg.sign_in(patron_id=patron["patron_id"])
        assert again["visit_id"] != visit["visit_id"]

    def test_once_at_a_time(self, reg):
        patron = reg.patron("Okafor", card_number="R-100")
        reg.sign_in(card_number="R-100")
        r = _send(reg.client, "post", reg.visits, {"patron_id": patron["patron_id"]})
        assert r.status_code == 409 and "signed in already" in _detail(r)

    def test_signed_out_at_the_time_they_left(self, reg, db_session):
        from app.models import LibraryVisit

        patron = reg.patron("Okafor")
        visit = reg.sign_in(patron_id=patron["patron_id"])
        # Signed in two hours ago, so a time can be given.
        two_hours_ago = datetime.now(timezone.utc) - timedelta(hours=2)
        db_session.query(LibraryVisit).filter(LibraryVisit.visit_id == visit["visit_id"]).update(
            {"signed_in_at": two_hours_ago})
        db_session.commit()
        before = (two_hours_ago - timedelta(minutes=1)).isoformat()
        later = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        for at, words in ((before, "before they signed in"), (later, "a time that has passed"),
                          ("2026-11-30T10:00:00", "with its time zone")):
            r = _send(reg.client, "post", f"{reg.visits}/{visit['visit_id']}/sign-out", {"at": at})
            assert r.status_code in (409, 422) and words in _detail(r), (at, r.get_json())
        left = (two_hours_ago + timedelta(minutes=45)).isoformat()
        out = reg.sign_out(visit, at=left)
        assert datetime.fromisoformat(out["signed_out_at"]) == datetime.fromisoformat(left)

    def test_sign_everyone_out_at_closing(self, reg):
        for name, card in (("One", "C-1"), ("Two", "C-2"), ("Three", "C-3")):
            reg.patron(name, card_number=card)
            reg.sign_in(card_number=card)
        reg.sign_out(reg.listed("?signed_in=true")["items"][0])
        assert _ok(_send(reg.client, "post", f"{reg.visits}/sign-out-all")) == {"signed_out": 2}
        assert reg.listed()["signed_in_now"] == 0
        assert _ok(_send(reg.client, "post", f"{reg.visits}/sign-out-all")) == {"signed_out": 0}

    def test_a_sign_in_made_by_mistake_is_deleted(self, reg):
        reg.patron("Wrong", card_number="W-1")
        visit = reg.sign_in(card_number="W-1")
        url = f"{reg.visits}/{visit['visit_id']}"
        assert _ok(_send(reg.client, "delete", url))["message"] == "Sign-in deleted"
        assert reg.listed()["total"] == 0
        assert _send(reg.client, "delete", url).status_code == 404


class TestWhoMaySignIn:
    def test_a_current_registration_and_no_block(self, reg):
        ended = reg.patron("Ended", card_number="E-1", registered_on="2020-01-01", expires_on="2021-01-01")
        r = _send(reg.client, "post", reg.visits, {"card_number": "E-1"})
        assert r.status_code == 409 and "registration ended on January 1, 2021; renew it before signing in" in _detail(r)
        assert ended["status"] == "expired"

        blocked = reg.patron("Blocked", card_number="B-1")
        _ok(_send(reg.client, "post", f"{reg.patrons}/{blocked['patron_id']}/blocks",
                  {"reason": "Damaged a map", "message": "Please see the librarian"}), 201)
        r = _send(reg.client, "post", reg.visits, {"card_number": "B-1"})
        assert r.status_code == 409
        assert "so they can\\u2019t be signed in" in _detail(r) and "Please see the librarian" in _detail(r)
        assert "Damaged a map" not in _detail(r)

    def test_naming_the_patron(self, reg):
        for body, status, words in (
            ({"card_number": "NOPE"}, 400, "No patron in this library has that card number"),
            ({"patron_id": "00000000-0000-0000-0000-000000000000"}, 400, "Patron not found"),
            ({}, 422, "not both"),
            ({"card_number": "A", "patron_id": "00000000-0000-0000-0000-000000000000"}, 422, "not both"),
        ):
            r = _send(reg.client, "post", reg.visits, body)
            assert r.status_code == status and words in _detail(r), (body, r.get_json())


class TestTheRegister:
    def test_a_day_who_is_in_and_a_patron(self, reg, db_session):
        from app.models import LibraryVisit, Organization

        db_session.query(Organization).filter(Organization.organization_id == reg.org.organization_id).update(
            {"timezone": "America/New_York"})
        db_session.commit()
        ada, ben = reg.patron("Ada"), reg.patron("Ben")
        oid = reg.org.organization_id

        def add(patron, signed_in, signed_out=None):
            v = LibraryVisit(organization_id=oid, patron_id=patron["patron_id"],
                             signed_in_at=datetime.fromisoformat(signed_in),
                             signed_out_at=datetime.fromisoformat(signed_out) if signed_out else None)
            db_session.add(v)
            db_session.flush()
            return str(v.visit_id)

        # 23:30 on 2 November in New York is 04:30 on the 3rd in UTC.
        late = add(ada, "2026-11-03T04:30:00+00:00", "2026-11-03T05:00:00+00:00")
        morning = add(ben, "2026-11-03T15:00:00+00:00", "2026-11-03T16:00:00+00:00")
        # Left open since that afternoon.
        forgotten = add(ada, "2026-11-03T19:00:00+00:00")
        db_session.commit()

        assert [v["visit_id"] for v in reg.listed("?day=2026-11-02")["items"]] == [late]
        assert [v["visit_id"] for v in reg.listed("?day=2026-11-03")["items"]] == [forgotten, morning]
        still = reg.listed("?signed_in=true")
        assert [v["visit_id"] for v in still["items"]] == [forgotten]
        assert still["items"][0]["left_open"] is True and still["signed_in_now"] == 1
        assert [v["visit_id"] for v in reg.listed("?signed_in=false")["items"]] == [morning, late]
        assert [v["visit_id"] for v in reg.listed(f"?patron_id={ada['patron_id']}")["items"]] == [forgotten, late]
        page = reg.listed("?limit=1&offset=1")
        assert (page["total"], [v["visit_id"] for v in page["items"]]) == (3, [morning])
        # Ada can't sign in while that visit is open.
        r = _send(reg.client, "post", reg.visits, {"patron_id": ada["patron_id"]})
        assert r.status_code == 409

    def test_deleting_the_patron_keeps_their_visits_without_them(self, reg):
        patron = reg.patron("Gone")
        visit = reg.sign_in(patron_id=patron["patron_id"])
        reg.sign_out(visit)
        assert _send(reg.client, "delete", f"{reg.patrons}/{patron['patron_id']}").status_code == 200
        kept = reg.listed()["items"]
        assert [(v["visit_id"], v["patron"]) for v in kept] == [(visit["visit_id"], None)]

    def test_another_librarys_visits_are_not_found(self, reg, db_session):
        from app.models import LibraryPatron, LibraryVisit, Organization

        other = Organization(name="Elsewhere", slug=f"else-{date.today().isoformat()}-v", status="active",
                             is_demo=False)
        db_session.add(other)
        db_session.flush()
        stranger = LibraryPatron(organization_id=other.organization_id, family_name="Stranger", card_number="X-1")
        db_session.add(stranger)
        db_session.flush()
        theirs = LibraryVisit(organization_id=other.organization_id, patron_id=stranger.patron_id)
        db_session.add(theirs)
        db_session.commit()
        assert reg.listed()["total"] == 0 and reg.listed()["signed_in_now"] == 0
        assert _send(reg.client, "post", f"{reg.visits}/{theirs.visit_id}/sign-out").status_code == 404
        assert _send(reg.client, "delete", f"{reg.visits}/{theirs.visit_id}").status_code == 404
        assert _send(reg.client, "post", reg.visits, {"card_number": "X-1"}).status_code == 400
        assert _send(reg.client, "post", reg.visits, {"patron_id": str(stranger.patron_id)}).status_code == 400
        assert _ok(_send(reg.client, "post", f"{reg.visits}/sign-out-all")) == {"signed_out": 0}


class TestDatabase:
    def test_once_at_a_time_and_out_after_in(self, reg, db_session):
        from app.models import LibraryVisit

        patron = reg.patron("Okafor")
        oid, pid = reg.org.organization_id, patron["patron_id"]
        now = datetime.now(timezone.utc)
        db_session.add(LibraryVisit(organization_id=oid, patron_id=pid, signed_in_at=now))
        db_session.flush()
        with pytest.raises(IntegrityError):
            with db_session.begin_nested():
                db_session.add(LibraryVisit(organization_id=oid, patron_id=pid, signed_in_at=now))
                db_session.flush()
        with pytest.raises(IntegrityError):
            with db_session.begin_nested():
                db_session.add(LibraryVisit(organization_id=oid, patron_id=None, signed_in_at=now,
                                            signed_out_at=now - timedelta(minutes=1)))
                db_session.flush()


def test_visits_take_the_request_permissions(auth_setup, client, db_session):
    admin, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    reg = _Register(admin, org)
    reg.patron("Private", card_number="P-1")
    visit = reg.sign_in(card_number="P-1")

    others = AuthenticatedClient(client, _member(db_session, org, [
        "library.view", "library.edit", "library.patrons.view", "library.patrons.edit",
    ]))
    assert others.get(reg.visits).status_code == 403
    assert _send(others, "post", reg.visits, {"card_number": "P-1"}).status_code == 403

    looker = AuthenticatedClient(client, _member(db_session, org, ["library.view", "library.circulation.view"]))
    assert looker.get(reg.visits).get_json()["total"] == 1
    for method, path in (("post", f"{reg.visits}/{visit['visit_id']}/sign-out"), ("post", f"{reg.visits}/sign-out-all"),
                         ("delete", f"{reg.visits}/{visit['visit_id']}")):
        assert _send(looker, method, path).status_code == 403, path

    # A desk that scans a card needs no patron permissions.
    desk = AuthenticatedClient(client, _member(db_session, org, [
        "library.view", "library.circulation.view", "library.circulation.edit",
    ]))
    assert _send(desk, "post", f"{reg.visits}/{visit['visit_id']}/sign-out").status_code == 200
    assert _send(desk, "post", reg.visits, {"card_number": "P-1"}).status_code == 201


def test_the_app_must_be_on(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library", enabled=False)
    db_session.commit()
    r = client.get(f"/api/organizations/{org.organization_id}/library/visits")
    assert r.status_code == 403 and "app_not_enabled" in _detail(r)

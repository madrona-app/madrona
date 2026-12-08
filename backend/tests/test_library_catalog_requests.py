"""Requests from the public library catalog (routers/discover_library_patron.py,
services/library_patron_sessions.py).

Security invariants under test:
  * the switches: unless the public catalog is on and the library takes
    requests there, every patron endpoint is a 404;
  * sign-in links go only to the email on a patron record (one patron per
    address), are random, kept as a keyed hash, single use, short-lived,
    bound to one library, and the newest spends the older;
  * "send link" answers the same whoever asks;
  * a patron session never authenticates staff endpoints, nor a staff or
    portal-member token the patron API; sign-out ends sessions;
  * a patron sees and cancels only their own requests, and requests only
    copies the public catalog shows, under the desk's rules;
  * state-changing requests are CSRF-checked;
  * a request's reason for a block is never shown, only its message.
"""
from __future__ import annotations

import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import ANY

import pytest

from app.fastapi_app.routers import discover_library_patron as patron_api
from app.services import library_patron_sessions as sessions
from app.services import library_time
from app.services.auth_utils import (
    generate_access_token,
    generate_library_patron_session,
    generate_portal_member_session,
    hash_portal_member_login_token,
)
from tests.conftest import enable_app
from tests.test_anonymous_routes_app_role import INDEX_HTML, ssr_html  # noqa: F401 - fixture

TODAY = date.today()


# The library's sign-in service, off and unset (services/library_patron_oidc.py);
# its redirect address, checked in tests/test_library_patron_oidc.py.
_OIDC_OFF = {
    "catalog_oidc_enabled": False, "catalog_oidc_label": None, "catalog_oidc_issuer": None,
    "catalog_oidc_client_id": None, "catalog_oidc_client_secret_set": False, "catalog_oidc_redirect_uri": ANY,
}


def _seed(db, *, slug=None, catalog_on=True, requests_on=True):
    from app.models import (
        BibHolding, BibItem, BibRecord, DiscoverConfig, LibraryPatron, LibrarySettings, Organization,
    )

    org = Organization(name="Reading Library", slug=slug or f"rr-{uuid.uuid4().hex[:8]}", status="active", is_demo=False)
    db.add(org)
    db.flush()
    oid = org.organization_id
    enable_app(db, oid, "discover")
    enable_app(db, oid, "library")
    db.add(DiscoverConfig(organization_id=oid, library_catalog_enabled=catalog_on))
    db.add(LibrarySettings(organization_id=oid, catalog_accounts_enabled=requests_on, catalog_requests_enabled=requests_on,
                           catalog_requests_note="Requests before noon are ready the same day."))
    ada = LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="R-1",
                        email="ada@example.com")
    ben = LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="R-2",
                        email="ben@example.com")
    # Two patrons sharing an address: a link must name one person.
    twin_a = LibraryPatron(organization_id=oid, family_name="Twin", given_names="A", email="family@example.com")
    twin_b = LibraryPatron(organization_id=oid, family_name="Twin", given_names="B", email="FAMILY@example.com")
    db.add_all([ada, ben, twin_a, twin_b])
    record = BibRecord(organization_id=oid, title="Letters home")
    hidden = BibRecord(organization_id=oid, title="Hidden book", suppressed=True)
    db.add_all([record, hidden])
    db.flush()
    shown = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
    secret = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id, suppressed=True)
    of_hidden = BibHolding(organization_id=oid, bib_record_id=hidden.bib_record_id)
    db.add_all([shown, secret, of_hidden])
    db.flush()
    items = SimpleNamespace(
        free=BibItem(organization_id=oid, holding_id=shown.holding_id, barcode="F-1", enumeration="v.1"),
        second=BibItem(organization_id=oid, holding_id=shown.holding_id, barcode="F-2", enumeration="v.2"),
        out=BibItem(organization_id=oid, holding_id=shown.holding_id, barcode="O-1", status="missing"),
        withdrawn=BibItem(organization_id=oid, holding_id=shown.holding_id, barcode="W-1", withdrawn=True),
        in_secret=BibItem(organization_id=oid, holding_id=secret.holding_id, barcode="S-1"),
        of_hidden=BibItem(organization_id=oid, holding_id=of_hidden.holding_id, barcode="H-1"),
    )
    db.add_all(vars(items).values())
    db.commit()
    return SimpleNamespace(org=org, slug=org.slug, oid=oid, ada=ada, ben=ben, record=record, items=items)


@pytest.fixture
def lib(db_session):
    return _seed(db_session)


def _base(slug):
    return f"/api/discover/{slug}/library/patron"


def _cookie(response):
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(f"{sessions.PATRON_SESSION_COOKIE}="):
            return header
    return None


def _sign_in(client, db, lib, patron):
    """Sign ``patron`` in with a freshly issued link; the session cookie is
    then set on the client."""
    token = sessions.issue_login_token(db, patron)
    db.commit()
    res = client.post(f"{_base(lib.slug)}/sign-in/exchange", json={"token": token})
    assert res.status_code == 200, res.json
    return res


def _token_from_email(mock_email):
    assert mock_email.send_email.called, "expected a sign-in email"
    match = re.search(r"#token=([A-Za-z0-9_\-]+)", mock_email.send_email.call_args.kwargs["text"])
    assert match
    return match.group(1)


def _place(client, lib, item, **body):
    return client.post(f"{_base(lib.slug)}/requests", json={"item_id": str(item.item_id), **body})


# =============================================================================
# Switches
# =============================================================================


class TestSwitches:
    @pytest.mark.parametrize("catalog_on,requests_on", [(True, False), (False, True)])
    def test_every_patron_endpoint_is_404_unless_both_are_on(self, client, db_session, catalog_on, requests_on):
        lib = _seed(db_session, catalog_on=catalog_on, requests_on=requests_on)
        cookie = generate_library_patron_session(str(lib.ada.patron_id), str(lib.oid), 0, int(time.time()), 60)
        client.cookies.set(sessions.PATRON_SESSION_COOKIE, cookie, path=_base(lib.slug))
        b = _base(lib.slug)
        for method, url, body in [
            ("get", f"{b}/session", None),
            ("post", f"{b}/sign-in/request", {"email": "ada@example.com"}),
            ("post", f"{b}/sign-in/exchange", {"token": "x" * 43}),
            ("post", f"{b}/sign-out", None),
            ("get", f"{b}/requests", None),
            ("post", f"{b}/requests", {"item_id": str(lib.items.free.item_id)}),
            ("post", f"{b}/requests/{uuid.uuid4()}/cancel", None),
            ("get", f"{b}/loans", None),
            ("post", f"{b}/loans/{uuid.uuid4()}/renew", None),
            ("get", f"{b}/holds", None),
            ("post", f"{b}/holds", {"bib_record_id": str(lib.record.bib_record_id)}),
            ("post", f"{b}/holds/{uuid.uuid4()}/cancel", None),
        ]:
            res = getattr(client, method)(url, **({"json": body} if body is not None else {}))
            assert res.status_code == 404, (method, url, res.status_code)

    def test_no_settings_row_means_off(self, client, db_session, lib):
        from app.models import LibrarySettings

        db_session.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).delete()
        db_session.commit()
        assert client.get(f"{_base(lib.slug)}/session").status_code == 404

    def test_session_says_on_with_the_librarys_note(self, client, lib):
        res = client.get(f"{_base(lib.slug)}/session")
        assert res.status_code == 200
        assert res.json == {
            "enabled": True,
            "features": {"pins": False, "renewals": False, "holds": False, "requests": True},
            "note": "Requests before noon are ready the same day.",
            "closed": {"weekdays": [], "closures": []},
            "patron": None,
            "signed_in_with": None,
            "sign_in_service": None,
        }
        assert res.headers["cache-control"] == "no-store"


# =============================================================================
# Sign-in links
# =============================================================================


class TestSignIn:
    def test_the_answer_is_the_same_whoever_asks(self, client, lib, mock_email_service):
        answers, sent = set(), set()
        for email in ("ada@example.com", "stranger@example.com", "family@example.com", "not-an-email"):
            mock_email_service.send_email.reset_mock()
            res = client.post(f"{_base(lib.slug)}/sign-in/request", json={"email": email})
            answers.add((res.status_code, res.json["message"]))
            if mock_email_service.send_email.called:
                sent.add(email)
        assert answers == {(202, patron_api.SIGN_IN_REQUEST_MESSAGE)}
        # Only the address one patron has; a shared one signs in neither.
        assert sent == {"ada@example.com"}

    def test_the_link_signs_in_once(self, client, lib, db_session, mock_email_service):
        from app.models import LibraryPatronLoginToken

        client.post(f"{_base(lib.slug)}/sign-in/request", json={"email": "  Ada@Example.COM "})
        kwargs = mock_email_service.send_email.call_args.kwargs
        assert kwargs["to"] == ["ada@example.com"] and "Reading Library" in kwargs["subject"]
        token = _token_from_email(mock_email_service)
        assert f"/c/{lib.slug}/library/patron/welcome#token={token}" in kwargs["text"]
        stored = db_session.query(LibraryPatronLoginToken).filter(LibraryPatronLoginToken.patron_id == lib.ada.patron_id).one()
        assert stored.token_hash == hash_portal_member_login_token(token) and token not in stored.token_hash

        res = client.post(f"{_base(lib.slug)}/sign-in/exchange", json={"token": token})
        assert res.status_code == 200
        assert res.json["patron"]["display_name"] == "Okafor, Ada"
        cookie = _cookie(res)
        assert cookie and "HttpOnly" in cookie and f"Path={_base(lib.slug)}" in cookie
        assert "samesite=lax" in cookie.lower()
        again = client.post(f"{_base(lib.slug)}/sign-in/exchange", json={"token": token})
        assert again.status_code == 400 and again.json["error"]["code"] == "invalid_link"

    def test_expired_other_librarys_and_spent_links_fail(self, client, lib, db_session):
        from app.models import LibraryPatronLoginToken

        other = _seed(db_session)
        foreign = sessions.issue_login_token(db_session, other.ada)
        old = sessions.issue_login_token(db_session, lib.ada)
        db_session.commit()
        newer = sessions.issue_login_token(db_session, lib.ada)
        expired = sessions.issue_login_token(db_session, lib.ben)
        db_session.commit()
        db_session.query(LibraryPatronLoginToken).filter(
            LibraryPatronLoginToken.token_hash == hash_portal_member_login_token(expired),
        ).update({"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)})
        db_session.commit()
        for token in (foreign, old, expired, "x" * 300, ""):
            res = client.post(f"{_base(lib.slug)}/sign-in/exchange", json={"token": token})
            assert res.status_code in (400, 422), token[:10]
        assert client.post(f"{_base(lib.slug)}/sign-in/exchange", json={"token": newer}).status_code == 200

    def test_signing_in_is_not_a_change_to_the_patron(self, client, lib, db_session):
        from app.models import EntityAuditEvent

        _sign_in(client, db_session, lib, lib.ada)
        assert db_session.query(EntityAuditEvent).filter(
            EntityAuditEvent.entity_type == "library_patron", EntityAuditEvent.change_type == "updated",
        ).count() == 0


# =============================================================================
# Sessions
# =============================================================================


class TestSessions:
    def test_the_session_says_who_and_whether_they_can_request(self, client, lib, db_session):
        from app.models import LibraryPatronBlock

        _sign_in(client, db_session, lib, lib.ada)
        patron = client.get(f"{_base(lib.slug)}/session").json["patron"]
        assert patron == {
            "display_name": "Okafor, Ada", "card_number": "R-1", "registration_current": True,
            "registration_ends": None, "blocked": False, "blocked_until": None, "block_message": None,
            "has_pin": False,
        }
        db_session.add(LibraryPatronBlock(organization_id=lib.oid, patron_id=lib.ada.patron_id,
                                          reason="Tore a map", message="Please see the librarian",
                                          ends_on=TODAY + timedelta(days=7)))
        db_session.commit()
        patron = client.get(f"{_base(lib.slug)}/session").json["patron"]
        assert (patron["blocked"], patron["block_message"]) == (True, "Please see the librarian")
        assert patron["blocked_until"] == (TODAY + timedelta(days=7)).isoformat()
        assert "Tore a map" not in str(patron)

    def test_signing_out_ends_the_session(self, client, lib, db_session):
        _sign_in(client, db_session, lib, lib.ada)
        stolen = client.cookies.get(sessions.PATRON_SESSION_COOKIE)
        res = client.post(f"{_base(lib.slug)}/sign-out")
        assert res.status_code == 200 and "Max-Age=0" in _cookie(res)
        client.cookies.set(sessions.PATRON_SESSION_COOKIE, stolen, path=_base(lib.slug))
        assert client.get(f"{_base(lib.slug)}/requests").status_code == 401
        assert client.get(f"{_base(lib.slug)}/session").json["patron"] is None

    def test_a_new_email_on_the_patron_record_ends_their_sessions(self, db_session, auth_setup):
        from app.models import LibraryPatron

        staff_client, staff_org, _ = auth_setup
        enable_app(db_session, staff_org.organization_id, "library")
        patron = LibraryPatron(organization_id=staff_org.organization_id, family_name="Moved", email="old@example.com")
        db_session.add(patron)
        db_session.commit()
        url = f"/api/organizations/{staff_org.organization_id}/library/patrons/{patron.patron_id}"

        def version():
            db_session.expire_all()
            return db_session.get(LibraryPatron, patron.patron_id).session_version

        # The same address in other letters, or another field, changes nothing.
        for body in ({"email": "OLD@example.com"}, {"notes": "x"}):
            assert staff_client.patch(url, json=body).status_code == 200
            assert version() == 0
        assert staff_client.patch(url, json={"email": "new@example.com"}).status_code == 200
        assert version() == 1
        assert staff_client.patch(url, json={"email": None}).status_code == 200
        assert version() == 2

    def test_tokens_dont_stand_in_for_each_other(self, client, lib, db_session, auth_setup):
        staff_client, staff_org, staff_user = auth_setup
        b = _base(lib.slug)
        staff = generate_access_token(user_id=str(staff_user.user_id), email=staff_user.email,
                                      active_organization_id=str(lib.oid), expires_minutes=5)
        member = generate_portal_member_session(str(lib.ada.patron_id), str(lib.oid), 0, int(time.time()), 60)
        for forged in (staff, member):
            client.cookies.set(sessions.PATRON_SESSION_COOKIE, forged, path=b)
            assert client.get(f"{b}/requests").status_code == 401
        # A staff bearer token is not read by the patron API.
        client.cookies.clear()
        assert client.get(f"{b}/requests", headers={"Authorization": f"Bearer {staff}"}).status_code == 401
        # A patron session is not a staff credential.
        patron_cookie = generate_library_patron_session(str(lib.ada.patron_id), str(lib.oid), 0, int(time.time()), 60)
        r = client.get(f"/api/organizations/{lib.oid}/library/requests", headers={"Authorization": f"Bearer {patron_cookie}"})
        assert r.status_code == 401

    def test_another_librarys_session_and_an_old_one_fail(self, client, lib, db_session):
        other = _seed(db_session)
        b = _base(lib.slug)
        theirs = generate_library_patron_session(str(other.ada.patron_id), str(other.oid), 0, int(time.time()), 60)
        long_ago = int(time.time()) - sessions.SESSION_ABSOLUTE_SECONDS - 10
        stale = generate_library_patron_session(str(lib.ada.patron_id), str(lib.oid), 0, long_ago, 60)
        wrong_version = generate_library_patron_session(str(lib.ada.patron_id), str(lib.oid), 5, int(time.time()), 60)
        for cookie in (theirs, stale, wrong_version):
            client.cookies.set(sessions.PATRON_SESSION_COOKIE, cookie, path=b)
            assert client.get(f"{b}/requests").status_code == 401


# =============================================================================
# Requests
# =============================================================================


class TestRequests:
    def test_request_a_copy_on_the_shelf(self, client, lib, db_session, auth_setup):
        from app.models import BibItem, LibraryRequest

        _sign_in(client, db_session, lib, lib.ada)
        future = (TODAY + timedelta(days=3)).isoformat()
        res = _place(client, lib, lib.items.free, needed_on=future, notes="  Box 3  ")
        assert res.status_code == 201, res.json
        made = res.json
        assert (made["status"], made["status_label"], made["title"], made["copy"]) == (
            "pending", "Requested", "Letters home", "v.1",
        )
        assert (made["needed_on"], made["notes"], made["can_cancel"]) == (future, "Box 3", True)
        assert made["bib_record_id"] == str(lib.record.bib_record_id)
        db_session.expire_all()
        row = db_session.query(LibraryRequest).filter(LibraryRequest.request_id == made["request_id"]).one()
        assert (row.placed_online, row.created_by_id, row.patron_id) == (True, None, lib.ada.patron_id)
        assert db_session.get(BibItem, lib.items.free.item_id).status == "paged"

        # The desk sees it, marked as asked for online.
        staff_client, staff_org, _ = auth_setup
        from tests.conftest import AuthenticatedClient
        from app.services.auth_utils import generate_access_token as token_for
        from app.models import OrganizationMembership, User

        member = db_session.query(OrganizationMembership).filter(
            OrganizationMembership.organization_id == staff_org.organization_id).first()
        user = db_session.get(User, member.user_id)
        db_session.add(OrganizationMembership(organization_id=lib.oid, user_id=user.user_id, role="admin",
                                              role_id=member.role_id, status="active"))
        db_session.commit()
        desk = AuthenticatedClient(client, token_for(user_id=str(user.user_id), email=user.email,
                                                     active_organization_id=str(lib.oid), expires_minutes=5))
        listed = desk.get(f"/api/organizations/{lib.oid}/library/requests").get_json()
        assert [(r["request_id"], r["placed_online"], r["created_by"]) for r in listed["items"]] == [
            (made["request_id"], True, None),
        ]

    def test_only_copies_the_catalog_shows(self, client, lib, db_session):
        _sign_in(client, db_session, lib, lib.ada)
        other = _seed(db_session)
        for item in (lib.items.withdrawn, lib.items.in_secret, lib.items.of_hidden, other.items.free):
            res = _place(client, lib, item)
            assert res.status_code == 404, item.barcode
        res = _place(client, lib, lib.items.out)
        assert res.status_code == 409 and "“Missing”" in res.json["error"]["message"]

    def test_a_copy_someone_has_asked_for(self, client, lib, db_session):
        _sign_in(client, db_session, lib, lib.ben)
        assert _place(client, lib, lib.items.free).status_code == 201
        # Signing in as someone else replaces the session cookie.
        _sign_in(client, db_session, lib, lib.ada)
        res = _place(client, lib, lib.items.free)
        assert res.status_code == 409 and res.json["error"]["code"] == "unavailable"

    def test_the_patron_must_be_registered_and_not_blocked(self, client, lib, db_session):
        from app.models import LibraryPatronBlock

        _sign_in(client, db_session, lib, lib.ada)
        lib.ada.registered_on = TODAY - timedelta(days=400)
        lib.ada.expires_on = TODAY - timedelta(days=1)
        db_session.commit()
        res = _place(client, lib, lib.items.free)
        assert res.status_code == 409
        assert res.json["error"]["message"].startswith(f"Your registration ended on {library_time.day_text(TODAY - timedelta(days=1))}")

        lib.ada.expires_on = None
        db_session.add(LibraryPatronBlock(organization_id=lib.oid, patron_id=lib.ada.patron_id,
                                          reason="Tore a map", message="Please see the librarian"))
        db_session.commit()
        res = _place(client, lib, lib.items.free)
        assert res.status_code == 409
        assert res.json["error"]["message"] == "You can't request items. Please see the librarian"
        assert "Tore a map" not in str(res.json)

    def test_the_day_and_how_many(self, client, lib, db_session, monkeypatch):
        _sign_in(client, db_session, lib, lib.ada)
        res = _place(client, lib, lib.items.free, needed_on=(TODAY - timedelta(days=1)).isoformat())
        assert res.status_code == 422 and "today or a later day" in str(res.json)
        assert _place(client, lib, lib.items.free, colour="red").status_code == 422
        monkeypatch.setattr(patron_api, "MAX_OPEN_ONLINE_REQUESTS", 1)
        assert _place(client, lib, lib.items.free).status_code == 201
        res = _place(client, lib, lib.items.second)
        assert res.status_code == 409 and res.json["error"]["code"] == "limit_reached"

    def test_my_requests_and_cancelling(self, client, lib, db_session):
        from app.models import BibItem, LibraryRequest

        _sign_in(client, db_session, lib, lib.ben)
        bens = _place(client, lib, lib.items.second).json
        _sign_in(client, db_session, lib, lib.ada)
        first = _place(client, lib, lib.items.free).json
        mine = client.get(f"{_base(lib.slug)}/requests").json
        assert [r["request_id"] for r in mine["open"]] == [first["request_id"]] and mine["closed"] == []
        assert mine["patron"]["display_name"] == "Okafor, Ada"

        # Someone else's request is not found.
        assert client.post(f"{_base(lib.slug)}/requests/{bens['request_id']}/cancel").status_code == 404
        done = client.post(f"{_base(lib.slug)}/requests/{first['request_id']}/cancel")
        assert done.status_code == 200
        assert (done.json["status"], done.json["status_label"], done.json["can_cancel"]) == ("cancelled", "Cancelled", False)
        db_session.expire_all()
        assert db_session.get(BibItem, lib.items.free.item_id).status == "available"
        assert db_session.get(LibraryRequest, first["request_id"]).cancel_reason == "Cancelled by the patron"
        mine = client.get(f"{_base(lib.slug)}/requests").json
        assert mine["open"] == [] and [r["request_id"] for r in mine["closed"]] == [first["request_id"]]
        again = client.post(f"{_base(lib.slug)}/requests/{first['request_id']}/cancel")
        assert again.status_code == 409 and "closed already" in again.json["error"]["message"]

    def test_once_fetched_the_desk_cancels(self, client, lib, db_session):
        from app.models import LibraryRequest
        from app.services import library_requests

        _sign_in(client, db_session, lib, lib.ada)
        made = _place(client, lib, lib.items.free).json
        row = db_session.get(LibraryRequest, made["request_id"])
        library_requests.deliver(row, None, datetime.now(timezone.utc))
        db_session.commit()
        res = client.post(f"{_base(lib.slug)}/requests/{made['request_id']}/cancel")
        assert res.status_code == 409 and "reading-room desk" in res.json["error"]["message"]
        listed = client.get(f"{_base(lib.slug)}/requests").json["open"]
        assert (listed[0]["status_label"], listed[0]["can_cancel"]) == ("Ready at the desk", False)

    def test_a_hidden_record_keeps_its_title_but_no_link(self, client, lib, db_session):
        _sign_in(client, db_session, lib, lib.ada)
        made = _place(client, lib, lib.items.free).json
        lib.record.suppressed = True
        db_session.commit()
        listed = client.get(f"{_base(lib.slug)}/requests").json["open"]
        assert (listed[0]["title"], listed[0]["bib_record_id"]) == ("Letters home", None)
        assert made["bib_record_id"]

    def test_writes_require_the_csrf_token(self, client, lib, db_session):
        from app.models import LibraryRequest

        _sign_in(client, db_session, lib, lib.ada)
        b = _base(lib.slug)
        for url, body in ((f"{b}/requests", {"item_id": str(lib.items.free.item_id)}),
                          (f"{b}/sign-in/request", {"email": "ada@example.com"}),
                          (f"{b}/sign-in/exchange", {"token": "x"}), (f"{b}/sign-out", {})):
            res = client.post(url, json=body, headers={"X-CSRF-Token": ""})
            assert res.status_code == 403 and res.json["error"]["code"] == "csrf_error", url
            keyed = client.post(url, json=body, headers={"X-CSRF-Token": "", "X-API-Key": "mkey_x"})
            assert keyed.status_code == 403, url
        assert db_session.query(LibraryRequest).count() == 0

    def test_the_csrf_pattern(self):
        from app.fastapi_app.middleware.csrf import CSRF_REQUIRED_PATTERNS

        assert any(p.match("/api/discover/org/library/patron/requests") for p in CSRF_REQUIRED_PATTERNS)
        assert not any(p.match("/api/discover/org/library/search") for p in CSRF_REQUIRED_PATTERNS)
        assert not any(p.match("/api/discover/org/library/oai") for p in CSRF_REQUIRED_PATTERNS)


# =============================================================================
# The public record, settings and pages
# =============================================================================


class TestRecordSettingsAndPages:
    def test_the_record_offers_copies_only_when_requests_are_on(self, client, lib, db_session):
        from app.models import LibrarySettings

        url = f"/api/discover/{lib.slug}/library/records/{lib.record.bib_record_id}"
        record = client.get(url).json
        assert record["requests_enabled"] is True
        copies = {i["enumeration"]: i for h in record["holdings"] for i in h["items"]}
        assert copies["v.1"]["item_id"] == str(lib.items.free.item_id) and copies["v.1"]["requestable"] is True
        missing = [i for h in record["holdings"] for i in h["items"] if i.get("item_id") == str(lib.items.out.item_id)]
        assert missing[0]["requestable"] is False
        db_session.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(
            {"catalog_requests_enabled": False})
        db_session.commit()
        record = client.get(url).json
        assert record["requests_enabled"] is False
        assert all("item_id" not in i and "requestable" not in i for h in record["holdings"] for i in h["items"])

    def test_the_settings(self, auth_setup, db_session):
        client, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "library")
        db_session.commit()
        url = f"/api/organizations/{org.organization_id}/library/settings"
        assert client.get(url).get_json() == {
            "marc_org_code": None, "catalog_accounts_enabled": False, "catalog_pins_enabled": False, "catalog_renewals_enabled": False, "catalog_holds_enabled": False, "catalog_requests_enabled": False,
            "catalog_requests_note": None, "hold_pickup_days": 7,
            "notices_hold_ready": False, "notices_due_soon_days": None, "notices_overdue_days": [], "notices_lost": False, "notices_footer": None,
            "currency": "USD", "fines_limit": None, "anonymize_after_days": 0, "patron_reads_kept_days": 365, **_OIDC_OFF,
        }
        client.put(url, json={"marc_org_code": "XxLib"})
        r = client.put(url, json={
            "catalog_accounts_enabled": True, "catalog_requests_enabled": True, "catalog_requests_note": "  Ready next day. ",
        })
        assert r.get_json() == {
            "marc_org_code": "XxLib", "catalog_accounts_enabled": True, "catalog_pins_enabled": False, "catalog_renewals_enabled": False,
            "catalog_holds_enabled": False, "catalog_requests_enabled": True, "catalog_requests_note": "Ready next day.",
            "hold_pickup_days": 7,
            "notices_hold_ready": False, "notices_due_soon_days": None, "notices_overdue_days": [], "notices_lost": False, "notices_footer": None,
            "currency": "USD", "fines_limit": None, "anonymize_after_days": 0, "patron_reads_kept_days": 365, **_OIDC_OFF,
        }
        assert client.put(url, json={}).get_json()["catalog_requests_enabled"] is True
        assert client.put(url, json={"catalog_requests_enabled": None}).status_code == 422
        r = client.put(url, json={"catalog_requests_note": ""})
        assert r.get_json()["catalog_requests_note"] is None and r.get_json()["marc_org_code"] == "XxLib"

    def test_the_patron_pages(self, client, lib, db_session, ssr_html):  # noqa: F811 - fixture
        from app.models import LibrarySettings

        for page in ("sign-in", "welcome", "account", "requests"):
            res = client.get(f"/c/{lib.slug}/library/patron/{page}")
            assert res.status_code == 200, page
            assert '<meta name="robots" content="noindex">' in res.text
        assert client.get(f"/c/{lib.slug}/library/patron/elsewhere").status_code == 404
        # Requests off, accounts on: the patron still signs in.
        db_session.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(
            {"catalog_requests_enabled": False})
        db_session.commit()
        assert client.get(f"/c/{lib.slug}/library/patron/sign-in").status_code == 200
        db_session.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(
            {"catalog_accounts_enabled": False})
        db_session.commit()
        assert client.get(f"/c/{lib.slug}/library/patron/sign-in").status_code == 404

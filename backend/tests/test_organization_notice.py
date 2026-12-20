"""A notice a platform administrator puts across the top of an organization."""

import pytest

from app.models import Organization, OrganizationMembership, RefreshToken, Role, User
from app.services.auth_utils import generate_refresh_token, hash_refresh_token, hash_password

NOTICE = {"text": "Maintenance on Sunday.", "links": [{"label": "Details", "url": "https://status.example.org/1"}]}


def _url(org):
    return f"/api/platform/organizations/{org.organization_id}"


def _session_for(client, db_session, user_id, org_id):
    """Sign this person in, as the cookie the app reads /api/me with."""
    from datetime import datetime, timedelta, timezone

    value = generate_refresh_token()
    db_session.add(RefreshToken(
        user_id=user_id, token_hash=hash_refresh_token(value), active_organization_id=org_id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
    db_session.commit()
    client.set_cookie("refresh_token", value)


class TestNotice:
    def test_set_shown_to_members_and_taken_down(self, auth_setup, client, db_session):
        auth_client, org, user = auth_setup
        resp = auth_client.put(_url(org), json={"notice": NOTICE})
        assert resp.status_code == 200, resp.text
        assert resp.json["notice"] == NOTICE

        _session_for(client, db_session, user.user_id, org.organization_id)
        (mine,) = client.get("/api/me").json["organizations"]
        assert mine["notice"] == NOTICE

        assert auth_client.put(_url(org), json={"notice": None}).status_code == 200
        (mine,) = client.get("/api/me").json["organizations"]
        assert mine["notice"] is None

    def test_changing_something_else_leaves_it_up(self, auth_setup, db_session):
        auth_client, org, _ = auth_setup
        auth_client.put(_url(org), json={"notice": NOTICE})
        auth_client.put(_url(org), json={"name": "Renamed"})
        db_session.expire_all()
        assert db_session.get(Organization, org.organization_id).notice == NOTICE

    @pytest.mark.parametrize("bad", [
        {"text": ""},
        {"text": "x" * 301},
        {"text": "x", "links": [{"label": "Click", "url": "javascript:alert(1)"}]},
        {"text": "x", "links": [{"label": "Click", "url": "https://a.example/ onclick=x"}]},
        {"text": "x", "links": [{"label": "", "url": "https://a.example"}]},
        {"text": "x", "links": [{"label": "a", "url": "https://a.example"}] * 4},
    ])
    def test_what_is_refused(self, auth_setup, bad):
        auth_client, org, _ = auth_setup
        assert auth_client.put(_url(org), json={"notice": bad}).status_code == 422

    def test_not_by_an_organizations_own_members(self, viewer_auth_setup):
        viewer, org, _ = viewer_auth_setup
        assert viewer.put(_url(org), json={"notice": NOTICE}).status_code == 403


@pytest.fixture
def local_passwords(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(type(get_settings()), "resolved_auth_provider", property(lambda self: "local"))


@pytest.mark.usefixtures("local_passwords")
class TestWhichOrganizationASessionOpens:
    """Somebody in two organizations, signing in with a password."""

    @pytest.fixture
    def two(self, db_session):
        from datetime import datetime, timedelta, timezone

        role = Role(role_key="viewer", display_name="Viewer", description="", is_system=True)
        user = User(email="both@example.org", status="active", password_hash=hash_password("Correct-horse-9!"))
        first, second = (Organization(name=n, slug=n.lower(), status="active") for n in ("Zebra", "Aardvark"))
        db_session.add_all([role, user, first, second])
        db_session.flush()
        joined = datetime.now(timezone.utc) - timedelta(days=5)
        # Added second-first, so neither table order nor the name explains a pass.
        for org, at in ((second, joined + timedelta(days=1)), (first, joined)):
            db_session.add(OrganizationMembership(
                organization_id=org.organization_id, user_id=user.user_id, role="member",
                role_id=role.role_id, status="active", created_at=at))
            db_session.flush()
        db_session.commit()
        return str(first.organization_id), str(second.organization_id)

    def _sign_in(self, client):
        resp = client.post("/api/auth/login", json={"email": "both@example.org", "password": "Correct-horse-9!"})
        assert resp.status_code == 200, resp.text
        return resp.json["active_organization_id"]

    def _suspend(self, db_session, org_id):
        db_session.query(Organization).filter_by(organization_id=org_id).update({"status": "suspended"})
        db_session.commit()

    def test_the_first_they_joined_then_the_one_they_last_used(self, client, two):
        first, second = two
        assert self._sign_in(client) == first
        assert client.post("/api/me/active-organization", json={"organization_id": second}).status_code == 200
        assert self._sign_in(client) == second

    def test_not_one_that_is_out_of_service(self, client, db_session, two):
        first, second = two
        assert self._sign_in(client) == first
        self._suspend(db_session, first)
        assert self._sign_in(client) == second
        # And it is not offered as somewhere to go.
        offered = client.get("/api/me").json["organizations"]
        assert [(o["organization_id"], o["in_service"]) for o in offered] == [(second, True)]

    def test_unless_it_is_the_only_one_left(self, client, db_session, two):
        for org_id in two:
            self._suspend(db_session, org_id)
        assert self._sign_in(client) == two[0]
        offered = client.get("/api/me").json["organizations"]
        assert [(o["organization_id"], o["in_service"]) for o in offered] == [(two[0], False)]


def test_accepting_an_invitation_opens_the_organization_it_was_for(client, db_session, local_passwords):
    import hashlib
    from datetime import datetime, timedelta, timezone

    from app.models import OrganizationInvitation

    role = Role(role_key="viewer", display_name="Viewer", description="", is_system=True)
    user = User(email="new@example.org", status="invited")
    orgs = [Organization(name=n, slug=n.lower(), status="active") for n in ("One", "Two")]
    db_session.add_all([role, user, *orgs])
    db_session.flush()
    for org in orgs:
        db_session.add(OrganizationMembership(
            organization_id=org.organization_id, user_id=user.user_id, role="member",
            role_id=role.role_id, status="active"))
        db_session.add(OrganizationInvitation(
            organization_id=org.organization_id, user_id=user.user_id, email=user.email, role="viewer",
            invited_by=user.user_id, token_hash=hashlib.sha256(org.slug.encode()).hexdigest(),
            expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
    db_session.commit()
    wanted = str(orgs[1].organization_id)

    resp = client.post("/api/auth/activate", json={"token": "two", "password": "Correct-horse-9!"})
    assert resp.status_code == 200, resp.text
    # What the app reads next, not just what that answer said.
    assert client.get("/api/me").json["active_organization_id"] == wanted

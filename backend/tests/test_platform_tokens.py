"""API tokens for /api/platform/*: what they open, and what stops them."""

import pytest
from click.testing import CliRunner

from app.models import Organization, OrganizationMembership, PlatformApiToken, User
from app.services import platform_tokens


@pytest.fixture
def token(auth_setup, db_session):
    _, _, user = auth_setup
    value = platform_tokens.create(db_session, name="hosting service", user=db_session.get(User, user.user_id))
    db_session.commit()
    return value


class TestWhatATokenOpens:
    def test_it_creates_and_updates_organizations_with_no_session_or_csrf_cookie(self, client, db_session, token, auth_setup):
        _, org, _ = auth_setup
        # `raw` sends exactly these headers: the test client's own CSRF help
        # would hide a token that only works with a browser's cookies.
        raw = client._client
        raw.cookies.clear()
        resp = raw.put(
            f"/api/platform/organizations/{org.organization_id}",
            json={"status": "suspended"}, headers={"X-API-Key": token},
        )
        assert resp.status_code == 200, resp.text
        db_session.expire_all()
        assert db_session.get(Organization, org.organization_id).status == "suspended"

    def test_it_opens_nothing_else(self, client, token, auth_setup):
        _, org, _ = auth_setup
        for path in ("/api/me", f"/api/organizations/{org.organization_id}/collections/objects"):
            assert client.get(path, headers={"X-API-Key": token}).status_code == 401, path

    def test_only_a_hash_is_kept(self, db_session, token):
        record = db_session.query(PlatformApiToken).one()
        assert token not in (record.token_hash, record.name)
        assert len(record.token_hash) == 64

    def test_using_it_is_recorded(self, client, db_session, token):
        assert db_session.query(PlatformApiToken).one().last_used_at is None
        client.get("/api/platform/applications", headers={"X-API-Key": token})
        db_session.expire_all()
        assert db_session.query(PlatformApiToken).one().last_used_at is not None


    def test_it_follows_an_organization_it_created_until_its_administrator_signs_in(
        self, client, db_session, token, auth_setup,
    ):
        from app.models import OrgProvisioningJob

        new = User(email="new@example.org", status="invited")
        db_session.add(new)
        db_session.flush()
        job = OrgProvisioningJob(
            idempotency_key="k", status="completed", request_payload={}, steps={},
            organization_slug="new", admin_user_id=new.user_id)
        db_session.add(job)
        db_session.commit()
        url = f"/api/platform/provision/{job.job_id}"

        assert client.get(url, headers={"X-API-Key": token}).json["admin_status"] == "invited"
        new.status = "active"
        db_session.commit()
        assert client.get(url, headers={"X-API-Key": token}).json["admin_status"] == "active"


class TestWhatStopsIt:
    def _get(self, client, token):
        return client.get("/api/platform/applications", headers={"X-API-Key": token}).status_code

    def test_a_made_up_token(self, client, token):
        assert self._get(client, "mpt_made-up") == 401

    def test_revoking_it(self, client, db_session, token):
        assert self._get(client, token) == 200
        assert platform_tokens.revoke(db_session, "hosting service") is True
        db_session.commit()
        assert self._get(client, token) == 401
        assert platform_tokens.revoke(db_session, "hosting service") is False

    def test_suspending_the_person_it_acts_as(self, client, db_session, token, auth_setup):
        db_session.query(User).filter_by(user_id=auth_setup[2].user_id).update({"status": "suspended"})
        db_session.commit()
        assert self._get(client, token) == 401

    def test_ending_their_membership(self, client, db_session, token, auth_setup):
        db_session.query(OrganizationMembership).filter_by(user_id=auth_setup[2].user_id).update(
            {"status": "deactivated"})
        db_session.commit()
        assert self._get(client, token) == 403

    def test_a_person_who_is_not_a_platform_administrator(self, client, db_session, viewer_auth_setup):
        user = db_session.get(User, viewer_auth_setup[2].user_id)
        value = platform_tokens.create(db_session, name="viewer", user=user)
        db_session.commit()
        assert self._get(client, value) == 403


def test_a_deactivated_platform_administrator_loses_the_platform_routes(auth_setup, db_session):
    """Signed in, not with a token: the check ignored the membership's status."""
    auth_client, _, user = auth_setup
    assert auth_client.get("/api/platform/applications").status_code == 200
    db_session.query(OrganizationMembership).filter_by(user_id=user.user_id).update({"status": "deactivated"})
    db_session.commit()
    assert auth_client.get("/api/platform/applications").status_code == 403


class TestTheCommand:
    @pytest.fixture(autouse=True)
    def _same_database(self, db_session, monkeypatch):
        from contextlib import contextmanager

        from app.commands import platform_tokens as command

        @contextmanager
        def session():
            yield db_session

        monkeypatch.setattr(command, "admin_db_session", session)
        self.run = lambda *args: CliRunner().invoke(command.cli, list(args))

    def test_create_list_revoke(self, client, auth_setup):
        made = self.run("create", "hosting service", "--as", "TestAdmin@example.com")
        assert made.exit_code == 0, made.output
        token = next(line for line in made.output.splitlines() if line.startswith("mpt_"))
        assert client.get("/api/platform/applications", headers={"X-API-Key": token}).status_code == 200

        again = self.run("create", "hosting service", "--as", "testadmin@example.com")
        assert again.exit_code == 1 and "already a token" in again.output

        assert self.run("revoke", "hosting service").exit_code == 0
        assert client.get("/api/platform/applications", headers={"X-API-Key": token}).status_code == 401
        listed = self.run("list").output
        assert "testadmin@example.com" in listed and "revoked" in listed and token not in listed
        # The name is free again.
        assert self.run("create", "hosting service", "--as", "testadmin@example.com").exit_code == 0

    def test_it_refuses_anyone_who_is_not_a_platform_administrator(self, viewer_auth_setup):
        email = viewer_auth_setup[2].email
        refused = self.run("create", "x", "--as", email)
        assert refused.exit_code == 1 and "not a platform administrator" in refused.output
        assert self.run("create", "x", "--as", "nobody@example.org").exit_code == 1

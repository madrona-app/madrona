"""What whoever runs an installation sees is every organization's, not just
their own.

Runs as the NOBYPASSRLS application role (rls_db_session / rls_client), as the
server does. The routes behind /admin that read through the request's own
connection answered from the administrator's active organization alone: with two
organizations the dashboard counted one, the activity list left out everything
the other's people did, and "rebuild search" for the other one found no records
and reported success.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from tests.conftest import AuthenticatedClient, _RLS_TEST_ROLE
from tests.test_platform_admin_route_org import _organization, _role


class Installation:
    pass


@pytest.fixture
def installation(rls_db_session, rls_client):
    """An administrator who belongs to a museum, and a library they don't
    belong to with one person in it."""
    from app.models import AuditLog, OrganizationMembership, User
    from app.services.agent_monitoring import GuideMetric
    from app.services.auth_utils import generate_access_token

    s = rls_db_session
    connection = s.connection()
    connection.execute(text("RESET ROLE"))
    it = Installation()
    try:
        museum, library = _organization(s, "Museum"), _organization(s, "Library")
        library.storage_used_bytes, library.db_used_bytes, library.search_used_bytes = 5_000, 300, 20
        platform = _role(s, "platform-admin", ["platform.admin"])
        librarian = _role(s, "librarian", ["library.view"])

        def person(name, org, role):
            user = User(email=f"{name}-{uuid4().hex[:8]}@example.com", display_name=name.title(),
                        password_hash="not_used_in_tests", status="active",
                        email_verified_at=datetime.now(timezone.utc))
            s.add(user)
            s.flush()
            s.add(OrganizationMembership(organization_id=org.organization_id, user_id=user.user_id,
                                         role="member", role_id=role.role_id, status="active"))
            return user

        admin, reader = person("admin", museum, platform), person("reader", library, librarian)
        s.flush()
        s.add_all([
            AuditLog(organization_id=library.organization_id, acting_user_id=reader.user_id,
                     target_user_id=reader.user_id, action="user.invited", details={}),
            AuditLog(organization_id=library.organization_id, acting_user_id=reader.user_id,
                     action="auth.login_success", details={}),
            AuditLog(organization_id=None, acting_user_id=None, action="auth.login_failure",
                     details={"email": "nobody@example.com"}),
            AuditLog(organization_id=library.organization_id, acting_user_id=reader.user_id,
                     action="org.settings_updated", details={}),
            GuideMetric(organization_id=library.organization_id, persona="staff", response_latency_ms=900,
                        model_provider="claude", input_tokens=70, output_tokens=7,
                        request_started_at=datetime.now(timezone.utc)),
        ])
        s.commit()
        it.museum, it.library = str(museum.organization_id), str(library.organization_id)
        it.reader_email, it.admin_id = reader.email, str(admin.user_id)
        token = generate_access_token(user_id=it.admin_id, email=admin.email,
                                      active_organization_id=it.museum, expires_minutes=60)
    finally:
        connection.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
    it.client = AuthenticatedClient(rls_client, token)
    return it


def _get(it, path):
    resp = it.client.get(path)
    assert resp.status_code == 200, resp.text
    return resp.json


def test_the_overview_counts_every_organization(installation):
    stats = _get(installation, "/api/admin/dashboard-stats")
    assert stats["organizations"] >= 2
    assert stats["users"] >= 2
    assert stats["storage_bytes"] >= 5_320  # files, database and search


def test_storage_lists_every_organization(installation):
    listed = {o["organization_id"] for o in _get(installation, "/api/platform/organizations/storage")["organizations"]}
    assert {installation.museum, installation.library} <= listed


def test_guide_usage_counts_every_organization(installation):
    usage = _get(installation, "/api/admin/guide-analytics?days=7")
    (theirs,) = [o for o in usage["by_org"] if o["organization_id"] == installation.library]
    assert theirs["requests"] == 1 and theirs["total_tokens"] == 77


class TestActivity:
    def _actions(self, it, query=""):
        logs = _get(it, f"/api/platform/audit-logs?limit=200{query}")
        return [(row["organization_id"], row["action"]) for row in logs["items"]]

    def test_every_organizations_people(self, installation):
        seen = self._actions(installation)
        assert (installation.library, "user.invited") in seen
        # Whoever failed to sign in belongs to no organization we know of.
        assert (None, "auth.login_failure") in seen

    def test_by_kind(self, installation):
        seen = {kind: set(self._actions(installation, f"&kind={kind}")) for kind in ("people", "sign_in", "other")}
        # Entries of no organization are everyone's, other tests' among them.
        assert (None, "auth.login_failure") in seen["sign_in"]
        kinds = {kind: {a for o, a in rows if o == installation.library} for kind, rows in seen.items()}
        assert kinds == {"people": {"user.invited"}, "sign_in": {"auth.login_success"}, "other": {"org.settings_updated"}}

    def test_a_kind_that_is_not_one(self, installation):
        assert installation.client.get("/api/platform/audit-logs?kind=lunch").status_code == 422

    def test_an_organizations_own_list_stays_its_own(self, installation):
        logs = _get(installation, f"/api/organizations/{installation.museum}/audit-logs?limit=200")
        assert all(row["organization_id"] == installation.museum for row in logs["items"])


class TestPeople:
    def test_of_an_organization_the_administrator_is_not_in(self, installation):
        (person,) = _get(installation, f"/api/platform/organizations/{installation.library}/users")["users"]
        assert person["email"] == installation.reader_email
        assert person["role"] == "librarian" and person["is_platform_admin"] is False

    def test_who_runs_the_installation(self, installation):
        (person,) = _get(installation, f"/api/platform/organizations/{installation.museum}/users")["users"]
        assert person["user_id"] == installation.admin_id and person["is_platform_admin"] is True

    def test_no_such_organization(self, installation):
        assert installation.client.get(f"/api/platform/organizations/{uuid4()}/users").status_code == 404


class TestOrganizations:
    def _listed(self, it, org_id):
        (org,) = [o for o in _get(it, "/api/platform/organizations")["organizations"] if o["organization_id"] == org_id]
        return org

    def test_a_suspended_one_says_so(self, auth_setup):
        """`status` is what its apps and contract dates say, so it read
        "active" for an organization nobody could sign in to."""
        client, org, _ = auth_setup
        path = f"/api/platform/organizations/{org.organization_id}"
        assert client.put(path, json={"status": "suspended"}).status_code == 200
        (listed,) = [o for o in client.get("/api/platform/organizations").json["organizations"]
                     if o["organization_id"] == str(org.organization_id)]
        assert listed["organization_status"] == "suspended"

    def test_the_defaults_are_marked_and_cannot_be_deleted(self, installation, rls_db_session):
        from app.models import Organization

        connection = rls_db_session.connection()
        connection.execute(text("RESET ROLE"))
        defaults = rls_db_session.query(Organization).filter_by(slug="system").first()
        if defaults is None:
            defaults = Organization(name="System Defaults", slug="system", status="active")
            rls_db_session.add(defaults)
        rls_db_session.commit()
        org_id = str(defaults.organization_id)
        connection.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))

        assert self._listed(installation, org_id)["is_internal"] is True
        assert self._listed(installation, installation.library)["is_internal"] is False
        resp = installation.client.delete(f"/api/platform/organizations/{org_id}?confirm=true")
        assert resp.status_code == 409
        assert self._listed(installation, org_id)


class TestServerActions:
    def _run(self, it, **body):
        return it.client.post("/api/admin/server-actions", json=body)

    @pytest.mark.parametrize("action, target", [
        ("reindex_collections", "app.search.collections.service.get_collections_search_service"),
        ("reindex_media", "app.search.media.service.get_media_search_service"),
        ("reindex_library", None),
    ])
    def test_rebuilding_search_reads_the_organizations_own_records(self, installation, monkeypatch, action, target):
        """The connection it's given has to be one that sees them."""
        from app.config import get_settings
        from app.models import OrganizationMembership

        def rebuild(db, organization_id):
            return {"seen": db.query(OrganizationMembership).filter_by(organization_id=organization_id).count()}

        monkeypatch.setattr(get_settings(), "opensearch_enabled", True)
        if target:
            service = type("Service", (), {"reindex_organization": staticmethod(rebuild)})
            monkeypatch.setattr(target, lambda: service)
        else:
            monkeypatch.setattr("app.search.library.service.reindex_organization", rebuild)
        resp = self._run(installation, action=action, organization_id=installation.library)
        assert resp.status_code == 200, resp.text
        assert resp.json["details"] == {"seen": 1}

    def test_no_search_no_rebuilding(self, installation, monkeypatch):
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "opensearch_enabled", False)
        assert self._run(installation, action="reindex_media", organization_id=installation.library).status_code == 409

    @pytest.mark.parametrize("body, status", [
        ({"action": "reindex_media"}, 400),
        ({"action": "reindex_media", "organization_id": "x"}, 422),
        ({"action": "defragment"}, 400),
    ])
    def test_what_is_refused(self, installation, body, status):
        assert self._run(installation, **body).status_code == status

    def test_clearing_caches_leaves_jobs_and_sign_ins(self, installation, monkeypatch):
        """Redis holds the job queue as well: emptying it lost whatever was waiting."""
        import fnmatch

        kept = {b"default", b"_kombu.binding.default", b"unacked", b"madrona:session:1", b"madrona:lockout:x",
                b"celery-task-meta-1", b"pipeline-lock:1"}
        cached = {b"madrona:pub:harbor:objects", b"geo:geocode:1", b"autocomplete:lcsh:a:5", b"madrona:catalog:1:a:0"}
        store = kept | cached

        class Client:
            def scan_iter(self, match, count):
                return [k for k in store if fnmatch.fnmatch(k.decode(), match)]

            def delete(self, *keys):
                store.difference_update(keys)
                return len(keys)

        monkeypatch.setattr("app.services.redis_client.get_redis_client",
                            lambda: SimpleNamespace(client=Client(), is_available=lambda: True))
        resp = self._run(installation, action="clear_redis_cache", confirm=True)
        assert resp.status_code == 200, resp.text
        assert resp.json["details"] == {"cleared": 4}
        assert store == kept


class TestServerStatus:
    def _services(self, it, monkeypatch, **settings):
        from app.config import get_settings

        for name, value in {"opensearch_enabled": False, **settings}.items():
            monkeypatch.setattr(get_settings(), name, value)
        monkeypatch.setattr("app.fastapi_app.routers.server_management._check_celery",
                            lambda: __import__("app.fastapi_app.schemas.server_management", fromlist=["x"])
                            .ServiceStatus(status="no_workers"))
        return _get(it, "/api/admin/server-status")["services"]

    def test_ollama_only_when_something_asks_it(self, installation, monkeypatch):
        services = self._services(installation, monkeypatch, agent_enabled=True, agent_provider="claude",
                                  semantic_search_enabled=True, embedding_provider="voyage")
        assert services["ollama"]["status"] == "disabled"

    @pytest.mark.parametrize("settings, status", [
        ({"email_enabled": False}, "disabled"),
        ({"email_enabled": True, "email_provider": "smtp", "smtp_host": ""}, "unavailable"),
        ({"email_enabled": True, "email_provider": "smtp", "smtp_host": "mail.example.org"}, "configured"),
    ])
    def test_email(self, installation, monkeypatch, settings, status):
        assert self._services(installation, monkeypatch, **settings)["email"]["status"] == status


class TestWorkerCheck:
    """Asking every worker takes the whole timeout, so it's only done once one has answered."""

    def _check(self, monkeypatch, workers):
        from app.celery_app import celery_app
        from app.fastapi_app.routers.server_management import _check_celery

        waited = []

        def inspect(timeout, limit=None):
            waited.append((timeout, limit))
            return SimpleNamespace(
                ping=lambda: {w: {"ok": "pong"} for w in workers[:limit]} or None,
                active=lambda: {w: [{}] for w in workers} or None,
                reserved=lambda: {w: [{}, {}] for w in workers} or None,
            )

        monkeypatch.setattr(celery_app.control, "inspect", inspect)
        return _check_celery(), waited

    def test_none_running(self, monkeypatch):
        found, waited = self._check(monkeypatch, [])
        assert found.status == "no_workers"
        assert found.details["worker_count"] == 0
        assert waited == [(3.0, 1)]

    def test_every_worker_is_counted(self, monkeypatch):
        found, waited = self._check(monkeypatch, ["one", "two"])
        assert found.status == "healthy"
        assert found.details == {"worker_count": 2, "queues": {
            "one": {"active": 1, "reserved": 2}, "two": {"active": 1, "reserved": 2}}}
        assert waited == [(3.0, 1), (0.5, None)]


class TestPermissions:
    """Built-in roles get their permissions from the seed, which runs at every start."""

    PATH = "/api/platform/role-permissions"

    def _seed(self, session, role_key, permission_key):
        from seeds.seed_roles_and_permissions import INSERT_ROLE_PERMISSION

        session.execute(INSERT_ROLE_PERMISSION, {"role_key": role_key, "permission_key": permission_key})
        session.flush()

    def _has(self, session, role, permission):
        from app.models import RolePermission

        session.expire_all()
        return session.get(RolePermission, (role.role_id, permission.permission_id)) is not None

    @pytest.fixture
    def viewer(self, auth_setup, db_session):
        """The built-in viewer, with one permission from the seed."""
        from app.models import Permission, Role

        role = db_session.query(Role).filter_by(role_key="viewer", organization_id=None).first()
        if role is None:
            role = Role(role_key="viewer", display_name="Viewer", is_system=True)
        permission = Permission(permission_key=f"seeded.view-{uuid4().hex[:6]}", scope="seeded", action="view",
                                display_name="See what is seeded")
        db_session.add_all([role, permission])
        db_session.flush()
        self._seed(db_session, "viewer", permission.permission_key)
        assert self._has(db_session, role, permission)
        client, _org, _user = auth_setup
        return client, role, permission

    def _body(self, role, permission):
        return {"role_id": str(role.role_id), "permission_id": str(permission.permission_id)}

    def test_one_taken_away_does_not_come_back_at_the_next_start(self, viewer, db_session):
        client, role, permission = viewer
        assert client.delete(self.PATH, json=self._body(role, permission)).status_code == 200
        self._seed(db_session, "viewer", permission.permission_key)
        assert not self._has(db_session, role, permission)

    def test_one_given_back_is_seeded_again(self, viewer, db_session):
        from app.models import RolePermission

        client, role, permission = viewer
        client.delete(self.PATH, json=self._body(role, permission))
        # Twice, because it's no error to give what a role has.
        for _ in range(2):
            assert client.post(self.PATH, json=self._body(role, permission)).status_code == 200
            assert self._has(db_session, role, permission)
        db_session.query(RolePermission).filter_by(**{"role_id": role.role_id, "permission_id": permission.permission_id}).delete()
        self._seed(db_session, "viewer", permission.permission_key)
        assert self._has(db_session, role, permission)

    def test_what_a_role_has_from_others_is_said(self, viewer, db_session):
        from app.models import Role

        client, _role_, _permission = viewer
        if db_session.query(Role).filter_by(role_key="publisher", organization_id=None).first() is None:
            db_session.add(Role(role_key="publisher", display_name="Publisher", is_system=True))
            db_session.flush()
        roles = {r["role_key"]: r for r in client.get("/api/platform/permissions-matrix").get_json()["roles"]}
        assert roles["viewer"]["inherits_from"] == []
        assert roles["publisher"]["inherits_from"] == ["viewer"]
        assert roles["viewer"]["is_system"] is True

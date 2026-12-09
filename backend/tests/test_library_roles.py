"""Library staff roles, and a person's role in the Library app
(app/permissions/roles.py, seeds/seed_roles_and_permissions.py,
dependencies/apps.py, services/rbac_service.py with_app_roles, GET /api/me).

Invariants under test:
  * the system roles for library staff hold only the Library permissions
    their work needs, and inherit nothing: Library administrator (all, its
    settings included), Cataloger (records, holdings, copies; no patrons),
    Circulation staff (patrons, circulation and interlibrary loan; not records),
    and two for interlibrary loan alone;
  * library.manage changes the library's settings; the organization's
    admin and registrar roles have it, as they have every Library permission;
  * a person's role in the Library app decides their library.* and ill.*
    permissions in Library routes, whichever way it goes, and GET /api/me says the same;
    their other permissions still come from their organization role; it
    counts only while their membership is active;
  * without one, the organization role decides, as before.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.permissions import Permission
from tests.conftest import AuthenticatedClient, _create_permission, _create_role_permission, enable_app

LIBRARY_PERMISSIONS = {p.value for p in Permission if p.value.startswith(("library.", "ill."))}


class TestTheRoles:
    def test_each_holds_only_the_library_permissions_its_work_needs(self):
        from app.permissions import ROLE_LABELS, get_role_inheritance_chain
        from app.permissions.roles import APP_OF_APP_ONLY_ROLE
        from seeds.seed_roles_and_permissions import ROLE_PERMISSIONS, ROLES

        roles = {r[1]: r for r in ROLES}
        for key, label in (("library_admin", "Library administrator"), ("library_cataloger", "Cataloger"),
                           ("library_circulation", "Circulation staff"),
                           ("ill_admin", "Interlibrary loan administrator"), ("ill_staff", "Interlibrary loan staff")):
            assert roles[key][2] == label and roles[key][4] is True
            assert roles[key][3].startswith("Interlibrary loan only:" if key.startswith("ill_") else "Library only:")
            assert APP_OF_APP_ONLY_ROLE[key] == "library"
            assert ROLE_LABELS[key] == label
            assert get_role_inheritance_chain(key) == [key]
            assert set(ROLE_PERMISSIONS[key]) <= LIBRARY_PERMISSIONS
        assert set(ROLE_PERMISSIONS["library_admin"]) == LIBRARY_PERMISSIONS
        assert set(ROLE_PERMISSIONS["library_cataloger"]) == {
            "library.view", "library.create", "library.edit", "library.delete"}
        assert set(ROLE_PERMISSIONS["library_circulation"]) == {
            "library.view", "library.patrons.view", "library.patrons.edit",
            "library.circulation.view", "library.circulation.edit", "ill.view", "ill.request"}
        assert set(ROLE_PERMISSIONS["ill_admin"]) == {"ill.view", "ill.request", "ill.manage"}
        assert set(ROLE_PERMISSIONS["ill_staff"]) == {"ill.view", "ill.request"}

    def test_the_organizations_admin_and_registrar_may_change_library_settings(self):
        from seeds.seed_roles_and_permissions import ROLE_PERMISSIONS

        assert "library.manage" in ROLE_PERMISSIONS["admin"] and "library.manage" in ROLE_PERMISSIONS["registrar"]
        assert LIBRARY_PERMISSIONS <= set(ROLE_PERMISSIONS["registrar"])


@pytest.fixture
def org(auth_setup, db_session):
    admin, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    record = admin.post(f"/api/organizations/{org.organization_id}/library/records",
                        data=json.dumps({"title": "Birds of the Lakes"}), content_type="application/json")
    assert record.status_code == 201, record.get_json()
    org.record_id = record.get_json()["bib_record_id"]
    return org


def _role(db_session, keys):
    from app.models import Role

    role = Role(role_key=f"limited-{uuid4().hex[:8]}", display_name="Limited", description="", is_system=False)
    db_session.add(role)
    db_session.flush()
    for key in keys:
        _create_role_permission(db_session, role, _create_permission(db_session, key))
    return role


def _person(client, db_session, org, keys, library_keys=None, *, status="active"):
    """A member whose organization role has ``keys``, and, given
    ``library_keys``, a Library role with those."""
    from app.models import AppRoleAssignment, OrganizationMembership, User
    from app.services.auth_utils import generate_access_token

    user = User(email=f"p-{uuid4().hex[:8]}@example.com", password_hash="x", status="active",
                email_verified_at=datetime.now(timezone.utc))
    db_session.add(user)
    db_session.flush()
    db_session.add(OrganizationMembership(organization_id=org.organization_id, user_id=user.user_id, role="member",
                                          role_id=_role(db_session, keys).role_id, status=status))
    if library_keys is not None:
        db_session.add(AppRoleAssignment(organization_id=org.organization_id, user_id=user.user_id, app_key="library",
                                         role_id=_role(db_session, library_keys).role_id))
    db_session.commit()
    token = generate_access_token(user_id=str(user.user_id), email=user.email,
                                  active_organization_id=str(org.organization_id), expires_minutes=60)
    person = AuthenticatedClient(client, token)
    person.user_id = user.user_id
    return person


def _records(org):
    return f"/api/organizations/{org.organization_id}/library/records"


def _settings(org):
    return f"/api/organizations/{org.organization_id}/library/settings"


def _write(person, org):
    return person.patch(f"{_records(org)}/{org.record_id}", data=json.dumps({"subtitle": "A field guide"}),
                        content_type="application/json")


class TestALibraryRole:
    def test_it_takes_library_permissions_away(self, org, client, db_session):
        person = _person(client, db_session, org, ["library.view", "library.edit"], library_keys=["library.view"])
        assert person.get(_records(org)).status_code == 200
        assert _write(person, org).status_code == 403
        # Without one, the organization role decides.
        assert _write(_person(client, db_session, org, ["library.view", "library.edit"]), org).status_code == 200

    def test_it_gives_library_permissions(self, org, client, db_session):
        person = _person(client, db_session, org, ["collections.view"],
                         library_keys=["library.view", "library.create", "library.edit", "library.delete"])
        assert _write(person, org).status_code == 200
        assert _write(_person(client, db_session, org, ["collections.view"]), org).status_code == 403

    def test_get_me_says_the_same(self, org, client, db_session):
        from datetime import timedelta

        from app.models import RefreshToken
        from app.services.auth_utils import generate_refresh_token, hash_refresh_token

        person = _person(client, db_session, org, ["collections.view", "library.view", "library.patrons.edit"],
                         library_keys=["library.view", "library.create"])
        # GET /api/me reads the session (its refresh cookie).
        raw = generate_refresh_token()
        db_session.add(RefreshToken(user_id=person.user_id, token_hash=hash_refresh_token(raw),
                                    active_organization_id=org.organization_id,
                                    expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
        db_session.commit()
        client.set_cookie("refresh_token", raw, domain="localhost")
        me = client.get("/api/me")
        assert me.status_code == 200, me.get_json()
        permissions = set(me.get_json()["permissions"])
        assert {"collections.view", "library.view", "library.create"} <= permissions
        assert "library.patrons.edit" not in permissions

    def test_other_permissions_still_from_the_organization_role(self, org, client, db_session):
        circulation = ["library.view", "library.patrons.view", "library.patrons.edit", "library.circulation.view",
                       "library.circulation.edit"]
        manager = _person(client, db_session, org, ["org.manage_settings"], library_keys=circulation)
        assert manager.put(_settings(org), json={"marc_org_code": "XxOne"}).status_code == 200
        assert _person(client, db_session, org, ["collections.view"], library_keys=circulation).put(
            _settings(org), json={"marc_org_code": "XxTwo"}).status_code == 403

    def test_library_manage_changes_the_settings(self, org, client, db_session):
        admin = _person(client, db_session, org, ["collections.view"], library_keys=["library.view", "library.manage"])
        out = admin.put(_settings(org), json={"marc_org_code": "XxLib"})
        assert out.status_code == 200 and out.get_json()["marc_org_code"] == "XxLib"
        assert _person(client, db_session, org, ["library.view", "library.manage"]).put(
            _settings(org), json={"marc_org_code": "XxOrg"}).status_code == 200

    def test_only_while_the_membership_is_active(self, org, client, db_session):
        person = _person(client, db_session, org, ["collections.view"], library_keys=["library.view"],
                         status="suspended")
        assert person.get(_records(org)).status_code == 403

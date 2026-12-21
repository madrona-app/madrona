"""A platform administrator's request is answered as the organization it names.

Runs as the NOBYPASSRLS application role (rls_db_session / rls_client), as the
server does. A platform administrator passes require_permission without the
membership check everyone else goes through, and that shortcut used to leave
the session scoped to their *active* organization. A request for another of
their organizations, made from a link or while a switch was still on its way,
then read none of that organization's rows: Library looked switched off
("The library app is not enabled for this organization") and lists came back
empty.

The fix scopes the request to the organization it names when the administrator
belongs to it. One they don't belong to stays out of reach, as before: the
admin console reaches those through admin_db_dep.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from tests.conftest import (
    AuthenticatedClient,
    _RLS_TEST_ROLE,
    _create_permission,
    _create_role_permission,
    enable_app,
)


def _role(session, key, permissions):
    from app.models import Role

    role = Role(role_key=f"{key}-{uuid4().hex[:8]}", display_name=key, description=key, is_system=False)
    session.add(role)
    session.flush()
    for permission in permissions:
        _create_role_permission(session, role, _create_permission(session, permission))
    return role


def _organization(session, name):
    from app.models import Organization

    org = Organization(name=name, slug=f"{name.lower().replace(' ', '-')}-{uuid4().hex[:8]}",
                       is_demo=False, status="active")
    session.add(org)
    session.flush()
    return org


@pytest.fixture
def administrator(rls_db_session):
    """A platform administrator whose active organization is a museum without
    Library, who also belongs to a library that has it. A third library, which
    they don't belong to, has it too."""
    from app.models import OrganizationMembership, User
    from app.services.auth_utils import generate_access_token

    connection = rls_db_session.connection()
    connection.execute(text("RESET ROLE"))
    try:
        museum = _organization(rls_db_session, "Museum")
        library = _organization(rls_db_session, "Library")
        other = _organization(rls_db_session, "Other Library")
        for org in (library, other):
            enable_app(rls_db_session, org.organization_id, "library")

        user = User(email=f"admin-{uuid4().hex[:8]}@example.com", password_hash="not_used_in_tests",
                    status="active", email_verified_at=datetime.now(timezone.utc))
        rls_db_session.add(user)
        rls_db_session.flush()
        platform = _role(rls_db_session, "platform-admin", ["platform.admin"])
        librarian = _role(rls_db_session, "librarian", ["library.view"])
        rls_db_session.add_all([
            OrganizationMembership(organization_id=museum.organization_id, user_id=user.user_id,
                                   role="admin", role_id=platform.role_id, status="active"),
            OrganizationMembership(organization_id=library.organization_id, user_id=user.user_id,
                                   role="member", role_id=librarian.role_id, status="active"),
        ])
        rls_db_session.commit()
        token = generate_access_token(user_id=str(user.user_id), email=user.email,
                                      active_organization_id=str(museum.organization_id),
                                      expires_minutes=60)
    finally:
        connection.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
    return SimpleNamespace(museum=museum.organization_id, library=library.organization_id,
                           other=other.organization_id, token=token)


def test_another_of_their_organizations_is_answered_as_itself(rls_client, administrator):
    """The switch to the library hasn't landed: the active organization is
    still the museum. The library's records are its own, and Library is on."""
    client = AuthenticatedClient(rls_client, administrator.token)

    response = client.get(f"/api/organizations/{administrator.library}/library/records")

    assert response.status_code == 200, response.get_json()


def test_the_rows_read_are_the_named_organizations(rls_client, rls_db_session, administrator):
    """Not just let through: the session reads the library's rows, so its
    settings are there rather than an empty answer."""
    client = AuthenticatedClient(rls_client, administrator.token)

    response = client.get(f"/api/organizations/{administrator.library}/applications")

    assert response.status_code == 200, response.get_json()
    enabled = {a["key"] for a in response.get_json()["applications"] if a.get("enabled")}
    assert "library" in enabled


def test_an_organization_they_dont_belong_to_stays_out_of_reach(rls_client, administrator):
    """No wider reach than before: the session stays on the active
    organization, which can't see the other library's settings."""
    client = AuthenticatedClient(rls_client, administrator.token)

    response = client.get(f"/api/organizations/{administrator.other}/library/records")

    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "app_not_enabled"


def test_their_active_organization_is_unchanged(rls_client, administrator):
    """The museum, active, without Library: refused as before."""
    client = AuthenticatedClient(rls_client, administrator.token)

    response = client.get(f"/api/organizations/{administrator.museum}/library/records")

    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "app_not_enabled"

"""library_app

Revision ID: 7d56f4197060
Revises: 7af089abb738
Create Date: 2026-11-28 12:00:00.000000

Registers Library as its own application. The library catalog (bib_records,
holdings, items; b7a3e91c4d62) shipped inside Collections. It now has its own
routes (/api/organizations/{org_id}/library/...), its own library.*
permissions, and a gate that refuses its routes when an organization has not
enabled the app.

Migrations run before seeds on boot, so the applications row is inserted here
(ON CONFLICT DO NOTHING, matching seeds/seed_applications.py). The seed owns
the presentational fields afterwards.

Permissions: library.view/create/edit/delete are registered, and every role
(system or custom) holding collections.<action> is granted library.<action>.

Backfill: every organization that has Collections today could already use
the library catalog. Each of them gets Library with the same enabled flag, so
nobody loses access when the routes start checking the new app. Any field
access policies defined for bib_record move from the Collections application
to Library, because the router now resolves policies under app_key "library".

Tables stay in the `collections` Postgres schema. RLS policies are keyed by
schema and table, not by app, so they are unaffected.

# MADRONA_MIGRATION_STRATEGY: owner
"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "7d56f4197060"
down_revision: Union[str, None] = "7af089abb738"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None

LIBRARY_APP_ID = "81104537-d03b-4c9c-a554-dc1441f9360f"

# Same namespace as seeds/seed_roles_and_permissions.py _registry_backfill.
_PERMISSION_ID_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")

# (key, action, display_name, description) — mirrors app/permissions/metadata.py
LIBRARY_PERMISSIONS = [
    ("library.view", "view", "View Library", "View library records, holdings and items"),
    ("library.create", "create", "Create Library Records", "Create new library records"),
    ("library.edit", "edit", "Edit Library Records", "Edit library records, their holdings, items, subjects and names"),
    ("library.delete", "delete", "Delete Library Records", "Delete library records and everything under them"),
]


def upgrade() -> None:
    conn = op.get_bind()

    conn.execute(sa.text("""
        INSERT INTO applications (
            application_id, key, display_name, description, icon,
            default_enabled, requires_contract, sort_order, status
        )
        VALUES (
            :app_id, 'library', 'Library',
            'Library catalog — bibliographic records, holdings and items for books, serials and other published materials',
            'Library', false, true, 5, 'active'
        )
        ON CONFLICT (key) DO NOTHING
    """), {"app_id": LIBRARY_APP_ID})

    # organization_id is set explicitly from the existing Collections row.
    conn.execute(sa.text("""
        INSERT INTO organization_applications (
            organization_id, application_id, enabled, enabled_at, enabled_by,
            contract_start_date, contract_end_date
        )
        SELECT oa.organization_id, lib.application_id, oa.enabled, now(),
               oa.enabled_by, oa.contract_start_date, oa.contract_end_date
        FROM organization_applications oa
        JOIN applications col ON col.application_id = oa.application_id
                             AND col.key = 'collections'
        CROSS JOIN (SELECT application_id FROM applications WHERE key = 'library') lib
        ON CONFLICT (organization_id, application_id) DO NOTHING
    """))

    # library.* permissions. Ids match the seed's registry backfill
    # (uuid5 of the key), so a fresh install and a migrated one agree.
    for key, action, display_name, description in LIBRARY_PERMISSIONS:
        conn.execute(sa.text("""
            INSERT INTO permissions (permission_id, permission_key, scope, action, display_name, description)
            VALUES (:pid, :key, 'library', :action, :display_name, :description)
            ON CONFLICT (permission_key) DO NOTHING
        """), {
            "pid": str(uuid.uuid5(_PERMISSION_ID_NAMESPACE, key)),
            "key": key,
            "action": action,
            "display_name": display_name,
            "description": description,
        })

    # Every role (system or custom) that holds collections.<action> gets
    # library.<action>, so the routes' switch to library.* changes nobody's access.
    for key, action, _, _ in LIBRARY_PERMISSIONS:
        conn.execute(sa.text("""
            INSERT INTO role_permissions (role_id, permission_id, created_at)
            SELECT rp.role_id, lib.permission_id, now()
            FROM role_permissions rp
            JOIN permissions col ON col.permission_id = rp.permission_id
                                AND col.permission_key = :collections_key
            CROSS JOIN (SELECT permission_id FROM permissions WHERE permission_key = :library_key) lib
            ON CONFLICT (role_id, permission_id) DO NOTHING
        """), {"collections_key": f"collections.{action}", "library_key": key})

    conn.execute(sa.text("""
        UPDATE field_access_policies
        SET application_id = (SELECT application_id FROM applications WHERE key = 'library')
        WHERE entity_type = 'bib_record'
          AND application_id = (SELECT application_id FROM applications WHERE key = 'collections')
    """))


def downgrade() -> None:
    conn = op.get_bind()

    conn.execute(sa.text("""
        UPDATE field_access_policies
        SET application_id = (SELECT application_id FROM applications WHERE key = 'collections')
        WHERE entity_type = 'bib_record'
          AND application_id = (SELECT application_id FROM applications WHERE key = 'library')
    """))
    conn.execute(sa.text("""
        DELETE FROM role_permissions
        WHERE permission_id IN (
            SELECT permission_id FROM permissions WHERE permission_key LIKE 'library.%'
        )
    """))
    conn.execute(sa.text("DELETE FROM permissions WHERE permission_key LIKE 'library.%'"))
    conn.execute(sa.text(
        "DELETE FROM app_role_assignments WHERE app_key = 'library'"
    ))
    conn.execute(sa.text("""
        DELETE FROM organization_applications
        WHERE application_id IN (
            SELECT application_id FROM applications WHERE key = 'library'
        )
    """))
    conn.execute(sa.text("DELETE FROM applications WHERE key = 'library'"))

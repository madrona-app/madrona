"""Library: reading-room requests, each time a requested copy is handed out,
and the permissions for them

A request is a patron's request to use one copy in the reading room. While it
is open the copy's status follows it, and one open request holds a copy at a
time. Each time the copy is handed to the researcher is a use, which the
reading-room statistics count.

Requests say which patron read which copy, so they have their own
permissions: library.circulation.view and .edit, granted to the registrar
and admin system roles only, as the seed grants them (the platform admin
inherits the admin's).

Revision ID: 0a375b950cf5
Revises: a97f3c63fa8d
Create Date: 2026-12-01 12:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0a375b950cf5"
down_revision: Union[str, None] = "a97f3c63fa8d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Same namespace as seeds/seed_roles_and_permissions.py _registry_backfill,
# so a fresh install and a migrated one give each permission the same id.
_PERMISSION_ID_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")

# (key, action, display_name, description): mirrors app/permissions/metadata.py
_PERMISSIONS = (
    ("library.circulation.view", "circulation_view", "View Library Requests",
     "See reading-room requests: which patron asked for which copy"),
    ("library.circulation.edit", "circulation_edit", "Handle Library Requests",
     "Place reading-room requests, fetch, hand out and take back copies, and close requests"),
)
_GRANT_ROLES = ("registrar", "admin")
_OPEN = "status IN ('pending', 'on_hold', 'in_use')"


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


def _org_fk() -> sa.Column:
    return sa.Column(
        "organization_id", sa.UUID(as_uuid=True),
        sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
    )


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    if not _exists("requests"):
        op.create_table(
            "requests",
            sa.Column("request_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            _org_fk(),
            sa.Column(
                "patron_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("library.patrons.patron_id", ondelete="SET NULL"), nullable=True,
            ),
            sa.Column(
                "item_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("library.bib_items.item_id", ondelete="SET NULL"), nullable=True,
            ),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("needed_on", sa.Date(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("cancel_reason", sa.String(500), nullable=True),
            _now("created_at"),
            _user_fk("created_by"),
            _now("updated_at"),
            _user_fk("updated_by"),
            sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
            _user_fk("delivered_by"),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            _user_fk("closed_by"),
            sa.CheckConstraint(
                "status IN ('pending', 'on_hold', 'in_use', 'completed', 'cancelled')", name="check_requests_status",
            ),
            sa.CheckConstraint(
                "(status IN ('completed', 'cancelled')) = (closed_at IS NOT NULL)", name="check_requests_closed_at",
            ),
            sa.CheckConstraint("cancel_reason IS NULL OR status = 'cancelled'", name="check_requests_cancel_reason"),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_requests_open_item ON library.requests (item_id) "
        f"WHERE {_OPEN} AND item_id IS NOT NULL"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_requests_org_status ON library.requests (organization_id, status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_requests_patron ON library.requests (patron_id) WHERE patron_id IS NOT NULL")
    op.execute("CREATE INDEX IF NOT EXISTS ix_requests_item ON library.requests (item_id) WHERE item_id IS NOT NULL")

    if not _exists("request_uses"):
        op.create_table(
            "request_uses",
            sa.Column("use_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            _org_fk(),
            sa.Column(
                "request_id", sa.UUID(as_uuid=True),
                sa.ForeignKey("library.requests.request_id", ondelete="CASCADE"), nullable=False,
            ),
            _now("issued_at"),
            _user_fk("issued_by"),
            sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
            _user_fk("returned_by"),
            sa.CheckConstraint("returned_at IS NULL OR returned_at >= issued_at", name="check_request_uses_returned"),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_request_uses_open ON library.request_uses (request_id) "
        "WHERE returned_at IS NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_request_uses_org_issued ON library.request_uses (organization_id, issued_at)"
    )

    conn = op.get_bind()
    for key, action, display_name, description in _PERMISSIONS:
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
        conn.execute(sa.text("""
            INSERT INTO role_permissions (role_id, permission_id, created_at)
            SELECT r.role_id, p.permission_id, now()
            FROM roles r
            CROSS JOIN (SELECT permission_id FROM permissions WHERE permission_key = :key) p
            WHERE r.is_system = true AND r.role_key = ANY(:roles)
            ON CONFLICT (role_id, permission_id) DO NOTHING
        """), {"key": key, "roles": list(_GRANT_ROLES)})


def downgrade() -> None:
    conn = op.get_bind()
    # Copies open requests hold keep their status (a researcher may have one
    # now); with no request holding them, staff can set it by hand again.
    keys = [key for key, *_ in _PERMISSIONS]
    conn.execute(sa.text("""
        DELETE FROM role_permissions
        WHERE permission_id IN (SELECT permission_id FROM permissions WHERE permission_key = ANY(:keys))
    """), {"keys": keys})
    conn.execute(sa.text("DELETE FROM permissions WHERE permission_key = ANY(:keys)"), {"keys": keys})
    op.execute("DROP TABLE IF EXISTS library.request_uses")
    op.execute("DROP TABLE IF EXISTS library.requests")

"""Library: loan policies, circulation rules, and the permission to set them

A loan policy says how a copy may be lent (how long, how often renewed, how
many at once), or that copies under it are for use in the library only.
Circulation rules choose a policy by shelving location, patron category,
loan type and material type, each empty for any; each combination once.

library.circulation.manage lets staff change them, granted to the registrar
and admin system roles, as the seed grants it (the platform admin inherits
the admin's). Row-level security for the new tables comes from
seeds/seed_rls_policies.py, run at every start.

Revision ID: d3a9c51e7f04
Revises: b6e1d3f27a48
Create Date: 2026-12-02 12:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d3a9c51e7f04"
down_revision: Union[str, None] = "b6e1d3f27a48"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Same namespace as seeds/seed_roles_and_permissions.py _registry_backfill,
# so a fresh install and a migrated one give the permission the same id.
_PERMISSION_ID_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
_PERMISSION = (
    "library.circulation.manage", "circulation_manage", "Manage Library Circulation Rules",
    "Set the library's loan policies and the circulation rules that choose them",
)
_GRANT_ROLES = ("registrar", "admin")
_ANY = "'00000000-0000-0000-0000-000000000000'::uuid"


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
    if not _exists("loan_policies"):
        op.create_table(
            "loan_policies",
            sa.Column("loan_policy_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            _org_fk(),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("loanable", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("loan_period", sa.Integer(), nullable=True),
            sa.Column("loan_period_unit", sa.String(10), nullable=True),
            sa.Column("max_renewals", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("max_loans", sa.Integer(), nullable=True),
            _now("created_at"),
            _now("updated_at"),
            _user_fk("created_by"),
            _user_fk("updated_by"),
            sa.CheckConstraint(
                "(loanable AND loan_period BETWEEN 1 AND 1000 AND "
                "loan_period_unit IN ('hours', 'days', 'weeks', 'months')) OR "
                "(NOT loanable AND loan_period IS NULL AND loan_period_unit IS NULL)",
                name="check_loan_policies_period",
            ),
            sa.CheckConstraint("max_renewals BETWEEN 0 AND 100", name="check_loan_policies_max_renewals"),
            sa.CheckConstraint("max_loans IS NULL OR max_loans BETWEEN 1 AND 10000", name="check_loan_policies_max_loans"),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_loan_policies_org_name ON library.loan_policies (organization_id, lower(name))"
    )

    if not _exists("circulation_rules"):
        op.create_table(
            "circulation_rules",
            sa.Column("rule_id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            _org_fk(),
            sa.Column("location_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.shelving_locations.location_id"), nullable=True),
            sa.Column("patron_category_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.patron_categories.patron_category_id"), nullable=True),
            sa.Column("loan_type_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.loan_types.loan_type_id"), nullable=True),
            sa.Column("material_type_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.material_types.material_type_id"), nullable=True),
            sa.Column("loan_policy_id", sa.UUID(as_uuid=True),
                      sa.ForeignKey("library.loan_policies.loan_policy_id"), nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            _now("created_at"),
            _now("updated_at"),
            _user_fk("created_by"),
            _user_fk("updated_by"),
            schema="library",
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_circulation_rules_matchers ON library.circulation_rules ("
        f"organization_id, coalesce(location_id, {_ANY}), coalesce(patron_category_id, {_ANY}), "
        f"coalesce(loan_type_id, {_ANY}), coalesce(material_type_id, {_ANY}))"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_circulation_rules_policy ON library.circulation_rules (loan_policy_id)")

    conn = op.get_bind()
    key, action, display_name, description = _PERMISSION
    conn.execute(sa.text("""
        INSERT INTO permissions (permission_id, permission_key, scope, action, display_name, description)
        VALUES (:pid, :key, 'library', :action, :display_name, :description)
        ON CONFLICT (permission_key) DO NOTHING
    """), {
        "pid": str(uuid.uuid5(_PERMISSION_ID_NAMESPACE, key)),
        "key": key, "action": action, "display_name": display_name, "description": description,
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
    key = _PERMISSION[0]
    conn.execute(sa.text("""
        DELETE FROM role_permissions
        WHERE permission_id IN (SELECT permission_id FROM permissions WHERE permission_key = :key)
    """), {"key": key})
    conn.execute(sa.text("DELETE FROM permissions WHERE permission_key = :key"), {"key": key})
    op.execute("DROP TABLE IF EXISTS library.circulation_rules")
    op.execute("DROP TABLE IF EXISTS library.loan_policies")

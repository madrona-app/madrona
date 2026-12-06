"""Staff single sign-on with an organization's OpenID Connect service

- sso_configurations: label, require_sso, break_glass_user_id;
  allowed_domains goes, its domains moving to organization_domains as
  shown by a platform administrator (who alone could set them);
- organization_domains: email domains an organization says are its own,
  and, once shown by DNS or a platform administrator, are;
- user_identities: a user's account at an organization's service;
- sso_access_requests: people the service signed in who aren't members,
  waiting for an administrator;
- refresh_tokens.sso_organization_id: the organization whose service a
  session was signed in with.

Revision ID: 4835b594cf6e
Revises: e51647d51ef8
Create Date: 2026-12-23 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "4835b594cf6e"
down_revision: Union[str, None] = "e51647d51ef8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so it may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}).scalar() is not None


def _has_column(table: str, column: str) -> bool:
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def upgrade() -> None:
    if not _has_column("sso_configurations", "label"):
        op.execute("ALTER TABLE sso_configurations ADD COLUMN label varchar(60)")
    if not _has_column("sso_configurations", "require_sso"):
        op.execute("ALTER TABLE sso_configurations ADD COLUMN require_sso boolean DEFAULT false NOT NULL")
    if not _has_column("sso_configurations", "break_glass_user_id"):
        op.execute(
            "ALTER TABLE sso_configurations ADD COLUMN break_glass_user_id uuid "
            "REFERENCES users (user_id) ON DELETE SET NULL"
        )
    if not _has_column("refresh_tokens", "sso_organization_id"):
        op.execute(
            "ALTER TABLE refresh_tokens ADD COLUMN sso_organization_id uuid "
            "REFERENCES organizations (organization_id) ON DELETE SET NULL"
        )

    if not _exists("organization_domains"):
        op.execute(
            """
            CREATE TABLE organization_domains (
                domain_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                domain varchar(253) NOT NULL,
                token varchar(64) NOT NULL,
                created_at timestamptz DEFAULT now() NOT NULL,
                verified_at timestamptz,
                verified_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                verified_how varchar(20),
                CONSTRAINT check_organization_domains_lower CHECK (domain = lower(domain)),
                CONSTRAINT check_organization_domains_verified CHECK (
                    (verified_at IS NULL AND verified_how IS NULL)
                    OR (verified_at IS NOT NULL AND verified_how IN ('dns', 'platform_admin'))
                )
            )
            """
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_organization_domains_org ON organization_domains (organization_id, domain)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_organization_domains_verified ON organization_domains (domain) "
        "WHERE verified_at IS NOT NULL"
    )
    if _has_column("sso_configurations", "allowed_domains"):
        # Only platform administrators could set these: shown on their say.
        # A domain two organizations named stays with the first.
        op.execute(
            """
            INSERT INTO organization_domains (organization_id, domain, token, verified_at, verified_how)
            SELECT DISTINCT ON (d.domain) d.organization_id, d.domain, md5(random()::text), now(), 'platform_admin'
            FROM (
                SELECT c.organization_id, lower(trim(both '@ ' from x)) AS domain, c.created_at
                FROM sso_configurations c, unnest(c.allowed_domains) AS x
            ) d
            WHERE d.domain <> ''
            ORDER BY d.domain, d.created_at
            ON CONFLICT DO NOTHING
            """
        )
        op.execute("ALTER TABLE sso_configurations DROP COLUMN allowed_domains")

    if not _exists("user_identities"):
        op.execute(
            """
            CREATE TABLE user_identities (
                identity_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                user_id uuid NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                issuer varchar(500) NOT NULL,
                subject varchar(255) NOT NULL,
                linked_at timestamptz DEFAULT now() NOT NULL,
                last_used_at timestamptz
            )
            """
        )
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_user_identities_subject ON user_identities (issuer, subject)")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_user_identities_user ON user_identities (user_id, issuer)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_user_identities_org ON user_identities (organization_id)")

    if not _exists("sso_access_requests"):
        op.execute(
            """
            CREATE TABLE sso_access_requests (
                request_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                user_id uuid NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
                requested_at timestamptz DEFAULT now() NOT NULL,
                decided_at timestamptz,
                decided_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                decision varchar(20),
                role_id uuid REFERENCES roles (role_id) ON DELETE SET NULL,
                CONSTRAINT check_sso_access_requests_decision CHECK (
                    (decided_at IS NULL AND decision IS NULL)
                    OR (decided_at IS NOT NULL AND decision IN ('approved', 'declined'))
                )
            )
            """
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_sso_access_requests_open ON sso_access_requests (organization_id, user_id) "
        "WHERE decided_at IS NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_sso_access_requests_org ON sso_access_requests (organization_id, requested_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sso_access_requests")
    op.execute("DROP TABLE IF EXISTS user_identities")
    if not _has_column("sso_configurations", "allowed_domains"):
        op.execute("ALTER TABLE sso_configurations ADD COLUMN allowed_domains varchar[]")
    op.execute(
        """
        UPDATE sso_configurations c SET allowed_domains = d.domains
        FROM (
            SELECT organization_id, array_agg(domain ORDER BY domain) AS domains
            FROM organization_domains WHERE verified_at IS NOT NULL GROUP BY organization_id
        ) d
        WHERE d.organization_id = c.organization_id
        """
    )
    op.execute("DROP TABLE IF EXISTS organization_domains")
    op.execute("ALTER TABLE refresh_tokens DROP COLUMN IF EXISTS sso_organization_id")
    op.execute("ALTER TABLE sso_configurations DROP COLUMN IF EXISTS break_glass_user_id")
    op.execute("ALTER TABLE sso_configurations DROP COLUMN IF EXISTS require_sso")
    op.execute("ALTER TABLE sso_configurations DROP COLUMN IF EXISTS label")

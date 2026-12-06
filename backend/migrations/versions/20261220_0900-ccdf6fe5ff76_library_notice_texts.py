"""Library: the library's own words for its notices

- library.notice_texts: for each kind of notice (and each overdue stage),
  the library's own subject, opening and closing; empty for Madrona's
  (services/library_notice_texts.py).

Revision ID: ccdf6fe5ff76
Revises: 2ec92222b8ff
Create Date: 2026-12-20 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "ccdf6fe5ff76"
down_revision: Union[str, None] = "2ec92222b8ff"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(table: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so it may already be there.
    return op.get_bind().execute(sa.text("SELECT to_regclass(:t)"), {"t": f"library.{table}"}).scalar() is not None


def upgrade() -> None:
    if not _exists("notice_texts"):
        op.execute(
            r"""
            CREATE TABLE library.notice_texts (
                notice_text_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
                organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE,
                kind varchar(20) NOT NULL,
                stage smallint DEFAULT 0 NOT NULL,
                subject varchar(200),
                opening text,
                closing text,
                updated_at timestamptz DEFAULT now() NOT NULL,
                updated_by uuid REFERENCES users (user_id) ON DELETE SET NULL,
                CONSTRAINT check_notice_texts_kind CHECK (kind IN ('hold_ready', 'due_soon', 'overdue', 'lost')),
                CONSTRAINT check_notice_texts_stage CHECK (
                    (kind = 'overdue' AND stage BETWEEN 1 AND 3) OR (kind <> 'overdue' AND stage = 0)
                ),
                CONSTRAINT check_notice_texts_subject CHECK (
                    subject IS NULL OR (subject <> '' AND subject !~ '[\r\n]')
                )
            )
            """
        )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_notice_texts_kind ON library.notice_texts (organization_id, kind, stage)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS library.notice_texts")

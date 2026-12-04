"""Library: loans that stop naming the patron lead nowhere back to them

Rows that still name a patron kept things that led to their loans after
those stopped naming them (services/library_privacy.py). This puts the
rows already there in the state the code now keeps them in:

- loans.borrower_key: cleared on loans that still name their patron (a
  loan gets its key only when it stops naming them; a check now refuses
  one that does), and on loans that no
  longer do but have a charge on them, or were lent or renewed for another
  organization (a fined loan's key, made from the patron, can't be made
  now; such loans count as their own borrower);
- notices about loans and holds that no longer name the patron: each in a
  batch of its own, no longer shared with the patron's other notices;
- disclosures over SIP2: at the start of the library's day, not the moment
  (services/library_sharing.py);
- ix_charges_loan: charges by loan, which the statistics now ask for.

Revision ID: 0ca14b2167a9
Revises: 8d4f2a6c1e37
Create Date: 2026-12-18 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0ca14b2167a9"
down_revision: Union[str, None] = "8d4f2a6c1e37"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_charges_loan ON library.charges (loan_id) WHERE loan_id IS NOT NULL"
    )
    op.execute("UPDATE library.loans SET borrower_key = NULL WHERE patron_id IS NOT NULL AND borrower_key IS NOT NULL")
    if not op.get_bind().execute(sa.text(
        "SELECT 1 FROM pg_constraint WHERE conrelid = 'library.loans'::regclass "
        "AND conname = 'check_loans_borrower_key_unnamed'"
    )).scalar():
        op.execute(
            "ALTER TABLE library.loans ADD CONSTRAINT check_loans_borrower_key_unnamed "
            "CHECK (borrower_key IS NULL OR patron_id IS NULL)"
        )
    op.execute(
        """
        UPDATE library.loans l SET borrower_key = NULL
        WHERE l.anonymized_at IS NOT NULL AND l.borrower_key IS NOT NULL AND (
            EXISTS (SELECT 1 FROM library.charges c WHERE c.loan_id = l.loan_id)
            OR EXISTS (SELECT 1 FROM library.self_check_accounts a
                       WHERE a.self_check_account_id = l.lent_at_self_check_id AND a.recipient_id IS NOT NULL)
            OR EXISTS (SELECT 1 FROM library.loan_renewals r
                       JOIN library.self_check_accounts a ON a.self_check_account_id = r.self_check_account_id
                       WHERE r.loan_id = l.loan_id AND a.recipient_id IS NOT NULL)
        )
        """
    )
    op.execute(
        """
        UPDATE library.notices n SET batch_id = gen_random_uuid()
        WHERE n.patron_id IS NULL AND (
            EXISTS (SELECT 1 FROM library.loans l WHERE l.loan_id = n.loan_id AND l.anonymized_at IS NOT NULL)
            OR EXISTS (SELECT 1 FROM library.holds h WHERE h.hold_id = n.hold_id AND h.anonymized_at IS NOT NULL)
        )
        """
    )
    # The library's zone, as services/library_time.py reads it: UTC when it
    # has none Postgres knows.
    op.execute(
        """
        UPDATE library.disclosures d
        SET at = date_trunc('day', d.at AT TIME ZONE z.tz) AT TIME ZONE z.tz
        FROM (
            SELECT o.organization_id,
                   CASE WHEN o.timezone IN (SELECT name FROM pg_timezone_names) THEN o.timezone ELSE 'UTC' END AS tz
            FROM organizations o
        ) z
        WHERE d.organization_id = z.organization_id AND d.channel = 'sip2'
        """
    )


def downgrade() -> None:
    # What was cleared can't be put back, and needn't be: the code before
    # this revision reads these rows as they are now.
    op.execute("ALTER TABLE library.loans DROP CONSTRAINT IF EXISTS check_loans_borrower_key_unnamed")
    op.execute("DROP INDEX IF EXISTS library.ix_charges_loan")

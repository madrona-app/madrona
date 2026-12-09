"""Interlibrary loan: requests

- library.ill_requests: one library's request to borrow from another.
- library.ill_attempts: the libraries to ask for it, in order, and what each said.
- library.ill_events: what was done to it. library.ill_messages: what the two
  libraries wrote each other.
- library.ill_lender_preferences: whom a library would rather ask, or not.
- library.ill_settings: what is the same for every library.
- library.ill_libraries: whether a library is emailed about its requests.

Revision ID: b7d2f04c6a18
Revises: a41c7e90b2d5
Create Date: 2026-12-26 09:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7d2f04c6a18"
down_revision: Union[str, None] = "a41c7e90b2d5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ORG = "organization_id uuid NOT NULL REFERENCES organizations (organization_id) ON DELETE CASCADE"
_REQUEST = "request_id uuid NOT NULL REFERENCES library.ill_requests (request_id) ON DELETE CASCADE"
_LIBRARY = "REFERENCES library.ill_libraries (library_id)"
_USER = "uuid REFERENCES users (user_id) ON DELETE SET NULL"

# In the order they are made.
TABLES = {
    "ill_requests": f"""
        request_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
        {_ORG},
        number integer NOT NULL,
        borrower_id uuid NOT NULL {_LIBRARY},
        lender_id uuid {_LIBRARY},
        status varchar(20) NOT NULL,
        title varchar(1000) NOT NULL,
        author varchar(500),
        format varchar(20) DEFAULT 'book' NOT NULL,
        publisher varchar(500),
        year smallint,
        edition varchar(300),
        isbns jsonb DEFAULT '[]' NOT NULL,
        oclc varchar(40),
        lccn varchar(40),
        patron_name varchar(200),
        patron_barcode varchar(80),
        patron_email varchar(255),
        patron_phone varchar(50),
        placed_by varchar(10) DEFAULT 'staff' NOT NULL,
        needed_by date,
        note text,
        staff_note text,
        due_on date,
        item_barcode varchar(80),
        call_number varchar(200),
        renewal varchar(10),
        renewals smallint DEFAULT 0 NOT NULL,
        collected_at timestamptz,
        shipped_at timestamptz,
        received_at timestamptz,
        returned_at timestamptz,
        closed_at timestamptz,
        borrower_read_at timestamptz,
        lender_read_at timestamptz,
        created_at timestamptz DEFAULT now() NOT NULL,
        created_by {_USER},
        updated_at timestamptz DEFAULT now() NOT NULL,
        CONSTRAINT uq_ill_requests_org_number UNIQUE (organization_id, number),
        CONSTRAINT check_ill_requests_status CHECK (status IN ('review', 'asking', 'unfilled', 'sending', 'shipped',
            'received', 'returned', 'done', 'cancelled', 'lost')),
        CONSTRAINT check_ill_requests_title CHECK (btrim(title) <> ''),
        CONSTRAINT check_ill_requests_placed_by CHECK (placed_by IN ('staff', 'patron')),
        CONSTRAINT check_ill_requests_renewal CHECK (renewal IS NULL OR renewal IN ('asked', 'yes', 'no')),
        CONSTRAINT check_ill_requests_lender CHECK (lender_id IS NULL OR lender_id <> borrower_id)
    """,
    "ill_attempts": f"""
        attempt_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
        {_ORG},
        {_REQUEST},
        library_id uuid NOT NULL {_LIBRARY},
        position smallint NOT NULL,
        status varchar(10) DEFAULT 'queued' NOT NULL,
        call_number varchar(200),
        location varchar(200),
        asked_at timestamptz,
        respond_by date,
        answered_at timestamptz,
        reason varchar(20),
        note varchar(1000),
        CONSTRAINT uq_ill_attempts_library UNIQUE (request_id, library_id),
        CONSTRAINT check_ill_attempts_status
            CHECK (status IN ('queued', 'asked', 'yes', 'no', 'expired', 'withdrawn')),
        CONSTRAINT check_ill_attempts_reason CHECK (reason IS NULL OR reason IN ('not_on_shelf', 'in_use', 'not_lent',
            'not_owned', 'poor_condition', 'on_order', 'closed', 'other'))
    """,
    "ill_events": f"""
        event_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
        {_ORG},
        {_REQUEST},
        at timestamptz DEFAULT now() NOT NULL,
        user_id {_USER},
        library_id uuid {_LIBRARY} ON DELETE SET NULL,
        what varchar(30) NOT NULL,
        from_status varchar(20),
        to_status varchar(20),
        detail jsonb DEFAULT '{{}}' NOT NULL
    """,
    "ill_messages": f"""
        message_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
        {_ORG},
        {_REQUEST},
        library_id uuid {_LIBRARY} ON DELETE SET NULL,
        lender_id uuid {_LIBRARY} ON DELETE SET NULL,
        user_id {_USER},
        at timestamptz DEFAULT now() NOT NULL,
        body text NOT NULL,
        CONSTRAINT check_ill_messages_body CHECK (btrim(body) <> '')
    """,
    "ill_lender_preferences": f"""
        preference_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
        {_ORG},
        library_id uuid NOT NULL {_LIBRARY} ON DELETE CASCADE,
        lender_id uuid NOT NULL {_LIBRARY} ON DELETE CASCADE,
        preference varchar(10) NOT NULL,
        rank smallint DEFAULT 0 NOT NULL,
        CONSTRAINT uq_ill_lender_preferences UNIQUE (library_id, lender_id),
        CONSTRAINT check_ill_lender_preferences_preference CHECK (preference IN ('preferred', 'blocked')),
        CONSTRAINT check_ill_lender_preferences_other CHECK (library_id <> lender_id)
    """,
    "ill_settings": f"""
        organization_id uuid NOT NULL PRIMARY KEY REFERENCES organizations (organization_id) ON DELETE CASCADE,
        respond_days smallint DEFAULT 3 NOT NULL,
        loan_days smallint DEFAULT 28 NOT NULL,
        renewal_days smallint DEFAULT 14 NOT NULL,
        max_renewals smallint DEFAULT 1 NOT NULL,
        max_lenders smallint DEFAULT 10 NOT NULL,
        spread_requests boolean DEFAULT true NOT NULL,
        forget_patron_days smallint DEFAULT 30 NOT NULL,
        next_number integer DEFAULT 1 NOT NULL,
        updated_at timestamptz DEFAULT now() NOT NULL,
        updated_by {_USER},
        CONSTRAINT check_ill_settings_respond_days CHECK (respond_days BETWEEN 1 AND 30),
        CONSTRAINT check_ill_settings_loan_days CHECK (loan_days BETWEEN 1 AND 365),
        CONSTRAINT check_ill_settings_renewal_days CHECK (renewal_days BETWEEN 1 AND 365),
        CONSTRAINT check_ill_settings_max_renewals CHECK (max_renewals BETWEEN 0 AND 20),
        CONSTRAINT check_ill_settings_max_lenders CHECK (max_lenders BETWEEN 1 AND 50),
        CONSTRAINT check_ill_settings_forget_patron_days CHECK (forget_patron_days BETWEEN 0 AND 3650)
    """,
}

INDEXES = (
    "INDEX IF NOT EXISTS ix_ill_requests_org_status ON library.ill_requests (organization_id, status)",
    "INDEX IF NOT EXISTS ix_ill_requests_borrower ON library.ill_requests (borrower_id, status)",
    "INDEX IF NOT EXISTS ix_ill_requests_lender ON library.ill_requests (lender_id, status)",
    "INDEX IF NOT EXISTS ix_ill_requests_org_created ON library.ill_requests (organization_id, created_at)",
    "UNIQUE INDEX IF NOT EXISTS uq_ill_attempts_asked ON library.ill_attempts (request_id) WHERE status = 'asked'",
    "INDEX IF NOT EXISTS ix_ill_attempts_library ON library.ill_attempts (library_id, asked_at)",
    "INDEX IF NOT EXISTS ix_ill_attempts_due ON library.ill_attempts (respond_by) WHERE status = 'asked'",
    "INDEX IF NOT EXISTS ix_ill_events_request ON library.ill_events (request_id, at)",
    "INDEX IF NOT EXISTS ix_ill_events_org_at ON library.ill_events (organization_id, at)",
    "INDEX IF NOT EXISTS ix_ill_messages_request ON library.ill_messages (request_id, at)",
)


def _exists(what: str, value: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so these may already be there.
    return op.get_bind().execute(sa.text(f"SELECT {what}"), {"v": value}).scalar() is not None


def upgrade() -> None:
    for table, columns in TABLES.items():
        if not _exists("to_regclass(:v)", f"library.{table}"):
            op.execute(f"CREATE TABLE library.{table} ({columns})")
    for index in INDEXES:
        op.execute(f"CREATE {index}")
    op.execute("ALTER TABLE library.ill_libraries ADD COLUMN IF NOT EXISTS notify varchar(10) DEFAULT 'each' NOT NULL")
    op.execute("ALTER TABLE library.ill_libraries ADD COLUMN IF NOT EXISTS notified_on date")
    if not _exists("(SELECT 1 FROM pg_constraint WHERE conname = :v)", "check_ill_libraries_notify"):
        op.execute("ALTER TABLE library.ill_libraries ADD CONSTRAINT check_ill_libraries_notify "
                   "CHECK (notify IN ('each', 'daily', 'never'))")


def downgrade() -> None:
    op.execute("ALTER TABLE library.ill_libraries DROP COLUMN IF EXISTS notify, DROP COLUMN IF EXISTS notified_on")
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS library.{table}")

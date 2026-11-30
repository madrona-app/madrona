"""Library: a copy's own location and call number, and a temporary location

A copy is where its holding is unless it says otherwise:

- location_id: the copy's own shelving location, when it is shelved apart
  from its holding (NULL: the holding's);
- temporary_location_id: where it is for now (on display, at the bindery);
- call_number: the copy's own call number (NULL: the holding's).

No existing copy has any of them, so nothing is moved.

Revision ID: b3d91f6a2c58
Revises: 4e7b2c9d1a63
Create Date: 2026-11-30 22:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3d91f6a2c58"
down_revision: Union[str, None] = "4e7b2c9d1a63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "library.bib_items"
_TRIGGER = "trg_bib_items_touch_record"

# The datestamp function (seeds/seed_library_triggers.py) as the previous
# revision's seed made it: the current one reads bib_items.location_id, which
# the downgrade drops. Frozen here, as this revision undoes it.
_PREVIOUS_TOUCH_FUNCTION = """
CREATE OR REPLACE FUNCTION library.touch_bib_records() RETURNS trigger
LANGUAGE plpgsql AS $fn$
DECLARE
    row_ record;
BEGIN
    IF TG_OP = 'DELETE' THEN row_ := OLD; ELSE row_ := NEW; END IF;

    IF TG_TABLE_NAME IN ('bib_holdings', 'bib_record_names', 'bib_record_subjects', 'bib_copy_notes') THEN
        UPDATE library.bib_records SET updated_at = now()
         WHERE bib_record_id = row_.bib_record_id AND updated_at IS DISTINCT FROM now();
        IF TG_OP = 'UPDATE' AND OLD.bib_record_id IS DISTINCT FROM NEW.bib_record_id THEN
            UPDATE library.bib_records SET updated_at = now()
             WHERE bib_record_id = OLD.bib_record_id AND updated_at IS DISTINCT FROM now();
        END IF;

    ELSIF TG_TABLE_NAME = 'bib_items' THEN
        UPDATE library.bib_records r SET updated_at = now()
          FROM library.bib_holdings h
         WHERE h.holding_id = row_.holding_id AND r.bib_record_id = h.bib_record_id
           AND r.updated_at IS DISTINCT FROM now();

    ELSIF TG_TABLE_NAME = 'names' THEN
        UPDATE library.bib_records r SET updated_at = now()
          FROM library.bib_record_names l
         WHERE l.name_id = row_.name_id AND r.bib_record_id = l.bib_record_id
           AND r.updated_at IS DISTINCT FROM now();

    ELSIF TG_TABLE_NAME = 'subjects' THEN
        UPDATE library.bib_records r SET updated_at = now()
          FROM library.bib_record_subjects l
         WHERE l.subject_id = row_.subject_id AND r.bib_record_id = l.bib_record_id
           AND r.updated_at IS DISTINCT FROM now();

    ELSIF TG_TABLE_NAME = 'shelving_locations' THEN
        -- A location's path includes its parents', so a rename or a move
        -- reaches everything shelved under it.
        WITH RECURSIVE tree(location_id) AS (
            SELECT row_.location_id
            UNION
            SELECT s.location_id FROM library.shelving_locations s JOIN tree t ON s.parent_id = t.location_id
        )
        UPDATE library.bib_records r SET updated_at = now()
          FROM library.bib_holdings h
         WHERE h.location_id IN (SELECT location_id FROM tree) AND r.bib_record_id = h.bib_record_id
           AND r.updated_at IS DISTINCT FROM now();

    ELSIF TG_TABLE_NAME = 'library_settings' THEN
        -- The MARC organization code is in every record the library sends
        -- out (001/003, 040, 852, $5), so a new code changes all of them.
        UPDATE library.bib_records SET updated_at = now()
         WHERE organization_id = row_.organization_id AND updated_at IS DISTINCT FROM now();
    END IF;
    RETURN NULL;
END
$fn$
"""


def _has_column(column: str) -> bool:
    # On a fresh database the consolidated migration builds every table from
    # the current models, so the columns may already be there.
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'library' AND table_name = 'bib_items' AND column_name = :c"
    ), {"c": column}).scalar())


def upgrade() -> None:
    for column in ("location_id", "temporary_location_id"):
        if not _has_column(column):
            op.add_column(
                "bib_items",
                sa.Column(
                    column, sa.UUID(as_uuid=True),
                    sa.ForeignKey("library.shelving_locations.location_id", ondelete="SET NULL"),
                    nullable=True,
                ),
                schema="library",
            )
    if not _has_column("call_number"):
        op.add_column("bib_items", sa.Column("call_number", sa.String(100), nullable=True), schema="library")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_bib_items_location ON {_TABLE} (location_id) "
        "WHERE location_id IS NOT NULL"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_bib_items_temporary_location ON {_TABLE} (temporary_location_id) "
        "WHERE temporary_location_id IS NOT NULL"
    )


def downgrade() -> None:
    # The datestamp trigger watches location_id and call_number, so it goes
    # before them, and comes back, with its function, as the previous
    # revision's seed made them.
    op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON {_TABLE}")
    op.execute("DROP INDEX IF EXISTS library.ix_bib_items_temporary_location")
    op.execute("DROP INDEX IF EXISTS library.ix_bib_items_location")
    for column in ("call_number", "temporary_location_id", "location_id"):
        if _has_column(column):
            op.drop_column("bib_items", column, schema="library")
    if op.get_bind().execute(sa.text("SELECT to_regprocedure('library.touch_bib_records()')")).scalar():
        op.execute(_PREVIOUS_TOUCH_FUNCTION)
        op.execute(
            f"CREATE TRIGGER {_TRIGGER} AFTER INSERT OR DELETE OR UPDATE OF holding_id, copy_number, enumeration, "
            f"chronology, withdrawn ON {_TABLE} FOR EACH ROW EXECUTE FUNCTION library.touch_bib_records()"
        )

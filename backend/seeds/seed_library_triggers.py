"""
Database triggers that keep a Library record's updated_at true.

A record's updated_at is its OAI-PMH datestamp: an incremental harvest
("what changed since Tuesday?") asks for records whose datestamp moved. What
a harvester receives for a record includes its names, subjects, holdings and
copies, and the shelving locations' paths, so a change to any of those
changes the record, and must move its datestamp:

  * a holding, a copy, a note about a copy, or a name or subject link
    added, changed or removed;
  * a name or subject heading the record uses edited (the library's own
    authority files), or a shelving location it is shelved in, or under,
    renamed or moved (a holding's location, or a copy's own).
  * the library's MARC organization code set or changed: it is in every
    record (001/003, 040, 852, $5), so every record's datestamp moves.

Some routes touched the record and some did not; triggers make it hold for
every write path, including ones not written yet. Only columns that reach a
harvested record count: a copy's circulation status does not, or every loan
would make a record new again; withdrawing a copy does, as it takes the copy
out of what harvesters receive. So does a copy's own shelving location or
call number (it is written as a location of its own, an 852), but not its
temporary location, which harvested records leave out, as they leave out
the status.

A record created in the same transaction already has updated_at = now()
(the column default), so the triggers skip it: a MARC import of thousands of
records adds no extra writes. A record touched twice in one transaction is
written once.

Idempotent (CREATE OR REPLACE, DROP TRIGGER IF EXISTS). Runs on every boot
after alembic, as the owner, like seeds.seed_rls_policies; the test database
runs it too (tests/conftest.py).

Run with:
    python -m seeds.seed_library_triggers
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import Settings  # noqa: E402

TOUCH_FUNCTION = """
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
        -- Where a holding is shelved, or a copy shelved apart from its
        -- holding; temporary locations are not harvested.
        UPDATE library.bib_records r SET updated_at = now()
          FROM library.bib_holdings h
         WHERE r.bib_record_id = h.bib_record_id AND r.updated_at IS DISTINCT FROM now()
           AND (h.location_id IN (SELECT location_id FROM tree)
                OR EXISTS (SELECT 1 FROM library.bib_items i
                            WHERE i.holding_id = h.holding_id
                              AND i.location_id IN (SELECT location_id FROM tree)));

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

# (table, trigger name, events, WHEN condition or None)
TRIGGERS = (
    ("bib_holdings", "trg_bib_holdings_touch_record",
     "INSERT OR DELETE OR UPDATE OF bib_record_id, location_id, call_number, holdings_statement, public_note, suppressed",
     None),
    ("bib_items", "trg_bib_items_touch_record",
     "INSERT OR DELETE OR UPDATE OF holding_id, location_id, call_number, copy_number, enumeration, chronology, "
     "withdrawn",
     None),
    ("bib_record_names", "trg_bib_record_names_touch_record", "INSERT OR DELETE OR UPDATE", None),
    ("bib_record_subjects", "trg_bib_record_subjects_touch_record", "INSERT OR DELETE OR UPDATE", None),
    # A private note never reaches a harvester, but making one public does.
    ("bib_copy_notes", "trg_bib_copy_notes_touch_record", "INSERT OR DELETE OR UPDATE", None),
    ("names", "trg_library_names_touch_records", "UPDATE",
     "OLD.heading IS DISTINCT FROM NEW.heading OR OLD.dates IS DISTINCT FROM NEW.dates "
     "OR OLD.name_type IS DISTINCT FROM NEW.name_type OR OLD.lcnaf_id IS DISTINCT FROM NEW.lcnaf_id"),
    ("subjects", "trg_library_subjects_touch_records", "UPDATE",
     "OLD.heading IS DISTINCT FROM NEW.heading OR OLD.subject_type IS DISTINCT FROM NEW.subject_type "
     "OR OLD.vocabulary IS DISTINCT FROM NEW.vocabulary OR OLD.authority_id IS DISTINCT FROM NEW.authority_id"),
    ("shelving_locations", "trg_shelving_locations_touch_records", "UPDATE",
     "OLD.name IS DISTINCT FROM NEW.name OR OLD.code IS DISTINCT FROM NEW.code "
     "OR OLD.parent_id IS DISTINCT FROM NEW.parent_id"),
    ("library_settings", "trg_library_settings_code_touch_records", "UPDATE OF marc_org_code",
     "OLD.marc_org_code IS DISTINCT FROM NEW.marc_org_code"),
    ("library_settings", "trg_library_settings_code_set_touch_records", "INSERT",
     "NEW.marc_org_code IS NOT NULL"),
)


def seed_library_triggers() -> None:
    settings = Settings()
    engine = create_engine(settings.database_url.unicode_string())
    with Session(engine) as session:
        exists = session.execute(text(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = 'library' AND table_name = 'bib_records'"
        )).scalar()
        if not exists:
            print("library.bib_records not found; Library triggers skipped")
            return
        session.execute(text(TOUCH_FUNCTION))
        for table, name, events, condition in TRIGGERS:
            session.execute(text(f"DROP TRIGGER IF EXISTS {name} ON library.{table}"))
            when = f" WHEN ({condition})" if condition else ""
            session.execute(text(
                f"CREATE TRIGGER {name} AFTER {events} ON library.{table} "
                f"FOR EACH ROW{when} EXECUTE FUNCTION library.touch_bib_records()"
            ))
        session.commit()
    print(f"Library triggers: {len(TRIGGERS)} in place")


if __name__ == "__main__":
    seed_library_triggers()

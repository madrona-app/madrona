"""
Database trigger that counts the storage an organization's media takes.

organizations.storage_used_bytes is what the storage limit is checked against
(services/uploads.py, check_storage_limit). The trigger keeps it equal to the
sum of media.file_size, whatever writes or deletes the media.

It runs when the transaction commits, so that an organization's row is locked
only for a moment: at the insert, a long import would hold up every other
upload in the organization until it finished.

The first time, what is already stored is counted. Idempotent: where the
trigger is in place only its function is replaced. Runs on every boot after
alembic, as the owner, like seeds.seed_library_triggers; the test database
runs it too (tests/conftest.py).

Run with:
    python -m seeds.seed_storage_trigger
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import Settings  # noqa: E402

TRIGGER = "trg_media_storage_used_bytes"

# As the owner: row-level security does not let a member of an organization
# change its row.
FUNCTION = """
CREATE OR REPLACE FUNCTION media.count_storage_used() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        UPDATE public.organizations
           SET storage_used_bytes = greatest(0, storage_used_bytes - coalesce(OLD.file_size, 0))
         WHERE organization_id = OLD.organization_id;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        UPDATE public.organizations
           SET storage_used_bytes = storage_used_bytes + coalesce(NEW.file_size, 0)
         WHERE organization_id = NEW.organization_id;
    END IF;
    RETURN NULL;
END
$fn$
"""

# Creating the trigger locks the table against writes until the transaction
# ends, so nothing is missed or counted twice in between.
CREATE = f"""
CREATE CONSTRAINT TRIGGER {TRIGGER}
    AFTER INSERT OR DELETE OR UPDATE OF file_size, organization_id ON media.media
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION media.count_storage_used()
"""

COUNT = """
UPDATE public.organizations o SET storage_used_bytes = stored.bytes
  FROM (SELECT g.organization_id, coalesce(sum(m.file_size), 0) AS bytes
          FROM public.organizations g LEFT JOIN media.media m USING (organization_id)
         GROUP BY g.organization_id) stored
 WHERE o.organization_id = stored.organization_id
   AND o.storage_used_bytes IS DISTINCT FROM stored.bytes
"""


def install(session: Session) -> str:
    """Put the trigger in place. The caller commits."""
    if session.execute(text("SELECT to_regclass('media.media')")).scalar() is None:
        return "media.media not found; storage trigger skipped"
    # Two containers starting at once take turns.
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:name))"), {"name": TRIGGER})
    session.execute(text(FUNCTION))
    if session.execute(
        text("SELECT 1 FROM pg_trigger WHERE tgname = :name AND tgrelid = 'media.media'::regclass"),
        {"name": TRIGGER},
    ).scalar():
        return "Storage trigger: already in place"
    session.execute(text(CREATE))
    counted = session.execute(text(COUNT)).rowcount
    return f"Storage trigger: in place, {counted} organization(s) counted"


def seed_storage_trigger() -> None:
    engine = create_engine(Settings().database_url.unicode_string())
    with Session(engine) as session:
        message = install(session)
        session.commit()
    print(message)


if __name__ == "__main__":
    seed_storage_trigger()

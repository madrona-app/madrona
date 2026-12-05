"""Library periodic tasks.

``send_library_notices`` runs every 15 minutes (celery_app.beat_schedule):
for every library with notices on, it makes the notices that are due and
sends them (services/library_notices.py), within each library's sending
hours. A miss heals on the next run, so it has no cron monitor.

``age_library_loans`` runs every hour: for every library with a fine policy
that declares loans lost after some days, it declares lost the loans still
out that long after their due day (services/library_lost.py). Not tied to
email: a loan is lost whether or not the patron can be told. A miss heals
on the next run.

``anonymize_library_loans`` runs every hour: for every library, whether or
not the Library app is on, the loans that have ended and the holds that
have closed stop naming the patron as the library's settings say
(services/library_privacy.py), and the log of staff shown patrons' details
forgets the days older than the library keeps (services/library_reads.py).
A miss heals on the next run.
"""
import logging
from typing import Any

from app.celery_app import celery_app
from app.tasks.base import SystemTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=SystemTask,
    name="app.tasks.library.send_library_notices",
    soft_time_limit=240,
    time_limit=300,
)
def send_library_notices_task() -> dict[str, Any]:
    from app.config import get_settings
    from app.services import library_notices
    from app.tasks.rls_helpers import admin_db_session

    if not get_settings().email_enabled:
        return {"skipped": "email_off"}
    # Across libraries, as the owner: every query names its organization.
    with admin_db_session() as db:
        totals = library_notices.run_scheduled(db)
    if totals["sent"] or totals["failed"] or totals["no_address"]:
        logger.info("Library notices: %s", totals)
    return totals


@celery_app.task(
    base=SystemTask,
    name="app.tasks.library.age_library_loans",
    soft_time_limit=240,
    time_limit=300,
)
def age_library_loans_task() -> dict[str, Any]:
    from app.services import library_lost
    from app.tasks.rls_helpers import admin_db_session

    # Across libraries, as the owner: every query names its organization.
    with admin_db_session() as db:
        totals = library_lost.run_scheduled(db)
    if totals["declared"] or totals["failed"]:
        logger.info("Library loans declared lost automatically: %s", totals)
    return totals


@celery_app.task(
    base=SystemTask,
    name="app.tasks.library.anonymize_library_loans",
    soft_time_limit=240,
    time_limit=300,
)
def anonymize_library_loans_task() -> dict[str, Any]:
    from app.services import library_privacy, library_reads
    from app.tasks.rls_helpers import admin_db_session

    # Across libraries, as the owner: every query names its organization.
    with admin_db_session() as db:
        totals = library_privacy.run_scheduled(db)
        try:
            totals["reads_forgotten"] = library_reads.forget_old(db)
        except Exception:  # noqa: BLE001 - the loans are done; the log goes on next hour
            db.rollback()
            totals["reads_forgotten"] = 0
            totals["failed"] += 1
            logger.exception("Forgetting old days of the log of staff shown patrons' details failed")
    if totals["loans"] or totals["holds"] or totals["failed"] or totals["reads_forgotten"]:
        logger.info("Library loans and holds anonymized: %s", totals)
    return totals


@celery_app.task(
    base=SystemTask,
    name="app.tasks.library.fetch_library_covers",
    soft_time_limit=1500,
    time_limit=1800,
)
def fetch_library_covers_task(org_id: str, user_id: str | None = None) -> dict[str, Any]:
    """Covers by ISBN for one library's records still without one: at most
    services/library_covers.PER_RUN, one lookup every few seconds."""
    from uuid import UUID

    from app.services import library_covers
    from app.tasks.rls_helpers import admin_db_session

    # As the owner: every query names the organization.
    with admin_db_session() as db:
        totals = library_covers.fetch_missing(db, UUID(org_id), user_id=UUID(user_id) if user_id else None)
    logger.info("Library covers for org %s: %s", org_id, totals)
    return totals

"""Library periodic tasks.

``send_library_notices`` runs every 15 minutes (celery_app.beat_schedule):
for every library with notices on, it makes the notices that are due and
sends them (services/library_notices.py), within each library's sending
hours. A miss heals on the next run, so it has no cron monitor.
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

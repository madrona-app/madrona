"""Deleting old errors from Madrona's own error log (services/error_log.py)."""

import logging

from app.celery_app import celery_app
from app.tasks.base import SystemTask

logger = logging.getLogger(__name__)


@celery_app.task(base=SystemTask, name='app.tasks.error_log.purge_old_errors')
def purge_old_errors() -> dict:
    """Delete errors older than ERROR_LOG_RETENTION_DAYS. A kept error can
    quote patron data, so it is kept no longer than it is useful."""
    from app.config import get_settings
    from app.services.error_log import purge

    days = get_settings().error_log_retention_days
    deleted = purge(days)
    logger.info("error_log_purged", extra={"deleted": deleted, "retention_days": days})
    return {"deleted": deleted, "retention_days": days}

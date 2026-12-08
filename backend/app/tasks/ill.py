"""Interlibrary loan's periodic tasks.

``see_to_ill_requests`` runs every hour (celery_app.beat_schedule): for every
group of libraries, it asks the next library where one hasn't answered in
time or has opened again, emails the libraries that like to be told once a
day, and forgets who old loans were for (services/ill_requests.py
run_scheduled). ``harvest_ill_catalogs`` runs every five minutes: it copies
catalogs into the shared one, and tries each library system's connection once
a day (services/ill_harvest.py). A miss heals on the next run, so neither has
a cron monitor.
"""
import logging
from typing import Any

from app.celery_app import celery_app
from app.tasks.base import SystemTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=SystemTask,
    name="app.tasks.ill.see_to_ill_requests",
    soft_time_limit=240,
    time_limit=300,
)
def see_to_ill_requests_task() -> dict[str, Any]:
    from app.services import ill_requests
    from app.tasks.rls_helpers import admin_db_session

    # Across organizations, as the owner: every query names its own.
    with admin_db_session() as db:
        totals = ill_requests.run_scheduled(db)
    if any(totals.values()):
        logger.info("Interlibrary loan requests seen to: %s", totals)
    return totals


@celery_app.task(
    base=SystemTask,
    name="app.tasks.ill.harvest_ill_catalogs",
    # It stops by itself after a few minutes, but for a slow answer.
    soft_time_limit=560,
    time_limit=600,
)
def harvest_ill_catalogs_task() -> dict[str, Any]:
    from app.services import ill_harvest
    from app.tasks.rls_helpers import admin_db_session

    # Across organizations, as the owner.
    with admin_db_session() as db:
        totals = ill_harvest.run(db)
    if any(totals.values()):
        logger.info("Interlibrary loan catalogs copied: %s", totals)
    return totals

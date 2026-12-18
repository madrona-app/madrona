"""
Background tasks for visitor session management.

Periodic tasks:
- check_ended_visits: Detect visits that have gone idle and mark them ended
- purge_expired_agent_conversations: Daily retention purge for agent conversations
- purge_expired_visitor_history: Daily deletion of what long-absent visitors looked at
- send_visit_recap_task: Send a post-visit recap email for a specific visit
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from app.celery_app import celery_app
from app.tasks.base import SystemTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=SystemTask,
    name='app.tasks.visitor.send_visit_recap',
    soft_time_limit=60,
    time_limit=120,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
    max_retries=3,
)
def send_visit_recap_task(visit_id: str) -> dict[str, Any]:
    """Send the summary a visitor asked for, once their visit has ended.

    Runs on the owner session, like check_ended_visits: a system task has no
    organization, and the visitor tables are under row-level security.
    It is sent once: the visit's row is locked while sending, and a sent
    visit has no address left.
    """
    from app.services.visit_recap_service import get_visit_recap_service
    from app.tasks.rls_helpers import admin_db_session

    with admin_db_session() as session:
        sent = get_visit_recap_service().send_recap(session, UUID(visit_id))
    return {"success": True, "visit_id": visit_id, "sent": sent}


@celery_app.task(
    base=SystemTask,
    name='app.tasks.visitor.check_ended_visits',
    soft_time_limit=120,
    time_limit=180,
)
def check_ended_visits_task() -> dict[str, Any]:
    """
    Check for visits that have gone idle and mark them as ended.

    A visit is considered ended if:
    - It has no ended_at timestamp
    - Its last interaction was more than 2 hours ago (or started_at if no interactions)

    Queues the summary for each ended visit whose visitor asked for one. Only
    an address given for that visit counts: "keep me posted" is a separate
    consent and never asks for a summary of every visit.
    """
    from app.models.visitor import Visit, VisitInteraction
    from app.tasks.rls_helpers import admin_db_session
    from sqlalchemy import func

    try:
        now = datetime.now(timezone.utc)
        idle_threshold = now - timedelta(hours=2)

        with admin_db_session() as session:
            # Find active visits with no recent activity
            active_visits = session.query(Visit).filter(
                Visit.ended_at.is_(None),
                Visit.started_at < idle_threshold,
            ).all()

            ended_count = 0
            recap_queued = 0

            for visit in active_visits:
                # Check for recent interactions
                last_interaction = session.query(
                    func.max(VisitInteraction.created_at)
                ).filter(
                    VisitInteraction.visit_id == visit.visit_id,
                ).scalar()

                last_activity = last_interaction or visit.started_at
                if last_activity and last_activity < idle_threshold:
                    visit.ended_at = last_activity + timedelta(minutes=5)
                    ended_count += 1

            # Commit ended visits before queueing async tasks
            # to avoid inconsistent state if commit fails
            session.commit()

            # Now queue recap tasks for visits that were just ended
            for visit in active_visits:
                if visit.ended_at and visit.recap_email and (visit.recap_sent_at is None):
                    send_visit_recap_task.apply_async(
                        args=[str(visit.visit_id)],
                        countdown=300,  # 5 minute delay
                    )
                    recap_queued += 1

        return {
            "success": True,
            "checked_at": now.isoformat(),
            "ended_count": ended_count,
            "recap_queued": recap_queued,
        }
    except Exception as e:
        logger.exception("Failed to check ended visits")
        return {"success": False, "error": "Internal error - see logs"}


@celery_app.task(
    base=SystemTask,
    name='app.tasks.visitor.purge_expired_agent_conversations',
    soft_time_limit=300,
    time_limit=600,
)
def purge_expired_agent_conversations_task() -> dict[str, Any]:
    """Daily retention purge for agent conversations.

    Deletes visitor and staff conversations beyond their configured
    retention window (default: 90 days visitor, 365 days staff).
    """
    from app.tasks.rls_helpers import admin_db_session
    from app.services.agent_retention import purge_expired_conversations

    try:
        with admin_db_session() as session:
            counts = purge_expired_conversations(session=session)
        return {
            "success": True,
            "purged_visitor": counts["visitor"],
            "purged_staff": counts["staff"],
        }
    except Exception as e:
        logger.exception("Failed to purge expired agent conversations")
        return {"success": False, "error": "Internal error - see logs"}


@celery_app.task(
    base=SystemTask,
    name='app.tasks.visitor.purge_expired_visitor_history',
    soft_time_limit=300,
    time_limit=600,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def purge_expired_visitor_history_task() -> dict[str, Any]:
    """Delete what visitors looked at once they have stayed away for as long
    as their museum keeps it (two years unless it chose otherwise)."""
    from app.services.visitor_interests import purge_expired
    from app.tasks.rls_helpers import admin_db_session

    with admin_db_session() as session:
        deleted = purge_expired(session)
    logger.info("Visitor history purge: %d interactions deleted", deleted)
    return {"success": True, "deleted": deleted}

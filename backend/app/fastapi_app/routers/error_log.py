"""Madrona's own error log (services/error_log.py).

Browsers report their crashes here, and platform admins read every error,
grouped by kind. Nothing here is sent anywhere else.
"""

import logging

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.fastapi_app.dependencies.admin_db import admin_db_dep
from app.fastapi_app.dependencies.auth import AuthContext, _resolve_from_cookie, require_platform_admin
from app.fastapi_app.schemas.error_log import (
    BrowserErrorReport,
    ErrorGroupsResponse,
    ErrorOccurrencesResponse,
)
from app.models.app_errors import APP_ERROR_SOURCES
from app.services import error_log
from app.services.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)

router = APIRouter(tags=["error-log"])

# Anyone can report, signed in or not (the public catalog crashes too).
_report_limiter = RateLimiter(max_requests=20, window_seconds=300)  # 20 / 5 min / IP


def _client_ip(request: Request) -> str:
    from app.fastapi_app.routers.auth import _get_client_ip

    return _get_client_ip(request) or "unknown"


@router.post("/api/errors/report", status_code=204, summary="Report a crash in the browser")
def report_browser_error(
    report: BrowserErrorReport,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    if not _report_limiter.allow(_client_ip(request), "error_report"):
        return Response(status_code=429, headers={"Retry-After": "300"})
    user_id = organization_id = None
    try:
        # Staff are known by their session; a patron or a visitor is not.
        payload, _ = _resolve_from_cookie(request.cookies.get("refresh_token"), db)
        if payload:
            user_id = payload.get("sub")
            organization_id = payload.get("active_organization_id")
    except Exception:
        logger.debug("error_report_session_unread", exc_info=True)
    error_log.record_browser_error(
        kind=report.kind,
        message=report.message,
        stack=report.stack,
        path=report.path,
        user_agent=request.headers.get("user-agent"),
        organization_id=organization_id,
        user_id=user_id,
    )
    return Response(status_code=204)


@router.get("/api/platform/errors", response_model=ErrorGroupsResponse, summary="List errors by kind")
def list_error_groups(
    days: int = Query(7, ge=1, le=366),
    source: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(require_platform_admin),
    db: Session = Depends(admin_db_dep),
):
    where = "occurred_at > now() - make_interval(days => :days)"
    params: dict = {"days": days, "limit": limit, "offset": offset}
    if source in APP_ERROR_SOURCES:
        where += " AND source = :source"
        params["source"] = source
    total = db.execute(
        text(f"SELECT count(DISTINCT fingerprint) FROM app_errors WHERE {where}"), params
    ).scalar() or 0
    rows = db.execute(
        text(f"""
            SELECT fingerprint,
                   (array_agg(source ORDER BY occurred_at DESC))[1] AS source,
                   (array_agg(kind ORDER BY occurred_at DESC))[1] AS kind,
                   (array_agg(location ORDER BY occurred_at DESC))[1] AS location,
                   (array_agg(route ORDER BY occurred_at DESC))[1] AS route,
                   (array_agg(method ORDER BY occurred_at DESC))[1] AS method,
                   (array_agg(release ORDER BY occurred_at DESC))[1] AS release,
                   count(*) AS count,
                   count(DISTINCT organization_id) AS organizations,
                   min(occurred_at) AS first_seen,
                   max(occurred_at) AS last_seen
            FROM app_errors WHERE {where}
            GROUP BY fingerprint
            ORDER BY max(occurred_at) DESC, fingerprint
            LIMIT :limit OFFSET :offset
        """),
        params,
    ).mappings().all()
    return {
        "items": [dict(r) for r in rows],
        "total": total,
        "days": days,
        "retention_days": get_settings().error_log_retention_days,
        "alerts_to": len(error_log.recipients()),
        "page": {"limit": limit, "offset": offset, "has_more": offset + limit < total},
    }


@router.get(
    "/api/platform/errors/{fingerprint}",
    response_model=ErrorOccurrencesResponse,
    summary="List the occurrences of one kind of error",
)
def list_error_occurrences(
    fingerprint: str,
    limit: int = Query(50, ge=1, le=200),
    auth: AuthContext = Depends(require_platform_admin),
    db: Session = Depends(admin_db_dep),
):
    total = db.execute(
        text("SELECT count(*) FROM app_errors WHERE fingerprint = :fp"), {"fp": fingerprint}
    ).scalar() or 0
    rows = db.execute(
        text("""
            SELECT e.id, e.occurred_at, e.source, e.kind, e.location, e.route, e.method,
                   e.message, e.stack, e.release, e.request_id, e.user_agent,
                   e.organization_id, o.name AS organization_name, e.user_id, e.alerted
            FROM app_errors e
            LEFT JOIN organizations o ON o.organization_id = e.organization_id
            WHERE e.fingerprint = :fp
            ORDER BY e.occurred_at DESC
            LIMIT :limit
        """),
        {"fp": fingerprint, "limit": limit},
    ).mappings().all()
    return {"fingerprint": fingerprint, "items": [dict(r) for r in rows], "total": total}

"""Staff single sign-on (FastAPI): signing in to Madrona with the
organization's OpenID Connect service.

  POST /api/auth/sso/discover          {email} -> the single sign-on to use, if any
  GET  /api/auth/sso/{org_slug}/start  off to the service (?return=/path, ?reauth=1)
  GET  /api/auth/sso/callback          back from it: signed in, waiting, or refused

Pre-auth, so on the owner's connection (``get_admin_db``): no one is signed
in yet. The callback answers with a redirect: to where the person was going
with Madrona's session cookie set; to the sign-in page saying their access
waits for an administrator; or to it saying what went wrong. Rules:
services/staff_sso.py.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_admin_db
from app.services import staff_sso
from app.services.auth_utils import generate_refresh_token, hash_refresh_token
from app.services.oidc_client import OidcRefused
from app.services.rate_limiter import RateLimiter
from app.services.session_cache import invalidate_session_cache

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])

_discover_limiter = RateLimiter(max_requests=30, window_seconds=300)
_callback_limiter = RateLimiter(max_requests=30, window_seconds=900)


class DiscoverBody(BaseModel):
    email: str = Field(max_length=320)


def _client_ip(request: Request) -> str:
    from app.fastapi_app.routers.auth import _get_client_ip

    return _get_client_ip(request) or "unknown"


def _cookie_secure() -> bool:
    s = get_settings()
    return not (s.is_development or s.is_testing)


def _to_login(**query: str) -> RedirectResponse:
    response = RedirectResponse(staff_sso.SIGN_IN_PATH + (f"?{urlencode(query)}" if query else ""), status_code=302)
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(staff_sso.FLOW_COOKIE, path=staff_sso.FLOW_PATH)
    return response


@router.post("/api/auth/sso/discover", summary="Which single sign-on an email uses")
def discover_sso(body: DiscoverBody, request: Request, db: Session = Depends(get_admin_db)):
    """``{"sso": {"org_slug", "label", "required"} | null}``: the single
    sign-on of the organization whose email domain this is, and whether its
    staff must use it (``required``: the password field is no use to them).
    Says nothing about whether anyone has that email."""
    if not _discover_limiter.allow(_client_ip(request), "sso_discover"):
        return JSONResponse(status_code=429, content={"error": {"code": "rate_limit_exceeded",
                                                                "message": "Too many requests", "details": {}}})
    cfg = staff_sso.config_for_email(db, body.email)
    if cfg is None:
        return {"sso": None}
    required = staff_sso.password_refused(db, body.email) is not None
    return {"sso": {"org_slug": cfg.org_slug, "label": cfg.label, "required": required}}


@router.get("/api/auth/sso/{org_slug}/start", summary="Off to the organization's single sign-on")
def start_sso(org_slug: str, request: Request, reauth: bool = False, db: Session = Depends(get_admin_db)):
    """Send the person to the service: to sign in, or (``reauth``, signed in
    already) to sign in again so sensitive actions are open to them again."""
    cfg = staff_sso.config_for_slug(db, org_slug)
    if cfg is None:
        return _to_login(sso_error="unavailable")
    return_to = request.query_params.get("return")
    reauth_user = None
    if reauth:
        token_record = _refresh_record(request, db)
        if token_record is None:
            return _to_login(sso_error="expired")
        reauth_user = token_record.user_id
    try:
        url, flow = staff_sso.start(cfg, return_to=return_to, reauth_user=reauth_user)
    except OidcRefused as exc:
        logger.warning("Single sign-on for org %s couldn't start: %s", cfg.org_id, exc)
        return _to_login(sso_error=exc.code)
    response = RedirectResponse(url, status_code=302)
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        key=staff_sso.FLOW_COOKIE, value=flow, httponly=True, secure=_cookie_secure(), samesite="lax",
        max_age=int(staff_sso.FLOW_TTL.total_seconds()), path=staff_sso.FLOW_PATH,
    )
    return response


def _refresh_record(request: Request, db: Session):
    """The session behind the refresh cookie, if it is good."""
    from app.models import RefreshToken

    value = request.cookies.get("refresh_token")
    if not value:
        return None
    record = db.query(RefreshToken).filter_by(token_hash=hash_refresh_token(value), revoked_at=None).first()
    if record is None:
        return None
    expires_at = record.expires_at if record.expires_at.tzinfo else record.expires_at.replace(tzinfo=timezone.utc)
    return record if expires_at > datetime.now(timezone.utc) else None


@router.get("/api/auth/sso/callback", summary="Back from the organization's single sign-on")
def finish_sso(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_admin_db),
):
    flow_cookie = request.cookies.get(staff_sso.FLOW_COOKIE)
    # Sent back without a session: the sign-in page says why, and where the
    # person was going (signed in already, they can go back to it).
    back = staff_sso.flow_return(flow_cookie)
    going = {"redirect": back} if back else {}
    if not _callback_limiter.allow(_client_ip(request), "sso_callback"):
        return _to_login(sso_error="busy", **going)
    if error:
        return _to_login(sso_error="cancelled" if error == "access_denied" else "refused", **going)
    try:
        outcome = staff_sso.finish(db, flow_cookie, state, code)
    except OidcRefused as exc:
        db.rollback()
        logger.info("Single sign-on refused: %s", exc)
        return _to_login(sso_error=exc.code, **going)

    if outcome.kind == "pending":
        db.commit()
        return _to_login(sso="pending", org=outcome.cfg.org_name)

    if outcome.kind == "reauth":
        record = _refresh_record(request, db)
        if record is None or record.user_id != outcome.user.user_id:
            db.rollback()
            return _to_login(sso_error="expired", **going)
        now = datetime.now(timezone.utc)
        record.mfa_verified, record.mfa_method, record.mfa_at = True, "sso", now
        record.sso_organization_id = outcome.cfg.org_id
        db.commit()
        invalidate_session_cache(record.token_hash)
        response = RedirectResponse(staff_sso.safe_return(outcome.return_to), status_code=302)
        response.headers["Cache-Control"] = "no-store"
        response.delete_cookie(staff_sso.FLOW_COOKIE, path=staff_sso.FLOW_PATH)
        return response

    return _start_session(db, outcome, _client_ip(request))


def _start_session(db: Session, outcome: staff_sso.Outcome, client_ip: str) -> RedirectResponse:
    """Madrona's own session for someone the service signed in, its second
    factor the service's own, in the organization whose service it was."""
    from app.fastapi_app.routers.auth import _set_refresh_cookie
    from app.models import RefreshToken
    from app.services.audit_service import log_login_success

    now = datetime.now(timezone.utc)
    refresh_token = generate_refresh_token()
    db.add(RefreshToken(
        user_id=outcome.user.user_id, token_hash=hash_refresh_token(refresh_token),
        active_organization_id=outcome.cfg.org_id, expires_at=now + staff_sso.SESSION_TTL,
        mfa_verified=True, mfa_method="sso", mfa_at=now, sso_organization_id=outcome.cfg.org_id,
    ))
    audit = db.begin_nested()
    try:
        log_login_success(db, organization_id=outcome.cfg.org_id, user_id=outcome.user.user_id,
                          email=outcome.user.email, ip_address=client_ip, mfa_used=True)
        audit.commit()
    except SQLAlchemyError:
        audit.rollback()
        logger.warning("Single sign-on audit log failed for user %s", outcome.user.user_id, exc_info=True)
    db.commit()
    response = RedirectResponse(staff_sso.safe_return(outcome.return_to), status_code=302)
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(staff_sso.FLOW_COOKIE, path=staff_sso.FLOW_PATH)
    return _set_refresh_cookie(response, refresh_token)

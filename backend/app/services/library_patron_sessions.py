"""Library patrons in the public catalog: sign-in links, sessions, and the
email that carries a link.

A patron registered by the library signs in with a one-time link sent to the
email on their patron record or, where the library lets them, with their card
number and PIN (services/library_patron_pins.py). Signed in, they can see and
manage what they have from the library (routers/discover_library_patron.py).
The session says which way they signed in.

Identity separation
-------------------
A patron is neither a staff user nor a portal member. The session is a
signed token in its own cookie (``PATRON_SESSION_COOKIE``), scoped by path
to the patron API of one library catalog, with its own token type and
audience (services/auth_utils.py). Staff authentication never reads it, and
the patron API never reads staff credentials. The same machinery as portal
members' (services/portal_members.py), kept apart because Library has no
link to Collections.
"""

from __future__ import annotations

import html
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import LibraryPatron, LibraryPatronLoginToken, Organization
from app.services.auth_utils import (
    decode_library_patron_session,
    generate_library_patron_session,
    generate_portal_member_login_token,
    hash_portal_member_login_token,
)

logger = logging.getLogger(__name__)

PATRON_SESSION_COOKIE = "madrona_library_patron"

#: A sign-in link is good for this long, once.
LOGIN_TOKEN_TTL = timedelta(minutes=15)
#: Idle limit. Each signed-in request slides it forward.
SESSION_IDLE_MINUTES = 120
#: Renew the cookie once the session is this old.
SESSION_RENEW_AFTER_SECONDS = 10 * 60
#: Absolute limit from the sign-in link, however active the session.
SESSION_ABSOLUTE_SECONDS = 12 * 60 * 60


_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,63}$")


def normalize_email(value: str | None) -> str | None:
    """Lower-cased, trimmed address, or None if it is not plausibly an email."""
    if not value:
        return None
    email = value.strip().lower()
    if len(email) > 320 or not _EMAIL_RE.match(email):
        return None
    return email


def patron_cookie_path(org_slug: str) -> str:
    return f"/api/discover/{org_slug}/library/patron"


def _cookie_secure() -> bool:
    settings = get_settings()
    return not (settings.is_development or settings.is_testing)


#: How a patron signed in: an emailed link, their card number and PIN, or an
#: outside sign-in service their account is linked to (services/library_patron_oidc.py).
SIGNED_IN_WITH = ("link", "pin", "oidc")


def signed_in_with(payload: dict) -> str:
    """How the session in ``payload`` was signed in to (sessions from before
    PINs were all by link)."""
    via = payload.get("via")
    return via if via in SIGNED_IN_WITH else "link"


def set_session_cookie(
    response, patron: LibraryPatron, org_slug: str, auth_time: int | None = None, via: str = "link",
) -> None:
    token = generate_library_patron_session(
        patron_id=str(patron.patron_id),
        organization_id=str(patron.organization_id),
        session_version=patron.session_version,
        auth_time=auth_time if auth_time is not None else int(time.time()),
        expires_minutes=SESSION_IDLE_MINUTES,
        via=via,
    )
    response.set_cookie(
        key=PATRON_SESSION_COOKIE,
        value=token,
        httponly=True,
        secure=_cookie_secure(),
        samesite="lax",
        max_age=SESSION_IDLE_MINUTES * 60,
        path=patron_cookie_path(org_slug),
    )


def clear_session_cookie(response, org_slug: str) -> None:
    response.set_cookie(
        key=PATRON_SESSION_COOKIE,
        value="",
        httponly=True,
        secure=_cookie_secure(),
        samesite="lax",
        max_age=0,
        path=patron_cookie_path(org_slug),
    )


def resolve_session(db: Session, org: Organization, token: str | None) -> tuple[LibraryPatron, dict] | None:
    """The patron a session cookie belongs to, or None.

    Checks signature, expiry, token type and audience; that the session was
    issued for this organization; the absolute limit; that the patron still
    exists in this organization; and that the session has not been ended.
    Their registration and blocks are not checked here: a patron whose
    registration has ended may still sign in to see their requests and be
    told why they can't place new ones.
    """
    if not token:
        return None
    payload = decode_library_patron_session(token)
    if not payload:
        return None
    if payload.get("org") != str(org.organization_id):
        return None
    auth_time = payload.get("auth_time")
    if not isinstance(auth_time, int) or time.time() - auth_time > SESSION_ABSOLUTE_SECONDS:
        return None
    patron = db.query(LibraryPatron).filter(
        LibraryPatron.patron_id == payload.get("sub"),
        LibraryPatron.organization_id == org.organization_id,
    ).first()
    if patron is None or payload.get("sv") != patron.session_version:
        return None
    return patron, payload


def patron_for_email(db: Session, org: Organization, email: str) -> LibraryPatron | None:
    """The one patron in this library with ``email``, whatever its case. An
    address two patrons share signs in neither: a link must name one person."""
    found = db.query(LibraryPatron).filter(
        LibraryPatron.organization_id == org.organization_id,
        func.lower(LibraryPatron.email) == email,
    ).limit(2).all()
    return found[0] if len(found) == 1 else None


def issue_login_token(db: Session, patron: LibraryPatron) -> str:
    """A one-time sign-in token for ``patron``. Earlier unused links are
    spent, so only the newest works. The caller commits."""
    now = datetime.now(timezone.utc)
    db.execute(
        update(LibraryPatronLoginToken)
        .where(LibraryPatronLoginToken.patron_id == patron.patron_id, LibraryPatronLoginToken.used_at.is_(None))
        .values(used_at=now)
    )
    token = generate_portal_member_login_token()
    db.add(LibraryPatronLoginToken(
        organization_id=patron.organization_id,
        patron_id=patron.patron_id,
        token_hash=hash_portal_member_login_token(token),
        expires_at=now + LOGIN_TOKEN_TTL,
    ))
    return token


def consume_login_token(db: Session, org: Organization, token: str) -> LibraryPatron | None:
    """Spend a sign-in token and return its patron, or None if it is not
    usable. Marked used in the same UPDATE that checks it is unused and
    unexpired, so two exchanges of one link cannot both succeed. The caller
    commits."""
    if not token or len(token) > 200:
        return None
    now = datetime.now(timezone.utc)
    row = db.execute(
        update(LibraryPatronLoginToken)
        .where(
            LibraryPatronLoginToken.token_hash == hash_portal_member_login_token(token),
            LibraryPatronLoginToken.organization_id == org.organization_id,
            LibraryPatronLoginToken.used_at.is_(None),
            LibraryPatronLoginToken.expires_at > now,
        )
        .values(used_at=now)
        .returning(LibraryPatronLoginToken.patron_id)
    ).first()
    if not row:
        return None
    patron = db.query(LibraryPatron).filter(
        LibraryPatron.patron_id == row[0], LibraryPatron.organization_id == org.organization_id,
    ).first()
    if patron is None:
        return None
    patron.last_signed_in_at = now
    return patron


def end_sessions(patron: LibraryPatron) -> None:
    """Invalidate every session issued to ``patron`` so far."""
    patron.session_version = (patron.session_version or 0) + 1


def sign_in_url(org_slug: str, token: str) -> str:
    """The catalog link that signs a patron in. The token travels in the URL
    fragment, which browsers never send to a server, so it stays out of
    access logs and Referer headers; the landing page posts it to the
    exchange endpoint."""
    base = get_settings().app_base_url.rstrip("/")
    return f"{base}/c/{quote(org_slug, safe='')}/library/patron/welcome#token={token}"


def send_sign_in_email(email: str, org_name: str, url: str) -> bool:
    """Email a sign-in link. Returns False if it could not be sent."""
    from app.services.email_service import get_email_service

    safe_org = html.escape(org_name)
    safe_url = html.escape(url, quote=True)
    minutes = int(LOGIN_TOKEN_TTL.total_seconds() // 60)
    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>Sign in to the library catalog</title></head>
<body style="margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;background-color:#ffffff;">
  <div style="max-width:600px;margin:0 auto;padding:40px 20px;">
    <h1 style="font-size:22px;font-weight:600;color:#1C1C1A;margin:0 0 16px 0;">Sign in to the library of {safe_org}</h1>
    <p style="margin:0 0 16px 0;font-size:16px;line-height:1.6;color:#1C1C1A;">Use this link to sign in to the library catalog, where you can request copies to use in the reading room:</p>
    <p style="margin:0 0 16px 0;font-size:16px;line-height:1.6;"><a href="{safe_url}" style="color:#8A3F2B;">Sign in to the library catalog of {safe_org}</a></p>
    <p style="margin:0 0 16px 0;font-size:16px;line-height:1.6;color:#1C1C1A;">The link works once and expires in {minutes} minutes. If you did not ask to sign in, you can ignore this email.</p>
  </div>
</body>
</html>"""
    text_body = (
        f"Sign in to the library of {org_name}\n\n"
        "Use this link to sign in to the library catalog, where you can request copies to use in the reading room:\n\n"
        f"{url}\n\n"
        f"The link works once and expires in {minutes} minutes. "
        "If you did not ask to sign in, you can ignore this email.\n"
    )
    try:
        return get_email_service().send_email(
            channel="accounts",
            to=[email],
            subject=f"Your sign-in link for the library of {org_name}",
            html=html_body,
            text=text_body,
            tags={"type": "library_patron_sign_in"},
        )
    except Exception:  # never let a mail failure surface to the caller
        logger.exception("Failed to send library patron sign-in email")
        return False

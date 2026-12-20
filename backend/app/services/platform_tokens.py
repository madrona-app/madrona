"""API tokens for the platform-administration routes (/api/platform/*).

An administrator's sign-in lasts fifteen minutes and belongs to a browser.
Another system that creates or suspends organizations here (a hosting
operator's, a consortium's, a script) needs something that lasts. A token
acts as one platform administrator, and only on /api/platform/*: every
request checks again that the person is active and is still a platform
administrator, so taking the role away from them stops their tokens too.

Made on the server, not in the browser, so that no web session can mint one:

    python -m app.commands.platform_tokens create "hosting service" --as admin@example.org

Sent as `X-API-Key: mpt_...`. Only a hash is stored.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import PlatformApiToken, User

PREFIX = "mpt_"
# The only routes a token opens.
PATH_PREFIX = "/api/platform/"

# last_used_at is for telling a live token from a forgotten one, which an
# hour's precision does without a write on every request.
_LAST_USED_PRECISION = timedelta(hours=1)


def _hash(token: str) -> str:
    # 256 random bits: nothing to guess, so no need of a slow hash.
    return hashlib.sha256(token.encode()).hexdigest()


def create(db: Session, *, name: str, user: User) -> str:
    """Returns the token. It cannot be read again."""
    token = PREFIX + secrets.token_urlsafe(32)
    db.add(PlatformApiToken(name=name, token_hash=_hash(token), user_id=user.user_id))
    db.flush()
    return token


def resolve(db: Session, presented: str) -> PlatformApiToken | None:
    """The live token this is, or None. Records that it was used."""
    record = db.query(PlatformApiToken).filter_by(token_hash=_hash(presented), revoked_at=None).first()
    if record is None:
        return None
    now = datetime.now(timezone.utc)
    if record.last_used_at is None or now - record.last_used_at > _LAST_USED_PRECISION:
        record.last_used_at = now
        db.commit()
    return record


def revoke(db: Session, name: str) -> bool:
    """False if there is no live token of that name."""
    record = db.query(PlatformApiToken).filter_by(name=name, revoked_at=None).first()
    if record is None:
        return False
    record.revoked_at = datetime.now(timezone.utc)
    db.flush()
    return True

"""Checking the API key a program sends.

A key says which organization a request is for, so it has to be looked up
before any organization is known. Under the app's database role the
``api_keys`` table shows no rows without one, so the lookup must run on the
owner session; on the app's own, every key was "invalid". The caller then
scopes whatever it reads to the key's organization.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import APIKey, Organization
from app.services.api_key_scopes import has_scope, normalize_scopes
from app.services.auth_utils import hash_api_key

logger = logging.getLogger(__name__)


class APIKeyRefused(Exception):
    """The key can't be used. ``status`` and ``code`` are what to answer."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CheckedKey:
    api_key_id: UUID
    organization_id: UUID
    organization_slug: str
    scopes: list[str]


def check_api_key(owner_db: Session, raw_key: str, required_scope: str) -> CheckedKey:
    """The organization a key is for, or ``APIKeyRefused``.

    ``owner_db`` is an owner (BYPASSRLS) session; see the module docstring.
    Records when the key was last used.
    """
    key = owner_db.query(APIKey).filter(
        APIKey.key_hash == hash_api_key(raw_key),
        APIKey.status == "active",
    ).first()
    if key is None:
        raise APIKeyRefused(401, "UNAUTHORIZED", "Invalid API key")

    # api_keys.expires_at is timestamptz, so the coercion is normally a no-op:
    # a naive value reaching the comparison would raise TypeError.
    if key.expires_at:
        expires_at = key.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < datetime.now(timezone.utc):
            raise APIKeyRefused(401, "UNAUTHORIZED", "API key has expired")

    scopes = normalize_scopes(key.scopes)
    if not has_scope(scopes, required_scope):
        raise APIKeyRefused(403, "FORBIDDEN", f"API key lacks required permission: {required_scope}")

    organization = owner_db.query(Organization).filter(
        Organization.organization_id == key.organization_id,
        Organization.status == "active",
    ).first()
    if organization is None:
        raise APIKeyRefused(403, "FORBIDDEN", "Organization not found or inactive")

    checked = CheckedKey(
        api_key_id=key.api_key_id,
        organization_id=organization.organization_id,
        organization_slug=organization.slug,
        scopes=sorted(scopes),
    )
    try:
        key.last_used_at = datetime.now(timezone.utc)
        owner_db.commit()
    except Exception:
        logger.warning("Could not record the use of API key %s", checked.api_key_id)
        owner_db.rollback()
    return checked

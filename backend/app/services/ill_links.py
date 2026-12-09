"""Interlibrary loan: the addresses of readers' pages.

A reader sees where a request is by a link they are emailed, which has its key
in it. The key is worked out from the request's id and the server's secret, so
nothing need be kept, and nobody else can. It opens that one request, for as
long as who the request is for is remembered.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import IllRequest, Organization
from app.services.oidc_client import derived_key

_PURPOSE = b"interlibrary loan request"


def slug_of(db: Session, org_id: uuid.UUID) -> str:
    return db.query(Organization.slug).filter(Organization.organization_id == org_id).scalar()


def pages(slug: str) -> str:
    """Where a group's readers' pages are."""
    return f"{get_settings().app_base_url.rstrip('/')}/borrow/{quote(slug, safe='')}"


def key_of(request_id: uuid.UUID) -> str:
    made = hmac.new(derived_key(_PURPOSE), request_id.bytes, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(made[:24]).decode()


def is_key(request_id: uuid.UUID, key: str | None) -> bool:
    return hmac.compare_digest(key_of(request_id).encode(), (key or "").encode())


def to_request(slug: str, request: IllRequest) -> str:
    # The key is after a #, which isn't sent to servers, so it isn't in logs.
    return f"{pages(slug)}/requests/{request.request_id}#{key_of(request.request_id)}"

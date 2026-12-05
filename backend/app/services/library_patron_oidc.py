"""Patrons signing in to the public catalog with an outside sign-in service:
OpenID Connect, such as a state's sign-in for its residents.

The library names the service (its ``issuer``, whose discovery document is
at ``{issuer}/.well-known/openid-configuration``), the client id it was
given, and if it has one the client secret (kept encrypted, with a key made
from the server's SECRET_KEY: a new SECRET_KEY means entering the secret
again), and turns it on (models.LibrarySettings ``catalog_oidc_*``). The
service is given the redirect address ``redirect_uri``.

Linking. Who a person is at the service says nothing of which patron they
are, so the service never decides it: a patron signs in another way (an
emailed link, or card number and PIN), then links their account at the
service from their catalog account. The link (models.LibraryPatronIdentity)
holds the service's lasting id for them (``sub``), never their email. From
then on, signing in with the service signs them in as that patron. An
account at the service is linked to one patron, and a patron to one account
there; patrons and staff can unlink it.

The sign-in itself (the authorization code flow, with PKCE, a state and a
nonce):

1. ``start``: where to send the patron at the service, and a short-lived,
   signed flow cookie holding the state, the nonce, the PKCE verifier and
   whether it is to link.
2. The service sends them back to ``redirect_uri`` with a code and the
   state; ``finish`` checks the state against the cookie, swaps the code
   for tokens at the service's token endpoint, and checks the ID token: its
   signature by the service's published keys (RS256, PS256 or ES256 only),
   its issuer, that it is for this client, that it hasn't expired, and the
   nonce. Its ``sub`` is the person.

Signing out of the catalog after signing in with the service also signs
them out of the service, where it offers that (``logout_url``).

The OpenID Connect parts (discovery, the code swap, checking the ID token)
are services/oidc_client.py, shared with staff single sign-on.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import LibraryPatron, LibraryPatronIdentity, LibrarySettings
from app.services import oidc_client
from app.services.oidc_client import OidcRefused as SignInRefused

FLOW_COOKIE = "madrona_library_oidc"
FLOW_TTL = timedelta(minutes=10)
_FLOW_AUDIENCE = "madrona-library-oidc-flow"
_SECRET_PURPOSE = b"madrona-library-oidc-secret"


class ConfigRefused(ValueError):
    """Said to staff: why these settings can't be saved."""


@dataclass(frozen=True)
class Config:
    issuer: str
    client_id: str
    client_secret: str | None
    label: str


def encrypt_secret(secret: str) -> bytes:
    return oidc_client.encrypt_secret(secret, _SECRET_PURPOSE)


def decrypt_secret(token: bytes | None) -> str | None:
    return oidc_client.decrypt_secret(token, _SECRET_PURPOSE)


def check_issuer(issuer: str) -> str:
    try:
        return oidc_client.check_issuer(issuer)
    except oidc_client.IssuerRefused as exc:
        raise ConfigRefused(str(exc)) from None


def config(settings: LibrarySettings | None) -> Config | None:
    """The library's sign-in service, if it is on and has what it needs."""
    if settings is None or not settings.catalog_accounts_enabled or not settings.catalog_oidc_enabled:
        return None
    if not settings.catalog_oidc_issuer or not settings.catalog_oidc_client_id:
        return None
    return Config(
        issuer=settings.catalog_oidc_issuer, client_id=settings.catalog_oidc_client_id,
        client_secret=decrypt_secret(settings.catalog_oidc_client_secret_encrypted),
        label=settings.catalog_oidc_label or "the sign-in service",
    )


def redirect_uri(org_slug: str) -> str:
    from app.config import get_settings

    base = (get_settings().app_base_url or "").rstrip("/")
    return f"{base}/api/discover/{org_slug}/library/patron/oidc/callback"


def _flow_key() -> bytes:
    return oidc_client.derived_key(b"madrona-library-oidc-flow")


def start(cfg: Config, org_id: UUID, org_slug: str, *, link_patron: UUID | None = None) -> tuple[str, str]:
    """Where to send the patron at the service, and the flow cookie's value."""
    begun = oidc_client.begin(cfg.issuer, cfg.client_id, redirect_uri(org_slug))
    now = datetime.now(timezone.utc)
    flow = jwt.encode({
        "aud": _FLOW_AUDIENCE, "org": str(org_id), "state": begun.state, "nonce": begun.nonce,
        "verifier": begun.verifier, "link": str(link_patron) if link_patron else None,
        "iat": now, "exp": now + FLOW_TTL,
    }, _flow_key(), algorithm="HS256")
    return begun.url, flow


@dataclass(frozen=True)
class Signed:
    subject: str
    # To link to this patron, signed in when the flow started; None: sign in.
    link_patron: UUID | None


def finish(cfg: Config, org_id: UUID, org_slug: str, flow_cookie: str | None, state: str | None,
           code: str | None) -> Signed:
    """Check the service's answer and the ID token; who it says the person
    is (SignInRefused otherwise)."""
    import secrets

    if not flow_cookie:
        raise SignInRefused("expired", "No flow cookie")
    try:
        flow = jwt.decode(flow_cookie, _flow_key(), algorithms=["HS256"], audience=_FLOW_AUDIENCE)
    except jwt.PyJWTError:
        raise SignInRefused("expired", "The flow cookie is no good") from None
    if flow.get("org") != str(org_id) or not state or not secrets.compare_digest(str(flow.get("state")), state):
        raise SignInRefused("expired", "The state doesn't match")
    claims = oidc_client.verify(cfg.issuer, cfg.client_id, cfg.client_secret, redirect_uri(org_slug), code,
                                flow["verifier"], flow["nonce"])
    link = flow.get("link")
    return Signed(subject=str(claims["sub"]), link_patron=UUID(link) if link else None)


def patron_for(db: Session, org_id: UUID, issuer: str, subject: str) -> LibraryPatron | None:
    identity = db.query(LibraryPatronIdentity).filter(
        LibraryPatronIdentity.organization_id == org_id, LibraryPatronIdentity.issuer == issuer,
        LibraryPatronIdentity.subject == subject,
    ).first()
    if identity is None:
        return None
    identity.last_used_at = datetime.now(timezone.utc)
    return db.get(LibraryPatron, identity.patron_id)


def identity_of(db: Session, patron: LibraryPatron, issuer: str | None = None) -> LibraryPatronIdentity | None:
    query = db.query(LibraryPatronIdentity).filter(LibraryPatronIdentity.patron_id == patron.patron_id)
    if issuer is not None:
        query = query.filter(LibraryPatronIdentity.issuer == issuer)
    return query.first()


def link(db: Session, patron: LibraryPatron, issuer: str, subject: str) -> LibraryPatronIdentity:
    """Link the patron to their account at the service; not committed."""
    taken = db.query(LibraryPatronIdentity).filter(
        LibraryPatronIdentity.organization_id == patron.organization_id, LibraryPatronIdentity.issuer == issuer,
        LibraryPatronIdentity.subject == subject,
    ).first()
    if taken is not None:
        if taken.patron_id == patron.patron_id:
            return taken
        raise SignInRefused("linked_elsewhere", "That account is linked to another patron")
    if identity_of(db, patron, issuer) is not None:
        raise SignInRefused("already_linked", "The patron is linked to another account there")
    identity = LibraryPatronIdentity(
        organization_id=patron.organization_id, patron_id=patron.patron_id, issuer=issuer, subject=subject,
    )
    try:
        with db.begin_nested():
            db.add(identity)
            db.flush()
    except IntegrityError:
        raise SignInRefused("linked_elsewhere", "Linked at the same moment elsewhere") from None
    return identity


def logout_url(cfg: Config, org_slug: str) -> str | None:
    """Where to send a patron who signed in with the service so that they
    are signed out of it too; None if it doesn't offer that."""
    from app.config import get_settings

    base = (get_settings().app_base_url or "").rstrip("/")
    return oidc_client.end_session_url(cfg.issuer, cfg.client_id, f"{base}/c/{org_slug}/library")

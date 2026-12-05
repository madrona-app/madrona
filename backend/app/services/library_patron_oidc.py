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

Discovery documents are fetched over HTTPS only (HTTP to localhost only in
development) and kept for an hour.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse
from uuid import UUID

import jwt
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import LibraryPatron, LibraryPatronIdentity, LibrarySettings

FLOW_COOKIE = "madrona_library_oidc"
FLOW_TTL = timedelta(minutes=10)
_FLOW_AUDIENCE = "madrona-library-oidc-flow"
ALGORITHMS = ["RS256", "PS256", "ES256"]
LEEWAY_SECONDS = 60
_DISCOVERY_TTL = 3600
_HTTP_TIMEOUT = 10
_discovered: dict[str, tuple[float, dict]] = {}


class SignInRefused(ValueError):
    """Why signing in or linking with the service didn't work, said to the
    patron (``code``) without the details."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


class ConfigRefused(ValueError):
    """Said to staff: why these settings can't be saved."""


@dataclass(frozen=True)
class Config:
    issuer: str
    client_id: str
    client_secret: str | None
    label: str


def _secret_key(purpose: bytes) -> bytes:
    from app.config import get_settings

    return hashlib.sha256(purpose + b"\x00" + get_settings().secret_key.encode()).digest()


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_secret_key(b"madrona-library-oidc-secret")))


def encrypt_secret(secret: str) -> bytes:
    return _fernet().encrypt(secret.encode())


def decrypt_secret(token: bytes | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(bytes(token)).decode()
    except InvalidToken:
        # Encrypted under another SECRET_KEY: the library enters it again.
        return None


def check_issuer(issuer: str) -> str:
    """The issuer as kept: an https URL (http only for localhost while
    developing), no query or fragment, no trailing slash."""
    from app.config import get_settings

    value = (issuer or "").strip().rstrip("/")
    parsed = urlparse(value)
    local = parsed.hostname in ("localhost", "127.0.0.1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local and get_settings().is_development):
        raise ConfigRefused("The sign-in service's address starts with https://.")
    if not parsed.hostname or parsed.query or parsed.fragment or parsed.username:
        raise ConfigRefused("The sign-in service's address is its issuer, like https://login.example.gov/oauth2/default.")
    return value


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


# The service, over HTTP. Tests replace these three.

def _http_get_json(url: str) -> dict:
    import httpx

    r = httpx.get(url, timeout=_HTTP_TIMEOUT, follow_redirects=False, headers={"Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def _http_post_form(url: str, data: dict, auth: tuple[str, str] | None) -> dict:
    import httpx

    r = httpx.post(url, data=data, auth=auth, timeout=_HTTP_TIMEOUT, follow_redirects=False,
                   headers={"Accept": "application/json"})
    if r.status_code >= 400:
        raise SignInRefused("token_refused", f"The token endpoint answered {r.status_code}")
    return r.json()


def _signing_key(jwks_uri: str, token: str):
    return jwt.PyJWKClient(jwks_uri, cache_keys=True, timeout=_HTTP_TIMEOUT).get_signing_key_from_jwt(token).key


def discover(issuer: str) -> dict:
    """The service's discovery document, checked: its issuer is the one
    named, and it has the endpoints a sign-in needs."""
    now = time.monotonic()
    kept = _discovered.get(issuer)
    if kept is not None and now - kept[0] < _DISCOVERY_TTL:
        return kept[1]
    try:
        doc = _http_get_json(f"{issuer}/.well-known/openid-configuration")
    except Exception as exc:  # noqa: BLE001 - any failure: the service can't be reached
        raise SignInRefused("unavailable", f"Discovery failed: {exc}") from None
    if not isinstance(doc, dict) or str(doc.get("issuer", "")).rstrip("/") != issuer:
        raise SignInRefused("unavailable", "The discovery document names another issuer")
    for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not str(doc.get(name, "")).startswith(("https://", "http://localhost", "http://127.0.0.1")):
            raise SignInRefused("unavailable", f"The discovery document has no usable {name}")
    _discovered[issuer] = (now, doc)
    return doc


def _flow_key() -> bytes:
    return _secret_key(b"madrona-library-oidc-flow")


def start(cfg: Config, org_id: UUID, org_slug: str, *, link_patron: UUID | None = None) -> tuple[str, str]:
    """Where to send the patron at the service, and the flow cookie's value."""
    doc = discover(cfg.issuer)
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    now = datetime.now(timezone.utc)
    flow = jwt.encode({
        "aud": _FLOW_AUDIENCE, "org": str(org_id), "state": state, "nonce": nonce, "verifier": verifier,
        "link": str(link_patron) if link_patron else None, "iat": now, "exp": now + FLOW_TTL,
    }, _flow_key(), algorithm="HS256")
    query = urlencode({
        "response_type": "code", "client_id": cfg.client_id, "redirect_uri": redirect_uri(org_slug),
        "scope": "openid", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    return f"{doc['authorization_endpoint']}?{query}", flow


@dataclass(frozen=True)
class Signed:
    subject: str
    # To link to this patron, signed in when the flow started; None: sign in.
    link_patron: UUID | None


def finish(cfg: Config, org_id: UUID, org_slug: str, flow_cookie: str | None, state: str | None,
           code: str | None) -> Signed:
    """Check the service's answer and the ID token; who it says the person
    is (SignInRefused otherwise)."""
    if not flow_cookie:
        raise SignInRefused("expired", "No flow cookie")
    try:
        flow = jwt.decode(flow_cookie, _flow_key(), algorithms=["HS256"], audience=_FLOW_AUDIENCE)
    except jwt.PyJWTError:
        raise SignInRefused("expired", "The flow cookie is no good") from None
    if flow.get("org") != str(org_id) or not state or not secrets.compare_digest(str(flow.get("state")), state):
        raise SignInRefused("expired", "The state doesn't match")
    if not code:
        raise SignInRefused("refused", "No code")
    doc = discover(cfg.issuer)
    data = {
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(org_slug),
        "code_verifier": flow["verifier"], "client_id": cfg.client_id,
    }
    tokens = _http_post_form(doc["token_endpoint"], data, (cfg.client_id, cfg.client_secret) if cfg.client_secret else None)
    id_token = tokens.get("id_token") if isinstance(tokens, dict) else None
    if not id_token:
        raise SignInRefused("refused", "No ID token")
    try:
        header = jwt.get_unverified_header(id_token)
        if header.get("alg") not in ALGORITHMS:
            raise SignInRefused("refused", f"ID token signed with {header.get('alg')}")
        key = _signing_key(doc["jwks_uri"], id_token)
        claims = jwt.decode(
            id_token, key, algorithms=ALGORITHMS, audience=cfg.client_id, issuer=doc["issuer"],
            leeway=LEEWAY_SECONDS, options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except SignInRefused:
        raise
    except Exception as exc:  # noqa: BLE001 - any failure to check the token refuses it
        raise SignInRefused("refused", f"ID token: {exc}") from None
    if not secrets.compare_digest(str(claims.get("nonce", "")), str(flow["nonce"])):
        raise SignInRefused("refused", "The nonce doesn't match")
    audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
    if len(audiences) > 1 and claims.get("azp") != cfg.client_id:
        raise SignInRefused("refused", "The ID token is for another client too")
    subject = str(claims["sub"])
    if not subject or len(subject) > 255:
        raise SignInRefused("refused", "No usable subject")
    link = flow.get("link")
    return Signed(subject=subject, link_patron=UUID(link) if link else None)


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

    try:
        doc = discover(cfg.issuer)
    except SignInRefused:
        return None
    end = doc.get("end_session_endpoint")
    if not end:
        return None
    base = (get_settings().app_base_url or "").rstrip("/")
    return f"{end}?{urlencode({'client_id': cfg.client_id, 'post_logout_redirect_uri': f'{base}/c/{org_slug}/library'})}"

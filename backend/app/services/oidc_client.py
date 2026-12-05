"""OpenID Connect, as a relying party: what patrons signing in to the public
catalog (services/library_patron_oidc.py) and staff signing in to Madrona
(services/staff_sso.py) share.

The authorization code flow, with PKCE (S256), a state and a nonce:

- ``discover``: the service's discovery document at
  ``{issuer}/.well-known/openid-configuration``, fetched over HTTPS only
  (HTTP to localhost only while developing), checked to name the same
  issuer and to have the endpoints a sign-in needs, and kept for an hour.
- ``begin``: the state, nonce and PKCE verifier for one sign-in, and the
  authorization URL to send the person to.
- ``verify``: swap the code (with the verifier, and the client secret if
  there is one, by HTTP basic auth) for tokens at the token endpoint, and
  check the ID token: signed by the service's published keys with RS256,
  PS256 or ES256 only (so never ``none`` or a shared secret), from the
  issuer, for this client (and only it, unless ``azp`` names it), unexpired
  (``LEEWAY_SECONDS``), with the nonce sent. Its claims, ``sub`` above all,
  say who the person is.

Errors are ``OidcRefused`` with a short ``code`` to tell the person, and the
details for the log.

A client secret is kept encrypted (``encrypt_secret``/``decrypt_secret``)
with a key made from the server's SECRET_KEY and the purpose.

The service is reached through ``_http_get_json``, ``_http_post_form`` and
``_signing_key``, which tests replace.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlparse

import jwt
from cryptography.fernet import Fernet, InvalidToken

ALGORITHMS = ["RS256", "PS256", "ES256"]
LEEWAY_SECONDS = 60
_DISCOVERY_TTL = 3600
_HTTP_TIMEOUT = 10
_WELL_KNOWN = "/.well-known/openid-configuration"
_discovered: dict[str, tuple[float, dict]] = {}


class OidcRefused(ValueError):
    """Why signing in with the service didn't work: ``code`` to tell the
    person, the message for the log."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


class IssuerRefused(ValueError):
    """Said to an administrator: why this isn't a usable issuer address."""


def derived_key(purpose: bytes) -> bytes:
    """32 bytes from the server's SECRET_KEY, for one purpose."""
    from app.config import get_settings

    return hashlib.sha256(purpose + b"\x00" + get_settings().secret_key.encode()).digest()


def _fernet(purpose: bytes) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(derived_key(purpose)))


def encrypt_secret(secret: str, purpose: bytes) -> bytes:
    return _fernet(purpose).encrypt(secret.encode())


def decrypt_secret(token: bytes | None, purpose: bytes) -> str | None:
    """The secret, or None if there is none or it was encrypted under another
    SECRET_KEY (then it is entered again)."""
    if not token:
        return None
    try:
        return _fernet(purpose).decrypt(bytes(token)).decode()
    except InvalidToken:
        return None


def check_issuer(issuer: str) -> str:
    """The issuer as kept: an https URL (http only for localhost while
    developing), no query or fragment, no trailing slash; a discovery URL is
    taken back to its issuer."""
    from app.config import get_settings

    value = (issuer or "").strip().removesuffix(_WELL_KNOWN).rstrip("/")
    parsed = urlparse(value)
    local = parsed.hostname in ("localhost", "127.0.0.1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local and get_settings().is_development):
        raise IssuerRefused("The sign-in service's address starts with https://.")
    if not parsed.hostname or parsed.query or parsed.fragment or parsed.username:
        raise IssuerRefused("The sign-in service's address is its issuer, like https://login.example.gov/oauth2/default.")
    return value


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
        raise OidcRefused("token_refused", f"The token endpoint answered {r.status_code}")
    return r.json()


def _signing_key(jwks_uri: str, token: str):
    return jwt.PyJWKClient(jwks_uri, cache_keys=True, timeout=_HTTP_TIMEOUT).get_signing_key_from_jwt(token).key


def forget_discovered() -> None:
    _discovered.clear()


def discover(issuer: str) -> dict:
    """The service's discovery document, checked."""
    now = time.monotonic()
    kept = _discovered.get(issuer)
    if kept is not None and now - kept[0] < _DISCOVERY_TTL:
        return kept[1]
    try:
        doc = _http_get_json(f"{issuer}{_WELL_KNOWN}")
    except Exception as exc:  # noqa: BLE001 - any failure: the service can't be reached
        raise OidcRefused("unavailable", f"Discovery failed: {exc}") from None
    if not isinstance(doc, dict) or str(doc.get("issuer", "")).rstrip("/") != issuer:
        raise OidcRefused("unavailable", "The discovery document names another issuer")
    for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not str(doc.get(name, "")).startswith(("https://", "http://localhost", "http://127.0.0.1")):
            raise OidcRefused("unavailable", f"The discovery document has no usable {name}")
    _discovered[issuer] = (now, doc)
    return doc


@dataclass(frozen=True)
class Begun:
    url: str
    state: str
    nonce: str
    verifier: str


def begin(issuer: str, client_id: str, redirect_uri: str, *, scope: str = "openid",
          extra: dict | None = None) -> Begun:
    """A new sign-in: its state, nonce and PKCE verifier, and where to send
    the person. ``scope``: "openid", or "openid email" where the email is
    needed; ``extra``: more authorization parameters (``prompt``, ``max_age``)."""
    doc = discover(issuer)
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri, "scope": scope,
        "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256",
        **(extra or {}),
    })
    return Begun(url=f"{doc['authorization_endpoint']}?{query}", state=state, nonce=nonce, verifier=verifier)


def verify(issuer: str, client_id: str, client_secret: str | None, redirect_uri: str, code: str | None,
           verifier: str, nonce: str) -> dict:
    """Swap the code for tokens and check the ID token; its claims."""
    if not code:
        raise OidcRefused("refused", "No code")
    doc = discover(issuer)
    data = {
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
        "code_verifier": verifier, "client_id": client_id,
    }
    tokens = _http_post_form(doc["token_endpoint"], data, (client_id, client_secret) if client_secret else None)
    id_token = tokens.get("id_token") if isinstance(tokens, dict) else None
    if not id_token:
        raise OidcRefused("refused", "No ID token")
    try:
        header = jwt.get_unverified_header(id_token)
        if header.get("alg") not in ALGORITHMS:
            raise OidcRefused("refused", f"ID token signed with {header.get('alg')}")
        key = _signing_key(doc["jwks_uri"], id_token)
        claims = jwt.decode(
            id_token, key, algorithms=ALGORITHMS, audience=client_id, issuer=doc["issuer"],
            leeway=LEEWAY_SECONDS, options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except OidcRefused:
        raise
    except Exception as exc:  # noqa: BLE001 - any failure to check the token refuses it
        raise OidcRefused("refused", f"ID token: {exc}") from None
    if not secrets.compare_digest(str(claims.get("nonce", "")), str(nonce)):
        raise OidcRefused("refused", "The nonce doesn't match")
    audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
    if len(audiences) > 1 and claims.get("azp") != client_id:
        raise OidcRefused("refused", "The ID token is for another client too")
    subject = str(claims["sub"])
    if not subject or len(subject) > 255:
        raise OidcRefused("refused", "No usable subject")
    return claims


def end_session_url(issuer: str, client_id: str, after: str) -> str | None:
    """Where to send someone to be signed out of the service too; None if it
    doesn't offer that."""
    try:
        doc = discover(issuer)
    except OidcRefused:
        return None
    end = doc.get("end_session_endpoint")
    if not end:
        return None
    return f"{end}?{urlencode({'client_id': client_id, 'post_logout_redirect_uri': after})}"

"""Staff signing in to Madrona with their organization's single sign-on
service (OpenID Connect).

The organization's administrators name the service (its issuer), the client
id and, if it has one, the client secret it gave them (kept encrypted, never
read back), the name staff know it by, whether staff on the organization's
own email domains must use it (``require_sso``), and one member who may
always sign in with a password (``break_glass_user_id``); and turn it on
(models.SSOConfiguration, provider "oidc"). The service is given the
redirect address ``redirect_uri()``.

The organization's own domains (models.OrganizationDomain) are the ones it
has shown are its own: by publishing a TXT record (``txt_name``,
``txt_value``) that only whoever runs the domain can, or by a platform
administrator saying so. A domain is shown to be one organization's only.
Until then single sign-on treats no email on it as the organization's, so
no organization can claim people at someone else's domain, or keep them
from their passwords.

Who someone is (``finish``):

1. Their account at the service, linked already (models.UserIdentity: the
   service's lasting id for them, ``sub``), is that user.
2. Otherwise, the email the service gives, if it says the email is verified
   and it is on one of the organization's domains, finds the Madrona user
   with that email, and the account is linked to them.
3. Otherwise, if the organization lets the service bring in new people
   (``auto_provision_users``), a user is made with that email and no
   password, and the account is linked.
4. Otherwise, they are refused (``not_invited``).

What they may do is their membership's, as for everyone. A user who is an
active member of the organization is signed in. One who isn't gets no
session and no membership: an access request (models.SSOAccessRequest)
waits for an administrator, who approves it with a role, which makes the
membership, or declines it. So someone new has no access until an
administrator gives it.

Platform administrators always sign in with their password and Madrona's
own second factor, never through an organization's service: their reach is
every organization's, not one's.

Passwords (``password_refused``): with ``require_sso`` on, signing in with a
password is refused for an email on the organization's domains, which are
told to use the service, except the break-glass member's (an outage of the
service doesn't lock everyone out) and platform administrators'. Turning it
on ends such people's password sessions (``end_password_sessions``).

Sessions are Madrona's own (the refresh cookie), marked as signed in with
the service (models.RefreshToken ``sso_organization_id``), with the
service's own checks standing for a second factor (``mfa_method`` "sso").
They last ``SESSION_TTL``, so someone the service stops letting in is out
within the day.
When an action needs a recent check, the person signs in with the service
again (``start`` with ``reauth``, asking it for a fresh sign-in), which
renews it. Signing out also signs them out of the service, where it offers
that (``logout_url``).

The OpenID Connect parts are services/oidc_client.py.
"""

from __future__ import annotations

import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Organization,
    OrganizationDomain,
    OrganizationMembership,
    RefreshToken,
    SSOAccessRequest,
    SSOConfiguration,
    User,
    UserIdentity,
)
from app.services import oidc_client
from app.services.oidc_client import OidcRefused

logger = logging.getLogger(__name__)

FLOW_COOKIE = "madrona_sso_flow"
FLOW_PATH = "/api/auth/sso"
FLOW_TTL = timedelta(minutes=10)
SIGN_IN_PATH = "/sign-in"
SESSION_TTL = timedelta(hours=12)
TXT_LABEL = "_madrona-verification"
_TXT_PREFIX = "madrona-domain-verification="
_FLOW_AUDIENCE = "madrona-staff-sso-flow"
_SECRET_PURPOSE = b"madrona-staff-sso-secret"
_DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


class SSORefused(ValueError):
    """Said to an administrator: why these settings can't be saved."""


def encrypt_secret(secret: str) -> bytes:
    return oidc_client.encrypt_secret(secret, _SECRET_PURPOSE)


def decrypt_secret(token: bytes | None) -> str | None:
    """The client secret; one saved under the storage credentials key (as
    platform administrators once saved it) is read with that."""
    secret = oidc_client.decrypt_secret(token, _SECRET_PURPOSE)
    if secret is not None or not token:
        return secret
    try:
        from cryptography.fernet import Fernet

        from app.services.storage.factory import _get_encryption_key

        return Fernet(_get_encryption_key()).decrypt(bytes(token)).decode()
    except Exception:  # noqa: BLE001 - no such key, or not encrypted with it: none to read
        return None


def domain_of(email: str | None) -> str:
    return (email or "").strip().lower().rpartition("@")[2]


def clean_domain(raw: str | None) -> str:
    """The domain as kept: lower case, without "@", a host name."""
    d = (raw or "").strip().lower().lstrip("@").rstrip(".")
    if not _DOMAIN.match(d):
        raise SSORefused(f"“{raw}” isn't an email domain, like library.example.org.")
    return d


def txt_name(domain: str) -> str:
    """Where the TXT record that shows a domain is the organization's goes."""
    return f"{TXT_LABEL}.{domain}"


def txt_value(token: str) -> str:
    return f"{_TXT_PREFIX}{token}"


def _txt_records(name: str) -> list[str]:
    """The TXT records at a name (none if it has none). Tests replace it."""
    import dns.exception
    import dns.resolver

    try:
        answer = dns.resolver.resolve(name, "TXT", lifetime=5)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except dns.exception.DNSException as exc:
        raise SSORefused("DNS couldn't be asked just now; try again in a minute.") from exc
    return [b"".join(r.strings).decode("utf-8", "replace") for r in answer]


def verified_domains(db: Session, org_id: UUID) -> tuple[str, ...]:
    return tuple(d for (d,) in db.query(OrganizationDomain.domain).filter(
        OrganizationDomain.organization_id == org_id, OrganizationDomain.verified_at.isnot(None),
    ).order_by(OrganizationDomain.domain))


def add_domain(db: Session, org_id: UUID, raw: str) -> OrganizationDomain:
    """A domain the organization says is its own, to show by DNS. Not committed."""
    domain = clean_domain(raw)
    row = db.query(OrganizationDomain).filter(
        OrganizationDomain.organization_id == org_id, OrganizationDomain.domain == domain,
    ).first()
    if row is not None:
        return row
    row = OrganizationDomain(organization_id=org_id, domain=domain, token=secrets.token_urlsafe(24))
    db.add(row)
    db.flush()
    return row


def _owned_elsewhere(db: Session, row: OrganizationDomain) -> bool:
    return db.query(OrganizationDomain.domain_id).filter(
        OrganizationDomain.domain == row.domain, OrganizationDomain.verified_at.isnot(None),
        OrganizationDomain.organization_id != row.organization_id,
    ).first() is not None


def verify_domain(db: Session, row: OrganizationDomain, user_id: UUID | None, *, how: str = "dns") -> None:
    """Show the domain is the organization's: by its TXT record (``how``
    "dns"), or a platform administrator's say (``how`` "platform_admin").
    SSORefused if it isn't shown, or is another organization's. Not committed."""
    if row.verified_at is not None:
        return
    if _owned_elsewhere(db, row):
        raise SSORefused(f"{row.domain} is another organization's.")
    if how == "dns" and txt_value(row.token) not in [t.strip() for t in _txt_records(txt_name(row.domain))]:
        raise SSORefused(
            f"There's no TXT record at {txt_name(row.domain)} saying {txt_value(row.token)} yet. "
            "DNS changes can take a while to show; try again later."
        )
    row.verified_at, row.verified_by, row.verified_how = datetime.now(timezone.utc), user_id, how
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        row.verified_at = row.verified_by = row.verified_how = None
        raise SSORefused(f"{row.domain} is another organization's.") from None


@dataclass(frozen=True)
class Config:
    org_id: UUID
    org_slug: str
    org_name: str
    issuer: str
    client_id: str
    client_secret: str | None
    label: str
    domains: tuple[str, ...]
    auto_provision: bool
    require_sso: bool
    break_glass_user_id: UUID | None


def config_of(row: SSOConfiguration | None, org: Organization | None, domains: tuple[str, ...]) -> Config | None:
    """The organization's single sign-on, if it is on and has what it needs."""
    if row is None or org is None or not row.enabled or row.provider != "oidc":
        return None
    if not row.discovery_url or not row.client_id:
        return None
    try:
        issuer = oidc_client.check_issuer(row.discovery_url)
    except oidc_client.IssuerRefused:
        return None
    return Config(
        org_id=org.organization_id, org_slug=org.slug, org_name=org.name, issuer=issuer, client_id=row.client_id,
        client_secret=decrypt_secret(row.client_secret_encrypted), label=row.label or "single sign-on",
        domains=domains, auto_provision=bool(row.auto_provision_users),
        require_sso=bool(row.require_sso), break_glass_user_id=row.break_glass_user_id,
    )


def config_for_org(db: Session, org_id: UUID) -> Config | None:
    org = db.get(Organization, org_id)
    row = db.query(SSOConfiguration).filter(SSOConfiguration.organization_id == org_id).first()
    if row is None or not row.enabled:
        return None
    return config_of(row, org, verified_domains(db, org_id))


def config_for_slug(db: Session, slug: str) -> Config | None:
    org = db.query(Organization).filter(Organization.slug == slug).first()
    return config_for_org(db, org.organization_id) if org is not None else None


def config_for_email(db: Session, email: str) -> Config | None:
    """The single sign-on of the organization the email's domain is shown to
    be, if it has one on."""
    domain = domain_of(email)
    if not domain:
        return None
    owner = db.query(OrganizationDomain.organization_id).filter(
        OrganizationDomain.domain == domain, OrganizationDomain.verified_at.isnot(None),
    ).first()
    return config_for_org(db, owner[0]) if owner is not None else None


def _is_platform_admin(db: Session, user_id: UUID) -> bool:
    from app.fastapi_app.dependencies.auth import _is_platform_admin as check

    return check(db, user_id)


def _keeps_password(db: Session, cfg: Config, user: User) -> bool:
    """The break-glass member and platform administrators keep their passwords."""
    return user.user_id == cfg.break_glass_user_id or _is_platform_admin(db, user.user_id)


def password_refused(db: Session, email: str) -> Config | None:
    """The single sign-on this email must use instead of a password, or None."""
    cfg = config_for_email(db, email)
    if cfg is None or not cfg.require_sso:
        return None
    user = db.query(User).filter(func.lower(User.email) == email.strip().lower()).first()
    if user is not None and _keeps_password(db, cfg, user):
        return None
    return cfg


def end_password_sessions(db: Session, cfg: Config) -> list[str]:
    """End the sessions not signed in with the service of everyone it now
    keeps to it; the ended sessions' token hashes (for the session cache).
    Not committed."""
    if not cfg.require_sso or not cfg.domains:
        return []
    users = db.query(User).filter(
        func.lower(func.split_part(User.email, "@", 2)).in_(cfg.domains),
    ).all()
    ended: list[str] = []
    now = datetime.now(timezone.utc)
    for user in users:
        if _keeps_password(db, cfg, user):
            continue
        for token in db.query(RefreshToken).filter(
            RefreshToken.user_id == user.user_id, RefreshToken.revoked_at.is_(None),
            (RefreshToken.sso_organization_id.is_(None)) | (RefreshToken.sso_organization_id != cfg.org_id),
        ):
            token.revoked_at = now
            ended.append(token.token_hash)
    return ended


_SETTING_KEYS = ("label", "discovery_url", "client_id", "client_secret", "auto_provision_users", "require_sso",
                 "break_glass_user_id", "enabled")


def apply_settings(db: Session, row: SSOConfiguration, data: dict) -> None:
    """Apply the single sign-on settings ``data`` has (only the keys it
    has; ``client_secret``: None or "" removes it) to an OpenID Connect
    configuration, and check the whole: SSORefused if it isn't usable.
    Not committed."""
    if "label" in data:
        label = (data["label"] or "").strip()
        if len(label) > 60:
            raise SSORefused("The name staff know the service by is 60 characters at most.")
        row.label = label or None
    if "discovery_url" in data:
        try:
            row.discovery_url = oidc_client.check_issuer(data["discovery_url"]) if data["discovery_url"] else None
        except oidc_client.IssuerRefused as exc:
            raise SSORefused(str(exc)) from None
    if "client_id" in data:
        client_id = (data["client_id"] or "").strip()
        if len(client_id) > 255:
            raise SSORefused("The client ID is 255 characters at most.")
        row.client_id = client_id or None
    if "client_secret" in data:
        secret = data["client_secret"] or ""
        row.client_secret_encrypted = encrypt_secret(secret) if secret else None
    for key in ("auto_provision_users", "require_sso", "enabled"):
        if key in data and data[key] is not None:
            setattr(row, key, bool(data[key]))
    if "break_glass_user_id" in data:
        row.break_glass_user_id = data["break_glass_user_id"] or None

    if row.enabled and row.provider == "oidc" and not (row.discovery_url and row.client_id and row.label):
        raise SSORefused("Single sign-on can't be on without the service's address, the client ID and its name.")
    if row.require_sso:
        if row.break_glass_user_id is None:
            raise SSORefused(
                "Requiring single sign-on needs someone who can always sign in with a password, "
                "in case the service is down."
            )
        member = db.query(OrganizationMembership.membership_id).join(
            User, User.user_id == OrganizationMembership.user_id,
        ).filter(
            OrganizationMembership.organization_id == row.organization_id,
            OrganizationMembership.user_id == row.break_glass_user_id,
            OrganizationMembership.status == "active", User.status == "active",
        ).first()
        if member is None:
            raise SSORefused("The person who can always sign in with a password must be an active member.")


def set_verified_domains(db: Session, org_id: UUID, domains: list[str], user_id: UUID | None) -> None:
    """A platform administrator's say: these are the organization's own
    domains (shown without DNS); its other shown domains no longer are.
    SSORefused if one is another organization's. Not committed."""
    wanted = []
    for raw in domains:
        d = clean_domain(raw)
        if d not in wanted:
            wanted.append(d)
    for row in db.query(OrganizationDomain).filter(OrganizationDomain.organization_id == org_id):
        if row.domain not in wanted:
            db.delete(row)
    db.flush()
    for d in wanted:
        verify_domain(db, add_domain(db, org_id, d), user_id, how="platform_admin")


def redirect_uri() -> str:
    from app.config import get_settings

    return f"{(get_settings().app_base_url or '').rstrip('/')}/api/auth/sso/callback"


def safe_return(path: str | None) -> str:
    """Where to go after signing in: a path of this site only."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path[:500]


def _flow_key() -> bytes:
    return oidc_client.derived_key(b"madrona-staff-sso-flow")


def start(cfg: Config, *, return_to: str | None = None, reauth_user: UUID | None = None) -> tuple[str, str]:
    """Where to send the person at the service, and the flow cookie's value.
    ``reauth_user``: someone signed in already, signing in again to renew
    the check for sensitive actions; the service is asked for a fresh sign-in."""
    extra = {"prompt": "login", "max_age": "0"} if reauth_user else None
    begun = oidc_client.begin(cfg.issuer, cfg.client_id, redirect_uri(), scope="openid email", extra=extra)
    now = datetime.now(timezone.utc)
    flow = jwt.encode({
        "aud": _FLOW_AUDIENCE, "org": str(cfg.org_id), "state": begun.state, "nonce": begun.nonce,
        "verifier": begun.verifier, "return": safe_return(return_to),
        "reauth": str(reauth_user) if reauth_user else None, "iat": now, "exp": now + FLOW_TTL,
    }, _flow_key(), algorithm="HS256")
    return begun.url, flow


@dataclass
class Outcome:
    """What a sign-in came to: ``signed_in`` (a session to start),
    ``reauth`` (a session to renew), or ``pending`` (an access request to
    wait on, no session)."""
    kind: str
    user: User
    cfg: Config
    return_to: str


def _flow(flow_cookie: str | None, state: str | None) -> dict:
    if not flow_cookie:
        raise OidcRefused("expired", "No flow cookie")
    try:
        flow = jwt.decode(flow_cookie, _flow_key(), algorithms=["HS256"], audience=_FLOW_AUDIENCE)
    except jwt.PyJWTError:
        raise OidcRefused("expired", "The flow cookie is no good") from None
    if not state or not secrets.compare_digest(str(flow.get("state")), state):
        raise OidcRefused("expired", "The state doesn't match")
    return flow


def flow_return(flow_cookie: str | None) -> str | None:
    """Where a sign-in (good or not) was meant to go: this site's path from
    the flow cookie, if it is one of ours and in date; None for "/"."""
    if not flow_cookie:
        return None
    try:
        flow = jwt.decode(flow_cookie, _flow_key(), algorithms=["HS256"], audience=_FLOW_AUDIENCE)
    except jwt.PyJWTError:
        return None
    path = safe_return(flow.get("return"))
    return None if path == "/" else path


def _verified_email(claims: dict) -> str | None:
    email = claims.get("email")
    verified = claims.get("email_verified")
    if not isinstance(email, str) or not (verified is True or str(verified).lower() == "true"):
        return None
    return email.strip().lower() or None


def finish(db: Session, flow_cookie: str | None, state: str | None, code: str | None) -> Outcome:
    """Check the service's answer and work out who signed in, and to what
    (OidcRefused otherwise). ``db`` is the owner's: no one is signed in yet.
    Not committed."""
    flow = _flow(flow_cookie, state)
    cfg = config_for_org(db, UUID(flow["org"]))
    if cfg is None:
        raise OidcRefused("unavailable", "Single sign-on was turned off meanwhile")
    claims = oidc_client.verify(cfg.issuer, cfg.client_id, cfg.client_secret, redirect_uri(), code,
                                flow["verifier"], flow["nonce"])
    subject = str(claims["sub"])
    now = datetime.now(timezone.utc)

    identity = db.query(UserIdentity).filter(UserIdentity.issuer == cfg.issuer, UserIdentity.subject == subject).first()
    user = db.get(User, identity.user_id) if identity is not None else None
    if user is None:
        email = _verified_email(claims)
        if email is None or domain_of(email) not in cfg.domains:
            raise OidcRefused("not_invited", "No linked account, and no verified email on the organization's domains")
        user = db.query(User).filter(func.lower(User.email) == email).first()
        if user is None:
            if not cfg.auto_provision:
                raise OidcRefused("not_invited", "No user with that email, and new people aren't brought in")
            user = User(email=email, status="active", email_verified_at=now)
            db.add(user)
            db.flush()
            logger.info("Single sign-on for org %s made a user for a new person", cfg.org_id)
        elif db.query(UserIdentity).filter(UserIdentity.user_id == user.user_id,
                                           UserIdentity.issuer == cfg.issuer).first() is not None:
            # This user is linked to another account at the same service.
            raise OidcRefused("linked_elsewhere", "The user is linked to another account at this service")
        identity = UserIdentity(user_id=user.user_id, organization_id=cfg.org_id, issuer=cfg.issuer, subject=subject)
        try:
            with db.begin_nested():
                db.add(identity)
                db.flush()
        except IntegrityError:
            raise OidcRefused("linked_elsewhere", "Linked at the same moment elsewhere") from None
    if user.status in ("invited", "pending"):
        # Invited, and not in yet: their organization's service vouches for
        # the email, as the invitation's link would have.
        user.status = "active"
        user.email_verified_at = user.email_verified_at or now
    if user.status != "active":
        raise OidcRefused("inactive", "The user isn't active")
    if _is_platform_admin(db, user.user_id):
        raise OidcRefused("password_only", "Platform administrators sign in with their password")
    identity.last_used_at = now

    reauth = flow.get("reauth")
    if reauth:
        if str(user.user_id) != reauth:
            raise OidcRefused("other_person", "Signed in again as someone else")
        return Outcome("reauth", user, cfg, flow.get("return") or "/")

    member = db.query(OrganizationMembership).filter(
        OrganizationMembership.organization_id == cfg.org_id, OrganizationMembership.user_id == user.user_id,
        OrganizationMembership.status == "active",
    ).first()
    if member is None:
        open_request = db.query(SSOAccessRequest).filter(
            SSOAccessRequest.organization_id == cfg.org_id, SSOAccessRequest.user_id == user.user_id,
            SSOAccessRequest.decided_at.is_(None),
        ).first()
        if open_request is None:
            try:
                with db.begin_nested():
                    db.add(SSOAccessRequest(organization_id=cfg.org_id, user_id=user.user_id))
                    db.flush()
            except IntegrityError:
                pass  # asked at the same moment elsewhere: one is waiting
        return Outcome("pending", user, cfg, flow.get("return") or "/")
    return Outcome("signed_in", user, cfg, flow.get("return") or "/")


def logout_url(cfg: Config) -> str | None:
    from app.config import get_settings

    return oidc_client.end_session_url(cfg.issuer, cfg.client_id, f"{(get_settings().app_base_url or '').rstrip('/')}{SIGN_IN_PATH}")

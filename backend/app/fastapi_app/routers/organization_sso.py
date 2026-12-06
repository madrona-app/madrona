"""An organization's staff single sign-on, kept by its own administrators
(FastAPI). Rules: services/staff_sso.py.

  GET    /api/organizations/{org_id}/sso                 settings, domains, redirect address
  PUT    /api/organizations/{org_id}/sso                 save the settings
  POST   /api/organizations/{org_id}/sso/check           can the service be reached?
  POST   /api/organizations/{org_id}/sso/domains         a domain to show is the organization's
  POST   /api/organizations/{org_id}/sso/domains/{id}/verify   look for its TXT record
  DELETE /api/organizations/{org_id}/sso/domains/{id}
  GET    /api/organizations/{org_id}/sso/requests        people waiting for access
  POST   /api/organizations/{org_id}/sso/requests/{id}/approve   {role_id}: makes them a member
  POST   /api/organizations/{org_id}/sso/requests/{id}/decline
  GET    /api/organizations/{org_id}/sso/identities      who is linked to an account at the service
  DELETE /api/organizations/{org_id}/sso/identities/{id} unlink, ending their sessions from it

Reading needs ``org.manage_settings``; changing the settings, domains and
links also needs a recent second check (``require_fresh_mfa``). Deciding
access requests makes members, so needs ``org.users.create`` as adding a
user does, and the recent check.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.auth import (
    AuthContext,
    check_permission_for_session,
    require_fresh_mfa,
    require_permission,
)
from app.models import (
    OrganizationDomain,
    OrganizationMembership,
    RefreshToken,
    Role,
    SSOAccessRequest,
    SSOConfiguration,
    User,
    UserIdentity,
)
from app.permissions import Permission
from app.permissions.roles import APP_ONLY_ROLES
from app.services import oidc_client, staff_sso
from app.services.session_cache import invalidate_session_cache

logger = logging.getLogger(__name__)

router = APIRouter(tags=["organizations"])

_BASE = "/api/organizations/{org_id}/sso"


def _refused(message: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": "validation_error", "message": message})


def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"code": "not_found", "message": f"{what} not found"})


def _domain_out(row: OrganizationDomain) -> dict:
    return {
        "domain_id": str(row.domain_id), "domain": row.domain,
        "verified_at": row.verified_at.isoformat() if row.verified_at else None,
        "verified_how": row.verified_how,
        "txt_name": staff_sso.txt_name(row.domain), "txt_value": staff_sso.txt_value(row.token),
    }


def _settings_out(db: Session, org_id: UUID) -> dict:
    row = db.query(SSOConfiguration).filter(SSOConfiguration.organization_id == org_id).first()
    domains = db.query(OrganizationDomain).filter(OrganizationDomain.organization_id == org_id).order_by(
        OrganizationDomain.domain).all()
    waiting = db.query(SSOAccessRequest).filter(
        SSOAccessRequest.organization_id == org_id, SSOAccessRequest.decided_at.is_(None)).count()
    config = None
    if row is not None:
        config = {
            "provider": row.provider,
            "enabled": bool(row.enabled) and row.provider == "oidc",
            "label": row.label, "issuer": row.discovery_url, "client_id": row.client_id,
            "has_client_secret": bool(row.client_secret_encrypted),
            "auto_provision_users": bool(row.auto_provision_users), "require_sso": bool(row.require_sso),
            "break_glass_user_id": str(row.break_glass_user_id) if row.break_glass_user_id else None,
        }
    # Active members, to choose who can always sign in with a password.
    members = db.query(User).join(OrganizationMembership, OrganizationMembership.user_id == User.user_id).filter(
        OrganizationMembership.organization_id == org_id, OrganizationMembership.status == "active",
        User.status == "active",
    ).order_by(User.email).all()
    return {
        "redirect_uri": staff_sso.redirect_uri(), "config": config,
        "domains": [_domain_out(d) for d in domains], "waiting": waiting,
        "members": [_person(u) for u in members],
    }


def _end_password_sessions(db: Session, org_id: UUID) -> int:
    """With single sign-on required, end the password sessions of everyone it
    now keeps to it. Committed."""
    cfg = staff_sso.config_for_org(db, org_id)
    if cfg is None:
        return 0
    ended = staff_sso.end_password_sessions(db, cfg)
    db.commit()
    for token_hash in ended:
        invalidate_session_cache(token_hash)
    if ended:
        logger.info("Single sign-on required for org %s: ended %d password sessions", org_id, len(ended))
    return len(ended)


@router.get(_BASE, summary="Get the organization's single sign-on")
def get_sso(
    org_id: UUID,
    auth: AuthContext = Depends(require_permission(Permission.ORG_MANAGE_SETTINGS)),
    db: Session = Depends(get_db),
):
    return _settings_out(db, org_id)


class SSOSettingsBody(BaseModel):
    enabled: bool = False
    label: str | None = Field(default=None, max_length=60)
    issuer: str | None = Field(default=None, max_length=500)
    client_id: str | None = Field(default=None, max_length=255)
    # Left out: kept as it is. "" or null: removed.
    client_secret: str | None = Field(default=None, max_length=2000)
    auto_provision_users: bool = False
    require_sso: bool = False
    break_glass_user_id: UUID | None = None


@router.put(_BASE, summary="Save the organization's single sign-on")
def save_sso(
    org_id: UUID,
    body: SSOSettingsBody,
    auth: AuthContext = Depends(require_permission(Permission.ORG_MANAGE_SETTINGS)),
    _mfa: AuthContext = Depends(require_fresh_mfa()),
    db: Session = Depends(get_db),
):
    data = body.model_dump(exclude_unset=True)
    changes = {key: value for key, value in data.items() if key not in ("issuer",)}
    if "issuer" in data:
        changes["discovery_url"] = data["issuer"]
    for key in ("enabled", "auto_provision_users", "require_sso"):
        changes.setdefault(key, getattr(body, key))
    row = db.query(SSOConfiguration).filter(SSOConfiguration.organization_id == org_id).first()
    if row is None:
        row = SSOConfiguration(organization_id=org_id, auto_provision_users=False)
        db.add(row)
    row.provider = "oidc"
    try:
        staff_sso.apply_settings(db, row, changes)
    except staff_sso.SSORefused as exc:
        db.rollback()
        raise _refused(str(exc)) from None
    db.commit()
    logger.info("Single sign-on for org %s saved by %s: enabled=%s required=%s",
                org_id, auth.user_id, row.enabled, row.require_sso)
    ended = _end_password_sessions(db, org_id) if row.enabled and row.require_sso else 0
    return {**_settings_out(db, org_id), "sessions_ended": ended}


class CheckBody(BaseModel):
    issuer: str = Field(max_length=500)


@router.post(f"{_BASE}/check", summary="Check the single sign-on service can be reached")
def check_sso(
    org_id: UUID,
    body: CheckBody,
    auth: AuthContext = Depends(require_permission(Permission.ORG_MANAGE_SETTINGS)),
):
    """Fetch the service's discovery document: ``{ok, message}``."""
    try:
        issuer = oidc_client.check_issuer(body.issuer)
        oidc_client.forget_discovered()
        oidc_client.discover(issuer)
    except oidc_client.IssuerRefused as exc:
        return {"ok": False, "message": str(exc)}
    except oidc_client.OidcRefused:
        return {"ok": False, "message": "The service couldn't be reached at that address, or isn't an OpenID Connect service."}
    return {"ok": True, "message": "The service answered."}


class DomainBody(BaseModel):
    domain: str = Field(max_length=253)


@router.post(f"{_BASE}/domains", status_code=201, summary="Add a domain to show is the organization's")
def add_domain(
    org_id: UUID,
    body: DomainBody,
    auth: AuthContext = Depends(require_permission(Permission.ORG_MANAGE_SETTINGS)),
    _mfa: AuthContext = Depends(require_fresh_mfa()),
    db: Session = Depends(get_db),
):
    try:
        row = staff_sso.add_domain(db, org_id, body.domain)
    except staff_sso.SSORefused as exc:
        db.rollback()
        raise _refused(str(exc)) from None
    out = _domain_out(row)
    db.commit()
    return out


def _domain(db: Session, org_id: UUID, domain_id: UUID) -> OrganizationDomain:
    row = db.query(OrganizationDomain).filter(
        OrganizationDomain.domain_id == domain_id, OrganizationDomain.organization_id == org_id).first()
    if row is None:
        raise _not_found("Domain")
    return row


@router.post(f"{_BASE}/domains/{{domain_id}}/verify", summary="Look for the domain's TXT record")
def verify_domain(
    org_id: UUID,
    domain_id: UUID,
    auth: AuthContext = Depends(require_permission(Permission.ORG_MANAGE_SETTINGS)),
    _mfa: AuthContext = Depends(require_fresh_mfa()),
    db: Session = Depends(get_db),
):
    row = _domain(db, org_id, domain_id)
    try:
        staff_sso.verify_domain(db, row, auth.user_id)
    except staff_sso.SSORefused as exc:
        db.rollback()
        raise _refused(str(exc)) from None
    out = _domain_out(row)
    db.commit()
    logger.info("Domain %s shown to be org %s's", row.domain, org_id)
    ended = _end_password_sessions(db, org_id)
    return {**out, "sessions_ended": ended}


@router.delete(f"{_BASE}/domains/{{domain_id}}", summary="Remove a domain")
def delete_domain(
    org_id: UUID,
    domain_id: UUID,
    auth: AuthContext = Depends(require_permission(Permission.ORG_MANAGE_SETTINGS)),
    _mfa: AuthContext = Depends(require_fresh_mfa()),
    db: Session = Depends(get_db),
):
    db.delete(_domain(db, org_id, domain_id))
    db.commit()
    return {"deleted": True}


def _person(user: User | None) -> dict:
    if user is None:
        return {"user_id": None, "email": None, "name": None}
    return {"user_id": str(user.user_id), "email": user.email, "name": user.display_name}


@router.get(f"{_BASE}/requests", summary="People waiting for access")
def list_requests(
    org_id: UUID,
    auth: AuthContext = Depends(require_permission(Permission.ORG_MANAGE_SETTINGS, Permission.ORG_USERS_CREATE)),
    db: Session = Depends(get_db),
):
    rows = db.query(SSOAccessRequest, User).join(User, User.user_id == SSOAccessRequest.user_id).filter(
        SSOAccessRequest.organization_id == org_id, SSOAccessRequest.decided_at.is_(None),
    ).order_by(SSOAccessRequest.requested_at).all()
    roles = db.query(Role).filter(
        (Role.organization_id.is_(None)) | (Role.organization_id == org_id),
        Role.role_key != "platform_admin", Role.role_key.notin_(APP_ONLY_ROLES), Role.is_active.isnot(False),
    ).order_by(Role.display_name).all()
    return {
        "requests": [
            {"request_id": str(r.request_id), "requested_at": r.requested_at.isoformat(), **_person(u)} for r, u in rows
        ],
        # The roles an approval may give.
        "roles": [{"role_id": str(r.role_id), "display_name": r.display_name} for r in roles],
    }


class ApproveBody(BaseModel):
    role_id: UUID


def _open_request(db: Session, org_id: UUID, request_id: UUID) -> SSOAccessRequest:
    row = db.query(SSOAccessRequest).filter(
        SSOAccessRequest.request_id == request_id, SSOAccessRequest.organization_id == org_id,
    ).with_for_update().first()
    if row is None:
        raise _not_found("Request")
    if row.decided_at is not None:
        raise HTTPException(status_code=409, detail={"code": "conflict", "message": "This request was decided already."})
    return row


def _may_add_people(db: Session, auth: AuthContext, org_id: UUID) -> None:
    if not check_permission_for_session(db, auth.user_id, org_id, Permission.ORG_USERS_CREATE):
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "Cannot add people to this organization"})


@router.post(f"{_BASE}/requests/{{request_id}}/approve", summary="Approve: make them a member")
def approve_request(
    org_id: UUID,
    request_id: UUID,
    body: ApproveBody,
    auth: AuthContext = Depends(require_fresh_mfa()),
    db: Session = Depends(get_db),
):
    _may_add_people(db, auth, org_id)
    row = _open_request(db, org_id, request_id)
    role = db.query(Role).filter(Role.role_id == body.role_id).first()
    if (role is None or role.role_key == "platform_admin" or role.role_key in APP_ONLY_ROLES
            or role.organization_id not in (None, org_id) or role.is_active is False):
        raise _refused("That role can't be given here.")
    user = db.get(User, row.user_id)
    if user is None or user.status != "active":
        raise _refused("That person's account isn't active.")
    membership = db.query(OrganizationMembership).filter(
        OrganizationMembership.organization_id == org_id, OrganizationMembership.user_id == row.user_id,
    ).first()
    if membership is not None and membership.status == "active":
        pass  # a member already, made another way meanwhile: the request just closes
    elif membership is not None:
        # Their access was taken away before: approving gives it back, with this role.
        membership.status, membership.role_id = "active", role.role_id
        membership.role = "admin" if role.role_key == "admin" else "member"
    else:
        db.add(OrganizationMembership(
            organization_id=org_id, user_id=row.user_id, role_id=role.role_id,
            role="admin" if role.role_key == "admin" else "member", status="active",
        ))
    row.decided_at, row.decided_by, row.decision, row.role_id = (
        datetime.now(timezone.utc), auth.user_id, "approved", role.role_id)
    db.commit()
    logger.info("Single sign-on access request %s approved by %s", request_id, auth.user_id)
    return {"approved": True}


@router.post(f"{_BASE}/requests/{{request_id}}/decline", summary="Decline")
def decline_request(
    org_id: UUID,
    request_id: UUID,
    auth: AuthContext = Depends(require_fresh_mfa()),
    db: Session = Depends(get_db),
):
    _may_add_people(db, auth, org_id)
    row = _open_request(db, org_id, request_id)
    row.decided_at, row.decided_by, row.decision = datetime.now(timezone.utc), auth.user_id, "declined"
    db.commit()
    return {"declined": True}


@router.get(f"{_BASE}/identities", summary="Who is linked to an account at the service")
def list_identities(
    org_id: UUID,
    auth: AuthContext = Depends(require_permission(Permission.ORG_MANAGE_SETTINGS)),
    db: Session = Depends(get_db),
):
    rows = db.query(UserIdentity, User).join(User, User.user_id == UserIdentity.user_id).filter(
        UserIdentity.organization_id == org_id).order_by(User.email).all()
    return {"identities": [
        {"identity_id": str(i.identity_id), "linked_at": i.linked_at.isoformat(),
         "last_used_at": i.last_used_at.isoformat() if i.last_used_at else None, **_person(u)}
        for i, u in rows
    ]}


@router.delete(f"{_BASE}/identities/{{identity_id}}", summary="Unlink, ending their sessions from the service")
def unlink_identity(
    org_id: UUID,
    identity_id: UUID,
    auth: AuthContext = Depends(require_permission(Permission.ORG_MANAGE_SETTINGS)),
    _mfa: AuthContext = Depends(require_fresh_mfa()),
    db: Session = Depends(get_db),
):
    """The person's account at the service no longer signs them in; it is
    linked again by their verified email next time they use it, if that is
    on the organization's domains."""
    row = db.query(UserIdentity).filter(
        UserIdentity.identity_id == identity_id, UserIdentity.organization_id == org_id).first()
    if row is None:
        raise _not_found("Link")
    now = datetime.now(timezone.utc)
    ended = []
    for token in db.query(RefreshToken).filter(
        RefreshToken.user_id == row.user_id, RefreshToken.sso_organization_id == org_id,
        RefreshToken.revoked_at.is_(None),
    ):
        token.revoked_at = now
        ended.append(token.token_hash)
    db.delete(row)
    db.commit()
    for token_hash in ended:
        invalidate_session_cache(token_hash)
    return {"unlinked": True, "sessions_ended": len(ended)}

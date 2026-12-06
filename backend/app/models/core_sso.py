"""
Core SSO/auth models: SSOConfiguration and related authentication tables.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models._helpers import uuid_pk, timestamp_now, timestamp_updated

__all__ = [
    "OrganizationDomain",
    "SSOAccessRequest",
    "SSOConfiguration",
    "UserIdentity",
]


class SSOConfiguration(Base):
    """
    SSO/SAML configuration for enterprise organizations.

    Supports SAML 2.0 identity provider integration with options for:
    - SAML settings (IdP entity ID, SSO URL, certificate)
    - OIDC settings (for future support)
    - User provisioning settings (auto-provision, default role)

    The email domains it is for are the organization's own, shown by DNS
    (OrganizationDomain).

    Each organization can have at most one SSO configuration (unique constraint on organization_id).
    """

    __tablename__ = "sso_configurations"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.organization_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="saml",
        comment="SSO provider type: 'saml' or 'oidc'"
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # SAML settings
    idp_entity_id: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        comment="Identity Provider Entity ID (e.g., https://idp.example.com/metadata)"
    )
    idp_sso_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        comment="Identity Provider Single Sign-On URL"
    )
    idp_certificate: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="IdP X.509 certificate in PEM format"
    )
    sp_entity_id: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        comment="Service Provider Entity ID (our entity ID for the customer to configure)"
    )

    # OIDC settings (for future)
    client_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # client_secret is Fernet-encrypted at rest, matching OrganizationStorageConfig pattern.
    # Application code must encrypt before writing and decrypt after reading.
    client_secret_encrypted: Mapped[bytes | None] = mapped_column(
        "client_secret_encrypted",
        nullable=True,
        comment="Fernet-encrypted OIDC client secret"
    )
    discovery_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        comment="OIDC Discovery URL (e.g., https://idp.example.com/.well-known/openid-configuration)"
    )

    # User provisioning settings
    auto_provision_users: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        comment="Automatically create user accounts on first SSO login"
    )
    default_app_roles: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="Per-app default roles for auto-provisioned users: {app_key: role_key}"
    )
    # Staff single sign-on (services/staff_sso.py): the name people know the
    # service by; whether staff on the organization's own domains must use
    # it; the one
    # member who may always sign in with a password, so an outage of the
    # service can't lock everyone out.
    label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    require_sso: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    break_glass_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True,
    )

    created_at: Mapped[datetime] = timestamp_now()
    updated_at: Mapped[datetime] = timestamp_updated()

    # Relationships
    organization: Mapped["Organization"] = relationship(back_populates="sso_config")

    __table_args__ = (
        Index("ix_sso_configurations_organization_id", "organization_id"),
        CheckConstraint(
            "provider IN ('saml', 'oidc')",
            name="check_sso_provider",
        ),
    )


class UserIdentity(Base):
    """A person's account at an organization's single sign-on service, linked
    to their Madrona user (services/staff_sso.py): the service's lasting id
    for them (``subject``, its ``sub``), never their email. One user for an
    account; one account at a service for a user.
    """

    __tablename__ = "user_identities"

    identity_id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False,
    )
    # The organization whose service it is.
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
    )
    issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    linked_at: Mapped[datetime] = timestamp_now()
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("uq_user_identities_subject", "issuer", "subject", unique=True),
        Index("uq_user_identities_user", "user_id", "issuer", unique=True),
        Index("ix_user_identities_org", "organization_id"),
    )


class SSOAccessRequest(Base):
    """Someone who signed in with an organization's single sign-on service
    but isn't one of its members: they get no access, and no membership,
    until an administrator approves them with a role (or declines). One open
    request for a person at an organization."""

    __tablename__ = "sso_access_requests"

    request_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False,
    )
    requested_at: Mapped[datetime] = timestamp_now()
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True,
    )
    # approved or declined, once decided.
    decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    role_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.role_id", ondelete="SET NULL"), nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "(decided_at IS NULL AND decision IS NULL) OR (decided_at IS NOT NULL AND decision IN ('approved', 'declined'))",
            name="check_sso_access_requests_decision",
        ),
        Index("uq_sso_access_requests_open", "organization_id", "user_id", unique=True,
              postgresql_where=text("decided_at IS NULL")),
        Index("ix_sso_access_requests_org", "organization_id", "requested_at"),
    )


class OrganizationDomain(Base):
    """An email domain an organization says is its own, and, once shown,
    is (services/staff_sso.py). It is shown by DNS: a TXT record holding
    ``token`` at a name under the domain, which only whoever runs the
    domain can publish; or a platform administrator says so. Only then does
    single sign-on treat emails on it as the organization's: finding its
    people by email, and keeping them to the service. A domain is shown to
    be one organization's only (``uq_organization_domains_verified``).
    """

    __tablename__ = "organization_domains"

    domain_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False,
    )
    domain: Mapped[str] = mapped_column(String(253), nullable=False)
    token: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = timestamp_now()
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True,
    )
    # dns, or platform_admin, once verified.
    verified_how: Mapped[str | None] = mapped_column(String(20), nullable=True)

    __table_args__ = (
        CheckConstraint("domain = lower(domain)", name="check_organization_domains_lower"),
        CheckConstraint(
            "(verified_at IS NULL AND verified_how IS NULL) OR "
            "(verified_at IS NOT NULL AND verified_how IN ('dns', 'platform_admin'))",
            name="check_organization_domains_verified",
        ),
        Index("uq_organization_domains_org", "organization_id", "domain", unique=True),
        Index("uq_organization_domains_verified", "domain", unique=True,
              postgresql_where=text("verified_at IS NOT NULL")),
    )

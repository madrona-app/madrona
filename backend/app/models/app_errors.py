"""Madrona's own error log (services/error_log.py).

One row per error: in the API, in a worker's task, or reported by a browser.
It stays in this database: nothing about an error is sent anywhere except
an alert email that names the kind of error and where it happened, never
its values. Rows are deleted after ERROR_LOG_RETENTION_DAYS.

Platform-level, read by platform admins (require_platform_admin), so there
is no row-level security: the organization a row names is where it
happened, not who may read it.
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._helpers import uuid_pk

__all__ = ["AppError", "APP_ERROR_SOURCES"]

APP_ERROR_SOURCES = ("api", "worker", "browser")


class AppError(Base):
    __tablename__ = "app_errors"

    id: Mapped[uuid.UUID] = uuid_pk()
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Where it came from: api, worker or browser.
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    # The error's type (ValueError, TypeError ...).
    kind: Mapped[str] = mapped_column(String(120), nullable=False)
    # Where in the code: "app/services/x.py:12 in lend" (the browser: a script frame).
    location: Mapped[str | None] = mapped_column(String(300))
    # The route template (/api/library/patrons/{patron_id}), the task's name,
    # or the browser page's path with its ids replaced.
    route: Mapped[str | None] = mapped_column(String(300))
    method: Mapped[str | None] = mapped_column(String(10))
    # The message and stack as raised. They may hold patron data, which is
    # why they stay here and are deleted on schedule.
    message: Mapped[str | None] = mapped_column(Text)
    stack: Mapped[str | None] = mapped_column(Text)
    release: Mapped[str | None] = mapped_column(String(80))
    request_id: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL")
    )
    # The same bug, wherever and whenever: source, kind, file and function, route.
    fingerprint: Mapped[str] = mapped_column(String(32), nullable=False)
    # Whether this occurrence was emailed (at most one per fingerprint an hour).
    alerted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"), default=False)

    __table_args__ = (
        CheckConstraint("source IN ('api', 'worker', 'browser')", name="check_app_errors_source"),
        Index("ix_app_errors_occurred_at", "occurred_at"),
        Index("ix_app_errors_fingerprint_occurred_at", "fingerprint", "occurred_at"),
        Index("ix_app_errors_organization_id", "organization_id"),
    )

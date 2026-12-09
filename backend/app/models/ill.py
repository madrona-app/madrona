"""Interlibrary loan: the libraries that lend to each other.

The organization runs interlibrary loan for a group of libraries (a state, a
consortium, a library with branches). ``IllLibrary`` is the directory of
them: who each is, how to reach it, what it lends, when it is closed
(``IllClosure``) and which connection its catalog is searched by
(connectors/core/library_system.py). Libraries that share one library system
share its connection, and are told apart by the codes the system marks their
copies with (``branch_codes``).

A library ``outside`` the group is in the directory too, so that loans to and
from it are kept like any other. It has nobody here: the library that borrows
from it, or lends to it, says what it has done; unless it is reached through a
system that says for itself (``system_id``: connectors/core/ill_system.py).

``IllLibraryStaff`` says which of the organization's people work for which
library: they act for it and no other, and its managers keep its entry.
Everything is the organization's, and lives in the Library app's ``library`` schema.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, SmallInteger, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models._helpers import JSONType, timestamp_now, uuid_fk, uuid_fk_nullable, uuid_pk

__all__ = ["ILL_LIBRARY_KINDS", "ILL_WEEKDAYS", "IllLibrary", "IllClosure", "IllLibraryStaff"]

SCHEMA = "library"

ILL_LIBRARY_KINDS = ("public", "school", "academic", "special", "other")
ILL_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _org_fk() -> Mapped[uuid.UUID]:
    return uuid_fk("organizations.organization_id")


def _library_fk() -> Mapped[uuid.UUID]:
    return uuid_fk("library.ill_libraries.library_id")


def _user_fk(name: str) -> Mapped[uuid.UUID | None]:
    return mapped_column(name, UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)


class IllLibrary(Base):
    """A library that lends to the others, borrows from them, or both."""

    __tablename__ = "ill_libraries"

    library_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # What the group calls it for short: on lists, labels and book straps.
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="public", server_default="public")
    # Its catalog. None, or a connection that is off: its copies aren't found,
    # though it may still borrow.
    connector_instance_id: Mapped[uuid.UUID | None] = uuid_fk_nullable(
        "flow.connector_instances.connector_instance_id")
    # The codes its copies are marked with there. None: the catalog is its alone.
    branch_codes: Mapped[list] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))

    # Not one of the group: asked after those that are, and by staff only.
    outside: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # The interlibrary loan system it is reached through. None: by hand.
    system_id: Mapped[uuid.UUID | None] = uuid_fk_nullable("flow.connector_instances.connector_instance_id")
    # What other systems know it by: ISIL:US-MB.
    symbol: Mapped[str | None] = mapped_column(String(100), nullable=True)

    lends: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    borrows: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    # Off: it has left the group. Its past loans keep its name.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))

    contact_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    street: Mapped[str | None] = mapped_column(String(300), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str | None] = mapped_column(String(60), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # How loans reach it: a courier's stop, a mailing address if it differs.
    courier_stop: Mapped[str | None] = mapped_column(String(60), nullable=True)
    delivery_note: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # When it is open: {"mon": "10-6", ...}. A day left out is one it closes.
    # Empty: not said, and taken to be open every day but at weekends.
    hours: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict, server_default=text("'{}'"))
    # What it lends and on what terms, for people to read.
    lending_policy: Mapped[str | None] = mapped_column(Text, nullable=True)
    # How long it lends for. None: as the group does.
    loan_days: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # How often what it lends can be renewed, and for how long each time.
    # None: as the group says.
    max_renewals: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    renewal_days: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # With this many requests to see to, it is asked after the others. None:
    # however many it has.
    lend_at_once: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # Formats it doesn't lend (services/ill_search.py FORMATS).
    formats_not_lent: Mapped[list] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    # Whether it is emailed about its requests: each time, once a day, or never.
    notify: Mapped[str] = mapped_column(String(10), nullable=False, default="each", server_default="each")
    # The last day it was.
    notified_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Whether its readers may ask for things themselves (IllSettings has what
    # that means), and are emailed about them. None: as the group does.
    reader_requests: Mapped[str | None] = mapped_column(String(10), nullable=True)
    email_readers: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # How many things each may ask for at once. None: as the group says.
    reader_limit: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # For the people who run interlibrary loan; the libraries don't see it.
    admin_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    closures: Mapped[list["IllClosure"]] = relationship(
        back_populates="library", cascade="all, delete-orphan", passive_deletes=True, order_by="IllClosure.starts_on")
    staff: Mapped[list["IllLibraryStaff"]] = relationship(
        back_populates="library", cascade="all, delete-orphan", passive_deletes=True)

    __table_args__ = (
        CheckConstraint("btrim(name) <> ''", name="check_ill_libraries_name"),
        CheckConstraint("btrim(code) <> ''", name="check_ill_libraries_code"),
        CheckConstraint("kind IN ('public', 'school', 'academic', 'special', 'other')", name="check_ill_libraries_kind"),
        CheckConstraint("loan_days IS NULL OR loan_days BETWEEN 1 AND 365", name="check_ill_libraries_loan_days"),
        CheckConstraint("max_renewals IS NULL OR max_renewals BETWEEN 0 AND 20", name="check_ill_libraries_max_renewals"),
        CheckConstraint("renewal_days IS NULL OR renewal_days BETWEEN 1 AND 365", name="check_ill_libraries_renewal_days"),
        CheckConstraint("lend_at_once IS NULL OR lend_at_once BETWEEN 1 AND 500", name="check_ill_libraries_lend_at_once"),
        CheckConstraint("reader_limit IS NULL OR reader_limit BETWEEN 1 AND 100", name="check_ill_libraries_reader_limit"),
        CheckConstraint("notify IN ('each', 'daily', 'never')", name="check_ill_libraries_notify"),
        CheckConstraint("reader_requests IS NULL OR reader_requests IN ('off', 'review', 'direct')",
                        name="check_ill_libraries_reader_requests"),
        Index("uq_ill_libraries_org_code", "organization_id", text("lower(code)"), unique=True),
        Index("uq_ill_libraries_org_name", "organization_id", text("lower(name)"), unique=True),
        Index("uq_ill_libraries_org_symbol", "organization_id", text("lower(symbol)"), unique=True),
        Index("ix_ill_libraries_connection", "connector_instance_id"),
        Index("ix_ill_libraries_system", "system_id"),
        {"schema": SCHEMA},
    )


class IllClosure(Base):
    """Days a library is closed and isn't asked to lend: or, with no library,
    days they all are."""

    __tablename__ = "ill_closures"

    closure_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    library_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("library.ill_libraries.library_id", ondelete="CASCADE"), nullable=True)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    # The last day it is closed.
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")

    library: Mapped[IllLibrary | None] = relationship(back_populates="closures")

    __table_args__ = (
        CheckConstraint("ends_on >= starts_on", name="check_ill_closures_dates"),
        Index("ix_ill_closures_org_ends", "organization_id", "ends_on"),
        Index("ix_ill_closures_library", "library_id"),
        {"schema": SCHEMA},
    )


class IllLibraryStaff(Base):
    """Someone who handles a library's loans. Its managers also keep its entry
    in the directory and its closures."""

    __tablename__ = "ill_library_staff"

    staff_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    library_id: Mapped[uuid.UUID] = _library_fk()
    user_id: Mapped[uuid.UUID] = uuid_fk("users.user_id")
    is_manager: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = timestamp_now()

    library: Mapped[IllLibrary] = relationship(back_populates="staff")

    __table_args__ = (
        UniqueConstraint("library_id", "user_id", name="uq_ill_library_staff"),
        Index("ix_ill_library_staff_org_user", "organization_id", "user_id"),
        {"schema": SCHEMA},
    )

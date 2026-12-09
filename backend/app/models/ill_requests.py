"""Interlibrary loan: one library's request to borrow from another,
and what became of it.

``IllRequest`` is what is wanted, which library wants it (and for whom), and
how far it has got:

  review     a reader asked; their library hasn't passed it on yet
  asking     a library is being asked (or the next to ask is closed)
  unfilled   none of those asked could; its library decides what next
  sending    one said it will send it
  shipped    it is on its way to the library that asked
  received   it is there
  returned   it is on its way back
  done       it is back
  cancelled  it isn't wanted any more
  lost       it went missing

``IllAttempt`` is each library to ask, in order, and what it said
(services/ill_routing.py puts them in order, services/ill_requests.py asks
them). ``IllEvent`` is everything that was done to a request, and by whom;
``IllMessage`` what the two libraries wrote each other about it.
``IllLenderPreference`` is whom a library would rather ask first, or not at
all, and ``IllSettings`` what is the same for every library.

A request to or from a library outside the group may be passed to the system
that library is reached through: ``outside_*`` is what is known of it there,
and ``IllSystemMessage`` each thing that system is told
(services/ill_outside.py).

Who it is for (``patron_*``) is for the borrowing library's eyes only, and is
forgotten some days after the loan is over.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, SmallInteger, String, Text, UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models._helpers import JSONType, timestamp_now, uuid_fk, uuid_pk
from app.models.ill import SCHEMA, IllLibrary, _library_fk, _org_fk, _user_fk

__all__ = [
    "ILL_ATTEMPT_STATUSES", "ILL_CLOSED", "ILL_REFUSALS", "ILL_STATUSES", "IllAttempt", "IllEvent", "IllLenderPreference",
    "IllMessage", "IllRequest", "IllSettings", "IllSystemMessage",
]

ILL_STATUSES = (
    "review", "asking", "unfilled", "sending", "shipped", "received", "returned", "done", "cancelled", "lost",
)
# Those nothing more is expected of.
ILL_CLOSED = ("done", "cancelled", "lost")
ILL_ATTEMPT_STATUSES = ("queued", "asked", "yes", "no", "expired", "withdrawn")
# Why a library can't lend something.
ILL_REFUSALS = ("not_on_shelf", "in_use", "not_lent", "not_owned", "poor_condition", "on_order", "closed", "other")


def _when() -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True), nullable=True)


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class IllRequest(Base):
    """A library's request to borrow something."""

    __tablename__ = "ill_requests"

    request_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    # What people call it, and what the barcode on its strap says.
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    # The library that wants it. A library with requests isn't deleted (but
    # deleting the organization deletes them all: so not ON DELETE RESTRICT).
    borrower_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("library.ill_libraries.library_id"), nullable=False)
    # The library being asked, or that is lending it.
    lender_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("library.ill_libraries.library_id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)

    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    author: Mapped[str | None] = mapped_column(String(500), nullable=True)
    format: Mapped[str] = mapped_column(String(20), nullable=False, default="book", server_default="book")
    publisher: Mapped[str | None] = mapped_column(String(500), nullable=True)
    year: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    edition: Mapped[str | None] = mapped_column(String(300), nullable=True)
    isbns: Mapped[list] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    oclc: Mapped[str | None] = mapped_column(String(40), nullable=True)
    lccn: Mapped[str | None] = mapped_column(String(40), nullable=True)

    # Who it is for; the lending library isn't told.
    patron_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    patron_barcode: Mapped[str | None] = mapped_column(String(80), nullable=True)
    patron_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    patron_phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    placed_by: Mapped[str] = mapped_column(String(10), nullable=False, default="staff", server_default="staff")
    # Placed by its reader, whose card and PIN their library's system knew.
    reader_checked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # When its reader was last reminded to bring it back.
    reader_reminded_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    needed_by: Mapped[date | None] = mapped_column(Date, nullable=True)
    # To the libraries asked.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The borrowing library's own.
    staff_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    item_barcode: Mapped[str | None] = mapped_column(String(80), nullable=True)
    call_number: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Whether more time was asked for: asked, yes or no.
    renewal: Mapped[str | None] = mapped_column(String(10), nullable=True)
    renewals: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))
    # When its reader collected it.
    collected_at: Mapped[datetime | None] = _when()
    shipped_at: Mapped[datetime | None] = _when()
    received_at: Mapped[datetime | None] = _when()
    returned_at: Mapped[datetime | None] = _when()
    closed_at: Mapped[datetime | None] = _when()
    # In the system of the library outside the group that is asked for it, or
    # asks for it: what it is called there, how it is getting on, in that
    # system's words, and the symbol this group's library goes by there.
    outside_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    outside_status: Mapped[str | None] = mapped_column(String(100), nullable=True)
    outside_as: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # When each library last read the messages about it.
    borrower_read_at: Mapped[datetime | None] = _when()
    lender_read_at: Mapped[datetime | None] = _when()

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()

    borrower: Mapped[IllLibrary] = relationship(foreign_keys=[borrower_id])
    lender: Mapped[IllLibrary | None] = relationship(foreign_keys=[lender_id])
    attempts: Mapped[list["IllAttempt"]] = relationship(
        back_populates="request", cascade="all, delete-orphan", passive_deletes=True, order_by="IllAttempt.position")

    __table_args__ = (
        UniqueConstraint("organization_id", "number", name="uq_ill_requests_org_number"),
        CheckConstraint(_one_of("status", ILL_STATUSES), name="check_ill_requests_status"),
        CheckConstraint("btrim(title) <> ''", name="check_ill_requests_title"),
        CheckConstraint("placed_by IN ('staff', 'patron')", name="check_ill_requests_placed_by"),
        CheckConstraint("renewal IS NULL OR renewal IN ('asked', 'yes', 'no')", name="check_ill_requests_renewal"),
        CheckConstraint("lender_id IS NULL OR lender_id <> borrower_id", name="check_ill_requests_lender"),
        Index("ix_ill_requests_org_status", "organization_id", "status"),
        Index("ix_ill_requests_borrower", "borrower_id", "status"),
        Index("ix_ill_requests_lender", "lender_id", "status"),
        Index("ix_ill_requests_org_created", "organization_id", "created_at"),
        Index("ix_ill_requests_outside", "borrower_id", "outside_id", postgresql_where=text("outside_id IS NOT NULL")),
        {"schema": SCHEMA},
    )


class IllAttempt(Base):
    """A library to ask for a request, in its turn: queued, asked (until
    ``respond_by``), then yes, no, expired (it didn't say) or withdrawn (it
    wasn't asked after all, or the request was cancelled)."""

    __tablename__ = "ill_attempts"

    attempt_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    request_id: Mapped[uuid.UUID] = uuid_fk("library.ill_requests.request_id")
    library_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("library.ill_libraries.library_id"), nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="queued", server_default="queued")
    call_number: Mapped[str | None] = mapped_column(String(200), nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    asked_at: Mapped[datetime | None] = _when()
    respond_by: Mapped[date | None] = mapped_column(Date, nullable=True)
    answered_at: Mapped[datetime | None] = _when()
    reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    request: Mapped[IllRequest] = relationship(back_populates="attempts")
    library: Mapped[IllLibrary] = relationship()

    __table_args__ = (
        UniqueConstraint("request_id", "library_id", name="uq_ill_attempts_library"),
        CheckConstraint(_one_of("status", ILL_ATTEMPT_STATUSES), name="check_ill_attempts_status"),
        CheckConstraint(f"reason IS NULL OR {_one_of('reason', ILL_REFUSALS)}", name="check_ill_attempts_reason"),
        Index("uq_ill_attempts_asked", "request_id", unique=True, postgresql_where=text("status = 'asked'")),
        Index("ix_ill_attempts_library", "library_id", "asked_at"),
        Index("ix_ill_attempts_due", "respond_by", postgresql_where=text("status = 'asked'")),
        {"schema": SCHEMA},
    )


class IllEvent(Base):
    """Something done to a request."""

    __tablename__ = "ill_events"

    event_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    request_id: Mapped[uuid.UUID] = uuid_fk("library.ill_requests.request_id")
    at: Mapped[datetime] = timestamp_now()
    # None: the system did it.
    user_id: Mapped[uuid.UUID | None] = _user_fk("user_id")
    # The library it was done for, or that was asked.
    library_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("library.ill_libraries.library_id", ondelete="SET NULL"), nullable=True)
    what: Mapped[str] = mapped_column(String(30), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    detail: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict, server_default=text("'{}'"))

    __table_args__ = (
        Index("ix_ill_events_request", "request_id", "at"),
        Index("ix_ill_events_org_at", "organization_id", "at"),
        {"schema": SCHEMA},
    )


class IllMessage(Base):
    """What one of a request's two libraries wrote the other."""

    __tablename__ = "ill_messages"

    message_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    request_id: Mapped[uuid.UUID] = uuid_fk("library.ill_requests.request_id")
    # Who wrote it: None, those who run interlibrary loan.
    library_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("library.ill_libraries.library_id", ondelete="SET NULL"), nullable=True)
    # The library it was to borrow from, then: another, asked later, doesn't see it.
    lender_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("library.ill_libraries.library_id", ondelete="SET NULL"), nullable=True)
    user_id: Mapped[uuid.UUID | None] = _user_fk("user_id")
    at: Mapped[datetime] = timestamp_now()
    body: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("btrim(body) <> ''", name="check_ill_messages_body"),
        Index("ix_ill_messages_request", "request_id", "at"),
        {"schema": SCHEMA},
    )


class IllSystemMessage(Base):
    """Something the system a library outside the group is reached through is
    to be told about a request: waiting, until it has been (sent), won't
    listen (failed), or someone has told that library some other way (dropped)."""

    __tablename__ = "ill_system_messages"

    message_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    request_id: Mapped[uuid.UUID] = uuid_fk("library.ill_requests.request_id")
    connector_instance_id: Mapped[uuid.UUID] = uuid_fk("flow.connector_instances.connector_instance_id")
    library_id: Mapped[uuid.UUID] = _library_fk()
    what: Mapped[str] = mapped_column(String(30), nullable=False)
    # Just as it is sent.
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="waiting", server_default="waiting")
    created_at: Mapped[datetime] = timestamp_now()
    tries: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))
    next_try_at: Mapped[datetime] = timestamp_now()
    sent_at: Mapped[datetime | None] = _when()
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('waiting', 'sent', 'failed', 'dropped')", name="check_ill_system_messages_status"),
        Index("ix_ill_system_messages_request", "request_id", "created_at"),
        Index("ix_ill_system_messages_waiting", "organization_id", "next_try_at",
              postgresql_where=text("status = 'waiting'")),
        {"schema": SCHEMA},
    )


class IllLenderPreference(Base):
    """A library another would rather ask first (in order of ``rank``), or
    not ask at all."""

    __tablename__ = "ill_lender_preferences"

    preference_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    library_id: Mapped[uuid.UUID] = _library_fk()
    lender_id: Mapped[uuid.UUID] = _library_fk()
    preference: Mapped[str] = mapped_column(String(10), nullable=False)
    rank: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))

    __table_args__ = (
        UniqueConstraint("library_id", "lender_id", name="uq_ill_lender_preferences"),
        CheckConstraint("preference IN ('preferred', 'blocked')", name="check_ill_lender_preferences_preference"),
        CheckConstraint("library_id <> lender_id", name="check_ill_lender_preferences_other"),
        {"schema": SCHEMA},
    )


class IllSettings(Base):
    """What is the same for every library."""

    __tablename__ = "ill_settings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE"), primary_key=True)
    # How many days it is open a library has to answer.
    respond_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=3, server_default=text("3"))
    # How many days a library outside the group has.
    outside_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=10, server_default=text("10"))
    # How long a loan is, if the lending library doesn't say, and how much
    # longer each time it is renewed.
    loan_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=28, server_default=text("28"))
    renewal_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=14, server_default=text("14"))
    max_renewals: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1, server_default=text("1"))
    # How many libraries a request is sent to before its library is told
    # that none could.
    max_lenders: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=10, server_default=text("10"))
    # Whether libraries that have been asked for little are asked first.
    spread_requests: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    # Whether a search shows each year's edition of something by itself, or
    # the same title, author and format as one.
    editions_apart: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # How long after a loan is over who it was for is kept.
    forget_patron_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=30, server_default=text("30"))
    # Whether there are pages where readers search, ask for things and see
    # where they are, without signing in as staff.
    reader_pages: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # Whether readers may ask for things there: no (off); yes, for their
    # library's staff to send on (review); or yes, and other libraries are
    # asked at once, if their own library's system knows their card (direct).
    reader_requests: Mapped[str] = mapped_column(String(10), nullable=False, default="review", server_default="review")
    # How many things a reader may be waiting for, or have, at once.
    reader_limit: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=10, server_default=text("10"))
    # What they are told there.
    reader_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Whether they are emailed: that something has come, and when it is due.
    email_readers: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    # The next request's number.
    next_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint("respond_days BETWEEN 1 AND 30", name="check_ill_settings_respond_days"),
        CheckConstraint("outside_days BETWEEN 1 AND 30", name="check_ill_settings_outside_days"),
        CheckConstraint("loan_days BETWEEN 1 AND 365", name="check_ill_settings_loan_days"),
        CheckConstraint("renewal_days BETWEEN 1 AND 365", name="check_ill_settings_renewal_days"),
        CheckConstraint("max_renewals BETWEEN 0 AND 20", name="check_ill_settings_max_renewals"),
        CheckConstraint("max_lenders BETWEEN 1 AND 50", name="check_ill_settings_max_lenders"),
        CheckConstraint("forget_patron_days BETWEEN 0 AND 3650", name="check_ill_settings_forget_patron_days"),
        CheckConstraint("reader_requests IN ('off', 'review', 'direct')", name="check_ill_settings_reader_requests"),
        CheckConstraint("reader_limit BETWEEN 1 AND 100", name="check_ill_settings_reader_limit"),
        {"schema": SCHEMA},
    )

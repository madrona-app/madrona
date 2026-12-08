"""Interlibrary loan, in Bridge: the shared catalog.

A library system's catalog may be copied here, so that a search needn't wait
for it and still finds what it has when it can't be reached
(connectors/core/library_system.py ``harvest``, services/ill_harvest.py).

``IllRecord`` is one record of one catalog: as much of it as searching and
showing it need (services/ill_shared.py). Whether its copies are in is never
taken from here: the library's own system is asked.

``IllHarvest`` is how the copying of each catalog is getting on, and whether
its connection worked when last tried. ``IllHarvestFile`` is a file of records
waiting to be read.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, LargeBinary, SmallInteger, String, Text,
    UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._helpers import JSONType, timestamp_now, uuid_fk, uuid_pk
from app.models.ill import SCHEMA, _org_fk, _user_fk

__all__ = ["IllHarvest", "IllHarvestFile", "IllRecord"]


def _connection_fk() -> Mapped[uuid.UUID]:
    return uuid_fk("flow.connector_instances.connector_instance_id")


def _when() -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True), nullable=True)


class IllHarvest(Base):
    """How one library system's connection is getting on."""

    __tablename__ = "ill_harvests"

    connector_instance_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("flow.connector_instances.connector_instance_id", ondelete="CASCADE"),
        primary_key=True)
    organization_id: Mapped[uuid.UUID] = _org_fk()

    # off: it isn't to be copied. waiting: it is to be, as soon as may be.
    # running: it is being. done and failed: it was, or couldn't be.
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="off", server_default="off")
    message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # How many times running it couldn't be.
    failures: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))
    # When it is next to be copied. None: when a file comes.
    next_at: Mapped[datetime | None] = _when()
    # Something is copying it, until then if it isn't heard from.
    busy_until: Mapped[datetime | None] = _when()
    started_at: Mapped[datetime | None] = _when()
    finished_at: Mapped[datetime | None] = _when()
    # The last time it was copied to the end. None: it isn't searched yet.
    succeeded_at: Mapped[datetime | None] = _when()
    # How many records have been read this time, and of them how many weren't
    # something to lend.
    read: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    left_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    # How many are in the shared catalog, and of them how many don't say what
    # copies there are.
    records: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    without_copies: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))

    # Whether all of it is being read: if so, what isn't there is taken out,
    # being of an earlier generation.
    full: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    full_at: Mapped[datetime | None] = _when()
    # Where it is to carry on from, in the middle of a list.
    token: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What has changed since is to be read next time; and what that will be
    # the time after.
    since: Mapped[datetime | None] = _when()
    began: Mapped[datetime | None] = _when()
    # What it is copied from, and how its records are read.
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Whether the connection worked when it was last tried.
    checked_at: Mapped[datetime | None] = _when()
    works: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    check_message: Mapped[str | None] = mapped_column(String(500), nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('off', 'waiting', 'running', 'done', 'failed')", name="check_ill_harvests_status"),
        Index("ix_ill_harvests_org", "organization_id"),
        {"schema": SCHEMA},
    )


class IllHarvestFile(Base):
    """A file of a catalog's records, until it has been read."""

    __tablename__ = "ill_harvest_files"

    file_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    connector_instance_id: Mapped[uuid.UUID] = _connection_fk()
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # It is the whole catalog: what isn't in it is gone.
    whole: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    # How many of its records have been read.
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")

    __table_args__ = (
        Index("ix_ill_harvest_files_connection", "connector_instance_id", "created_at"),
        Index("ix_ill_harvest_files_org", "organization_id"),
        {"schema": SCHEMA},
    )


class IllRecord(Base):
    """One catalog's record, in the shared catalog."""

    __tablename__ = "ill_records"

    record_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    connector_instance_id: Mapped[uuid.UUID] = _connection_fk()
    # What its catalog calls it.
    source_id: Mapped[str] = mapped_column(String(300), nullable=False)
    generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    # Those with the same are the same title (services/ill_search.py title_key).
    key: Mapped[str] = mapped_column(String(24), nullable=False)
    # Its title without what catalogers differ on.
    plain_title: Mapped[str] = mapped_column(String(200), nullable=False)
    # What is shown of it, and the copies there are (services/ill_shared.py).
    about: Mapped[dict] = mapped_column(JSONType, nullable=False)
    copies: Mapped[list] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    # What it can be found by: A its title, B who made it, C what it is about,
    # D the rest.
    words: Mapped[str] = mapped_column(TSVECTOR, nullable=False, deferred=True)

    __table_args__ = (
        UniqueConstraint("connector_instance_id", "source_id", name="uq_ill_records_source"),
        Index("ix_ill_records_org_key", "organization_id", "key"),
        Index("ix_ill_records_org_title", "organization_id", "plain_title"),
        Index("ix_ill_records_words", "words", postgresql_using="gin"),
        {"schema": SCHEMA},
    )

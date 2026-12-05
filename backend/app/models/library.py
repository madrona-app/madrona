"""Library: bibliographic records, holdings, items, and the library's own
authority files, shelving locations and media.

A library collection (books, serials, braille, large print, audio) is
described at three levels, the way library systems do it:

- ``BibRecord``: the work as published (title, statement of responsibility,
  edition, imprint, identifiers, classification).
- ``BibHolding``: what this organization holds of that record at one shelving
  location (local call number, a holdings statement such as "v.1-12,
  1956-1968").
- ``BibItem``: one physical piece (a volume, a copy, a cassette), with its
  barcode, copy number, enumeration/chronology and circulation status. A
  copy is where its holding is unless it says otherwise: it may have its own
  shelving location and call number, and a temporary location
  (services/library_holdings.py).

Library is its own app with its own data model, in its own ``library``
schema. Names and subjects are library authority records (``LibraryName``,
``LibrarySubject``), controlled by Library of Congress and other authority
identifiers the way library catalogs do it; holdings are shelved at library
``ShelvingLocation`` records. Nothing here references the Collections schema
(tests/test_library_separation.py holds that), so a library heading never
lands in Collections' people or subject lists, and the reverse.

Media attach through one join table per entity, the pattern every app uses
(collection_object_media, constituent_media): ``BibRecordMedia`` for covers,
title pages and digitized pages, and ``BibItemMedia`` for what belongs to one
copy (a binding, a bookplate, an inscription, its condition).

What is true of the library's own copy rather than of the edition (where it
came from, who owned it, its binding, what was done to it) is a
``BibCopyNote``: MARC 541, 561, 562, 563 and 583, each with a privacy flag.

``LibrarySettings`` holds what the library says about itself, such as its
MARC organization code.

Each library keeps its own lists of material types (what a copy is: a book,
a braille volume, an audio CD) and loan types (how it lends: standard,
short loan, reading room only), as ``LibraryMaterialType`` and
``LibraryLoanType``.

``LibraryPatron`` is someone registered to use the library, in one of the
library's own ``LibraryPatronCategory`` kinds of patron; a
``LibraryPatronBlock`` stops them using it for a while. A ``LibraryRequest``
is a patron's request to use a copy in the reading room, and each time the
copy is handed to them is a ``LibraryRequestUse``. A ``LibraryVisit`` is a
patron's time in the reading room, from signing in to signing out.

How a copy may be lent is a ``LibraryLoanPolicy``, named and reused, which
``LibraryCirculationRule`` rows choose by shelving location, patron category,
loan type and material type (services/library_circulation_rules.py). A
``LibraryLoan`` is a copy a patron has borrowed, until it comes back.

A loan policy may name a ``LibraryFinePolicy``: what a loan under it is
fined for each day or hour it is overdue. A ``LibraryCharge`` is money a
patron owes (an overdue fine, or a charge staff add), and each
``LibraryChargeAction`` reduces one: a payment, a waiver, or a cancellation
of a charge made in error (services/library_fines.py).

The library is closed on the weekdays it always closes
(``LibrarySettings.closed_weekdays``) and during its ``LibraryClosure``
periods, once or every year; loans due on a closed day move as their policy
says (services/library_calendar.py).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    and_,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.database import Base
from app.models._helpers import timestamp_now, uuid_pk

SCHEMA = "library"

BIB_RECORD_TYPES = (
    "book", "serial", "pamphlet", "braille", "large_print",
    "audio", "video", "manuscript", "other",
)
# Where a copy is and what is happening to it. Staff set the first four by
# hand. Circulation sets the rest, as it lends, requests, pages and moves
# copies, and the API refuses them by hand, so that a circulation status
# stands for a loan or a request (services/library_items.py).
BIB_ITEM_STAFF_STATUSES = ("available", "in_processing", "missing", "lost")
BIB_ITEM_CIRCULATION_STATUSES = ("checked_out", "in_use", "paged", "awaiting_pickup", "in_transit")
BIB_ITEM_STATUSES = BIB_ITEM_STAFF_STATUSES + BIB_ITEM_CIRCULATION_STATUSES
# Facts about a copy that hold whatever its status, each with its own date and
# reason (see BibItem).
BIB_ITEM_FLAGS = ("withdrawn", "damaged", "not_for_loan", "restricted")
BIB_NAME_ROLES = (
    "author", "editor", "translator", "illustrator", "narrator", "transcriber",
    "compiler", "contributor", "publisher",
    # Provenance: people and bodies connected with the library's own copy
    # (MARC relators fmo, dnr, bsl, bnd, ins, ann, ato, dte), so former owners
    # and binders are access points, searchable like any other name.
    "former_owner", "donor", "bookseller", "binder", "inscriber", "annotator", "autographer", "dedicatee",
    "other",
)
PROVENANCE_ROLES = frozenset({
    "former_owner", "donor", "bookseller", "binder", "inscriber", "annotator", "autographer", "dedicatee",
})
# What is true of the library's copy, not of the edition. Each is one MARC
# field: 541 immediate source of acquisition, 561 ownership and custodial
# history (bookplates, inscriptions and other evidence of provenance), 562
# copy and version identification, 563 binding, 583 action (conservation,
# reformatting, review).
BIB_COPY_NOTE_TYPES = ("acquisition", "provenance", "copy_identification", "binding", "action")
# Kept from the public unless the library says otherwise: a source of
# acquisition often names a donor or a price, and actions are internal work.
BIB_COPY_NOTE_PRIVATE_BY_DEFAULT = frozenset({"acquisition", "action"})
# MARC 100/110/111 and 600/610/611: personal, corporate, meeting; family
# names are personal names in MARC with first indicator 3.
LIBRARY_NAME_TYPES = ("personal", "corporate", "meeting", "family")
# MARC 650 topical, 651 geographic, 655 genre/form, 648 chronological; 600-630
# name and title headings used as subjects.
LIBRARY_SUBJECT_TYPES = ("topical", "geographic", "genre_form", "chronological", "name", "title")
# The thesaurus a heading comes from (MARC 6XX second indicator / $2).
LIBRARY_SUBJECT_VOCABULARIES = ("lcsh", "lcgft", "mesh", "fast", "local", "other")
BIB_RECORD_MEDIA_USAGE_TYPES = ("cover", "title_page", "page", "spine", "other")
BIB_ITEM_MEDIA_USAGE_TYPES = ("binding", "bookplate", "inscription", "condition", "spine", "other")

# A MARC organization code (MARC Code List for Organizations: Latin letters
# and hyphens, "DLC", "NjP") or an ISIL (ISO 15511: up to 16 letters, digits,
# hyphens, solidi and colons, "DE-101"). Case is kept: "NjP" is written so.
MARC_ORG_CODE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9:/-]{0,15}$"
# An ISO 4217 currency code: "USD", "GBP", "EUR".
CURRENCY_CODE_PATTERN = r"^[A-Z]{3}$"
# Money: up to 99,999,999.99 in the library's currency
# (LibrarySettings.currency).
MONEY = Numeric(10, 2)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _fk(target: str, *, ondelete: str, nullable: bool = False) -> Mapped:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _org_fk() -> Mapped[uuid.UUID]:
    return _fk("organizations.organization_id", ondelete="CASCADE")


def _flag() -> Mapped[bool]:
    return mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))


def _library_today(context) -> date:
    """A date column's default: today in the row's organization's time zone,
    as every Library rule counts days (services/library_time.py), not the
    server's UTC date."""
    from app.services import library_time

    org_id = context.get_current_parameters().get("organization_id")
    name = None
    if org_id is not None:
        name = context.connection.execute(
            text("SELECT timezone FROM organizations WHERE organization_id = :org"), {"org": org_id},
        ).scalar()
    try:
        zone = ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    return library_time.now().astimezone(zone).date()


def _user_fk(name: str) -> Mapped[uuid.UUID | None]:
    return mapped_column(
        name, UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True
    )


# ============================================================================
# Records, holdings, items
# ============================================================================

class BibRecord(Base):
    """A bibliographic record: one published work or edition."""

    __tablename__ = "bib_records"

    bib_record_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()

    record_type: Mapped[str] = mapped_column(String(20), nullable=False, default="book")

    # Title and responsibility
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    subtitle: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    statement_of_responsibility: Mapped[str | None] = mapped_column(Text, nullable=True)
    edition: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Imprint
    place: Mapped[str | None] = mapped_column(String(255), nullable=True)
    publisher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    date_display: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Publication years (library dates are years far more often than days).
    date_earliest: Mapped[int | None] = mapped_column(Integer, nullable=True)
    date_latest: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Description
    extent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    series_statement: Mapped[str | None] = mapped_column(String(500), nullable=True)
    language: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Identifiers and classification
    isbn: Mapped[str | None] = mapped_column(String(50), nullable=True)
    issn: Mapped[str | None] = mapped_column(String(20), nullable=True)
    lccn: Mapped[str | None] = mapped_column(String(50), nullable=True)
    oclc_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    call_number: Mapped[str | None] = mapped_column(String(100), nullable=True)

    format_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # MARC fields kept verbatim from an import that have no column here.
    marc_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Hidden from the public catalog. The catalog shows every other record:
    # libraries publish their catalog whole and hide by exception.
    suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # A brief record made at the loan desk for a copy with no record yet
    # (services/library_fast_add.py): to be catalogued, then cleared.
    needs_cataloging: Mapped[bool] = _flag()

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    holdings: Mapped[list["BibHolding"]] = relationship(
        "BibHolding", back_populates="record", cascade="all, delete-orphan",
    )
    subject_links: Mapped[list["BibRecordSubject"]] = relationship(
        "BibRecordSubject", back_populates="record", cascade="all, delete-orphan",
    )
    name_links: Mapped[list["BibRecordName"]] = relationship(
        "BibRecordName", back_populates="record", cascade="all, delete-orphan",
    )
    media_links: Mapped[list["BibRecordMedia"]] = relationship(
        "BibRecordMedia", back_populates="record", cascade="all, delete-orphan",
    )
    copy_notes: Mapped[list["BibCopyNote"]] = relationship(
        "BibCopyNote", back_populates="record", cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index(
            "ix_bib_records_needs_cataloging", "organization_id", postgresql_where=text("needs_cataloging"),
        ),
        CheckConstraint(_in_list("record_type", BIB_RECORD_TYPES), name="check_bib_record_type"),
        CheckConstraint(
            "date_earliest IS NULL OR date_latest IS NULL OR date_latest >= date_earliest",
            name="check_bib_record_dates",
        ),
        Index("ix_bib_records_org_type", "organization_id", "record_type"),
        Index("ix_bib_records_org_title", "organization_id", "title"),
        Index("ix_bib_records_org_isbn", "organization_id", "isbn"),
        Index("ix_bib_records_org_call_number", "organization_id", "call_number"),
        {"schema": SCHEMA},
    )


class BibHolding(Base):
    """What the organization holds of a record at one shelving location."""

    __tablename__ = "bib_holdings"

    holding_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    bib_record_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.bib_records.bib_record_id", ondelete="CASCADE")
    location_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.shelving_locations.location_id", ondelete="SET NULL", nullable=True,
    )

    call_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    holdings_statement: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    shelving_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    public_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    staff_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Hidden from the public catalog, while the record itself stays shown.
    suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    record: Mapped["BibRecord"] = relationship("BibRecord", back_populates="holdings")
    items: Mapped[list["BibItem"]] = relationship(
        "BibItem", back_populates="holding", cascade="all, delete-orphan",
    )
    location: Mapped["ShelvingLocation | None"] = relationship("ShelvingLocation", foreign_keys=[location_id])

    __table_args__ = (
        Index("ix_bib_holdings_record", "organization_id", "bib_record_id"),
        Index("ix_bib_holdings_location", "location_id"),
        {"schema": SCHEMA},
    )


class BibItem(Base):
    """One physical piece held: a volume, copy, disc or cassette.

    ``status`` says where the copy is and what is happening to it (on the
    shelf, checked out, in use in the reading room, missing...), and
    ``status_changed_at`` since when. Only one status holds at a time.

    Flags say what holds of the copy whatever its status, each with the date
    it was set (``<flag>_on``, unknown for some migrated copies) and a reason
    for staff. The system gives each a meaning:

    - ``withdrawn``: no longer part of the collection. Kept, with its history,
      but out of the public catalog, its counts and harvesting.
    - ``damaged``: needs attention; staff only.
    - ``not_for_loan``: used in the library, never lent.
    - ``restricted``: seen only with permission.

    Clearing a flag clears its date and reason; the audit log keeps them.

    Where the copy is: ``location_id`` and ``call_number`` are the copy's own
    when it is shelved apart from its holding (NULL: the holding's), and
    ``temporary_location_id`` is where it is for now (on display, at the
    bindery, on a reserve shelf). services/library_holdings.py works out the
    effective values.

    ``last_seen_at``: when staff last had the copy in hand: lent, taken
    back, put aside for a hold, handed out or back in the reading room, or
    scanned in an inventory (services/library_inventory.py). Unknown for
    copies not handled since it was recorded.
    """

    __tablename__ = "bib_items"

    item_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    holding_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.bib_holdings.holding_id", ondelete="CASCADE")
    # Deleting a location in use is refused (routers/library_authorities.py);
    # should one go anyway, the copy falls back to its holding's location.
    location_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.shelving_locations.location_id", ondelete="SET NULL", nullable=True,
    )
    temporary_location_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.shelving_locations.location_id", ondelete="SET NULL", nullable=True,
    )
    call_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # What the copy is, and how it lends: its loan type, and one for now (a
    # copy on a reserve shelf lends for two hours). A type in use cannot be
    # deleted (no ON DELETE: checked at the end of the statement, so deleting
    # an organization still takes its copies and types together).
    material_type_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.material_types.material_type_id"), nullable=True,
    )
    loan_type_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.loan_types.loan_type_id"), nullable=True,
    )
    temporary_loan_type_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.loan_types.loan_type_id"), nullable=True,
    )

    barcode: Mapped[str | None] = mapped_column(String(100), nullable=True)
    copy_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    enumeration: Mapped[str | None] = mapped_column(String(255), nullable=True)
    chronology: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="available")
    status_changed_at: Mapped[datetime] = timestamp_now()
    condition_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What replacing the copy would cost the library: what a patron is
    # charged when their loan of it is declared lost, if their fine policy
    # charges replacement costs (services/library_lost.py).
    replacement_cost: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)

    withdrawn: Mapped[bool] = _flag()
    withdrawn_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    withdrawn_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    damaged: Mapped[bool] = _flag()
    damaged_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    damaged_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    not_for_loan: Mapped[bool] = _flag()
    not_for_loan_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    not_for_loan_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    restricted: Mapped[bool] = _flag()
    restricted_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    restricted_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    holding: Mapped["BibHolding"] = relationship("BibHolding", back_populates="items")
    media_links: Mapped[list["BibItemMedia"]] = relationship(
        "BibItemMedia", back_populates="item", cascade="all, delete-orphan",
    )
    material_type: Mapped["LibraryMaterialType | None"] = relationship(
        "LibraryMaterialType", foreign_keys=[material_type_id],
    )
    loan_type: Mapped["LibraryLoanType | None"] = relationship("LibraryLoanType", foreign_keys=[loan_type_id])
    temporary_loan_type: Mapped["LibraryLoanType | None"] = relationship(
        "LibraryLoanType", foreign_keys=[temporary_loan_type_id],
    )

    __table_args__ = (
        # NULL barcodes (pieces not yet barcoded) do not collide.
        UniqueConstraint("organization_id", "barcode", name="uq_bib_items_org_barcode"),
        CheckConstraint(_in_list("status", BIB_ITEM_STATUSES), name="check_bib_item_status"),
        CheckConstraint(
            "replacement_cost IS NULL OR replacement_cost > 0", name="check_bib_item_replacement_cost",
        ),
        *(
            CheckConstraint(
                f"{flag} OR ({flag}_on IS NULL AND {flag}_reason IS NULL)", name=f"check_bib_item_{flag}_set",
            )
            for flag in BIB_ITEM_FLAGS
        ),
        Index("ix_bib_items_holding", "organization_id", "holding_id"),
        Index("ix_bib_items_location", "location_id", postgresql_where=text("location_id IS NOT NULL")),
        Index(
            "ix_bib_items_temporary_location", "temporary_location_id",
            postgresql_where=text("temporary_location_id IS NOT NULL"),
        ),
        *(
            Index(f"ix_bib_items_{column[:-3]}", column, postgresql_where=text(f"{column} IS NOT NULL"))
            for column in ("material_type_id", "loan_type_id", "temporary_loan_type_id")
        ),
        {"schema": SCHEMA},
    )

    @validates("status")
    def _stamp_status(self, _key, value):
        if value != self.status:
            self.status_changed_at = datetime.now(timezone.utc)
        return value

    @hybrid_property
    def is_available(self) -> bool:
        """On the shelf and part of the collection."""
        return self.status == "available" and not self.withdrawn

    @is_available.inplace.expression
    @classmethod
    def _is_available_expression(cls):
        return and_(cls.status == "available", cls.withdrawn == false())


class BibCopyNote(Base):
    """A note about the library's own copy: its source, provenance, markings,
    binding or an action taken on it.

    A note belongs to a record and may be narrowed to one holding or one item
    (never both). Unnarrowed, it is about the library's copy of the record,
    which is what a single-copy special collection needs; ``materials_specified``
    (MARC $3, "Copy 2", "v. 3") says which part it concerns, in the
    cataloger's words.

    ``is_private`` keeps a note from the public catalog, its search and
    harvesting; staff see every note. MARC carries the flag as the first
    indicator of 541, 561 and 583 (0 private, 1 not private).

    ``marc_subfields`` keeps an imported field's subfields (without $3, $5,
    $6, $8), so an unedited note is exported exactly as it came in; once the
    text is edited, the note is written as $a.
    """

    __tablename__ = "bib_copy_notes"

    copy_note_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    bib_record_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.bib_records.bib_record_id", ondelete="CASCADE")
    holding_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.bib_holdings.holding_id", ondelete="CASCADE", nullable=True,
    )
    item_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.bib_items.item_id", ondelete="CASCADE", nullable=True)

    note_type: Mapped[str] = mapped_column(String(30), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    materials_specified: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # sqlalchemy.false(), not text("false"): the column above is named text.
    is_private: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    marc_subfields: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    record: Mapped["BibRecord"] = relationship("BibRecord", back_populates="copy_notes")

    __table_args__ = (
        CheckConstraint(_in_list("note_type", BIB_COPY_NOTE_TYPES), name="check_bib_copy_note_type"),
        CheckConstraint("holding_id IS NULL OR item_id IS NULL", name="check_bib_copy_note_one_scope"),
        Index("ix_bib_copy_notes_record", "organization_id", "bib_record_id"),
        Index("ix_bib_copy_notes_holding", "holding_id"),
        Index("ix_bib_copy_notes_item", "item_id"),
        {"schema": SCHEMA},
    )


# ============================================================================
# Authority files and shelving locations
# ============================================================================

class LibraryName(Base):
    """A name heading: a person, family, body or meeting named on records.

    ``heading`` is the authorized form as cataloged ("Keller, Helen,
    1880-1968"); ``lcnaf_id`` is its Library of Congress Name Authority File
    identifier ("n79005614"), the key authority control matches on.
    """

    __tablename__ = "names"

    name_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name_type: Mapped[str] = mapped_column(String(20), nullable=False, default="personal")
    heading: Mapped[str] = mapped_column(String(500), nullable=False)
    dates: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Other forms of the name, for searching ("Keller, Helen Adams").
    variant_forms: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    lcnaf_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    viaf_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint(_in_list("name_type", LIBRARY_NAME_TYPES), name="check_library_name_type"),
        Index("ix_library_names_org_heading", "organization_id", "heading"),
        Index(
            "uq_library_names_org_lcnaf", "organization_id", "lcnaf_id", unique=True,
            postgresql_where=text("lcnaf_id IS NOT NULL"),
        ),
        {"schema": SCHEMA},
    )


class LibrarySubject(Base):
    """A subject heading, with its subdivisions ("Blind -- Education -- History").

    ``vocabulary`` is the thesaurus it comes from and ``authority_id`` its
    identifier there (an LCSH "sh85014887"); together they are what
    authority control matches on.
    """

    __tablename__ = "subjects"

    subject_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    heading: Mapped[str] = mapped_column(String(1000), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(20), nullable=False, default="topical")
    vocabulary: Mapped[str] = mapped_column(String(20), nullable=False, default="lcsh")
    authority_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint(_in_list("subject_type", LIBRARY_SUBJECT_TYPES), name="check_library_subject_type"),
        CheckConstraint(
            _in_list("vocabulary", LIBRARY_SUBJECT_VOCABULARIES), name="check_library_subject_vocabulary",
        ),
        Index("ix_library_subjects_org_heading", "organization_id", "heading"),
        Index(
            "uq_library_subjects_org_authority", "organization_id", "vocabulary", "authority_id", unique=True,
            postgresql_where=text("authority_id IS NOT NULL"),
        ),
        {"schema": SCHEMA},
    )


class ShelvingLocation(Base):
    """Where the library shelves things: a branch, a room, a range of shelves.

    Nested through ``parent_id`` (branch > room > range). ``code`` is the
    short form used on labels and in MARC 852 $b/$c.
    """

    __tablename__ = "shelving_locations"

    location_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    parent_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.shelving_locations.location_id", ondelete="RESTRICT", nullable=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    parent: Mapped["ShelvingLocation | None"] = relationship(
        "ShelvingLocation", remote_side=[location_id], foreign_keys=[parent_id],
    )

    __table_args__ = (
        CheckConstraint("parent_id IS NULL OR parent_id <> location_id", name="check_shelving_location_not_own_parent"),
        Index("ix_shelving_locations_org_parent", "organization_id", "parent_id"),
        Index(
            "uq_shelving_locations_org_code", "organization_id", "code", unique=True,
            postgresql_where=text("code IS NOT NULL"),
        ),
        {"schema": SCHEMA},
    )


# ============================================================================
# Material and loan types
# ============================================================================

class _LibraryTypeColumns:
    """What a material type and a loan type both have: a name, a short code
    for labels and exports, a description, whether it is still offered, and
    its place in the list. Names are unique in a library, whatever their case."""

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))

    created_at: Mapped[datetime] = timestamp_now()
    updated_at: Mapped[datetime] = timestamp_now()


def _type_table_args(table: str) -> tuple:
    return (
        Index(f"uq_{table}_org_name", "organization_id", text("lower(name)"), unique=True),
        Index(
            f"uq_{table}_org_code", "organization_id", text("lower(code)"), unique=True,
            postgresql_where=text("code IS NOT NULL"),
        ),
        {"schema": SCHEMA},
    )


class LibraryMaterialType(_LibraryTypeColumns, Base):
    """What a copy is, physically: a book, a braille volume, an audio CD, a
    digital talking-book cartridge, a map. Each library has its own list.

    A record's type (``BibRecord.record_type``) says what the work is; a
    copy's material type says what this copy is, as an audiobook may be held
    on CD and on cartridge. Circulation rules will match on it.
    """

    __tablename__ = "material_types"

    material_type_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = _type_table_args("material_types")


class LibraryLoanType(_LibraryTypeColumns, Base):
    """How a copy lends: standard loan, short loan, reading room only. Each
    library has its own list, and circulation rules will match on it (with
    the material type, the reader's category and the location) to say how
    long a copy lends for.

    Not the same as the not-for-loan flag, which says this one copy is never
    lent whatever its type (BibItem).
    """

    __tablename__ = "loan_types"

    loan_type_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = _type_table_args("loan_types")


# ============================================================================
# Patrons
# ============================================================================

class LibraryPatronCategory(_LibraryTypeColumns, Base):
    """A kind of patron: a visiting researcher, a staff member, a student, a
    reader by post. Each library has its own list. Circulation rules will
    match on it (with the loan type, the material type and the location).

    ``registration_months`` is how long a registration in the category lasts:
    a new patron's registration ends that many months after it starts, and
    renewing adds it again. Empty: registrations in it do not end.

    ``associated``: its patrons belong to the library or its parent
    organization (staff, students, members), so reading-room statistics count
    them as internal users, the SAA/ACRL-RBMS standard's "User Association";
    everyone else is external.

    ``max_holds`` is how many holds its patrons may have open at once (empty:
    no limit).
    """

    __tablename__ = "patron_categories"

    patron_category_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    registration_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    associated: Mapped[bool] = _flag()
    # How many holds a patron in the category may have open at once; empty:
    # no limit.
    max_holds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint(
            "registration_months IS NULL OR registration_months BETWEEN 1 AND 1200",
            name="check_patron_categories_registration_months",
        ),
        CheckConstraint("max_holds IS NULL OR max_holds BETWEEN 1 AND 1000", name="check_patron_categories_max_holds"),
        *_type_table_args("patron_categories"),
    )


class LibraryPatron(Base):
    """Someone registered to use the library: a researcher in the reading
    room now, a borrower once lending exists.

    Personal data, so it has its own permissions (library.patrons.*) apart
    from cataloguing, stays out of the search index, and its history records
    that a personal field changed but not what it said (services/entity_audit.py).
    What a patron has asked for is kept on their requests (``LibraryRequest``).

    A registration runs from ``registered_on`` to ``expires_on`` (empty: it
    does not end). ``identity_checked_on`` is the day staff saw proof of who
    the patron is, and ``rules_accepted_on`` the day they agreed to the
    library's rules; neither keeps the document itself.
    """

    __tablename__ = "patrons"

    patron_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()

    # The number on the patron's card; unique in a library whatever its case.
    card_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    family_name: Mapped[str] = mapped_column(String(200), nullable=False)
    given_names: Mapped[str | None] = mapped_column(String(200), nullable=True)

    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    affiliation: Mapped[str | None] = mapped_column(String(300), nullable=True)
    research_topic: Mapped[str | None] = mapped_column(Text, nullable=True)

    # No ON DELETE: a category patrons have cannot be deleted (the API says
    # so first), while deleting the organization takes both.
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.patron_categories.patron_category_id"), nullable=True,
    )
    registered_on: Mapped[date] = mapped_column(
        Date, nullable=False, default=_library_today, server_default=text("CURRENT_DATE"),
    )
    expires_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    identity_checked_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    rules_accepted_on: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Staff notes; never shown to the patron.
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Signing in to the public catalog (services/library_patron_sessions.py):
    # carried in the session cookie, and raised to end every session issued
    # before (signing out, a staff "sign out everywhere").
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    last_signed_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # A PIN, typed with the card number to sign in to the public catalog or
    # at a self-check machine (services/library_patron_pins.py). Only its
    # hash is kept. Wrong PINs in a row are counted, and enough of them lock
    # it until ``pin_locked_until``.
    pin_hash: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pin_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pin_failures: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))
    pin_locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = timestamp_now()
    updated_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    category: Mapped["LibraryPatronCategory | None"] = relationship("LibraryPatronCategory")
    blocks: Mapped[list["LibraryPatronBlock"]] = relationship(
        "LibraryPatronBlock", back_populates="patron", cascade="all, delete-orphan",
        passive_deletes=True, order_by="LibraryPatronBlock.starts_on",
    )

    __table_args__ = (
        CheckConstraint("(pin_hash IS NULL) = (pin_set_at IS NULL)", name="check_patrons_pin_set_at"),
        CheckConstraint("pin_failures >= 0", name="check_patrons_pin_failures"),
        CheckConstraint(
            "expires_on IS NULL OR expires_on >= registered_on",
            name="check_patrons_expires_after_registered",
        ),
        Index(
            "uq_patrons_org_card_number", "organization_id", text("lower(card_number)"), unique=True,
            postgresql_where=text("card_number IS NOT NULL"),
        ),
        Index("ix_patrons_org_name", "organization_id", text("lower(family_name)"), text("lower(given_names)")),
        Index("ix_patrons_category", "category_id", postgresql_where=text("category_id IS NOT NULL")),
        {"schema": SCHEMA},
    )


class LibraryPatronBlock(Base):
    """A block on a patron: while it is in force they cannot place requests
    or be handed anything in the reading room (nor borrow, once lending
    exists). Staff put one on for a reason (damage to a book, a rule broken,
    an unpaid charge) and it lasts from ``starts_on`` to ``ends_on`` (empty:
    until it is lifted). Lifting it ends it at once and records who lifted
    it, when, and why.

    ``reason`` is for staff only. ``message`` is what the patron is told, so
    the desk sees it when the block stops a request, and the public catalog
    will show it to a patron who signs in. A patron may have several blocks;
    each ended or lifted one stays as their record until it is deleted (for
    one put on by mistake). In the patron's history a block shows as added,
    changed or removed, by whom and when, but not what its reason or message
    said, the same as the patron's own details (services/entity_audit.py).
    """

    __tablename__ = "patron_blocks"

    block_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="CASCADE")

    reason: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    starts_on: Mapped[date] = mapped_column(
        Date, nullable=False, default=_library_today, server_default=text("CURRENT_DATE"),
    )
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)

    lifted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lifted_by_id: Mapped[uuid.UUID | None] = _user_fk("lifted_by")
    lift_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    created_at: Mapped[datetime] = timestamp_now()
    updated_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    patron: Mapped["LibraryPatron"] = relationship("LibraryPatron", back_populates="blocks")

    __table_args__ = (
        CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="check_patron_blocks_ends_after_starts"),
        CheckConstraint("lift_reason IS NULL OR lifted_at IS NOT NULL", name="check_patron_blocks_lift_reason"),
        Index("ix_patron_blocks_patron", "patron_id"),
        Index("ix_patron_blocks_org", "organization_id"),
        {"schema": SCHEMA},
    )


class LibraryPatronLoginToken(Base):
    """A one-time link that signs a patron in to the public catalog, sent to
    the email on their record. Only a keyed hash of the token is kept; it
    works once, for a few minutes, and a newer link spends the older ones.
    """

    __tablename__ = "patron_login_tokens"

    token_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="CASCADE")
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = timestamp_now()

    __table_args__ = (
        Index("ix_patron_login_tokens_patron", "patron_id"),
        {"schema": SCHEMA},
    )


class LibraryPatronIdentity(Base):
    """A patron's account at an outside sign-in service (OpenID Connect, such
    as a state's residents' sign-in), linked by the patron while signed in to
    the public catalog, so they can sign in with it
    (services/library_patron_oidc.py). ``subject`` is the service's lasting
    id for the person (its ``sub``), never their email.
    """

    __tablename__ = "patron_identities"

    identity_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="CASCADE")
    issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    linked_at: Mapped[datetime] = timestamp_now()
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # One patron for an account; one account at a service for a patron.
        Index("uq_patron_identities_subject", "organization_id", "issuer", "subject", unique=True),
        Index("uq_patron_identities_patron", "patron_id", "issuer", unique=True),
        {"schema": SCHEMA},
    )


# ============================================================================
# Circulation policies
# ============================================================================

LOAN_PERIOD_UNITS = ("hours", "days", "weeks", "months")
# A loan that would fall due on a day the library is closed is due at the end
# of the next open day (the usual), at the end of the last open day before,
# or as it falls (services/library_calendar.py).
CLOSED_DAY_DUE_RULES = ("next_open_day", "previous_open_day", "keep")

# Overdue fines are charged for each day, or each hour, a loan is overdue.
LIBRARY_FINE_UNITS = ("day", "hour")


class LibraryFinePolicy(Base):
    """What a loan is charged when it is late or lost, named and reused:
    "Adult books, 0.25 a day, at most 5.00; lost: replacement cost and 5.00
    processing". Loan policies name one (``LibraryLoanPolicy.fine_policy_id``).

    Overdue. A loan is fined ``overdue_fine`` for each ``overdue_fine_unit``
    (day or hour) it is overdue; empty: never fined for being late, as in a
    library that charges only for lost copies. One back within
    ``grace_period`` of those units is not fined at all; one later is fined
    for all of them. A loan's overdue fines together come to no more than
    ``max_overdue_fine`` (empty: no limit). Time the library is closed
    (services/library_calendar.py) is not counted unless
    ``count_closed_days``. How it is counted, and when a fine is charged, is
    services/library_fines.py.

    Lost. A loan declared lost is charged for the copy: its own
    replacement cost if ``charge_replacement_cost`` and it has one, else
    ``lost_item_fee`` (empty: nothing); and ``lost_processing_fee``. When the
    copy comes back within ``lost_refund_days`` of being declared lost
    (empty: whenever it does), the charge for the copy is refunded if
    ``refund_lost_fee``, and the processing fee if ``refund_processing_fee``.
    A loan still out ``lost_after_days`` days after its due day is declared
    lost automatically (empty: only staff declare loans lost). How, is
    services/library_lost.py.
    """

    __tablename__ = "fine_policies"

    fine_policy_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    overdue_fine: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    overdue_fine_unit: Mapped[str] = mapped_column(
        String(10), nullable=False, default="day", server_default=text("'day'"),
    )
    grace_period: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    max_overdue_fine: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    count_closed_days: Mapped[bool] = _flag()
    charge_replacement_cost: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true"),
    )
    lost_item_fee: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    lost_processing_fee: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    refund_lost_fee: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    refund_processing_fee: Mapped[bool] = _flag()
    lost_refund_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lost_after_days: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = timestamp_now()
    updated_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint("overdue_fine IS NULL OR overdue_fine > 0", name="check_fine_policies_overdue_fine"),
        CheckConstraint("lost_item_fee IS NULL OR lost_item_fee > 0", name="check_fine_policies_lost_item_fee"),
        CheckConstraint(
            "lost_processing_fee IS NULL OR lost_processing_fee > 0", name="check_fine_policies_lost_processing_fee",
        ),
        CheckConstraint(
            "lost_refund_days IS NULL OR lost_refund_days BETWEEN 1 AND 3650", name="check_fine_policies_lost_refund_days",
        ),
        CheckConstraint(
            "lost_after_days IS NULL OR lost_after_days BETWEEN 1 AND 3650", name="check_fine_policies_lost_after_days",
        ),
        CheckConstraint(_in_list("overdue_fine_unit", LIBRARY_FINE_UNITS), name="check_fine_policies_unit"),
        CheckConstraint("grace_period BETWEEN 0 AND 1000", name="check_fine_policies_grace_period"),
        CheckConstraint(
            "max_overdue_fine IS NULL OR max_overdue_fine > 0", name="check_fine_policies_max_overdue_fine",
        ),
        Index("uq_fine_policies_org_name", "organization_id", text("lower(name)"), unique=True),
        {"schema": SCHEMA},
    )


class LibraryLoanPolicy(Base):
    """How a copy may be lent, named and reused: "Standard loan, 3 weeks,
    renewable twice", "Short loan, 4 hours", "Reading room use only".

    A policy that is not ``loanable`` keeps copies in the library: they can
    be requested and used in the reading room, not borrowed. A loanable one
    lends for ``loan_period`` ``loan_period_unit``, may be renewed
    ``max_renewals`` times, and lets a patron have at most ``max_loans``
    copies under it at once (empty: no limit). A loan that would fall due on
    a day the library is closed moves as ``closed_day_due`` says: to the end
    of the next open day, of the last open day before, or not at all.
    ``holds_allowed``: patrons may place holds on copies lent under it.
    ``fine_policy_id``: what a loan under it is fined while overdue; with
    none, loans under it are never fined, which is the default.

    Circulation rules choose a policy (``LibraryCirculationRule``).
    """

    __tablename__ = "loan_policies"

    loan_policy_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    loanable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    loan_period: Mapped[int | None] = mapped_column(Integer, nullable=True)
    loan_period_unit: Mapped[str | None] = mapped_column(String(10), nullable=True)
    max_renewals: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    max_loans: Mapped[int | None] = mapped_column(Integer, nullable=True)
    closed_day_due: Mapped[str] = mapped_column(
        String(20), nullable=False, default="next_open_day", server_default=text("'next_open_day'"),
    )
    # Patrons may place holds on copies lent under it.
    holds_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    # No ON DELETE: a fine policy a loan policy names can't be deleted.
    fine_policy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.fine_policies.fine_policy_id"), nullable=True,
    )

    created_at: Mapped[datetime] = timestamp_now()
    updated_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    fine_policy: Mapped["LibraryFinePolicy | None"] = relationship("LibraryFinePolicy")

    __table_args__ = (
        CheckConstraint(_in_list("closed_day_due", CLOSED_DAY_DUE_RULES), name="check_loan_policies_closed_day_due"),
        # A loanable policy says how long; one that is not, says nothing of loans.
        CheckConstraint(
            "(loanable AND loan_period BETWEEN 1 AND 1000 AND "
            f"{_in_list('loan_period_unit', LOAN_PERIOD_UNITS)}) OR "
            "(NOT loanable AND loan_period IS NULL AND loan_period_unit IS NULL)",
            name="check_loan_policies_period",
        ),
        CheckConstraint("max_renewals BETWEEN 0 AND 100", name="check_loan_policies_max_renewals"),
        CheckConstraint("max_loans IS NULL OR max_loans BETWEEN 1 AND 10000", name="check_loan_policies_max_loans"),
        Index("uq_loan_policies_org_name", "organization_id", text("lower(name)"), unique=True),
        {"schema": SCHEMA},
    )


# A rule's empty matchers, for the uniqueness of each combination.
_ANY = "'00000000-0000-0000-0000-000000000000'::uuid"


class LibraryCirculationRule(Base):
    """Which loan policy applies to a copy for a patron. Each matcher is
    empty for "any": the shelving location (matching copies there or
    anywhere below it), the patron category, the loan type and the material
    type. Of the rules that match, the one naming the most wins; between
    those naming as many, one naming a loan type, then a location (the
    closest), then a patron category, then a material type
    (services/library_circulation_rules.py). With no rule at all, copies are
    for use in the library only.

    Each combination appears once. A location, category, type or policy a
    rule names cannot be deleted until the rule is changed.
    """

    __tablename__ = "circulation_rules"

    rule_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    # No ON DELETE: what a rule names cannot be deleted under it (the API
    # says so first), while deleting the organization takes both.
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.shelving_locations.location_id"), nullable=True,
    )
    patron_category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.patron_categories.patron_category_id"), nullable=True,
    )
    loan_type_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.loan_types.loan_type_id"), nullable=True,
    )
    material_type_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.material_types.material_type_id"), nullable=True,
    )
    loan_policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.loan_policies.loan_policy_id"), nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = timestamp_now()
    updated_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    loan_policy: Mapped["LibraryLoanPolicy"] = relationship("LibraryLoanPolicy")

    __table_args__ = (
        Index(
            "uq_circulation_rules_matchers", "organization_id",
            text(f"coalesce(location_id, {_ANY})"), text(f"coalesce(patron_category_id, {_ANY})"),
            text(f"coalesce(loan_type_id, {_ANY})"), text(f"coalesce(material_type_id, {_ANY})"),
            unique=True,
        ),
        Index("ix_circulation_rules_policy", "loan_policy_id"),
        {"schema": SCHEMA},
    )


# How a loan was lent, renewed or taken back: by staff at the desk, at a
# self-check machine (app/sip2/), or, renewing only, by the patron in the
# public catalog. Kept on the loan and its renewals themselves, so the
# statistics still say so after a machine's account is removed.
LIBRARY_LOAN_CHANNELS = ("desk", "self_check")
LIBRARY_RENEWAL_CHANNELS = ("desk", "self_check", "catalog")


class LibraryLoan(Base):
    """A copy lent to a patron, from check-out until it is checked in, or
    declared lost.

    The due date comes from the loan policy the circulation rules chose when
    it was lent (``loan_policy_id``) and moves on with each renewal. While a
    loan is open the copy is checked out; one open loan holds a copy at a
    time (a partial unique index).

    A loan declared lost ends then (``lost_at``, and ``returned_at`` and
    ``returned_by_id`` with it: the loan is over, though the copy didn't come
    back), and the copy is lost (services/library_lost.py): by staff, or
    ``lost_automatically`` when it was still out its fine policy's
    ``lost_after_days`` after its due day. If the copy turns up and is
    checked in, the loan says when (``found_at``).

    ``lent_via`` says where it was lent, and ``returned_via`` where it was
    checked in (empty while it is out, and for a loan declared lost); each
    renewal is a ``LibraryLoanRenewal``.

    A loan that has ended stops naming its patron as the library's settings
    say (``anonymized_at``; services/library_privacy.py). For statistics it
    keeps the patron's category when lent (``patron_category_id``) and
    from then ``borrower_key``, a code that tells one patron's loans from
    another's without saying whose: empty while the loan names its patron.

    Like requests, a loan is its own record of who borrowed what, kept out of
    the audit history. Deleting the patron, or the copy, clears them from
    their past loans, which stay for the statistics; a patron, or a copy,
    with an open loan cannot be deleted (the API says so).
    """

    __tablename__ = "loans"

    loan_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="SET NULL", nullable=True)
    item_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.bib_items.item_id", ondelete="SET NULL", nullable=True)
    # The policy it was lent and last renewed under; a policy no rule chooses
    # any more can be deleted, and then renewing asks the rules again.
    loan_policy_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.loan_policies.loan_policy_id", ondelete="SET NULL", nullable=True,
    )

    loaned_at: Mapped[datetime] = timestamp_now()
    loaned_by_id: Mapped[uuid.UUID | None] = _user_fk("loaned_by")
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    renewals: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    last_renewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    returned_by_id: Mapped[uuid.UUID | None] = _user_fk("returned_by")
    # Lent, or taken back, at a self-check machine rather than by staff
    # (app/sip2/). Deleting the machine's account clears it.
    lent_at_self_check_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.self_check_accounts.self_check_account_id", ondelete="SET NULL", nullable=True,
    )
    returned_at_self_check_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.self_check_accounts.self_check_account_id", ondelete="SET NULL", nullable=True,
    )
    lost_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    found_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    found_by_id: Mapped[uuid.UUID | None] = _user_fk("found_by")
    lost_automatically: Mapped[bool] = _flag()
    lent_via: Mapped[str] = mapped_column(String(20), nullable=False, default="desk", server_default=text("'desk'"))
    returned_via: Mapped[str | None] = mapped_column(String(20), nullable=True)
    patron_category_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.patron_categories.patron_category_id", ondelete="SET NULL", nullable=True,
    )
    borrower_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    patron: Mapped["LibraryPatron | None"] = relationship("LibraryPatron")
    item: Mapped["BibItem | None"] = relationship("BibItem")
    loan_policy: Mapped["LibraryLoanPolicy | None"] = relationship("LibraryLoanPolicy")
    lent_at_self_check: Mapped["LibrarySelfCheckAccount | None"] = relationship(
        "LibrarySelfCheckAccount", foreign_keys=[lent_at_self_check_id],
    )
    returned_at_self_check: Mapped["LibrarySelfCheckAccount | None"] = relationship(
        "LibrarySelfCheckAccount", foreign_keys=[returned_at_self_check_id],
    )

    __table_args__ = (
        CheckConstraint("due_at > loaned_at", name="check_loans_due_after_loaned"),
        CheckConstraint("returned_at IS NULL OR returned_at >= loaned_at", name="check_loans_returned"),
        CheckConstraint("renewals >= 0", name="check_loans_renewals"),
        CheckConstraint("lost_at IS NULL OR lost_at = returned_at", name="check_loans_lost"),
        CheckConstraint("found_at IS NULL OR (lost_at IS NOT NULL AND found_at >= lost_at)", name="check_loans_found"),
        CheckConstraint("NOT lost_automatically OR lost_at IS NOT NULL", name="check_loans_lost_automatically"),
        CheckConstraint(_in_list("lent_via", LIBRARY_LOAN_CHANNELS), name="check_loans_lent_via"),
        CheckConstraint(
            f"returned_via IS NULL OR ({_in_list('returned_via', LIBRARY_LOAN_CHANNELS)} "
            "AND returned_at IS NOT NULL AND lost_at IS NULL)",
            name="check_loans_returned_via",
        ),
        CheckConstraint(
            "anonymized_at IS NULL OR (patron_id IS NULL AND returned_at IS NOT NULL)", name="check_loans_anonymized",
        ),
        # No row that names a patron holds their borrower key.
        CheckConstraint("borrower_key IS NULL OR patron_id IS NULL", name="check_loans_borrower_key_unnamed"),
        # Loans still naming their patron, for the run that anonymizes them.
        Index(
            "ix_loans_org_named_returned", "organization_id", "returned_at",
            postgresql_where=text("patron_id IS NOT NULL AND returned_at IS NOT NULL"),
        ),
        # A copy's loan declared lost and not yet found: one at a time.
        Index(
            "uq_loans_lost_item", "item_id", unique=True,
            postgresql_where=text("lost_at IS NOT NULL AND found_at IS NULL AND item_id IS NOT NULL"),
        ),
        # One open loan holds a copy at a time.
        Index(
            "uq_loans_open_item", "item_id", unique=True,
            postgresql_where=text("returned_at IS NULL AND item_id IS NOT NULL"),
        ),
        Index("ix_loans_patron_open", "patron_id", postgresql_where=text("returned_at IS NULL AND patron_id IS NOT NULL")),
        Index("ix_loans_org_due_open", "organization_id", "due_at", postgresql_where=text("returned_at IS NULL")),
        Index("ix_loans_org_loaned", "organization_id", "loaned_at"),
        {"schema": SCHEMA},
    )


class LibraryLoanRenewal(Base):
    """One renewal of a loan: when, ``via`` what (staff at the desk, a
    self-check machine, the patron in the public catalog), by whom or at
    which machine, and the due date it moved from and to. Counted by the
    circulation statistics (services/library_circulation_stats.py); never
    changed. Deleting the loan takes its renewals.
    """

    __tablename__ = "loan_renewals"

    renewal_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    loan_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.loans.loan_id", ondelete="CASCADE")
    renewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    via: Mapped[str] = mapped_column(String(20), nullable=False)
    renewed_by_id: Mapped[uuid.UUID | None] = _user_fk("renewed_by")
    self_check_account_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.self_check_accounts.self_check_account_id", ondelete="SET NULL", nullable=True,
    )
    due_before: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    loan: Mapped["LibraryLoan"] = relationship("LibraryLoan")

    __table_args__ = (
        CheckConstraint(_in_list("via", LIBRARY_RENEWAL_CHANNELS), name="check_loan_renewals_via"),
        CheckConstraint("via = 'self_check' OR self_check_account_id IS NULL", name="check_loan_renewals_machine"),
        CheckConstraint("due_after >= due_before", name="check_loan_renewals_due"),
        Index("ix_loan_renewals_org_renewed", "organization_id", "renewed_at"),
        Index("ix_loan_renewals_loan", "loan_id"),
        {"schema": SCHEMA},
    )


# A hold's course: in the queue for its title (``waiting``), then a copy is
# put aside on the hold shelf for the patron (``ready``), until they borrow it
# (``fulfilled``), it is ``cancelled``, or it is not collected in time, or not
# filled before the patron no longer needs it (``expired``).
LIBRARY_HOLD_OPEN_STATUSES = ("waiting", "ready")
LIBRARY_HOLD_CLOSED_STATUSES = ("fulfilled", "cancelled", "expired")
LIBRARY_HOLD_STATUSES = LIBRARY_HOLD_OPEN_STATUSES + LIBRARY_HOLD_CLOSED_STATUSES


class LibraryHold(Base):
    """A patron waiting to borrow a title: the next copy back, or one copy
    only (``item_level``).

    Holds on a title queue in the order they were placed. When a copy comes
    back, it is put aside for the first hold it can fill, and kept on the
    hold shelf until ``pickup_by``, the last day to collect it; while it is,
    the copy is awaiting pickup and is lent to that patron only
    (services/library_holds.py). ``item_id`` is the copy asked for, for a
    hold on one copy, or the copy put aside.

    A hold can be suspended until a day (``suspended_until``: it keeps its
    place and is passed over before then), and lapses after the day the
    patron no longer needs it (``expires_on``).

    Like loans, a hold is its own record, kept out of the audit history.
    Deleting the patron, the record or the copy clears them from closed
    holds; while a hold is open they cannot be deleted (the API says so).
    A closed hold stops naming its patron as loans do (``anonymized_at``).
    """

    __tablename__ = "holds"

    hold_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="SET NULL", nullable=True)
    bib_record_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.bib_records.bib_record_id", ondelete="SET NULL", nullable=True,
    )
    item_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.bib_items.item_id", ondelete="SET NULL", nullable=True)
    item_level: Mapped[bool] = _flag()

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="waiting")
    suspended_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    expires_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The patron placed it themselves, in the public catalog.
    placed_online: Mapped[bool] = _flag()

    placed_at: Mapped[datetime] = timestamp_now()
    placed_by_id: Mapped[uuid.UUID | None] = _user_fk("placed_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")
    # When a copy was put aside for it, by whom, and the last day to collect it.
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ready_by_id: Mapped[uuid.UUID | None] = _user_fk("ready_by")
    pickup_by: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The loan that filled it.
    loan_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.loans.loan_id", ondelete="SET NULL", nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_id: Mapped[uuid.UUID | None] = _user_fk("closed_by")
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    patron: Mapped["LibraryPatron | None"] = relationship("LibraryPatron")
    record: Mapped["BibRecord | None"] = relationship("BibRecord")
    item: Mapped["BibItem | None"] = relationship("BibItem")

    __table_args__ = (
        CheckConstraint(
            "anonymized_at IS NULL OR (patron_id IS NULL AND closed_at IS NOT NULL)", name="check_holds_anonymized",
        ),
        CheckConstraint(_in_list("status", LIBRARY_HOLD_STATUSES), name="check_holds_status"),
        CheckConstraint(
            f"({_in_list('status', LIBRARY_HOLD_CLOSED_STATUSES)}) = (closed_at IS NOT NULL)",
            name="check_holds_closed_at",
        ),
        CheckConstraint("cancel_reason IS NULL OR status = 'cancelled'", name="check_holds_cancel_reason"),
        # An open hold is on a record; a ready one, or one on one copy, names it.
        CheckConstraint(
            f"NOT ({_in_list('status', LIBRARY_HOLD_OPEN_STATUSES)}) OR "
            "(bib_record_id IS NOT NULL AND patron_id IS NOT NULL AND (item_id IS NOT NULL OR NOT item_level))",
            name="check_holds_open",
        ),
        CheckConstraint(
            "status <> 'ready' OR (item_id IS NOT NULL AND ready_at IS NOT NULL AND pickup_by IS NOT NULL)",
            name="check_holds_ready",
        ),
        # One copy is put aside for one hold at a time.
        Index("uq_holds_ready_item", "item_id", unique=True, postgresql_where=text("status = 'ready'")),
        # A patron holds a title once, and a copy once: holds on single
        # copies of one record (the volumes of a set) are separate.
        Index(
            "uq_holds_open_patron_record", "patron_id", "bib_record_id", unique=True,
            postgresql_where=text(f"{_in_list('status', LIBRARY_HOLD_OPEN_STATUSES)} AND NOT item_level"),
        ),
        Index(
            "uq_holds_open_patron_item", "patron_id", "item_id", unique=True,
            postgresql_where=text(f"{_in_list('status', LIBRARY_HOLD_OPEN_STATUSES)} AND item_level"),
        ),
        Index(
            "ix_holds_record_queue", "bib_record_id", "placed_at",
            postgresql_where=text("status = 'waiting'"),
        ),
        Index("ix_holds_org_status", "organization_id", "status"),
        Index("ix_holds_patron", "patron_id", postgresql_where=text("patron_id IS NOT NULL")),
        Index("ix_holds_item", "item_id", postgresql_where=text("item_id IS NOT NULL")),
        {"schema": SCHEMA},
    )


LIBRARY_NOTICE_KINDS = ("hold_ready", "due_soon", "overdue", "lost")
LIBRARY_NOTICE_STATUSES = ("queued", "sent", "failed", "no_address")
#: Overdue notices a library may send for one loan, at the days it chooses.
LIBRARY_OVERDUE_NOTICE_STAGES = 3


class LibraryNotice(Base):
    """A notice to a patron about one loan or hold: a copy put aside for
    them (``hold_ready``), a loan due soon (``due_soon``), overdue
    (``overdue``, at ``stage`` 1 to 3), or declared lost and what they were
    charged for it (``lost``) (services/library_notices.py).

    Each is sent once: for a hold, once; for a loan, once for each due day
    and stage, so a renewed loan can be told of its new due day. A patron's
    notices of one kind found at one time go in one email, ``batch_id``.
    ``about_on`` is the day it is about (the due day, or the last day to
    collect), and ``title`` and ``item_label`` say what, as they were when it
    was made, so the log still reads after a record changes.

    ``status``: ``queued`` until the email is sent, then ``sent``, or
    ``failed`` (tried again, up to three ``attempts``); ``no_address`` when
    the patron has no email address, for the library to tell them another
    way: a printed letter (services/library_notice_letters.py), when it was
    printed and by whom in ``printed_at`` and ``printed_by_id``. Like loans,
    notices are their own log, kept out of the audit history.
    """

    __tablename__ = "notices"

    notice_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="SET NULL", nullable=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    stage: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))
    loan_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.loans.loan_id", ondelete="SET NULL", nullable=True)
    hold_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.holds.hold_id", ondelete="SET NULL", nullable=True)
    about_on: Mapped[date] = mapped_column(Date, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    item_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = timestamp_now()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    printed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    printed_by_id: Mapped[uuid.UUID | None] = _user_fk("printed_by")

    patron: Mapped["LibraryPatron | None"] = relationship("LibraryPatron")
    loan: Mapped["LibraryLoan | None"] = relationship("LibraryLoan")
    hold: Mapped["LibraryHold | None"] = relationship("LibraryHold")

    __table_args__ = (
        CheckConstraint(_in_list("kind", LIBRARY_NOTICE_KINDS), name="check_notices_kind"),
        CheckConstraint(_in_list("status", LIBRARY_NOTICE_STATUSES), name="check_notices_status"),
        CheckConstraint(
            f"(kind = 'overdue' AND stage BETWEEN 1 AND {LIBRARY_OVERDUE_NOTICE_STAGES}) "
            "OR (kind <> 'overdue' AND stage = 0)",
            name="check_notices_stage",
        ),
        CheckConstraint("(status = 'sent') = (sent_at IS NOT NULL)", name="check_notices_sent_at"),
        # A letter is printed for a notice that couldn't be emailed.
        CheckConstraint("printed_at IS NULL OR status = 'no_address'", name="check_notices_printed"),
        # Once for a hold; once for a loan's due day and stage.
        Index("uq_notices_hold", "hold_id", "kind", unique=True, postgresql_where=text("hold_id IS NOT NULL")),
        Index(
            "uq_notices_loan", "loan_id", "kind", "about_on", "stage", unique=True,
            postgresql_where=text("loan_id IS NOT NULL"),
        ),
        Index("ix_notices_org_created", "organization_id", "created_at"),
        Index("ix_notices_patron", "patron_id", postgresql_where=text("patron_id IS NOT NULL")),
        Index("ix_notices_batch", "batch_id"),
        {"schema": SCHEMA},
    )


class LibraryNoticeText(Base):
    """A library's own words for one kind of notice, and for overdue notices
    one stage of them: the subject, the paragraph that opens it and the one
    that closes it (services/library_notice_texts.py). A column left empty
    (NULL) is Madrona's own words; an empty opening or closing, none.
    """

    __tablename__ = "notice_texts"

    notice_text_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    stage: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))
    subject: Mapped[str | None] = mapped_column(String(200), nullable=True)
    opening: Mapped[str | None] = mapped_column(Text, nullable=True)
    closing: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint(_in_list("kind", LIBRARY_NOTICE_KINDS), name="check_notice_texts_kind"),
        CheckConstraint(
            f"(kind = 'overdue' AND stage BETWEEN 1 AND {LIBRARY_OVERDUE_NOTICE_STAGES}) "
            "OR (kind <> 'overdue' AND stage = 0)",
            name="check_notice_texts_stage",
        ),
        # A subject is one line: it goes in the email's header.
        CheckConstraint(
            "subject IS NULL OR (subject <> '' AND subject !~ '[\\r\\n]')", name="check_notice_texts_subject",
        ),
        Index("uq_notice_texts_kind", "organization_id", "kind", "stage", unique=True),
        {"schema": SCHEMA},
    )


# ============================================================================
# Fines and fees
# ============================================================================

# What a charge is for: an overdue fine (services/library_fines.py); a lost
# copy, and the fee for processing its replacement (services/library_lost.py);
# or one staff add by hand (a lost card, a damaged copy, photocopies).
LIBRARY_CHARGE_KINDS = ("overdue", "lost", "lost_processing", "manual")
LIBRARY_LOST_CHARGE_KINDS = ("lost", "lost_processing")
# What brings a charge down: money paid; a waiver, the library forgiving
# it; a cancellation, the charge made in error; the lost copy charged for
# coming back (``found``), so what was still owed no longer is. A
# ``refund`` gives back money paid on a charge that is owed back.
LIBRARY_CHARGE_ACTION_KINDS = ("payment", "waiver", "cancellation", "found", "refund")
# Actions that move money, and so say how: in, or back out.
LIBRARY_MONEY_ACTION_KINDS = ("payment", "refund")
LIBRARY_PAYMENT_METHODS = ("cash", "card", "cheque", "other")
# A set-off moves no money: what the library owes a patron back pays what
# they owe, a refund and a payment by ``set_off`` in one batch
# (services/library_fines.py, ``set_off``).
LIBRARY_ACTION_METHODS = LIBRARY_PAYMENT_METHODS + ("set_off",)


class LibraryCharge(Base):
    """Money a patron owes the library: ``amount`` charged, ``outstanding``
    still owed. Payments, waivers and cancellations (``LibraryChargeAction``)
    bring it down, never below nothing; once nothing is owed it is settled.

    An overdue fine (``kind`` ``overdue``) is about one loan and the due date
    it missed (``due_at``), counted until the copy came back or the loan was
    renewed (``overdue_until``): ``overdue_units`` days or hours. One is
    charged per loan and due date (a unique index), so a renewed loan can be
    fined again for its new due date. A ``manual`` charge says what it is
    for (``description``), and may be about a copy.

    ``title`` and ``item_label`` say what it was about as it was when
    charged, so the ledger still reads after a record changes. Charges are
    never deleted: the ledger is the record of what was owed and paid, kept
    out of the audit history like loans. Deleting the patron clears them
    from it; a patron who owes anything can't be deleted.

    A ``lost`` or ``lost_processing`` charge is about the loan declared lost
    (one of each per loan, a unique index). When the copy comes back and the
    policy refunds it, what is still owed no longer is (a ``found`` action)
    and what was paid on it is owed back to the patron (``refund_due``),
    until the library gives it back (a ``refund``).
    """

    __tablename__ = "charges"

    charge_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="SET NULL", nullable=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    outstanding: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    loan_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.loans.loan_id", ondelete="SET NULL", nullable=True)
    item_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.bib_items.item_id", ondelete="SET NULL", nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    item_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    overdue_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    overdue_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overdue_unit: Mapped[str | None] = mapped_column(String(10), nullable=True)
    refund_due: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")

    patron: Mapped["LibraryPatron | None"] = relationship("LibraryPatron")
    loan: Mapped["LibraryLoan | None"] = relationship("LibraryLoan")
    item: Mapped["BibItem | None"] = relationship("BibItem")
    actions: Mapped[list["LibraryChargeAction"]] = relationship(
        "LibraryChargeAction", back_populates="charge",
        order_by="(LibraryChargeAction.created_at, LibraryChargeAction.action_id)",
    )

    __table_args__ = (
        CheckConstraint(_in_list("kind", LIBRARY_CHARGE_KINDS), name="check_charges_kind"),
        CheckConstraint("amount > 0", name="check_charges_amount"),
        CheckConstraint("outstanding >= 0 AND outstanding <= amount", name="check_charges_outstanding"),
        CheckConstraint("refund_due >= 0 AND refund_due <= amount", name="check_charges_refund_due"),
        CheckConstraint(
            "(kind = 'overdue' AND due_at IS NOT NULL AND overdue_until > due_at AND overdue_units >= 1 AND "
            f"{_in_list('overdue_unit', LIBRARY_FINE_UNITS)}) OR "
            "(kind <> 'overdue' AND due_at IS NULL AND overdue_until IS NULL AND overdue_units IS NULL "
            "AND overdue_unit IS NULL)",
            name="check_charges_overdue",
        ),
        # One overdue fine per loan and due date.
        Index(
            "uq_charges_overdue", "loan_id", "due_at", unique=True,
            postgresql_where=text("kind = 'overdue' AND loan_id IS NOT NULL"),
        ),
        # One charge for a lost copy, and one processing fee, per loan.
        Index(
            "uq_charges_lost", "loan_id", "kind", unique=True,
            postgresql_where=text(f"{_in_list('kind', LIBRARY_LOST_CHARGE_KINDS)} AND loan_id IS NOT NULL"),
        ),
        Index("ix_charges_refund_due", "patron_id", postgresql_where=text("refund_due > 0")),
        # Whether a loan was fined: anonymizing, and the statistics, ask
        # (services/library_privacy.py).
        Index("ix_charges_loan", "loan_id", postgresql_where=text("loan_id IS NOT NULL")),
        Index("ix_charges_org_created", "organization_id", "created_at"),
        Index("ix_charges_patron", "patron_id", postgresql_where=text("patron_id IS NOT NULL")),
        {"schema": SCHEMA},
    )


class LibraryChargeAction(Base):
    """One thing done to a charge: a ``payment`` (``method``, and the
    receipt or transaction ``reference`` if any), a ``waiver`` or a
    ``cancellation`` (each with a ``note`` saying why), or ``found`` (the
    lost copy came back), each bringing down what is owed; or a ``refund``
    (``method`` and ``reference``), money paid given back. One payment,
    waiver, cancellation or refund over several charges is a row for each,
    sharing a ``batch_id``. A set-off is a refund and a payment by
    ``set_off`` sharing one: what was owed back paying what is owed, no
    money changing hands. Never changed or deleted.
    """

    __tablename__ = "charge_actions"

    action_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    charge_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.charges.charge_id", ondelete="CASCADE")
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")

    charge: Mapped["LibraryCharge"] = relationship("LibraryCharge", back_populates="actions")

    __table_args__ = (
        CheckConstraint(_in_list("kind", LIBRARY_CHARGE_ACTION_KINDS), name="check_charge_actions_kind"),
        CheckConstraint("amount > 0", name="check_charge_actions_amount"),
        CheckConstraint(
            f"({_in_list('kind', LIBRARY_MONEY_ACTION_KINDS)} AND {_in_list('method', LIBRARY_ACTION_METHODS)}) "
            f"OR (NOT {_in_list('kind', LIBRARY_MONEY_ACTION_KINDS)} AND method IS NULL AND reference IS NULL)",
            name="check_charge_actions_method",
        ),
        CheckConstraint(
            "kind IN ('payment', 'refund', 'found') OR note IS NOT NULL", name="check_charge_actions_note",
        ),
        Index("ix_charge_actions_org_created", "organization_id", "created_at"),
        Index("ix_charge_actions_charge", "charge_id"),
        Index("ix_charge_actions_batch", "batch_id"),
        {"schema": SCHEMA},
    )


# ============================================================================
# Reading room
# ============================================================================

# A request's course: placed and waiting to be fetched (``pending``), at the
# reading-room desk (``on_hold``), with the researcher (``in_use``), then back
# on the shelf (``completed``) or ``cancelled``. While it is open the copy's
# status follows it (services/library_requests.py), so no one sets it by hand.
LIBRARY_REQUEST_OPEN_STATUSES = ("pending", "on_hold", "in_use")
LIBRARY_REQUEST_CLOSED_STATUSES = ("completed", "cancelled")
LIBRARY_REQUEST_STATUSES = LIBRARY_REQUEST_OPEN_STATUSES + LIBRARY_REQUEST_CLOSED_STATUSES


class LibraryRequest(Base):
    """A patron's request to use one copy in the reading room.

    Staff fetch the copy from where it is shelved, keep it at the desk, hand
    it to the researcher and take it back, as often as the researcher needs,
    then return it to the shelf. Each time it is handed out is a
    ``LibraryRequestUse``, which is what reading-room statistics count.

    One open request holds a copy at a time (a partial unique index), and
    while it does, the copy's status says where it is: paged, awaiting pickup,
    in use.

    The request is its own record of who did what: who placed it, who first
    brought the copy to the desk, who closed it, and when. It is not copied
    into the audit history, so what a patron read is kept here only. Deleting
    the patron clears them from their past requests, which stay for the
    statistics; a patron, or a copy, with an open request cannot be deleted
    (the API says so).
    """

    __tablename__ = "requests"

    request_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="SET NULL", nullable=True)
    item_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.bib_items.item_id", ondelete="SET NULL", nullable=True)

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    # The day the researcher wants it, for a visit booked ahead; empty: as soon
    # as it can be fetched.
    needed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # What the researcher asked for within the copy ("box 3, folder 2") and
    # anything staff need to know.
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The patron asked for it themselves, in the public catalog, rather than
    # at the desk; then no staff member placed it.
    placed_online: Mapped[bool] = _flag()

    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")
    # When the copy first reached the desk (or the researcher, if handed
    # straight over), and who brought it.
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_by_id: Mapped[uuid.UUID | None] = _user_fk("delivered_by")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_id: Mapped[uuid.UUID | None] = _user_fk("closed_by")

    patron: Mapped["LibraryPatron | None"] = relationship("LibraryPatron")
    item: Mapped["BibItem | None"] = relationship("BibItem")
    uses: Mapped[list["LibraryRequestUse"]] = relationship(
        "LibraryRequestUse", back_populates="request", cascade="all, delete-orphan",
        order_by="LibraryRequestUse.issued_at",
    )

    __table_args__ = (
        CheckConstraint(_in_list("status", LIBRARY_REQUEST_STATUSES), name="check_requests_status"),
        CheckConstraint(
            f"({_in_list('status', LIBRARY_REQUEST_CLOSED_STATUSES)}) = (closed_at IS NOT NULL)",
            name="check_requests_closed_at",
        ),
        CheckConstraint(
            "cancel_reason IS NULL OR status = 'cancelled'", name="check_requests_cancel_reason",
        ),
        # One open request holds a copy at a time.
        Index(
            "uq_requests_open_item", "item_id", unique=True,
            postgresql_where=text(
                f"{_in_list('status', LIBRARY_REQUEST_OPEN_STATUSES)} AND item_id IS NOT NULL"
            ),
        ),
        Index("ix_requests_org_status", "organization_id", "status"),
        Index("ix_requests_patron", "patron_id", postgresql_where=text("patron_id IS NOT NULL")),
        Index("ix_requests_item", "item_id", postgresql_where=text("item_id IS NOT NULL")),
        {"schema": SCHEMA},
    )


class LibraryRequestUse(Base):
    """One time a requested copy was handed to the researcher, until it was
    taken back. The SAA/ACRL-RBMS statistics standard calls this a checkout:
    each hand-out counts, a copy kept on hold does not, and the time between
    hand-out and return is its usage time. At most one is open per request.
    """

    __tablename__ = "request_uses"

    use_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    request_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.requests.request_id", ondelete="CASCADE")
    issued_at: Mapped[datetime] = timestamp_now()
    issued_by_id: Mapped[uuid.UUID | None] = _user_fk("issued_by")
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    returned_by_id: Mapped[uuid.UUID | None] = _user_fk("returned_by")

    request: Mapped["LibraryRequest"] = relationship("LibraryRequest", back_populates="uses")

    __table_args__ = (
        CheckConstraint("returned_at IS NULL OR returned_at >= issued_at", name="check_request_uses_returned"),
        Index("uq_request_uses_open", "request_id", unique=True, postgresql_where=text("returned_at IS NULL")),
        Index("ix_request_uses_org_issued", "organization_id", "issued_at"),
        {"schema": SCHEMA},
    )


class LibraryVisit(Base):
    """A patron's time in the reading room: signed in at the desk as they
    arrive, signed out as they leave. Signing out for lunch and in again is a
    second visit on the same day.

    The SAA/ACRL-RBMS statistics count these: each patron once on each day
    they came (User Days), and the time they spent (User Hours), within each
    day. A patron is signed in at most once at a time (a partial unique
    index).

    Like requests, visits are their own record of who came when, kept out of
    the audit history; deleting the patron clears them from their visits,
    which stay for the statistics.
    """

    __tablename__ = "visits"

    visit_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="SET NULL", nullable=True)
    signed_in_at: Mapped[datetime] = timestamp_now()
    signed_in_by_id: Mapped[uuid.UUID | None] = _user_fk("signed_in_by")
    signed_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    signed_out_by_id: Mapped[uuid.UUID | None] = _user_fk("signed_out_by")

    patron: Mapped["LibraryPatron | None"] = relationship("LibraryPatron")

    __table_args__ = (
        CheckConstraint("signed_out_at IS NULL OR signed_out_at >= signed_in_at", name="check_visits_signed_out"),
        # A patron is signed in once at a time.
        Index(
            "uq_visits_open_patron", "patron_id", unique=True,
            postgresql_where=text("signed_out_at IS NULL AND patron_id IS NOT NULL"),
        ),
        Index("ix_visits_org_signed_in", "organization_id", "signed_in_at"),
        Index("ix_visits_patron", "patron_id", postgresql_where=text("patron_id IS NOT NULL")),
        {"schema": SCHEMA},
    )


# ============================================================================
# Record links
# ============================================================================

class BibRecordName(Base):
    """A name on a record, with its role (author, narrator...)."""

    __tablename__ = "bib_record_names"

    link_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    bib_record_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.bib_records.bib_record_id", ondelete="CASCADE")
    name_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.names.name_id", ondelete="RESTRICT")
    role: Mapped[str] = mapped_column(String(30), nullable=False, default="author")
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")

    record: Mapped["BibRecord"] = relationship("BibRecord", back_populates="name_links")
    name: Mapped["LibraryName"] = relationship("LibraryName", foreign_keys=[name_id])

    __table_args__ = (
        UniqueConstraint("bib_record_id", "name_id", "role", name="uq_bib_record_names_record_name_role"),
        CheckConstraint(_in_list("role", BIB_NAME_ROLES), name="check_bib_record_name_role"),
        Index("ix_bib_record_names_name", "organization_id", "name_id"),
        {"schema": SCHEMA},
    )


class BibRecordSubject(Base):
    """A subject heading on a record."""

    __tablename__ = "bib_record_subjects"

    link_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    bib_record_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.bib_records.bib_record_id", ondelete="CASCADE")
    subject_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.subjects.subject_id", ondelete="RESTRICT")
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")

    record: Mapped["BibRecord"] = relationship("BibRecord", back_populates="subject_links")
    subject: Mapped["LibrarySubject"] = relationship("LibrarySubject", foreign_keys=[subject_id])

    __table_args__ = (
        UniqueConstraint("bib_record_id", "subject_id", name="uq_bib_record_subjects_record_subject"),
        Index("ix_bib_record_subjects_subject", "organization_id", "subject_id"),
        {"schema": SCHEMA},
    )


# ============================================================================
# Media (one join table per entity, like collection_object_media)
# ============================================================================

class BibRecordMedia(Base):
    """A media file on a record: a cover, a title page, a digitized page."""

    __tablename__ = "bib_record_media"

    bib_record_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.bib_records.bib_record_id", ondelete="CASCADE"), primary_key=True,
    )
    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media.media.media_id", ondelete="CASCADE"), primary_key=True,
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    caption_override: Mapped[str | None] = mapped_column(String(500), nullable=True)
    usage_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = timestamp_now()
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True,
    )

    record: Mapped["BibRecord"] = relationship("BibRecord", back_populates="media_links")
    media = relationship("Media", primaryjoin="BibRecordMedia.media_id == Media.media_id")

    __table_args__ = (
        Index("ix_bib_record_media_media", "media_id"),
        Index("ix_bib_record_media_primary", "bib_record_id", "is_primary"),
        CheckConstraint(
            f"usage_type IS NULL OR {_in_list('usage_type', BIB_RECORD_MEDIA_USAGE_TYPES)}",
            name="check_bib_record_media_usage_type",
        ),
        {"schema": SCHEMA},
    )


class BibItemMedia(Base):
    """A media file on one copy: its binding, a bookplate, an inscription."""

    __tablename__ = "bib_item_media"

    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.bib_items.item_id", ondelete="CASCADE"), primary_key=True,
    )
    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media.media.media_id", ondelete="CASCADE"), primary_key=True,
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    caption_override: Mapped[str | None] = mapped_column(String(500), nullable=True)
    usage_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = timestamp_now()
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True,
    )

    item: Mapped["BibItem"] = relationship("BibItem", back_populates="media_links")
    media = relationship("Media", primaryjoin="BibItemMedia.media_id == Media.media_id")

    __table_args__ = (
        Index("ix_bib_item_media_media", "media_id"),
        Index("ix_bib_item_media_primary", "item_id", "is_primary"),
        CheckConstraint(
            f"usage_type IS NULL OR {_in_list('usage_type', BIB_ITEM_MEDIA_USAGE_TYPES)}",
            name="check_bib_item_media_usage_type",
        ),
        {"schema": SCHEMA},
    )


class BibRecordTombstone(Base):
    """A record that has left the public catalog: deleted, or hidden from it.

    OAI-PMH harvesters must be told when a record goes, or a union catalog
    keeps it for ever; the repository promises this ("deletedRecord:
    persistent"). So the library keeps a note of every record that was public
    and is not any more. Making a hidden record public again removes its note.
    Kept by session events (services/library_tombstones.py), not by routes.
    No foreign key: the record it names may be gone.
    """

    __tablename__ = "bib_record_tombstones"

    bib_record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[uuid.UUID] = _org_fk()
    record_type: Mapped[str] = mapped_column(String(20), nullable=False)
    removed_at: Mapped[datetime] = timestamp_now()

    __table_args__ = (
        Index("ix_bib_record_tombstones_org_removed", "organization_id", "removed_at"),
        {"schema": SCHEMA},
    )


# ============================================================================
# Calendar
# ============================================================================


class LibraryClosure(Base):
    """Days the library is closed besides the weekdays it always closes
    (``LibrarySettings.closed_weekdays``): a public holiday, a week for
    stocktaking, a renovation. From ``starts_on`` to ``ends_on``, both
    included. One that recurs ``every_year`` (Christmas Day, a winter break
    from 24 December to 2 January) falls on the same dates each year from
    its first, and lasts less than a year.

    Loans due on a closed day move as their loan policy says, and patrons
    can't ask from the public catalog for a copy on one
    (services/library_calendar.py). The name is shown to them.
    """

    __tablename__ = "closures"

    closure_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    every_year: Mapped[bool] = _flag()

    created_at: Mapped[datetime] = timestamp_now()
    updated_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint("ends_on >= starts_on", name="check_closures_dates"),
        # Each year's closure ends before the next one starts.
        CheckConstraint("NOT every_year OR ends_on - starts_on < 365", name="check_closures_every_year"),
        Index("ix_closures_org_starts", "organization_id", "starts_on"),
        {"schema": SCHEMA},
    )


class LibrarySettings(Base):
    """What the library says about itself: one row per organization, made
    the first time a setting is saved.

    ``marc_org_code`` identifies the library in the MARC it exports and
    harvesters collect: as the holder of each copy (852 $a, $5 on notes
    about its copies), as the owner of the record number (001 and 003), and
    as the agency that created or changed a record (040). Without one,
    records go out without those.

    ``catalog_accounts_enabled`` lets registered patrons sign in to the
    public catalog with an emailed link and see their loans, holds and
    reading-room requests (routers/discover_library_patron.py). With it on,
    ``catalog_renewals_enabled`` lets them renew loans there,
    ``catalog_holds_enabled`` place and cancel holds, and
    ``catalog_requests_enabled`` request copies to use in the reading room;
    each is off until the library turns it on, and does nothing while
    accounts are off. ``catalog_pins_enabled`` lets them sign in with their
    card number and PIN as well as by link, and choose their own PIN there
    (services/library_patron_pins.py). ``catalog_requests_note`` is what they are told when
    they request: when copies are fetched, how long they are kept at the
    desk.

    ``closed_weekdays`` are the days of the week the library is always
    closed, as ISO numbers (Monday 1 to Sunday 7), at least one day open
    (services/library_calendar.py).

    ``hold_pickup_days`` is how many days the library is open that a copy
    put aside for a hold waits on the hold shelf (services/library_holds.py).

    Notices to patrons by email (services/library_notices.py), each off until
    the library turns it on: ``notices_hold_ready`` when a copy is put aside
    for them; ``notices_due_soon_days`` days before a loan is due;
    ``notices_overdue_days``, up to three days after the due day, one notice
    each; ``notices_lost`` when a loan is declared lost, saying what they were
    charged. ``notices_footer`` ends every notice: the library's hours,
    address, telephone.

    ``currency`` is what the library's fines and charges are in (ISO 4217).
    A patron who owes ``fines_limit`` or more can't borrow, renew or place
    holds until they pay it down (empty: what they owe never stops them).

    ``anonymize_after_days``: how long after a loan ends, or a hold closes,
    it stops naming the patron (services/library_privacy.py); 0, as soon as
    the next run comes; empty, never, the patron keeps their history.

    ``patron_reads_kept_days``: how long the log of staff shown patrons'
    details keeps a day (services/library_reads.py); empty, for good.
    """

    __tablename__ = "library_settings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE"), primary_key=True,
    )
    marc_org_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    catalog_accounts_enabled: Mapped[bool] = _flag()
    catalog_renewals_enabled: Mapped[bool] = _flag()
    catalog_holds_enabled: Mapped[bool] = _flag()
    catalog_requests_enabled: Mapped[bool] = _flag()
    catalog_pins_enabled: Mapped[bool] = _flag()
    # Signing in to the public catalog with an outside OpenID Connect service
    # (services/library_patron_oidc.py); the secret is kept encrypted.
    catalog_oidc_enabled: Mapped[bool] = _flag()
    catalog_oidc_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    catalog_oidc_issuer: Mapped[str | None] = mapped_column(String(500), nullable=True)
    catalog_oidc_client_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    catalog_oidc_client_secret_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    catalog_requests_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    closed_weekdays: Mapped[list[int]] = mapped_column(
        ARRAY(SmallInteger), nullable=False, default=list, server_default=text("'{}'::smallint[]"),
    )
    hold_pickup_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7, server_default=text("7"))
    notices_hold_ready: Mapped[bool] = _flag()
    notices_due_soon_days: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    notices_overdue_days: Mapped[list[int]] = mapped_column(
        ARRAY(SmallInteger), nullable=False, default=list, server_default=text("'{}'::smallint[]"),
    )
    notices_lost: Mapped[bool] = _flag()
    notices_footer: Mapped[str | None] = mapped_column(Text, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD", server_default=text("'USD'"))
    fines_limit: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    anonymize_after_days: Mapped[int | None] = mapped_column(
        SmallInteger, nullable=True, default=0, server_default=text("0"),
    )
    patron_reads_kept_days: Mapped[int | None] = mapped_column(
        SmallInteger, nullable=True, default=365, server_default=text("365"),
    )
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint(
            f"marc_org_code IS NULL OR marc_org_code ~ '{MARC_ORG_CODE_PATTERN}'",
            name="check_library_settings_marc_org_code",
        ),
        CheckConstraint(
            "closed_weekdays <@ '{1,2,3,4,5,6,7}'::smallint[] AND cardinality(closed_weekdays) < 7",
            name="check_library_settings_closed_weekdays",
        ),
        CheckConstraint("hold_pickup_days BETWEEN 1 AND 60", name="check_library_settings_hold_pickup_days"),
        CheckConstraint(
            "NOT catalog_oidc_enabled OR (catalog_oidc_issuer IS NOT NULL AND catalog_oidc_client_id IS NOT NULL)",
            name="check_library_settings_catalog_oidc",
        ),
        CheckConstraint(
            "anonymize_after_days IS NULL OR anonymize_after_days BETWEEN 0 AND 3650",
            name="check_library_settings_anonymize_after_days",
        ),
        CheckConstraint(
            "patron_reads_kept_days IS NULL OR patron_reads_kept_days BETWEEN 1 AND 3650",
            name="check_library_settings_patron_reads_kept_days",
        ),
        CheckConstraint(
            "notices_due_soon_days IS NULL OR notices_due_soon_days BETWEEN 1 AND 14",
            name="check_library_settings_notices_due_soon_days",
        ),
        CheckConstraint(
            f"cardinality(notices_overdue_days) <= {LIBRARY_OVERDUE_NOTICE_STAGES} "
            "AND 1 <= ALL(notices_overdue_days) AND 365 >= ALL(notices_overdue_days)",
            name="check_library_settings_notices_overdue_days",
        ),
        CheckConstraint(f"currency ~ '{CURRENCY_CODE_PATTERN}'", name="check_library_settings_currency"),
        CheckConstraint("fines_limit IS NULL OR fines_limit > 0", name="check_library_settings_fines_limit"),
        {"schema": SCHEMA},
    )


#: The character sets a self-check machine may speak.
LIBRARY_SELF_CHECK_ENCODINGS = ("utf-8", "cp850", "latin-1")


class LibrarySelfCheckAccount(Base):
    """A self-check machine, or another SIP2 client (a payment kiosk, a
    proxy server checking patrons), and what it may do (app/sip2/).

    It signs in with ``login`` and a password the library is shown once;
    only the password's hash is kept. ``login`` is made by Madrona and is
    unique on the server, since a machine signs in before it says which
    library it is. A machine may sign in only from ``allowed_networks``
    (addresses or networks; empty: from anywhere).

    What it may do: ``may_lend`` lend and renew (and keep a card, which
    blocks the patron), ``may_take_returns`` check copies in,
    ``may_take_payments`` take payments towards what patrons owe. Patron
    details go to it only when ``requires_pin`` is off or the patron's PIN
    was given and right, and their address, email and telephone only when
    ``shares_contact`` is on. ``institution_id`` is how the library is named
    to it (SIP2 field AO; empty: the library's MARC organization code, else
    its web address name). ``encoding`` is the character set it speaks.

    ``recipient_id``: the other organization that runs it (an interlibrary
    loan system checking patrons, say); empty: the library's own machine.
    One another organization runs is told about a patron, and acts for
    them, only if they consented to their data going to it
    (LibraryPatronConsent), and each time is logged (LibraryDisclosure).
    """

    __tablename__ = "self_check_accounts"

    self_check_account_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    login: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(100), nullable=False)
    institution_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    may_lend: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    may_take_returns: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    may_take_payments: Mapped[bool] = _flag()
    requires_pin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    shares_contact: Mapped[bool] = _flag()
    encoding: Mapped[str] = mapped_column(String(16), nullable=False, default="utf-8", server_default=text("'utf-8'"))
    allowed_networks: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), nullable=False, default=list, server_default=text("'{}'::varchar[]"),
    )
    # No ON DELETE: a recipient an account names can't be deleted, so an
    # account never becomes the library's own by its recipient going.
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.data_recipients.recipient_id"), nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    last_signed_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_signed_in_from: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint(
            "encoding IN (" + ", ".join(f"'{e}'" for e in LIBRARY_SELF_CHECK_ENCODINGS) + ")",
            name="check_self_check_accounts_encoding",
        ),
        CheckConstraint("login ~ '^[a-z0-9]{6,64}$'", name="check_self_check_accounts_login"),
        Index("uq_self_check_accounts_login", text("lower(login)"), unique=True),
        Index("uq_self_check_accounts_org_name", "organization_id", text("lower(name)"), unique=True),
        Index("ix_self_check_accounts_recipient", "recipient_id", postgresql_where=text("recipient_id IS NOT NULL")),
        {"schema": SCHEMA},
    )

    recipient: Mapped["LibraryDataRecipient | None"] = relationship("LibraryDataRecipient")


# ============================================================================
# Patron data going to other organizations
# ============================================================================

# How a patron's consent was given or withdrawn.
LIBRARY_CONSENT_METHODS = ("desk", "form", "email", "telephone")
# How patron data left: told to a SIP2 account another organization runs, or
# downloaded by staff.
LIBRARY_DISCLOSURE_CHANNELS = ("sip2", "export")


class LibraryDataRecipient(Base):
    """Another organization the library may give patron data to, and what
    for: an interlibrary loan system checking patrons, a consortium, a
    service that prints and posts notices (services/library_sharing.py).

    Patron data goes to it only for the patrons who consented
    (LibraryPatronConsent), and each time it does is logged
    (LibraryDisclosure). A SIP2 account it runs names it
    (LibrarySelfCheckAccount.recipient_id). One that consents, accounts or
    the log name can't be deleted, only taken out of use (``is_active``
    off), when nothing more goes to it.
    """

    __tablename__ = "data_recipients"

    recipient_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # What it gets patron data for, as patrons are told when asked to agree.
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    # Who there answers for it: a name, an address.
    contact: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = timestamp_now()
    created_by_id: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by_id: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint("btrim(name) <> ''", name="check_data_recipients_name"),
        CheckConstraint("btrim(purpose) <> ''", name="check_data_recipients_purpose"),
        Index("uq_data_recipients_org_name", "organization_id", text("lower(name)"), unique=True),
        {"schema": SCHEMA},
    )


class LibraryPatronConsent(Base):
    """A patron's consent to their data going to a recipient: when and how
    it was given and who recorded it, and when and how it was withdrawn.

    A consent withdrawn is kept, so the history says what was agreed when;
    agreeing again makes a new one. At most one is current (not withdrawn)
    for each patron and recipient. Deleting the patron deletes their
    consents.
    """

    __tablename__ = "patron_consents"

    consent_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="CASCADE")
    # No ON DELETE: a recipient with consents can't be deleted (checked at
    # the end of the statement, so deleting an organization takes both).
    recipient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.data_recipients.recipient_id"), nullable=False,
    )
    given_at: Mapped[datetime] = timestamp_now()
    given_by_id: Mapped[uuid.UUID | None] = _user_fk("given_by")
    given_how: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    withdrawn_by_id: Mapped[uuid.UUID | None] = _user_fk("withdrawn_by")
    withdrawn_how: Mapped[str | None] = mapped_column(String(20), nullable=True)

    recipient: Mapped["LibraryDataRecipient"] = relationship("LibraryDataRecipient")

    __table_args__ = (
        CheckConstraint(_in_list("given_how", LIBRARY_CONSENT_METHODS), name="check_patron_consents_given_how"),
        CheckConstraint(
            f"(withdrawn_at IS NULL) = (withdrawn_how IS NULL) AND "
            f"(withdrawn_how IS NULL OR {_in_list('withdrawn_how', LIBRARY_CONSENT_METHODS)})",
            name="check_patron_consents_withdrawn",
        ),
        CheckConstraint("withdrawn_at IS NULL OR withdrawn_at >= given_at", name="check_patron_consents_order"),
        Index(
            "uq_patron_consents_current", "patron_id", "recipient_id", unique=True,
            postgresql_where=text("withdrawn_at IS NULL"),
        ),
        Index("ix_patron_consents_recipient", "organization_id", "recipient_id",
              postgresql_where=text("withdrawn_at IS NULL")),
        {"schema": SCHEMA},
    )


class LibraryDisclosure(Base):
    """Patron data that left the library: when, through what, to whom,
    about whom, and what.

    Written by the SIP2 server each time an account another organization
    runs is told about a patron or acts for them (one a patron), and by each
    download of patron data by staff: patrons, or a report naming them. A
    download for a recipient is logged once for each patron in it; one for
    the library's own use (no recipient) once, with how many patrons. A
    patron's entries stay when the patron is deleted, without saying who.
    """

    __tablename__ = "disclosures"

    disclosure_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    at: Mapped[datetime] = timestamp_now()
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    # None: downloaded for the library's own use.
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.data_recipients.recipient_id"), nullable=True,
    )
    self_check_account_id: Mapped[uuid.UUID | None] = _fk(
        f"{SCHEMA}.self_check_accounts.self_check_account_id", ondelete="SET NULL", nullable=True,
    )
    user_id: Mapped[uuid.UUID | None] = _user_fk("user_id")
    patron_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="SET NULL", nullable=True)
    # How many patrons: 1 for one patron's entry.
    patrons: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    what: Mapped[str] = mapped_column(String(500), nullable=False)

    recipient: Mapped["LibraryDataRecipient | None"] = relationship("LibraryDataRecipient")
    self_check_account: Mapped["LibrarySelfCheckAccount | None"] = relationship("LibrarySelfCheckAccount")

    __table_args__ = (
        CheckConstraint(_in_list("channel", LIBRARY_DISCLOSURE_CHANNELS), name="check_disclosures_channel"),
        CheckConstraint("patrons >= 0", name="check_disclosures_patrons"),
        CheckConstraint("channel <> 'sip2' OR recipient_id IS NOT NULL", name="check_disclosures_sip2_recipient"),
        Index("ix_disclosures_org_at", "organization_id", text("at DESC")),
        Index("ix_disclosures_patron", "patron_id", text("at DESC"), postgresql_where=text("patron_id IS NOT NULL")),
        Index("ix_disclosures_recipient", "recipient_id", text("at DESC"),
              postgresql_where=text("recipient_id IS NOT NULL")),
        {"schema": SCHEMA},
    )


#: What of a patron's a member of staff was shown (services/library_reads.py).
LIBRARY_PATRON_READ_WHAT = (
    "record",    # their record
    "list",      # their row in the list of patrons
    "loans",
    "holds",
    "requests",  # reading-room requests
    "charges",
    "notices",
    "visits",    # the sign-in register
    "blocks",
    "sharing",   # their consents, and the log of their data going elsewhere
    "history",   # the changes to their record
    "reports",   # a report on screen naming them
    "reads",     # this log
)


class LibraryPatronRead(Base):
    """A member of staff shown a patron's details: who, whose, what, and on
    what day of the library's, with how many times that day
    (services/library_reads.py).

    The day, not the moment: a moment could be matched to a loan made then,
    and the patron found by it after the loan stops naming them
    (services/library_privacy.py). A patron's rows stay when the patron is
    deleted, without saying who; a member of staff's, when they are.
    """

    __tablename__ = "patron_reads"

    read_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    patron_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.patrons.patron_id", ondelete="SET NULL", nullable=True)
    user_id: Mapped[uuid.UUID | None] = _user_fk("user_id")
    day: Mapped[date] = mapped_column(Date, nullable=False)
    what: Mapped[str] = mapped_column(String(20), nullable=False)
    times: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))

    __table_args__ = (
        CheckConstraint(_in_list("what", LIBRARY_PATRON_READ_WHAT), name="check_patron_reads_what"),
        CheckConstraint("times >= 1", name="check_patron_reads_times"),
        # Once a day for each member of staff, patron and what; both are
        # always there when a row is written.
        Index("uq_patron_reads_day", "patron_id", "user_id", "day", "what", unique=True),
        Index("ix_patron_reads_org_day", "organization_id", text("day DESC")),
        Index("ix_patron_reads_user", "user_id", text("day DESC"), postgresql_where=text("user_id IS NOT NULL")),
        {"schema": SCHEMA},
    )


# ============================================================================
# Inventory
# ============================================================================

# What a scan in an inventory found (services/library_inventory.py).
LIBRARY_INVENTORY_OUTCOMES = (
    "shelf",       # on the shelf, as its status says
    "on_loan",     # on loan: never checked in
    "status",      # its status puts it elsewhere: paged, in use, on the hold shelf, in transit, in processing
    "found",       # was missing: on the shelf again
    "lost",        # declared lost: to be taken back at the desk, which settles its charges
    "withdrawn",   # withdrawn from the collection
    "unknown",     # no copy has this barcode
    "again",       # scanned already in this inventory
)
LIBRARY_INVENTORY_STATUSES = ("open", "closed")


class LibraryInventory(Base):
    """An inventory (stocktaking) of a shelving location and those inside it,
    from ``call_number_from`` to ``call_number_to`` when given (shelf order:
    services/library_call_numbers.py).

    Staff scan what is there; each scan says what the copy is doing
    (``LibraryInventoryScan``). What should be there and was not seen is
    what services/library_inventory.py lists, and staff may mark it missing
    (``marked_missing`` counts how many were). Once ``closed``, nothing more
    is scanned or marked.
    """

    __tablename__ = "inventories"

    inventory_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    location_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.shelving_locations.location_id", ondelete="RESTRICT")
    call_number_from: Mapped[str | None] = mapped_column(String(100), nullable=True)
    call_number_to: Mapped[str | None] = mapped_column(String(100), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", server_default="open")
    marked_missing: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_by_id: Mapped[uuid.UUID | None] = _user_fk("started_by")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_id: Mapped[uuid.UUID | None] = _user_fk("closed_by")

    location: Mapped["ShelvingLocation"] = relationship("ShelvingLocation", foreign_keys=[location_id])

    __table_args__ = (
        CheckConstraint(_in_list("status", LIBRARY_INVENTORY_STATUSES), name="check_inventories_status"),
        CheckConstraint("(status = 'closed') = (closed_at IS NOT NULL)", name="check_inventories_closed"),
        CheckConstraint("marked_missing >= 0", name="check_inventories_marked_missing"),
        Index("ix_inventories_org_started", "organization_id", "started_at"),
        {"schema": SCHEMA},
    )


class LibraryInventoryScan(Base):
    """One barcode scanned in an inventory, and what it found: ``outcome``
    (LIBRARY_INVENTORY_OUTCOMES); ``misplaced``, shelved outside the
    inventory's location or call numbers (``belongs_at`` says where, as it
    was then); ``out_of_order``, before the copy scanned on the shelf just
    before it; ``item_status``, the copy's status when scanned. A copy that
    is deleted later leaves its scan, without the copy.
    """

    __tablename__ = "inventory_scans"

    scan_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    inventory_id: Mapped[uuid.UUID] = _fk(f"{SCHEMA}.inventories.inventory_id", ondelete="CASCADE")
    barcode: Mapped[str] = mapped_column(String(100), nullable=False)
    item_id: Mapped[uuid.UUID | None] = _fk(f"{SCHEMA}.bib_items.item_id", ondelete="SET NULL", nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    item_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    misplaced: Mapped[bool] = _flag()
    belongs_at: Mapped[str | None] = mapped_column(String(500), nullable=True)
    out_of_order: Mapped[bool] = _flag()
    scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scanned_by_id: Mapped[uuid.UUID | None] = _user_fk("scanned_by")

    item: Mapped["BibItem | None"] = relationship("BibItem")

    __table_args__ = (
        CheckConstraint(_in_list("outcome", LIBRARY_INVENTORY_OUTCOMES), name="check_inventory_scans_outcome"),
        Index("ix_inventory_scans_inventory", "inventory_id", "scanned_at"),
        Index("ix_inventory_scans_item", "item_id"),
        {"schema": SCHEMA},
    )


# The periods a saved report may run for, worked out on the library's day
# each time it runs (services/library_report_views.py); "dates": its own.
LIBRARY_REPORT_PERIODS = (
    "this_month", "last_month", "this_year", "last_year", "last_30_days", "last_12_months", "dates",
)


class LibrarySavedReport(Base):
    """One of the library's ready-made reports (services/library_reports.py),
    with its options and the library's view of it (which columns, in what
    order, sorted how, which rows), saved under a name to run again
    (services/library_report_views.py)."""

    __tablename__ = "saved_reports"

    saved_report_id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    report_key: Mapped[str] = mapped_column(String(40), nullable=False)
    # For a report over a period.
    period: Mapped[str | None] = mapped_column(String(20), nullable=True)
    start_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # NO ACTION: a location a saved report names isn't deleted under it.
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.shelving_locations.location_id"), nullable=True,
    )
    min_days: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    kinds: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), nullable=False, default=list, server_default=text("'{}'::varchar[]"),
    )
    # Empty: every column, in the report's order.
    columns: Mapped[list[str]] = mapped_column(
        ARRAY(String(60)), nullable=False, default=list, server_default=text("'{}'::varchar[]"),
    )
    sort: Mapped[str | None] = mapped_column(String(60), nullable=True)
    descending: Mapped[bool] = _flag()
    # [{"field": ..., "op": ..., "value": ...}]
    filters: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime] = timestamp_now()
    created_by: Mapped[uuid.UUID | None] = _user_fk("created_by")
    updated_at: Mapped[datetime] = timestamp_now()
    updated_by: Mapped[uuid.UUID | None] = _user_fk("updated_by")

    __table_args__ = (
        CheckConstraint("btrim(name) <> ''", name="check_saved_reports_name"),
        CheckConstraint(
            f"period IS NULL OR {_in_list('period', LIBRARY_REPORT_PERIODS)}", name="check_saved_reports_period",
        ),
        # Its own dates only for "dates", and then both.
        CheckConstraint(
            "CASE WHEN period = 'dates' THEN start_on IS NOT NULL AND end_on IS NOT NULL "
            "ELSE start_on IS NULL AND end_on IS NULL END",
            name="check_saved_reports_dates",
        ),
        CheckConstraint("start_on IS NULL OR start_on <= end_on", name="check_saved_reports_order"),
        CheckConstraint("min_days IS NULL OR min_days BETWEEN 1 AND 3650", name="check_saved_reports_min_days"),
        Index("uq_saved_reports_name", "organization_id", text("lower(name)"), unique=True),
        Index("ix_saved_reports_location", "location_id", postgresql_where=text("location_id IS NOT NULL")),
        {"schema": SCHEMA},
    )


class LibraryCoverCheck(Base):
    """When a record was last looked up for a cover by its ISBN and none was
    found (services/library_covers.py), kept apart from the record so the
    lookup is neither in its history nor a change harvesters collect."""

    __tablename__ = "cover_checks"

    bib_record_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.bib_records.bib_record_id", ondelete="CASCADE"), primary_key=True,
    )
    organization_id: Mapped[uuid.UUID] = _org_fk()
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_cover_checks_org", "organization_id"),
        {"schema": SCHEMA},
    )


__all__ = [
    "BIB_COPY_NOTE_PRIVATE_BY_DEFAULT",
    "BIB_COPY_NOTE_TYPES",
    "BIB_ITEM_CIRCULATION_STATUSES",
    "BIB_ITEM_FLAGS",
    "BIB_ITEM_MEDIA_USAGE_TYPES",
    "BIB_ITEM_STAFF_STATUSES",
    "BIB_ITEM_STATUSES",
    "BIB_NAME_ROLES",
    "BIB_RECORD_MEDIA_USAGE_TYPES",
    "BIB_RECORD_TYPES",
    "CLOSED_DAY_DUE_RULES",
    "CURRENCY_CODE_PATTERN",
    "LIBRARY_CHARGE_ACTION_KINDS",
    "LIBRARY_CHARGE_KINDS",
    "LIBRARY_LOST_CHARGE_KINDS",
    "LIBRARY_MONEY_ACTION_KINDS",
    "LIBRARY_FINE_UNITS",
    "LIBRARY_PAYMENT_METHODS",
    "LIBRARY_ACTION_METHODS",
    "LIBRARY_LOAN_CHANNELS",
    "LIBRARY_RENEWAL_CHANNELS",
    "LIBRARY_HOLD_CLOSED_STATUSES",
    "LIBRARY_HOLD_OPEN_STATUSES",
    "LIBRARY_HOLD_STATUSES",
    "LIBRARY_NAME_TYPES",
    "LIBRARY_NOTICE_KINDS",
    "LIBRARY_NOTICE_STATUSES",
    "LIBRARY_OVERDUE_NOTICE_STAGES",
    "LOAN_PERIOD_UNITS",
    "LIBRARY_REQUEST_CLOSED_STATUSES",
    "LIBRARY_REQUEST_OPEN_STATUSES",
    "LIBRARY_REQUEST_STATUSES",
    "LIBRARY_SUBJECT_TYPES",
    "LIBRARY_SUBJECT_VOCABULARIES",
    "MARC_ORG_CODE_PATTERN",
    "PROVENANCE_ROLES",
    "BibCopyNote",
    "BibHolding",
    "BibItem",
    "BibItemMedia",
    "BibRecord",
    "BibRecordMedia",
    "BibRecordName",
    "BibRecordSubject",
    "BibRecordTombstone",
    "LibraryCharge",
    "LibraryChargeAction",
    "LibraryCirculationRule",
    "LibraryClosure",
    "LibraryFinePolicy",
    "LibraryHold",
    "LibraryLoan",
    "LibraryLoanRenewal",
    "LibraryLoanPolicy",
    "LibraryLoanType",
    "LibraryMaterialType",
    "LibraryName",
    "LibraryNotice",
    "LibraryNoticeText",
    "LibraryPatron",
    "LibraryPatronBlock",
    "LibraryPatronCategory",
    "LibraryPatronLoginToken",
    "LibraryPatronIdentity",
    "LibraryRequest",
    "LibraryRequestUse",
    "LibrarySettings",
    "LibrarySubject",
    "LibraryVisit",
    "ShelvingLocation",
    "LIBRARY_SELF_CHECK_ENCODINGS",
    "LibrarySelfCheckAccount",
    "LIBRARY_CONSENT_METHODS",
    "LIBRARY_DISCLOSURE_CHANNELS",
    "LibraryDataRecipient",
    "LibraryDisclosure",
    "LibraryPatronConsent",
    "LIBRARY_PATRON_READ_WHAT",
    "LibraryPatronRead",
    "LIBRARY_INVENTORY_OUTCOMES",
    "LIBRARY_INVENTORY_STATUSES",
    "LibraryInventory",
    "LibraryInventoryScan",
    "LibraryCoverCheck",
    "LIBRARY_REPORT_PERIODS",
    "LibrarySavedReport",
]

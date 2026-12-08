"""Request and response schemas for the Library app: bib records, holdings,
items, their name and subject links and media, and the library's own name
and subject authorities and shelving locations."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RecordType = Literal[
    "book", "serial", "pamphlet", "braille", "large_print",
    "audio", "video", "manuscript", "other",
]
ItemStatus = Literal[
    "available", "in_processing", "missing", "lost",
    "checked_out", "in_use", "paged", "awaiting_pickup", "in_transit",
]
NameRole = Literal[
    "author", "editor", "translator", "illustrator", "narrator", "transcriber",
    "compiler", "contributor", "publisher",
    "former_owner", "donor", "bookseller", "binder", "inscriber", "annotator", "autographer", "dedicatee",
    "other",
]
CopyNoteType = Literal["acquisition", "provenance", "copy_identification", "binding", "action"]
NameType = Literal["personal", "corporate", "meeting", "family"]
SubjectType = Literal["topical", "geographic", "genre_form", "chronological", "name", "title"]
SubjectVocabulary = Literal["lcsh", "lcgft", "mesh", "fast", "local", "other"]
RecordMediaUsage = Literal["cover", "title_page", "page", "spine", "other"]
ItemMediaUsage = Literal["binding", "bookplate", "inscription", "condition", "spine", "other"]

_YEAR = dict(ge=-9999, le=9999)


_CENT = Decimal("0.01")
_MONEY_MAX = Decimal("100000000")


def _money_in(value, what: str = "an amount"):
    """Money as sent: a number or a string of one, more than 0, to the cent
    at most. Empty: None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise ValueError(f"Enter {what} as a number, such as 2.50")
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValueError(f"Enter {what} as a number, such as 2.50") from None
    if not amount.is_finite():
        raise ValueError(f"Enter {what} as a number, such as 2.50")
    if amount <= 0:
        raise ValueError(f"Enter {what} more than 0")
    # Before rounding to the cent: a number with more digits than that can
    # take ("1e999999") can't be rounded, and would fail there.
    if amount >= _MONEY_MAX:
        raise ValueError(f"{what[0].upper()}{what[1:]} that large can't be recorded")
    if amount != amount.quantize(_CENT):
        raise ValueError(f"Enter {what} to the cent at most, such as 2.50")
    return amount.quantize(_CENT)


def _blank_to_none(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# ============================================================================
# Records
# ============================================================================

_RECORD_TEXT_FIELDS = (
    "title", "subtitle", "statement_of_responsibility", "edition", "place",
    "publisher", "date_display", "extent", "series_statement", "language",
    "isbn", "issn", "lccn", "oclc_number", "call_number", "format_notes", "notes",
)


class _RecordFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_type: RecordType | None = None
    title: str | None = Field(default=None, max_length=1000)
    subtitle: str | None = Field(default=None, max_length=1000)
    statement_of_responsibility: str | None = None
    edition: str | None = Field(default=None, max_length=255)
    place: str | None = Field(default=None, max_length=255)
    publisher: str | None = Field(default=None, max_length=255)
    date_display: str | None = Field(default=None, max_length=100)
    date_earliest: int | None = Field(default=None, **_YEAR)
    date_latest: int | None = Field(default=None, **_YEAR)
    extent: str | None = Field(default=None, max_length=500)
    series_statement: str | None = Field(default=None, max_length=500)
    language: str | None = Field(default=None, max_length=100)
    isbn: str | None = Field(default=None, max_length=50)
    issn: str | None = Field(default=None, max_length=20)
    lccn: str | None = Field(default=None, max_length=50)
    oclc_number: str | None = Field(default=None, max_length=50)
    call_number: str | None = Field(default=None, max_length=100)
    format_notes: str | None = None
    notes: str | None = None
    # Hidden from the public catalog.
    suppressed: bool = False
    # A brief record from the loan desk, waiting to be catalogued.
    needs_cataloging: bool = False

    @field_validator(*_RECORD_TEXT_FIELDS, mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _years_in_order(self):
        if self.date_earliest is not None and self.date_latest is not None and self.date_latest < self.date_earliest:
            raise ValueError("Latest year must be the same as or later than earliest year")
        return self


class BibRecordCreate(_RecordFields):
    record_type: RecordType = "book"
    title: str = Field(min_length=1, max_length=1000)

    @field_validator("title", mode="before")
    @classmethod
    def _title_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Title is required")
        return value


class BibRecordUpdate(_RecordFields):
    """Partial update: only the fields sent are changed."""


# ============================================================================
# Holdings and items
# ============================================================================

class _HoldingFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_id: str | None = None
    call_number: str | None = Field(default=None, max_length=100)
    holdings_statement: str | None = Field(default=None, max_length=1000)
    shelving_notes: str | None = None
    public_note: str | None = None
    staff_note: str | None = None
    # Hidden from the public catalog, while the record stays shown.
    suppressed: bool = False

    @field_validator(
        "location_id", "call_number", "holdings_statement", "shelving_notes",
        "public_note", "staff_note", mode="before",
    )
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class BibHoldingCreate(_HoldingFields):
    pass


class BibHoldingUpdate(_HoldingFields):
    pass


class _ItemFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Where the copy is, when not where its holding is (None: the holding's),
    # and where it is for now.
    location_id: str | None = None
    temporary_location_id: str | None = None
    call_number: str | None = Field(default=None, max_length=100)
    # What the copy is and how it lends (the library's own types), and a loan
    # type for now.
    material_type_id: str | None = None
    loan_type_id: str | None = None
    temporary_loan_type_id: str | None = None
    barcode: str | None = Field(default=None, max_length=100)
    copy_number: str | None = Field(default=None, max_length=50)
    enumeration: str | None = Field(default=None, max_length=255)
    chronology: str | None = Field(default=None, max_length=255)
    # Staff may set only some statuses; services/library_items.py checks
    # which, so the refusal can say why.
    status: ItemStatus | None = None
    condition_note: str | None = None
    # What replacing the copy would cost; charged when a loan of it is
    # declared lost, if the fine policy charges replacement costs.
    replacement_cost: Decimal | None = None

    # Flags: each with the date it was set (None: not known) and a reason.
    withdrawn: bool | None = None
    withdrawn_on: date | None = None
    withdrawn_reason: str | None = Field(default=None, max_length=500)
    damaged: bool | None = None
    damaged_on: date | None = None
    damaged_reason: str | None = Field(default=None, max_length=500)
    not_for_loan: bool | None = None
    not_for_loan_on: date | None = None
    not_for_loan_reason: str | None = Field(default=None, max_length=500)
    restricted: bool | None = None
    restricted_on: date | None = None
    restricted_reason: str | None = Field(default=None, max_length=500)

    @field_validator(
        "location_id", "temporary_location_id", "call_number",
        "material_type_id", "loan_type_id", "temporary_loan_type_id",
        "barcode", "copy_number", "enumeration", "chronology", "condition_note",
        "withdrawn_reason", "damaged_reason", "not_for_loan_reason", "restricted_reason", mode="before",
    )
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @field_validator("replacement_cost", mode="before")
    @classmethod
    def _cost(cls, value):
        return _money_in(value, "the replacement cost")


class BibItemCreate(_ItemFields):
    status: ItemStatus = "available"


class BibItemUpdate(_ItemFields):
    pass


# ============================================================================
# Notes about the library's copy
# ============================================================================

class _CopyNoteFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note_type: CopyNoteType | None = None
    # One MARC field holds at most 9,999 bytes.
    text: str | None = Field(default=None, max_length=9000)
    # MARC $3: which part the note is about, in the cataloger's words ("Copy 2", "v. 3").
    materials_specified: str | None = Field(default=None, max_length=500)
    is_private: bool | None = None
    # Narrow the note to one holding or one item of the record; neither means
    # the library's copy of the record.
    holding_id: str | None = None
    item_id: str | None = None

    @field_validator("text", "materials_specified", "holding_id", "item_id", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _one_scope(self):
        if self.holding_id and self.item_id:
            raise ValueError("A note is about one holding or one item, not both.")
        return self


class BibCopyNoteCreate(_CopyNoteFields):
    note_type: CopyNoteType

    @model_validator(mode="after")
    def _has_text(self):
        if not self.text:
            raise ValueError("Enter the note.")
        return self


class BibCopyNoteUpdate(_CopyNoteFields):
    @model_validator(mode="after")
    def _text_not_cleared(self):
        if "text" in self.model_fields_set and not self.text:
            raise ValueError("Enter the note.")
        if "note_type" in self.model_fields_set and self.note_type is None:
            raise ValueError("Choose the kind of note.")
        if "is_private" in self.model_fields_set and self.is_private is None:
            raise ValueError("Say whether the note is private.")
        return self


# ============================================================================
# Authority links
# ============================================================================

class BibSubjectAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_id: str


class BibNameAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name_id: str
    role: NameRole = "author"


# ============================================================================
# Name and subject authorities, shelving locations
# ============================================================================

def _strip_list(value):
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("Must be a list of strings")
    cleaned = []
    for v in value:
        if not isinstance(v, str):
            raise ValueError("Must be a list of strings")
        v = v.strip()
        if v and v not in cleaned:
            cleaned.append(v)
    return cleaned or None


class _NameFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name_type: NameType | None = None
    heading: str | None = Field(default=None, max_length=500)
    dates: str | None = Field(default=None, max_length=100)
    variant_forms: list[str] | None = None
    lcnaf_id: str | None = Field(default=None, max_length=50)
    viaf_id: str | None = Field(default=None, max_length=50)
    notes: str | None = None

    @field_validator("heading", "dates", "lcnaf_id", "viaf_id", "notes", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @field_validator("variant_forms", mode="before")
    @classmethod
    def _variants(cls, value):
        return _strip_list(value)


class LibraryNameCreate(_NameFields):
    name_type: NameType = "personal"
    heading: str = Field(min_length=1, max_length=500)

    @field_validator("heading", mode="before")
    @classmethod
    def _heading_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Heading is required")
        return value


class LibraryNameUpdate(_NameFields):
    """Partial update: only the fields sent are changed."""


class _SubjectFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    heading: str | None = Field(default=None, max_length=1000)
    subject_type: SubjectType | None = None
    vocabulary: SubjectVocabulary | None = None
    authority_id: str | None = Field(default=None, max_length=100)
    notes: str | None = None

    @field_validator("heading", "authority_id", "notes", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibrarySubjectCreate(_SubjectFields):
    heading: str = Field(min_length=1, max_length=1000)
    subject_type: SubjectType = "topical"
    vocabulary: SubjectVocabulary = "lcsh"

    @field_validator("heading", mode="before")
    @classmethod
    def _heading_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Heading is required")
        return value


class LibrarySubjectUpdate(_SubjectFields):
    """Partial update: only the fields sent are changed."""


class _LocationFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_id: str | None = None
    name: str | None = Field(default=None, max_length=255)
    code: str | None = Field(default=None, max_length=50)
    notes: str | None = None
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=100000)

    @field_validator("parent_id", "name", "code", "notes", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class ShelvingLocationCreate(_LocationFields):
    name: str = Field(min_length=1, max_length=255)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=100000)

    @field_validator("name", mode="before")
    @classmethod
    def _name_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Name is required")
        return value


class ShelvingLocationUpdate(_LocationFields):
    """Partial update: only the fields sent are changed."""


class _TypeFields(BaseModel):
    """A material type or a loan type."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=100)
    code: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=100000)

    @field_validator("name", "code", "description", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryTypeCreate(_TypeFields):
    name: str = Field(min_length=1, max_length=100)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=100000)

    @field_validator("name", mode="before")
    @classmethod
    def _name_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Name is required")
        return value


class LibraryTypeUpdate(_TypeFields):
    """Partial update: only the fields sent are changed."""


class LibraryPatronCategoryCreate(LibraryTypeCreate):
    # Months a registration in the category lasts; empty: it does not end.
    registration_months: int | None = Field(default=None, ge=1, le=1200)
    # Its patrons belong to the library or its parent organization: internal
    # users in the reading-room statistics.
    associated: bool = False
    # Holds its patrons may have open at once; empty: no limit.
    max_holds: int | None = Field(default=None, ge=1, le=1000)


class LibraryPatronCategoryUpdate(LibraryTypeUpdate):
    """Partial update: only the fields sent are changed."""

    registration_months: int | None = Field(default=None, ge=1, le=1200)
    associated: bool = False
    max_holds: int | None = Field(default=None, ge=1, le=1000)


# Something with an @ and a dot after it, and no spaces: enough to catch a
# slip, without refusing an address a mail server would take.
# An email address, as the patron form and the patron loader take one.
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class _PatronFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card_number: str | None = Field(default=None, max_length=64)
    family_name: str | None = Field(default=None, max_length=200)
    given_names: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=50)
    address: str | None = Field(default=None, max_length=2000)
    affiliation: str | None = Field(default=None, max_length=300)
    research_topic: str | None = Field(default=None, max_length=4000)
    category_id: str | None = None
    registered_on: date | None = None
    expires_on: date | None = None
    identity_checked_on: date | None = None
    rules_accepted_on: date | None = None
    notes: str | None = Field(default=None, max_length=10000)

    @field_validator(
        "card_number", "family_name", "given_names", "email", "phone", "address",
        "affiliation", "research_topic", "category_id", "notes", mode="before",
    )
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        if value is not None and not EMAIL_PATTERN.match(value):
            raise ValueError("Enter an email address such as name@example.org")
        return value

    @model_validator(mode="after")
    def _expires_after_registered(self):
        if self.registered_on and self.expires_on and self.expires_on < self.registered_on:
            raise ValueError("The registration cannot end before it starts")
        return self


class LibraryPatronCreate(_PatronFields):
    family_name: str = Field(min_length=1, max_length=200)

    @field_validator("family_name", mode="before")
    @classmethod
    def _family_name_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Family name is required")
        return value


class LibraryPatronUpdate(_PatronFields):
    """Partial update: only the fields sent are changed."""


class LibraryPatronLoadProblem(BaseModel):
    # The line of the file the row starts on; the header is line 1.
    line: int
    message: str


class LibraryPatronLoadChange(BaseModel):
    line: int
    card_number: str
    action: Literal["create", "update"]
    name: str
    # The columns an update changes.
    fields: list[str] = []


class LibraryPatronLoadOut(BaseModel):
    """What loading a file of patrons would do (dry_run), or did."""
    dry_run: bool
    # Patrons' rows in the file, and what comes of them.
    rows: int
    create: int
    update: int
    unchanged: int
    skip: int
    # Columns neither Madrona nor Koha names, so not read.
    ignored_columns: list[str] = []
    # The first 200 problems, and how many there are; any stops the load.
    problems: list[LibraryPatronLoadProblem] = []
    problems_total: int = 0
    # The first 200 patrons registered or changed.
    changes: list[LibraryPatronLoadChange] = []


class LibraryNameOut(BaseModel):
    name_id: str
    name_type: str
    heading: str
    dates: str | None = None
    variant_forms: list[str] | None = None
    lcnaf_id: str | None = None
    viaf_id: str | None = None
    notes: str | None = None
    record_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class LibraryNameListResponse(BaseModel):
    items: list[LibraryNameOut]
    total: int
    limit: int
    offset: int


class LibrarySubjectOut(BaseModel):
    subject_id: str
    heading: str
    subject_type: str
    vocabulary: str
    authority_id: str | None = None
    notes: str | None = None
    record_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class LibrarySubjectListResponse(BaseModel):
    items: list[LibrarySubjectOut]
    total: int
    limit: int
    offset: int


class ShelvingLocationOut(BaseModel):
    location_id: str
    parent_id: str | None = None
    name: str
    code: str | None = None
    path: str
    depth: int = 0
    notes: str | None = None
    is_active: bool = True
    sort_order: int = 0
    holding_count: int = 0
    # Copies whose own or temporary location this is (each copy once).
    item_count: int = 0
    child_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class ShelvingLocationListResponse(BaseModel):
    items: list[ShelvingLocationOut]
    total: int


class _ListEntryOut(BaseModel):
    name: str
    code: str | None = None
    description: str | None = None
    is_active: bool = True
    sort_order: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class _TypeOut(_ListEntryOut):
    # Copies that have it (a loan type: as theirs or for now; each copy once).
    item_count: int = 0


class LibraryMaterialTypeOut(_TypeOut):
    material_type_id: str


class LibraryLoanTypeOut(_TypeOut):
    loan_type_id: str


class LibraryMaterialTypeListResponse(BaseModel):
    items: list[LibraryMaterialTypeOut]
    total: int


class LibraryLoanTypeListResponse(BaseModel):
    items: list[LibraryLoanTypeOut]
    total: int


class LibraryPatronCategoryOut(_ListEntryOut):
    patron_category_id: str
    registration_months: int | None = None
    associated: bool = False
    max_holds: int | None = None
    # Patrons in the category.
    patron_count: int = 0


class LibraryPatronCategoryListResponse(BaseModel):
    items: list[LibraryPatronCategoryOut]
    total: int


PatronStatus = Literal["current", "expired"]


class LibraryPatronSummaryOut(BaseModel):
    """What the patron list shows: enough to find someone, not their address."""

    patron_id: str
    card_number: str | None = None
    family_name: str
    given_names: str | None = None
    # "Family, Given" as libraries file names.
    display_name: str
    email: str | None = None
    category_id: str | None = None
    category_name: str | None = None
    registered_on: str | None = None
    expires_on: str | None = None
    # Expired: the registration ended before today.
    status: PatronStatus = "current"
    # A block is in force today, so they cannot place requests or be handed
    # anything.
    blocked: bool = False


class LibraryPatronIdentityOut(BaseModel):
    """A patron's account at the library's sign-in service, linked by them
    (services/library_patron_oidc.py). Its id there is never shown."""
    issuer: str
    linked_at: str | None = None
    last_used_at: str | None = None


class LibraryPatronOut(LibraryPatronSummaryOut):
    phone: str | None = None
    address: str | None = None
    affiliation: str | None = None
    research_topic: str | None = None
    identity_checked_on: str | None = None
    rules_accepted_on: str | None = None
    notes: str | None = None
    # How long a renewal adds: the category's registration period, if any.
    category_registration_months: int | None = None
    # Their PIN, for the public catalog and self-check machines: whether they
    # have one and since when, and, after too many wrong ones, until when it
    # is locked. Never the PIN.
    pin_set: bool = False
    pin_set_at: str | None = None
    pin_locked_until: str | None = None
    # Their linked account at the library's sign-in service, if any.
    sign_in_service: LibraryPatronIdentityOut | None = None
    created_at: str | None = None
    updated_at: str | None = None


class LibraryPatronPinSet(BaseModel):
    """A PIN staff give a patron: one they chose, typed at the desk."""

    model_config = ConfigDict(extra="forbid")

    pin: str = Field(..., max_length=200)


class LibraryPatronListResponse(BaseModel):
    items: list[LibraryPatronSummaryOut]
    total: int
    limit: int
    offset: int


class _BlockFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Why, for staff only.
    reason: str | None = Field(default=None, max_length=2000)
    # What the patron is told: read out at the desk, and shown to them in the
    # public catalog once patrons sign in there.
    message: str | None = Field(default=None, max_length=1000)
    starts_on: date | None = None
    # Empty: until it is lifted.
    ends_on: date | None = None

    @field_validator("reason", "message", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _ends_after_starts(self):
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("The block cannot end before it starts")
        return self


class LibraryPatronBlockCreate(_BlockFields):
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def _reason_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Say why the patron is blocked")
        return value


class LibraryPatronBlockUpdate(_BlockFields):
    """Partial update: only the fields sent are changed."""


class LibraryPatronBlockLift(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


BlockState = Literal["in_force", "upcoming", "ended", "lifted"]


class LibraryPatronBlockOut(BaseModel):
    block_id: str
    patron_id: str
    reason: str
    message: str | None = None
    starts_on: str
    ends_on: str | None = None
    # Today: in force, not started yet, past its last day, or lifted.
    state: BlockState
    lifted_at: str | None = None
    lifted_by: str | None = None
    lift_reason: str | None = None
    created_at: str | None = None
    created_by: str | None = None
    updated_at: str | None = None


class LibraryPatronBlockListResponse(BaseModel):
    items: list[LibraryPatronBlockOut]


# ============================================================================
# Loan policies and circulation rules
# ============================================================================

LoanPeriodUnit = Literal["hours", "days", "weeks", "months"]
# A loan due on a day the library is closed: due at the end of the next open
# day, of the last open day before, or as it falls.
ClosedDayDue = Literal["next_open_day", "previous_open_day", "keep"]


class _LoanPolicyFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    # False: copies under it are for use in the library only.
    loanable: bool | None = None
    loan_period: int | None = Field(default=None, ge=1, le=1000)
    loan_period_unit: LoanPeriodUnit | None = None
    max_renewals: int | None = Field(default=None, ge=0, le=100)
    # At most this many copies under the policy at once, per patron; empty: no limit.
    max_loans: int | None = Field(default=None, ge=1, le=10000)
    closed_day_due: ClosedDayDue | None = None
    # Patrons may place holds on copies lent under it.
    holds_allowed: bool | None = None
    # What loans under it are fined while overdue; empty: never fined.
    fine_policy_id: str | None = None

    @field_validator("name", "description", "fine_policy_id", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryLoanPolicyCreate(_LoanPolicyFields):
    name: str = Field(min_length=1, max_length=200)
    loanable: bool = True
    max_renewals: int = Field(default=0, ge=0, le=100)
    closed_day_due: ClosedDayDue = "next_open_day"
    holds_allowed: bool = True

    @field_validator("name", mode="before")
    @classmethod
    def _name_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Give the policy a name")
        return value


class LibraryLoanPolicyUpdate(_LoanPolicyFields):
    """Partial update: only the fields sent are changed."""


class LibraryLoanPolicyOut(BaseModel):
    loan_policy_id: str
    name: str
    description: str | None = None
    loanable: bool
    loan_period: int | None = None
    loan_period_unit: LoanPeriodUnit | None = None
    max_renewals: int = 0
    max_loans: int | None = None
    closed_day_due: ClosedDayDue = "next_open_day"
    holds_allowed: bool = True
    fine_policy: "LibraryFinePolicyRef | None" = None
    # Rules that choose it.
    rule_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class LibraryLoanPolicyListResponse(BaseModel):
    items: list[LibraryLoanPolicyOut]


# ============================================================================
# Fine policies
# ============================================================================

FineUnit = Literal["day", "hour"]


class _FinePolicyFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    # Fined this much for each day, or hour, overdue; empty: never fined for
    # being late.
    overdue_fine: Decimal | None = None
    overdue_fine_unit: FineUnit | None = None
    # Back within this many days or hours: not fined at all.
    grace_period: int | None = Field(default=None, ge=0, le=1000)
    # A loan's overdue fines come to no more than this; empty: no limit.
    max_overdue_fine: Decimal | None = None
    # Closed days (and their hours) count too.
    count_closed_days: bool | None = None
    # A loan declared lost is charged the copy's replacement cost, if it has
    # one and this is on; else the lost-item fee (empty: nothing for the
    # copy); and the processing fee.
    charge_replacement_cost: bool | None = None
    lost_item_fee: Decimal | None = None
    lost_processing_fee: Decimal | None = None
    # Refunded when the copy comes back: the charge for the copy, the
    # processing fee; only within this many days of being declared lost
    # (empty: whenever it does).
    refund_lost_fee: bool | None = None
    refund_processing_fee: bool | None = None
    lost_refund_days: int | None = Field(default=None, ge=1, le=3650)
    # A loan still out this many days after its due day is declared lost
    # automatically (empty: only by staff).
    lost_after_days: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("name", "description", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @field_validator("overdue_fine", mode="before")
    @classmethod
    def _fine(cls, value):
        return _money_in(value, "the fine")

    @field_validator("lost_item_fee", mode="before")
    @classmethod
    def _lost_fee(cls, value):
        return _money_in(value, "the lost-item fee")

    @field_validator("lost_processing_fee", mode="before")
    @classmethod
    def _processing_fee(cls, value):
        return _money_in(value, "the processing fee")

    @field_validator("max_overdue_fine", mode="before")
    @classmethod
    def _max(cls, value):
        return _money_in(value, "the most a loan is fined")


class LibraryFinePolicyCreate(_FinePolicyFields):
    name: str = Field(min_length=1, max_length=200)
    overdue_fine_unit: FineUnit = "day"
    grace_period: int = Field(default=0, ge=0, le=1000)
    count_closed_days: bool = False
    charge_replacement_cost: bool = True
    refund_lost_fee: bool = True
    refund_processing_fee: bool = False

    @field_validator("name", mode="before")
    @classmethod
    def _name_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Give the policy a name")
        return value


class LibraryFinePolicyUpdate(_FinePolicyFields):
    """Partial update: only the fields sent are changed."""


class LibraryFinePolicyRef(BaseModel):
    id: str
    name: str


class LibraryFinePolicyOut(BaseModel):
    fine_policy_id: str
    name: str
    description: str | None = None
    # Money as text, to the cent: "0.25". Empty: never fined for being late.
    overdue_fine: str | None = None
    overdue_fine_unit: FineUnit = "day"
    grace_period: int = 0
    max_overdue_fine: str | None = None
    count_closed_days: bool = False
    charge_replacement_cost: bool = True
    lost_item_fee: str | None = None
    lost_processing_fee: str | None = None
    refund_lost_fee: bool = True
    refund_processing_fee: bool = False
    lost_refund_days: int | None = None
    lost_after_days: int | None = None
    # Loan policies that name it.
    loan_policy_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class LibraryFinePolicyListResponse(BaseModel):
    items: list[LibraryFinePolicyOut]
    # The library's currency (ISO 4217).
    currency: str = "USD"


LibraryLoanPolicyOut.model_rebuild()


class _RuleFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Each empty for "any".
    location_id: str | None = None
    patron_category_id: str | None = None
    loan_type_id: str | None = None
    material_type_id: str | None = None
    loan_policy_id: str | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator(
        "location_id", "patron_category_id", "loan_type_id", "material_type_id", "loan_policy_id", "notes",
        mode="before",
    )
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryCirculationRuleCreate(_RuleFields):
    loan_policy_id: str

    @field_validator("loan_policy_id", mode="before")
    @classmethod
    def _policy_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Choose the loan policy the rule applies")
        return value


class LibraryCirculationRuleUpdate(_RuleFields):
    """Partial update: only the fields sent are changed; an empty matcher
    means "any"."""


class _Named(BaseModel):
    id: str
    name: str


class LibraryCirculationRuleOut(BaseModel):
    rule_id: str
    location: _Named | None = None
    patron_category: _Named | None = None
    loan_type: _Named | None = None
    material_type: _Named | None = None
    loan_policy: _Named
    notes: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class LibraryCirculationRuleListResponse(BaseModel):
    # Strongest first: the order rules are weighed in.
    items: list[LibraryCirculationRuleOut]


class LibraryCirculationMatchOut(BaseModel):
    """Which rule and policy apply to a copy for a patron, and whether it
    can be lent."""

    item_id: str
    barcode: str | None = None
    title: str
    patron_id: str | None = None
    patron_name: str | None = None
    # What the rules matched on.
    location: _Named | None = None
    patron_category: _Named | None = None
    loan_type: _Named | None = None
    material_type: _Named | None = None
    rule: LibraryCirculationRuleOut | None = None
    loan_policy: LibraryLoanPolicyOut | None = None
    loanable: bool
    reason: str | None = None
    # For a loan made now.
    due_at: str | None = None
    # Every rule that matched, strongest first.
    also_matched: list[LibraryCirculationRuleOut] = []


# ============================================================================
# Reading-room requests
# ============================================================================

RequestStatus = Literal["pending", "on_hold", "in_use", "completed", "cancelled"]


class LibraryRequestCreate(BaseModel):
    """A request for one copy. The patron is given by id or card number, the
    copy by id or barcode, as a desk scans them."""

    model_config = ConfigDict(extra="forbid")

    patron_id: str | None = None
    card_number: str | None = Field(default=None, max_length=64)
    item_id: str | None = None
    barcode: str | None = Field(default=None, max_length=100)
    needed_on: date | None = None
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator("patron_id", "card_number", "item_id", "barcode", "notes", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _one_of_each(self):
        if (self.patron_id is None) == (self.card_number is None):
            raise ValueError("Give the patron or their card number, not both")
        if (self.item_id is None) == (self.barcode is None):
            raise ValueError("Give the copy or its barcode, not both")
        return self


class LibraryRequestUpdate(BaseModel):
    """Partial update of an open request: only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")

    needed_on: date | None = None
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator("notes", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryRequestCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)
    # Staff went to fetch the copy and it was not there: it is marked missing.
    not_on_shelf: bool = False

    @field_validator("reason", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryRequestPatronOut(BaseModel):
    patron_id: str
    display_name: str
    card_number: str | None = None
    expires_on: str | None = None
    status: PatronStatus = "current"
    # A block is in force today: they cannot be handed anything.
    blocked: bool = False


class LibraryRequestItemOut(BaseModel):
    item_id: str
    holding_id: str
    bib_record_id: str
    title: str
    statement_of_responsibility: str | None = None
    barcode: str | None = None
    copy_number: str | None = None
    enumeration: str | None = None
    chronology: str | None = None
    # Where to find it: its temporary location, else where it is shelved,
    # and its own call number, else its holding's.
    call_number: str | None = None
    location_id: str | None = None
    location_path: str | None = None
    status: ItemStatus
    restricted: bool = False
    not_for_loan: bool = False


class LibraryRequestUseOut(BaseModel):
    use_id: str
    issued_at: str
    issued_by: str | None = None
    returned_at: str | None = None
    returned_by: str | None = None


class LibraryRequestOut(BaseModel):
    request_id: str
    status: RequestStatus
    status_label: str
    needed_on: str | None = None
    notes: str | None = None
    cancel_reason: str | None = None
    # Cleared once the patron, or the copy, is deleted; the request stays
    # for the statistics.
    patron: LibraryRequestPatronOut | None = None
    item: LibraryRequestItemOut | None = None
    # The patron asked for it in the public catalog; no staff member placed it.
    placed_online: bool = False
    created_at: str
    created_by: str | None = None
    delivered_at: str | None = None
    closed_at: str | None = None
    closed_by: str | None = None
    # How many times the copy has been handed out on this request, and since
    # when it has been out, if it is now.
    use_count: int = 0
    in_use_since: str | None = None
    uses: list[LibraryRequestUseOut] | None = None


class LibraryRequestListResponse(BaseModel):
    items: list[LibraryRequestOut]
    total: int
    limit: int
    offset: int


class _UseMeasures(BaseModel):
    checkouts: int
    # Each patron once on each day they signed in or were handed something.
    user_days: int
    unique_users: int
    usage_hours: float
    # From signing in to signing out, within each day (3.2 User Hours).
    user_hours: float = 0.0


class LibraryReadingRoomTotals(_UseMeasures):
    days_open: int
    # Handed out and not yet back: counted as checkouts, not in the hours.
    still_out: int
    sign_ins: int = 0
    # Signed in and not yet out: their visit is a user day, not in the hours.
    still_signed_in: int = 0
    average_visit_minutes: int | None = None
    user_days_per_user: float | None = None
    internal_users: int
    external_users: int
    registered_users: int
    new_registrations: int
    returning_users: int
    requests_placed: int
    requests_finished: int
    requests_cancelled: int
    checkouts_per_user_day: float | None = None
    user_days_per_day_open: float | None = None
    average_use_minutes: int | None = None


class LibraryReadingRoomMonth(_UseMeasures):
    month: str


class LibraryReadingRoomCategory(_UseMeasures):
    category_id: str | None = None
    category_name: str | None = None
    associated: bool = False
    patron_deleted: bool = False


class LibraryReadingRoomLocation(BaseModel):
    location_id: str | None = None
    location_path: str | None = None
    copy_deleted: bool = False
    checkouts: int


class LibraryReadingRoomRecord(BaseModel):
    bib_record_id: str
    title: str
    checkouts: int
    unique_users: int


class LibraryReadingRoomStatistics(BaseModel):
    """Reading-room statistics for a period, by the SAA/ACRL-RBMS measures
    (services/library_reading_room_stats.py)."""

    start: str
    end: str
    # Days are counted midnight to midnight in this time zone.
    timezone: str
    totals: LibraryReadingRoomTotals
    by_month: list[LibraryReadingRoomMonth]
    by_category: list[LibraryReadingRoomCategory]
    by_location: list[LibraryReadingRoomLocation]
    most_used: list[LibraryReadingRoomRecord]


class LibraryVisitCreate(BaseModel):
    """Sign a patron in, given by id or by card number as a desk scans it."""

    model_config = ConfigDict(extra="forbid")

    patron_id: str | None = None
    card_number: str | None = Field(default=None, max_length=64)

    @field_validator("patron_id", "card_number", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _one(self):
        if (self.patron_id is None) == (self.card_number is None):
            raise ValueError("Give the patron or their card number, not both")
        return self


class LibraryVisitSignOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # When they left; empty: now.
    at: datetime | None = None


class LibraryVisitOut(BaseModel):
    visit_id: str
    patron: LibraryRequestPatronOut | None = None
    signed_in_at: str
    signed_in_by: str | None = None
    signed_out_at: str | None = None
    signed_out_by: str | None = None
    # Signed in on an earlier day than today and not signed out.
    left_open: bool = False


class LibraryVisitListResponse(BaseModel):
    items: list[LibraryVisitOut]
    total: int
    limit: int
    offset: int
    # Everyone signed in and not yet out, whatever the filters.
    signed_in_now: int


class LibraryVisitSignOutAll(BaseModel):
    signed_out: int


class LibraryLoanCreate(BaseModel):
    """Lend a copy: the patron by id or card number, the copy by id or
    barcode, as a desk scans them."""

    model_config = ConfigDict(extra="forbid")

    patron_id: str | None = None
    card_number: str | None = Field(default=None, max_length=64)
    item_id: str | None = None
    barcode: str | None = Field(default=None, max_length=100)

    @field_validator("patron_id", "card_number", "item_id", "barcode", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _one_of_each(self):
        if (self.patron_id is None) == (self.card_number is None):
            raise ValueError("Give the patron or their card number, not both")
        if (self.item_id is None) == (self.barcode is None):
            raise ValueError("Give the copy or its barcode, not both")
        return self


class LibraryLoanCheckIn(BaseModel):
    """Check a copy in by id or by its barcode."""

    model_config = ConfigDict(extra="forbid")

    item_id: str | None = None
    barcode: str | None = Field(default=None, max_length=100)

    @field_validator("item_id", "barcode", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _one(self):
        if (self.item_id is None) == (self.barcode is None):
            raise ValueError("Give the copy or its barcode, not both")
        return self


class LibraryDeskCard(BaseModel):
    """The card scanned at the desk."""

    model_config = ConfigDict(extra="forbid")

    card_number: str = Field(min_length=1, max_length=64)

    @field_validator("card_number", mode="before")
    @classmethod
    def _strip(cls, value):
        return value.strip() if isinstance(value, str) else value


class LibraryLoanPolicyRef(BaseModel):
    id: str
    name: str
    max_renewals: int = 0


class LibraryLoanOut(BaseModel):
    loan_id: str
    # Cleared once the patron, or the copy, is deleted; the loan stays for
    # the statistics.
    patron: LibraryRequestPatronOut | None = None
    item: LibraryRequestItemOut | None = None
    loan_policy: LibraryLoanPolicyRef | None = None
    loaned_at: str
    loaned_by: str | None = None
    # The self-check machine it was lent at, when not by staff.
    lent_at_self_check: str | None = None
    due_at: str
    # The same in the library's own time: the day, and the time ("15:30")
    # only for a loan counted in hours.
    due_on: str
    due_time: str | None = None
    # Open and past its due date.
    overdue: bool = False
    renewals: int = 0
    last_renewed_at: str | None = None
    # When the loan ended: the copy came back, or (``lost_at``) was
    # declared lost.
    returned_at: str | None = None
    returned_by: str | None = None
    returned_at_self_check: str | None = None
    lost_at: str | None = None
    # Declared lost by the schedule, its fine policy's days after it was
    # due, not by staff.
    lost_automatically: bool = False
    # No longer naming the patron (services/library_privacy.py).
    anonymized: bool = False
    # Open loans whose fine policy says so: the day it will be declared lost
    # automatically.
    lost_on: str | None = None
    # A copy declared lost that was checked in after.
    found_at: str | None = None
    found_by: str | None = None
    # Open loans: what declaring it lost would charge, if anything.
    lost_fees: "LibraryLostFeesOut | None" = None
    # Checking in only: the copy was put aside for this hold, and goes to
    # the hold shelf rather than back on the shelf.
    put_aside_for: "LibraryHoldOut | None" = None
    # Checking out only: the patron's hold had another copy put aside; where
    # that copy goes now.
    other_copy_now: "LibraryHoldShelvingOut | None" = None
    # Open and overdue under a policy that fines: what it would be fined if
    # it came back now.
    fine_so_far: "LibraryLoanFineOut | None" = None
    # Checking in, renewing or declaring lost only: the overdue fine just
    # charged.
    charged: "LibraryLoanFineOut | None" = None
    # Declaring lost only: what was charged for the copy and processing.
    charged_lost: list["LibraryLostChargeOut"] = []
    # Checking in a copy declared lost only: what was refunded.
    found: "LibraryLoanFoundOut | None" = None


class LibraryLoanFineOut(BaseModel):
    amount: str
    units: int
    unit: FineUnit
    currency: str = "USD"
    charge_id: str | None = None


class LibraryLostFeesOut(BaseModel):
    # For the copy: its own replacement cost (``from_copy``), or the fine
    # policy's lost-item fee.
    for_copy: str | None = None
    from_copy: bool = False
    processing: str | None = None
    # Refunded if it comes back: the charge for the copy, the processing
    # fee, and within how many days of being declared lost (empty: any).
    refunds_copy: bool = False
    refunds_processing: bool = False
    refund_days: int | None = None
    currency: str = "USD"


class LibraryLostChargeOut(BaseModel):
    charge_id: str
    kind: str
    kind_label: str
    amount: str
    currency: str = "USD"


class LibraryLoanFoundOut(BaseModel):
    # Back in time for the policy to refund (else every charge stands).
    in_time: bool
    # What was still owed on the refunded charges, and no longer is.
    no_longer_owed: str
    # What was paid on them, now owed back to the patron.
    refund_due: str
    # Charges for the copy that stand.
    kept: list[LibraryLostChargeOut] = []
    currency: str = "USD"


class LibraryDeskPatronOut(LibraryRequestPatronOut):
    """Who is at the desk: what staff need to know before lending."""

    category_name: str | None = None
    # Why they can't borrow anything today, if they can't.
    cannot_borrow: str | None = None
    on_loan: int = 0
    overdue: int = 0
    # What they owe the library.
    owed: str = "0.00"
    currency: str = "USD"
    # On the hold shelf for them, and still to come.
    holds_ready: list["LibraryHoldOut"] = []
    holds_waiting: int = 0


class LibraryLoanListResponse(BaseModel):
    items: list[LibraryLoanOut]
    total: int
    limit: int
    offset: int


class LibraryCirculationCounts(BaseModel):
    """Loans, renewals, the two together, and the patrons who borrowed or
    renewed, each once."""
    loans: int = 0
    renewals: int = 0
    circulation: int = 0
    active_borrowers: int = 0


class LibraryCirculationGroup(LibraryCirculationCounts):
    # What the group is: a month (YYYY-MM), a type, category or location's
    # name, "A deleted copy", "No …".
    label: str
    id: str | None = None
    month: str | None = None
    record_type: str | None = None
    associated: bool | None = None
    copy_deleted: bool | None = None


class LibraryCirculationChannel(LibraryCirculationCounts):
    """Where: the desk, a self-check machine (each by name), the catalog."""
    via: Literal["desk", "self_check", "catalog"]
    machine_id: str | None = None
    label: str
    returns: int = 0


class LibraryCirculationTitle(BaseModel):
    bib_record_id: str
    title: str
    label: str
    loans: int
    renewals: int
    active_borrowers: int


class LibraryCirculationTotals(LibraryCirculationCounts):
    returns: int = 0
    returned_late: int = 0
    declared_lost: int = 0
    declared_lost_automatically: int = 0
    found: int = 0
    holds_placed: int = 0
    holds_filled: int = 0
    holds_cancelled: int = 0
    holds_expired: int = 0
    new_registrations: int = 0


class LibraryReportDefinitionOut(BaseModel):
    key: str
    title: str
    description: str
    # The permission running it takes.
    permission: str
    # What it takes: period, location, min_days, kinds.
    params: list[str]


class LibraryReportListResponse(BaseModel):
    items: list[LibraryReportDefinitionOut]


class LibraryReportColumn(BaseModel):
    field: str
    label: str


class LibraryReportOut(BaseModel):
    """A report: its first 500 rows on screen, and how many there are."""
    key: str
    title: str
    subtitle: str
    columns: list[LibraryReportColumn]
    rows: list[dict[str, Any]]
    total: int
    note: str | None = None
    # Every column the report has, shown or not, in its own order.
    all_columns: list[LibraryReportColumn] = Field(default_factory=list)


class LibraryReportFilter(BaseModel):
    field: str = Field(max_length=60)
    op: Literal["contains", "is", "at_least", "at_most"]
    value: str = Field(max_length=200)


class LibraryReportView(BaseModel):
    """Which columns, in what order, sorted how, which rows
    (services/library_report_views.py)."""
    columns: list[str] = Field(default_factory=list, max_length=60)
    sort: str | None = Field(default=None, max_length=60)
    descending: bool = False
    filters: list[LibraryReportFilter] = Field(default_factory=list, max_length=10)


ReportPeriod = Literal["this_month", "last_month", "this_year", "last_year", "last_30_days", "last_12_months", "dates"]
ReportKind = Literal["missing", "lost", "damaged", "withdrawn"]


class LibrarySavedReportCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    report_key: str = Field(max_length=40)
    period: ReportPeriod | None = None
    start: date | None = None
    end: date | None = None
    location_id: str | None = None
    min_days: int | None = Field(default=None, ge=1, le=3650)
    kinds: list[ReportKind] = Field(default_factory=list)
    view: LibraryReportView = Field(default_factory=LibraryReportView)


class LibrarySavedReportUpdate(BaseModel):
    """Only what is sent changes; the report stays the same one."""
    name: str | None = Field(default=None, min_length=1, max_length=120)
    period: ReportPeriod | None = None
    start: date | None = None
    end: date | None = None
    location_id: str | None = None
    min_days: int | None = Field(default=None, ge=1, le=3650)
    kinds: list[ReportKind] | None = None
    view: LibraryReportView | None = None


class LibrarySavedReportOut(BaseModel):
    saved_report_id: str
    name: str
    report_key: str
    report_title: str
    period: str | None = None
    period_label: str | None = None
    start: date | None = None
    end: date | None = None
    location_id: str | None = None
    location: str | None = None
    min_days: int | None = None
    kinds: list[str] = Field(default_factory=list)
    view: LibraryReportView
    created_at: datetime | None = None
    created_by: str | None = None
    updated_at: datetime | None = None
    updated_by: str | None = None


class LibrarySavedReportList(BaseModel):
    items: list[LibrarySavedReportOut]


class LibraryCirculationStatistics(BaseModel):
    """Circulation statistics for a period (services/library_circulation_stats.py)."""
    start: str
    end: str
    # Days are counted midnight to midnight in this time zone.
    timezone: str
    totals: LibraryCirculationTotals
    by_month: list[LibraryCirculationGroup]
    by_record_type: list[LibraryCirculationGroup]
    by_material_type: list[LibraryCirculationGroup]
    by_loan_type: list[LibraryCirculationGroup]
    by_category: list[LibraryCirculationGroup]
    by_location: list[LibraryCirculationGroup]
    by_channel: list[LibraryCirculationChannel]
    most_borrowed: list[LibraryCirculationTitle]


class LibraryPagingListResponse(BaseModel):
    """Requests waiting to be fetched, in shelf order."""

    items: list[LibraryRequestOut]
    total: int
    # Only requests needed on or before this day (or on no particular day).
    through: str


# ============================================================================
# Media
# ============================================================================

class BibMediaLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    media_id: str
    is_primary: bool = False
    sort_order: int = Field(default=0, ge=0, le=100000)
    caption_override: str | None = Field(default=None, max_length=500)
    usage_type: str | None = Field(default=None, max_length=50)

    @field_validator("caption_override", "usage_type", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class BibMediaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sort_order: int | None = Field(default=None, ge=0, le=100000)
    caption_override: str | None = Field(default=None, max_length=500)
    usage_type: str | None = Field(default=None, max_length=50)

    @field_validator("caption_override", "usage_type", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class BibMediaOut(BaseModel):
    media_id: str
    is_primary: bool = False
    sort_order: int = 0
    caption_override: str | None = None
    usage_type: str | None = None
    filename: str | None = None
    media_type: str | None = None
    mime_type: str | None = None
    title: str | None = None
    thumbnail_url: str | None = None
    preview_url: str | None = None
    url: str | None = None


class BibMediaListResponse(BaseModel):
    media: list[BibMediaOut]
    count: int


# ============================================================================
# Responses
# ============================================================================

class BibItemOut(BaseModel):
    item_id: str
    holding_id: str
    # The copy's own location and call number (None: its holding's), and
    # where it is for now.
    location_id: str | None = None
    location_name: str | None = None
    location_code: str | None = None
    temporary_location_id: str | None = None
    temporary_location_name: str | None = None
    temporary_location_code: str | None = None
    call_number: str | None = None
    # Where the copy is now (temporary, own, else the holding's) and its call
    # number (own, else the holding's).
    effective_location_id: str | None = None
    effective_location_name: str | None = None
    effective_location_code: str | None = None
    effective_call_number: str | None = None
    material_type_id: str | None = None
    material_type_name: str | None = None
    loan_type_id: str | None = None
    loan_type_name: str | None = None
    temporary_loan_type_id: str | None = None
    temporary_loan_type_name: str | None = None
    # How the copy lends now: its loan type for now, else its own.
    effective_loan_type_id: str | None = None
    effective_loan_type_name: str | None = None
    barcode: str | None = None
    copy_number: str | None = None
    enumeration: str | None = None
    chronology: str | None = None
    status: str
    status_changed_at: str | None = None
    condition_note: str | None = None
    # Money as text, to the cent: "35.00".
    replacement_cost: str | None = None
    withdrawn: bool = False
    withdrawn_on: str | None = None
    withdrawn_reason: str | None = None
    damaged: bool = False
    damaged_on: str | None = None
    damaged_reason: str | None = None
    not_for_loan: bool = False
    not_for_loan_on: str | None = None
    not_for_loan_reason: str | None = None
    restricted: bool = False
    restricted_on: str | None = None
    restricted_reason: str | None = None
    media_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class BibHoldingOut(BaseModel):
    holding_id: str
    bib_record_id: str
    location_id: str | None = None
    location_name: str | None = None
    location_code: str | None = None
    call_number: str | None = None
    holdings_statement: str | None = None
    shelving_notes: str | None = None
    public_note: str | None = None
    staff_note: str | None = None
    suppressed: bool = False
    items: list[BibItemOut] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None


class BibSubjectOut(BaseModel):
    link_id: str
    subject_id: str
    heading: str | None = None
    subject_type: str | None = None
    vocabulary: str | None = None
    authority_id: str | None = None
    display_order: int = 0


class BibNameOut(BaseModel):
    link_id: str
    name_id: str
    heading: str | None = None
    name_type: str | None = None
    dates: str | None = None
    role: str
    display_order: int = 0


class BibCopyNoteOut(BaseModel):
    copy_note_id: str
    bib_record_id: str
    holding_id: str | None = None
    item_id: str | None = None
    note_type: str
    text: str
    materials_specified: str | None = None
    is_private: bool = False
    # What the note is about, for display: materials specified, else the
    # holding or item it is narrowed to.
    applies_to: str | None = None
    display_order: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class BibRecordOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    bib_record_id: str
    organization_id: str
    record_type: str | None = None
    title: str | None = None
    subtitle: str | None = None
    statement_of_responsibility: str | None = None
    edition: str | None = None
    place: str | None = None
    publisher: str | None = None
    date_display: str | None = None
    date_earliest: int | None = None
    date_latest: int | None = None
    extent: str | None = None
    series_statement: str | None = None
    language: str | None = None
    isbn: str | None = None
    issn: str | None = None
    lccn: str | None = None
    oclc_number: str | None = None
    call_number: str | None = None
    format_notes: str | None = None
    notes: str | None = None
    suppressed: bool = False
    needs_cataloging: bool = False
    holding_count: int = 0
    item_count: int = 0
    holdings: list[BibHoldingOut] | None = None
    subjects: list[BibSubjectOut] | None = None
    names: list[BibNameOut] | None = None
    copy_notes: list[BibCopyNoteOut] | None = None
    created_at: str | None = None
    updated_at: str | None = None
    restricted_fields: list[str] = Field(
        default_factory=list,
        validation_alias="_restricted_fields",
        serialization_alias="_restricted_fields",
    )


class FacetBucket(BaseModel):
    value: str
    count: int


class BibRecordListResponse(BaseModel):
    items: list[BibRecordOut]
    total: int
    limit: int
    offset: int
    # Counts per value for the current results, when the search index
    # answered; None when the list came from the database instead.
    facets: dict[str, list[FacetBucket]] | None = None


# ============================================================================
# Holds
# ============================================================================

HoldStatus = Literal["waiting", "ready", "fulfilled", "cancelled", "expired"]


class _HoldDates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Passed over until this day, keeping its place.
    suspended_until: date | None = None
    # The day after which the patron no longer needs it.
    expires_on: date | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("notes", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryHoldCreate(_HoldDates):
    """A hold for a patron (by id or card number) on a title (the record),
    or on a copy (by id or barcode): with ``item_level``, that copy only;
    without, the title it is a copy of."""

    patron_id: str | None = None
    card_number: str | None = Field(default=None, max_length=100)
    bib_record_id: str | None = None
    item_id: str | None = None
    barcode: str | None = Field(default=None, max_length=100)
    item_level: bool = False

    @field_validator("patron_id", "card_number", "bib_record_id", "item_id", "barcode", mode="before")
    @classmethod
    def _blank(cls, value):
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _one_of_each(self):
        if (self.patron_id is None) == (self.card_number is None):
            raise ValueError("Give the patron or their card number, not both")
        given = sum(x is not None for x in (self.bib_record_id, self.item_id, self.barcode))
        if given != 1:
            raise ValueError("Give the record, the copy or its barcode: one of them")
        if self.item_level and self.bib_record_id is not None:
            raise ValueError("A hold on one copy names the copy")
        return self


class LibraryHoldUpdate(_HoldDates):
    """Partial update: only the fields sent are changed; empty clears."""


class LibraryHoldCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryHoldPutAside(LibraryLoanCheckIn):
    """A copy pulled from the shelf, by id or barcode."""


class LibraryHoldRecordOut(BaseModel):
    bib_record_id: str
    title: str
    statement_of_responsibility: str | None = None


class LibraryHoldOut(BaseModel):
    hold_id: str
    status: HoldStatus
    # Cleared once the patron, or the record, is deleted; the hold stays for
    # the statistics.
    patron: LibraryRequestPatronOut | None = None
    # No longer naming the patron (services/library_privacy.py).
    anonymized: bool = False
    record: LibraryHoldRecordOut | None = None
    # The copy asked for, for a hold on one copy, or the copy put aside.
    item: LibraryRequestItemOut | None = None
    item_level: bool = False
    # Waiting: its place in the title's queue, first 1.
    queue_position: int | None = None
    # Waiting, and passed over today: suspended, or past the day it's needed by.
    suspended: bool = False
    lapsed: bool = False
    suspended_until: str | None = None
    expires_on: str | None = None
    notes: str | None = None
    cancel_reason: str | None = None
    placed_online: bool = False
    placed_at: str
    placed_by: str | None = None
    ready_at: str | None = None
    # The last day to collect the copy put aside, and whether it has passed.
    pickup_by: str | None = None
    past_pickup: bool = False
    loan_id: str | None = None
    closed_at: str | None = None
    closed_by: str | None = None


class LibraryHoldListResponse(BaseModel):
    items: list[LibraryHoldOut]
    total: int
    limit: int
    offset: int


class LibraryHoldShelvingOut(BaseModel):
    """Where a copy goes now: put aside for ``hold``, or (no hold) back on
    the shelf."""

    item: LibraryRequestItemOut
    hold: LibraryHoldOut | None = None


class LibraryHoldCancelOut(BaseModel):
    hold: LibraryHoldOut
    # The copy that was put aside for it, if one was.
    copy_now: LibraryHoldShelvingOut | None = None


class LibraryHoldClearOut(BaseModel):
    # Holds not collected in time, and their copies, each put aside for the
    # next hold or back to the shelf.
    expired: int
    copies: list[LibraryHoldShelvingOut]
    # Waiting holds past the day they were needed by.
    lapsed: int


class LibraryHoldPullOut(BaseModel):
    item: LibraryRequestItemOut
    hold: LibraryHoldOut


class LibraryHoldPullListResponse(BaseModel):
    """Copies on the shelf that holds are waiting for, in shelf order."""

    items: list[LibraryHoldPullOut]


LibraryLoanOut.model_rebuild()
LibraryDeskPatronOut.model_rebuild()


# ============================================================================
# Settings
# ============================================================================

class LibrarySettingsUpdate(BaseModel):
    """Only the settings sent are changed. An empty code or note clears it."""
    model_config = ConfigDict(extra="forbid")
    marc_org_code: str | None = None
    # Registered patrons may sign in to the public catalog and see their
    # loans, holds and requests; with that on, renew loans, place holds and
    # request copies for the reading room, each as turned on.
    catalog_accounts_enabled: bool | None = None
    catalog_pins_enabled: bool | None = None
    catalog_renewals_enabled: bool | None = None
    catalog_holds_enabled: bool | None = None
    catalog_requests_enabled: bool | None = None
    # Signing in to the catalog with an outside OpenID Connect service
    # (services/library_patron_oidc.py). The secret is written, never read
    # back: empty clears it.
    catalog_oidc_enabled: bool | None = None
    catalog_oidc_label: str | None = Field(default=None, max_length=60)
    catalog_oidc_issuer: str | None = Field(default=None, max_length=500)
    catalog_oidc_client_id: str | None = Field(default=None, max_length=255)
    catalog_oidc_client_secret: str | None = Field(default=None, max_length=1000)
    # What patrons are told when they request (when copies are fetched, how
    # long they are kept at the desk).
    catalog_requests_note: str | None = Field(default=None, max_length=2000)
    # Open days a copy put aside for a hold waits on the hold shelf.
    hold_pickup_days: int | None = Field(default=None, ge=1, le=60)
    # Notices to patrons by email: when a copy is put aside for them; this
    # many days before a loan is due (empty: none); on each of these days
    # after it was due (up to three; empty: none); when a loan is declared
    # lost; and what each ends with.
    notices_hold_ready: bool | None = None
    notices_due_soon_days: int | None = Field(default=None, ge=1, le=14)
    notices_overdue_days: list[int] | None = Field(default=None, max_length=3)
    notices_lost: bool | None = None
    notices_footer: str | None = Field(default=None, max_length=2000)
    # What fines and charges are in (ISO 4217), and what a patron may owe
    # before they can't borrow, renew or place holds (empty: no limit).
    currency: str | None = None
    fines_limit: Decimal | None = None
    # How many days after a loan ends, or a hold closes, it stops naming the
    # patron: 0, at the next run; empty (null), never.
    anonymize_after_days: int | None = Field(default=None, ge=0, le=3650)
    # How long the log of staff shown patrons' details keeps a day; empty
    # (null), for good.
    patron_reads_kept_days: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, value):
        if value is None:
            return None
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z]{3}", value.strip()):
            raise ValueError("Enter the currency's three-letter code, such as USD, GBP or EUR")
        return value.strip().upper()

    @field_validator("fines_limit", mode="before")
    @classmethod
    def _limit(cls, value):
        return _money_in(value, "the limit")

    @field_validator("catalog_requests_note", "notices_footer", mode="before")
    @classmethod
    def _note(cls, value):
        return _blank_to_none(value)

    @field_validator("notices_overdue_days")
    @classmethod
    def _overdue_days(cls, value):
        if value is None:
            return []
        if any(day < 1 or day > 365 for day in value):
            raise ValueError("Overdue notices go 1 to 365 days after the due day")
        if len(set(value)) != len(value):
            raise ValueError("Choose a different day for each overdue notice")
        return sorted(value)

    @field_validator("marc_org_code", mode="before")
    @classmethod
    def _code(cls, value):
        import re

        from app.models import MARC_ORG_CODE_PATTERN

        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Enter the code as text.")
        value = value.strip()
        if not value:
            return None
        if not re.fullmatch(MARC_ORG_CODE_PATTERN, value):
            raise ValueError(
                "A MARC organization code is letters and hyphens, such as DLC or NjP; an ISIL may also have "
                "digits, / and :, such as DE-101. Up to 16 characters, with no spaces."
            )
        return value


class LibraryZ3950Connection(BaseModel):
    """Where Z39.50 clients connect: ``address`` ("host:port") when the
    server's runner has said, else this server's address and ``port``; the
    database is the portal's name."""
    address: str | None
    port: int
    database: str


class LibraryConnectionsOut(BaseModel):
    """Where other library systems reach the public catalog. None of these
    answers while ``catalog_public`` is false."""
    catalog_public: bool
    catalog_url: str
    oai_pmh_url: str
    sru_url: str
    z3950: LibraryZ3950Connection


class LibrarySettingsOut(BaseModel):
    marc_org_code: str | None
    catalog_accounts_enabled: bool = False
    catalog_pins_enabled: bool = False
    catalog_renewals_enabled: bool = False
    catalog_holds_enabled: bool = False
    catalog_requests_enabled: bool = False
    catalog_oidc_enabled: bool = False
    catalog_oidc_label: str | None = None
    catalog_oidc_issuer: str | None = None
    catalog_oidc_client_id: str | None = None
    # Whether a client secret is kept; it is never sent back.
    catalog_oidc_client_secret_set: bool = False
    # Where the sign-in service sends patrons back: to give to it.
    catalog_oidc_redirect_uri: str | None = None
    catalog_requests_note: str | None = None
    hold_pickup_days: int = 7
    notices_hold_ready: bool = False
    notices_due_soon_days: int | None = None
    notices_overdue_days: list[int] = Field(default_factory=list)
    notices_lost: bool = False
    notices_footer: str | None = None
    currency: str = "USD"
    fines_limit: str | None = None
    # Null: loans and holds keep naming the patron.
    anonymize_after_days: int | None = 0
    # Null: the log of staff shown patrons' details keeps every day.
    patron_reads_kept_days: int | None = 365


# ============================================================================
# Notices
# ============================================================================

NoticeKind = Literal["hold_ready", "due_soon", "overdue", "lost"]
NoticeStatus = Literal["queued", "sent", "failed", "no_address"]


class LibraryNoticeOut(BaseModel):
    notice_id: str
    patron: LibraryRequestPatronOut | None = None
    # About a loan or hold that no longer names the patron.
    anonymized: bool = False
    kind: NoticeKind
    kind_label: str
    # Overdue: which of the library's notices, 1 to 3; otherwise 0.
    stage: int = 0
    # What it was about, as it was when made.
    title: str | None = None
    item_label: str | None = None
    # The due day, or the last day to collect.
    about_on: str
    status: NoticeStatus
    status_label: str
    attempts: int = 0
    last_error: str | None = None
    created_at: str
    sent_at: str | None = None
    # A letter printed for a notice that couldn't be emailed.
    printed_at: str | None = None
    loan_id: str | None = None
    hold_id: str | None = None


class LibraryNoticeListResponse(BaseModel):
    items: list[LibraryNoticeOut]
    total: int
    limit: int
    offset: int
    # Whether the server sends email at all, and the library sends notices.
    email_enabled: bool
    notices_on: bool


class LibraryNoticeSendOut(BaseModel):
    sent: int
    failed: int
    no_address: int
    # Emails left for the next run.
    more: bool = False
    # Why nothing was looked for: email_off, off, busy.
    skipped: str | None = None


# ============================================================================
# Fines and charges
# ============================================================================

ChargeKind = Literal["overdue", "lost", "lost_processing", "manual"]
ChargeActionKind = Literal["payment", "waiver", "cancellation", "found", "refund"]
PaymentMethod = Literal["cash", "card", "cheque", "other"]
# How a payment or refund was made: one of those, or a set-off, what was
# owed back to the patron paying what they owe.
ActionMethod = Literal["cash", "card", "cheque", "other", "set_off"]
ChargeStatus = Literal["owed", "settled"]


class LibraryChargeCreate(BaseModel):
    """A charge staff add: the patron by id or card number, what it is
    for, and, if it is about one, the copy by id or barcode."""
    model_config = ConfigDict(extra="forbid")

    patron_id: str | None = None
    card_number: str | None = Field(default=None, max_length=100)
    amount: Decimal
    description: str = Field(max_length=500)
    item_id: str | None = None
    barcode: str | None = Field(default=None, max_length=100)

    @field_validator("patron_id", "card_number", "item_id", "barcode", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, value):
        value = _money_in(value, "the amount")
        if value is None:
            raise ValueError("Say how much to charge")
        return value

    @field_validator("description", mode="before")
    @classmethod
    def _description(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Say what the charge is for")
        return value

    @model_validator(mode="after")
    def _patron(self):
        if (self.patron_id is None) == (self.card_number is None):
            raise ValueError("Give the patron's id or card number")
        if self.item_id is not None and self.barcode is not None:
            raise ValueError("Give the copy's id or its barcode, not both")
        return self


class _ChargesChosen(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patron_id: str
    # These charges only, oldest first; empty: everything the patron owes.
    charge_ids: list[str] | None = Field(default=None, max_length=500)


class LibraryChargePay(_ChargesChosen):
    amount: Decimal
    method: PaymentMethod
    # A receipt or transaction number.
    reference: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, value):
        value = _money_in(value, "the amount paid")
        if value is None:
            raise ValueError("Say how much was paid")
        return value

    @field_validator("reference", "note", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryChargeWaive(_ChargesChosen):
    # Empty: all that is owed on them.
    amount: Decimal | None = None
    reason: str = Field(max_length=2000)

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, value):
        return _money_in(value, "the amount waived")

    @field_validator("reason", mode="before")
    @classmethod
    def _reason(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Say why it is waived")
        return value


class LibraryChargeRefund(_ChargesChosen):
    """Money owed back to a patron, given back."""
    # Empty: all that is owed back on them.
    amount: Decimal | None = None
    method: PaymentMethod
    # A receipt or transaction number.
    reference: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, value):
        return _money_in(value, "the amount given back")

    @field_validator("reference", "note", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryChargeSetOff(_ChargesChosen):
    """What the library owes a patron back, put towards what they owe (the
    charges chosen, or all): no money changes hands."""
    # Empty: as much as can be, the lesser of what is owed back and owed.
    amount: Decimal | None = None
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, value):
        return _money_in(value, "the amount set off")

    @field_validator("note", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryChargeCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def _reason(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Say why the charge was made in error")
        return value


class LibraryChargeActionOut(BaseModel):
    action_id: str
    kind: ChargeActionKind
    kind_label: str
    amount: str
    method: ActionMethod | None = None
    method_label: str | None = None
    reference: str | None = None
    note: str | None = None
    batch_id: str
    created_at: str
    created_by: str | None = None


class LibraryChargeOut(BaseModel):
    charge_id: str
    kind: ChargeKind
    kind_label: str
    # What it is for: staff's words, or "5 days overdue".
    description: str | None = None
    # Cleared once the patron is deleted.
    patron: LibraryRequestPatronOut | None = None
    loan_id: str | None = None
    item_id: str | None = None
    # The copy's barcode now, while it exists.
    barcode: str | None = None
    bib_record_id: str | None = None
    # As they were when charged.
    title: str | None = None
    item_label: str | None = None
    amount: str
    outstanding: str
    paid: str = "0.00"
    waived: str = "0.00"
    cancelled: str = "0.00"
    # A lost copy that came back: what was owed and no longer is; what was
    # paid and is owed back, and what has been given back.
    found: str = "0.00"
    refund_due: str = "0.00"
    refunded: str = "0.00"
    status: ChargeStatus
    # Overdue fines: the due date missed, until when, and how much time counted.
    due_at: str | None = None
    overdue_until: str | None = None
    overdue_units: int | None = None
    overdue_unit: FineUnit | None = None
    created_at: str
    created_by: str | None = None
    actions: list[LibraryChargeActionOut] = Field(default_factory=list)


class LibraryChargeListResponse(BaseModel):
    items: list[LibraryChargeOut]
    total: int
    limit: int
    offset: int
    currency: str = "USD"
    # Still owed on every charge the filters find, and owed back on them.
    outstanding_total: str = "0.00"
    refund_due_total: str = "0.00"
    # Listing one patron's charges: what they owe, and the library's limit;
    # and what the library owes them back.
    balance: str | None = None
    fines_limit: str | None = None
    refund_due: str | None = None


class LibraryChargeBatchOut(BaseModel):
    """A payment, waiver or refund over one or more charges; or a set-off,
    a refund and a payment of ``amount`` each."""
    batch_id: str
    kind: ChargeActionKind | Literal["set_off"]
    amount: str
    currency: str = "USD"
    charges: list[LibraryChargeOut]
    # What the patron owes now, and what the library owes them back.
    balance: str
    refund_due: str = "0.00"


class LibraryTransactionOut(LibraryChargeActionOut):
    charge_id: str
    charge_kind: ChargeKind
    charge_label: str
    charge_description: str | None = None
    title: str | None = None
    patron: LibraryRequestPatronOut | None = None


class LibraryTransactionTotals(BaseModel):
    payments: str = "0.00"
    waivers: str = "0.00"
    cancellations: str = "0.00"
    # Owed on lost copies that came back, and no longer.
    found: str = "0.00"
    # Money given back.
    refunds: str = "0.00"
    # What was owed back put towards what was owed: no money changed hands,
    # so neither among payments nor refunds.
    set_off: str = "0.00"
    # Payments by method: cash, card, cheque, other; and refunds by method.
    by_method: dict[str, str] = Field(default_factory=dict)
    refunds_by_method: dict[str, str] = Field(default_factory=dict)
    # Charged in the period, overdue fines and others.
    charged: str = "0.00"


class LibraryTransactionListResponse(BaseModel):
    items: list[LibraryTransactionOut]
    total: int
    limit: int
    offset: int
    currency: str = "USD"
    start: str
    end: str
    totals: LibraryTransactionTotals


# ============================================================================
# Calendar
# ============================================================================


class LibraryClosedWeekdaysUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # ISO weekday numbers, Monday 1 to Sunday 7.
    closed_weekdays: list[int] = Field(max_length=7)

    @field_validator("closed_weekdays")
    @classmethod
    def _weekdays(cls, value):
        if any(day < 1 or day > 7 for day in value):
            raise ValueError("Days of the week are numbered 1 (Monday) to 7 (Sunday)")
        value = sorted(set(value))
        if len(value) == 7:
            raise ValueError("The library must be open on at least one day of the week")
        return value


class _ClosureFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    starts_on: date | None = None
    ends_on: date | None = None
    every_year: bool | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryClosureCreate(_ClosureFields):
    name: str = Field(min_length=1, max_length=200)
    starts_on: date
    # Empty: the one day.
    every_year: bool = False

    @field_validator("name", mode="before")
    @classmethod
    def _name_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Give the closure a name, such as Christmas Day")
        return value


class LibraryClosureUpdate(_ClosureFields):
    """Partial update: only the fields sent are changed."""


class LibraryClosureOut(BaseModel):
    closure_id: str
    name: str
    starts_on: str
    ends_on: str
    every_year: bool = False
    # The dates it next covers, today's if it covers today; empty once a
    # one-off closure is over.
    next_starts_on: str | None = None
    next_ends_on: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class LibraryCalendarOut(BaseModel):
    closed_weekdays: list[int]
    # Coming and current first, by their next dates; then past ones, latest first.
    closures: list[LibraryClosureOut]
    # Open loans, not yet overdue, due on a day the library is closed.
    loans_due_on_closed_days: int = 0
    today: str
    time_zone: str


class LibraryCalendarDayOut(BaseModel):
    date: str
    open: bool
    # Why it is closed: the closure's name, or "Closed on Sundays".
    closed_because: str | None = None


class LibraryCalendarDaysResponse(BaseModel):
    items: list[LibraryCalendarDayOut]


class LibraryMoveDueDatesOut(BaseModel):
    moved: int


# ============================================================================
# Self-check machines (SIP2)
# ============================================================================

SelfCheckEncoding = Literal["utf-8", "cp850", "latin-1"]


class _SelfCheckFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    # How the library is named to the machine (SIP2 AO); empty: its MARC
    # organization code, else its web address name.
    institution_id: str | None = Field(default=None, max_length=64)
    may_lend: bool | None = None
    may_take_returns: bool | None = None
    may_take_payments: bool | None = None
    requires_pin: bool | None = None
    shares_contact: bool | None = None
    encoding: SelfCheckEncoding | None = None
    # Addresses or networks it may sign in from; empty: anywhere.
    allowed_networks: list[str] | None = Field(default=None, max_length=50)
    is_active: bool | None = None
    # The other organization that runs it (a data recipient); null: the
    # library's own machine.
    recipient_id: str | None = None

    @field_validator("name", "institution_id", "recipient_id", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)

    @field_validator("institution_id")
    @classmethod
    def _no_separator(cls, value):
        if value is not None and "|" in value:
            raise ValueError("The name given to machines can't contain |")
        return value


class LibrarySelfCheckCreate(_SelfCheckFields):
    name: str = Field(..., min_length=1, max_length=200)


class LibrarySelfCheckUpdate(_SelfCheckFields):
    """Only the fields sent are changed."""


class LibrarySelfCheckOut(BaseModel):
    self_check_account_id: str
    name: str
    login: str
    institution_id: str | None = None
    # What machines are told the library is called (AO), now.
    institution_sent: str
    may_lend: bool
    may_take_returns: bool
    may_take_payments: bool
    requires_pin: bool
    shares_contact: bool
    encoding: SelfCheckEncoding
    allowed_networks: list[str]
    is_active: bool
    # The other organization that runs it; null: the library's own.
    recipient_id: str | None = None
    recipient_name: str | None = None
    last_signed_in_at: str | None = None
    last_signed_in_from: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class LibrarySelfCheckCreated(LibrarySelfCheckOut):
    # Shown this once; only its hash is kept.
    password: str


class LibrarySelfCheckPassword(BaseModel):
    login: str
    password: str


class LibrarySelfCheckServer(BaseModel):
    # Where machines connect ("host:port"), if the server says; else only the port.
    address: str | None = None
    port: int
    tls: bool


class LibrarySelfCheckListResponse(BaseModel):
    items: list[LibrarySelfCheckOut]
    server: LibrarySelfCheckServer


# ============================================================================
# Inventories (services/library_inventory.py)
# ============================================================================

class LibraryInventoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    location_id: str
    call_number_from: str | None = Field(default=None, max_length=100)
    call_number_to: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator("name", mode="before")
    @classmethod
    def _name_required(cls, value):
        value = _blank_to_none(value)
        if value is None:
            raise ValueError("Give the inventory a name, such as Reading Room, spring")
        return value

    @field_validator("call_number_from", "call_number_to", "notes", mode="before")
    @classmethod
    def _blank(cls, value):
        return _blank_to_none(value)


class LibraryInventoryScanRequest(BaseModel):
    """Barcodes in the order they were read: one, as scanned at the shelf, or
    a handheld scanner's file of them."""
    barcodes: list[str] = Field(min_length=1, max_length=1000)


class LibraryInventoryMarkMissing(BaseModel):
    item_ids: list[str] = Field(min_length=1, max_length=5000)


class LibraryInventoryCounts(BaseModel):
    scanned: int
    copies: int
    by_outcome: dict[str, int]
    misplaced: int
    out_of_order: int


class LibraryInventoryOut(BaseModel):
    inventory_id: str
    name: str
    location_id: str
    location: str
    call_number_from: str | None = None
    call_number_to: str | None = None
    notes: str | None = None
    status: str
    marked_missing: int
    started_at: datetime
    started_by: str | None = None
    closed_at: datetime | None = None
    closed_by: str | None = None
    scanned: int


class LibraryInventoryListResponse(BaseModel):
    items: list[LibraryInventoryOut]


class LibraryInventoryScanOut(BaseModel):
    scan_id: str
    barcode: str
    outcome: str
    outcome_label: str
    item_status: str | None = None
    misplaced: bool
    belongs_at: str | None = None
    out_of_order: bool
    scanned_at: datetime
    item_id: str | None = None
    title: str | None = None
    call_number: str | None = None
    copy_label: str | None = None
    location: str | None = None


class LibraryInventoryDetail(LibraryInventoryOut):
    counts: LibraryInventoryCounts
    # Copies that belong here and haven't been seen yet.
    not_seen: int
    # The latest scans, newest first.
    recent: list[LibraryInventoryScanOut]


class LibraryInventoryScanResponse(BaseModel):
    scans: list[LibraryInventoryScanOut]
    counts: LibraryInventoryCounts


class LibraryInventoryResultRow(BaseModel):
    item_id: str | None = None
    barcode: str | None = None
    title: str | None = None
    call_number: str | None = None
    copy_label: str | None = None
    location: str | None = None
    status: str | None = None
    outcome_label: str | None = None
    item_status: str | None = None
    belongs_at: str | None = None
    scanned_at: datetime | None = None


class LibraryInventoryResultList(BaseModel):
    key: str
    label: str
    total: int
    rows: list[LibraryInventoryResultRow]


class LibraryInventoryResults(BaseModel):
    lists: list[LibraryInventoryResultList]
    # Rows shown in each list; the CSV has them all.
    shown: int


class LibraryInventoryMarked(BaseModel):
    marked: int
    # Chosen, but seen meanwhile (or not this inventory's to mark).
    skipped: int
    not_seen: int


# ============================================================================
# Labels (services/library_labels.py)
# ============================================================================

class LibraryLabelLayoutFields(BaseModel):
    """A sheet of labels, in millimetres from the sheet's top left corner."""
    page: Literal["letter", "a4"]
    columns: int = Field(ge=1, le=20)
    rows: int = Field(ge=1, le=50)
    width: float = Field(gt=0, le=300)
    height: float = Field(gt=0, le=300)
    top: float = Field(ge=0, le=300)
    left: float = Field(ge=0, le=300)
    pitch_x: float = Field(ge=0, le=300)
    pitch_y: float = Field(ge=0, le=300)


class LibraryLabelLayoutOut(LibraryLabelLayoutFields):
    key: str
    name: str
    per_sheet: int


class LibraryLabelLayoutList(BaseModel):
    items: list[LibraryLabelLayoutOut]


class LibraryLabelsAdded(BaseModel):
    start: date
    end: date
    location_id: str | None = None


class LibraryLabelsRequest(BaseModel):
    """Labels for the copies named by ``barcodes``, or those ``added`` in a
    period; on a sheet ``layout`` (a key from the list, or "custom" with
    ``custom``)."""
    kind: Literal["spine", "barcode"]
    layout: str = Field(default="avery-5160", max_length=50)
    custom: LibraryLabelLayoutFields | None = None
    start_at: int = Field(default=1, ge=1, le=1000)
    per_copy: int = Field(default=1, ge=1, le=10)
    symbology: Literal["code128", "code39", "codabar"] = "code128"
    include_copy: bool = True
    include_location_code: bool = False
    outline: bool = False
    barcodes: list[str] | None = Field(default=None, max_length=2000)
    added: LibraryLabelsAdded | None = None
    format: Literal["json", "pdf"] = "pdf"


class LibraryLabelOut(BaseModel):
    item_id: str
    barcode: str | None = None
    title: str
    call_number: str | None = None
    spine: list[str]


class LibraryLabelsPreview(BaseModel):
    labels: list[LibraryLabelOut]
    # Labels printed: copies times labels a copy.
    count: int
    sheets: int
    layout: LibraryLabelLayoutOut


# ============================================================================
# Batch edits of copies (services/library_batch.py)
# ============================================================================

class LibraryBatchSelect(BaseModel):
    """The copies: ``barcodes``, or those at a location (and inside it),
    between call numbers, of a material type, with a status."""
    barcodes: list[str] | None = Field(default=None, max_length=5000)
    location_id: str | None = None
    call_number_from: str | None = Field(default=None, max_length=100)
    call_number_to: str | None = Field(default=None, max_length=100)
    material_type_id: str | None = None
    status: str | None = Field(default=None, max_length=20)

    @field_validator("call_number_from", "call_number_to", "location_id", "material_type_id", "status", mode="before")
    @classmethod
    def _blank(cls, value):
        return _blank_to_none(value)


class LibraryBatchFlag(BaseModel):
    set: bool
    # With ``set``: why; the flag's date is today.
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason", mode="before")
    @classmethod
    def _blank(cls, value):
        return _blank_to_none(value)


class LibraryBatchNote(BaseModel):
    note_type: str = Field(max_length=30)
    text: str = Field(min_length=1, max_length=4000)
    # Unsaid: private for acquisition and action notes, public otherwise.
    is_private: bool | None = None


class LibraryBatchChanges(BaseModel):
    """Only the fields sent change; null clears one that may be empty (a
    copy's own location: then it is shelved as its holding)."""
    location_id: str | None = None
    temporary_location_id: str | None = None
    material_type_id: str | None = None
    loan_type_id: str | None = None
    temporary_loan_type_id: str | None = None
    status: str | None = Field(default=None, max_length=20)
    withdrawn: LibraryBatchFlag | None = None
    damaged: LibraryBatchFlag | None = None
    not_for_loan: LibraryBatchFlag | None = None
    restricted: LibraryBatchFlag | None = None
    note: LibraryBatchNote | None = None


class LibraryBatchRequest(BaseModel):
    select: LibraryBatchSelect
    changes: LibraryBatchChanges
    # False: say what would change. True: change it.
    apply: bool = False


class LibraryBatchChange(BaseModel):
    field: str
    before: str
    after: str


class LibraryBatchCopy(BaseModel):
    item_id: str
    barcode: str | None = None
    title: str
    call_number: str | None = None
    changes: list[LibraryBatchChange]
    note_added: bool = False
    refused: str | None = None


class LibraryBatchResult(BaseModel):
    # The first copies; the counts are of them all.
    copies: list[LibraryBatchCopy]
    total: int
    changed: int
    unchanged: int
    refused: int
    applied: bool


# ============================================================================
# Covers by ISBN (services/library_covers.py)
# ============================================================================

class LibraryCoversOut(BaseModel):
    enabled: bool
    source: str
    # Records looked up in one run.
    per_run: int
    with_isbn: int
    with_cover: int
    # With an ISBN, no cover, and not looked up lately.
    to_check: int


class LibraryCoversQueued(BaseModel):
    queued: bool
    to_check: int


class LibraryCoverFound(BaseModel):
    # added, has_cover, no_isbn, not_found
    result: str
    media_id: str | None = None


# ============================================================================
# Fast add at the loan desk (services/library_fast_add.py)
# ============================================================================

class LibraryFastAdd(BaseModel):
    barcode: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=1000)
    author: str | None = Field(default=None, max_length=500)
    call_number: str | None = Field(default=None, max_length=100)
    record_type: RecordType = "book"
    location_id: str | None = None
    material_type_id: str | None = None
    loan_type_id: str | None = None

    @field_validator("author", "call_number", "location_id", "material_type_id", "loan_type_id", mode="before")
    @classmethod
    def _blank(cls, value):
        return _blank_to_none(value)


class LibraryFastAdded(BaseModel):
    bib_record_id: str
    holding_id: str
    item_id: str
    barcode: str
    title: str


class LibraryToCatalogRecord(BaseModel):
    bib_record_id: str
    title: str
    statement_of_responsibility: str | None = None
    record_type: str
    barcodes: list[str]
    created_at: datetime
    created_by: str | None = None


class LibraryToCatalogList(BaseModel):
    items: list[LibraryToCatalogRecord]
    total: int


# ============================================================================
# Notices printed as letters (services/library_notice_letters.py)
# ============================================================================

class LibraryNoticeLetterOut(BaseModel):
    batch_id: str
    kind: str
    kind_label: str
    patron_id: str | None = None
    patron: str | None = None
    card_number: str | None = None
    has_address: bool
    items: int
    printed_at: datetime | None = None


class LibraryNoticeLetters(BaseModel):
    # Not printed yet, of notices still true.
    waiting: list[LibraryNoticeLetterOut]
    # Printed lately, newest first.
    printed: list[LibraryNoticeLetterOut]


class LibraryNoticeWords(BaseModel):
    subject: str
    opening: str
    closing: str


class LibraryNoticeTextOut(LibraryNoticeWords):
    """One kind of notice's words (services/library_notice_texts.py)."""
    kind: Literal["hold_ready", "due_soon", "overdue", "lost"]
    # 1 to 3 for an overdue notice's stage; 0 otherwise.
    stage: int
    label: str
    # Madrona's own words for it.
    standard: LibraryNoticeWords
    # Whether any of its words are the library's own.
    own: bool


class LibraryNoticeTextList(BaseModel):
    items: list[LibraryNoticeTextOut]
    # Placeholder -> what it is filled in with.
    placeholders: dict[str, str]


class LibraryNoticeTextIn(BaseModel):
    """A notice's words. Null: Madrona's own; an empty opening or closing:
    nothing there."""
    subject: str | None = Field(default=None, max_length=200)
    opening: str | None = Field(default=None, max_length=2000)
    closing: str | None = Field(default=None, max_length=2000)


class LibraryNoticePreview(BaseModel):
    """A notice as it would be sent, about made-up copies."""
    subject: str
    text: str
    html: str


class LibraryNoticeLettersPrint(BaseModel):
    """Print these letters (by batch), or every letter waiting."""
    batch_ids: list[str] | None = Field(default=None, max_length=500)
    page: Literal["letter", "a4"] = "letter"


# ============================================================================
# Copies and open loans loaded from another system
# (services/library_copy_load.py, services/library_loan_load.py)
# ============================================================================

class LibraryLoadLine(BaseModel):
    # The line of the file the row starts on; the header is line 1.
    line: int
    message: str


class LibraryCopyLoadMatched(BaseModel):
    key: str
    label: str
    copies: int


class LibraryCopyLoadPlace(BaseModel):
    # The location's path; None: copies loaded with no location.
    location: str | None = None
    copies: int


class LibraryCopyLoadStatus(BaseModel):
    status: str
    label: str
    copies: int


class LibraryCopyLoadCopy(BaseModel):
    line: int
    barcode: str
    title: str
    location: str | None = None
    # Which identifier found its record.
    matched_by: str


class LibraryCopyLoadOut(BaseModel):
    """What loading a file of copies would do (dry_run), or did."""
    dry_run: bool
    # Copies' rows in the file; those added; those whose barcode a copy here has, left alone.
    rows: int
    create: int
    skip: int
    new_holdings: int
    ignored_columns: list[str] = []
    # The first 200 problems, and how many there are; any stops the load.
    problems: list[LibraryLoadLine] = []
    problems_total: int = 0
    # Counts of the copies added, to set beside the old system's.
    matched_by: list[LibraryCopyLoadMatched] = []
    by_location: list[LibraryCopyLoadPlace] = []
    by_status: list[LibraryCopyLoadStatus] = []
    withdrawn: int = 0
    # The first 200 copies added.
    copies: list[LibraryCopyLoadCopy] = []


class LibraryLoanLoadPolicy(BaseModel):
    # None: loans no rule lends, loaded without a policy.
    policy: str | None = None
    loans: int


class LibraryLoanLoadLoan(BaseModel):
    line: int
    card_number: str
    patron: str
    barcode: str
    title: str
    loaned_at: datetime
    due_at: datetime
    policy: str | None = None


class LibraryLoanLoadOut(BaseModel):
    """What loading a file of open loans would do (dry_run), or did."""
    dry_run: bool
    # Loans' rows in the file; those lent; those on loan here to the patron already, left alone.
    rows: int
    create: int
    skip: int
    overdue: int
    without_policy: int
    ignored_columns: list[str] = []
    problems: list[LibraryLoadLine] = []
    problems_total: int = 0
    # Loans that load, with something to know about them.
    warnings: list[LibraryLoadLine] = []
    warnings_total: int = 0
    by_policy: list[LibraryLoanLoadPolicy] = []
    # The first 200 loans lent.
    loans: list[LibraryLoanLoadLoan] = []


class LibraryHistoryLoadYear(BaseModel):
    year: int
    loans: int


class LibraryHistoryLoadCategory(BaseModel):
    # None: loans counted under no category.
    category: str | None = None
    loans: int


class LibraryHistoryLoadLoan(BaseModel):
    line: int
    barcode: str
    title: str
    loaned_at: datetime
    returned_at: datetime
    category: str | None = None


class LibraryHistoryLoadOut(BaseModel):
    """What loading a file of past loans would do (dry_run), or did
    (services/library_history_load.py)."""
    dry_run: bool
    # Loans' rows in the file; those added; those here already, left alone;
    # those of copies not here, skipped.
    rows: int
    create: int
    skip: int
    unknown: int
    # Added with a borrower key (the card number is a patron's here).
    with_borrower: int
    ignored_columns: list[str] = []
    problems: list[LibraryLoadLine] = []
    problems_total: int = 0
    warnings: list[LibraryLoadLine] = []
    warnings_total: int = 0
    by_year: list[LibraryHistoryLoadYear] = []
    by_category: list[LibraryHistoryLoadCategory] = []
    # The first 200 loans added.
    loans: list[LibraryHistoryLoadLoan] = []


# ============================================================================
# Patron data going to other organizations (services/library_sharing.py)
# ============================================================================

ConsentMethod = Literal["desk", "form", "email", "telephone"]


class _RecipientFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    # What it gets patron data for, as patrons are told when asked to agree.
    purpose: str | None = Field(default=None, max_length=4000)
    contact: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None

    @field_validator("name", "purpose", "contact", mode="before")
    @classmethod
    def _strip(cls, value):
        return _blank_to_none(value)


class LibraryRecipientCreate(_RecipientFields):
    name: str | None = Field(..., max_length=200)
    purpose: str | None = Field(..., max_length=4000)

    @field_validator("name", "purpose")
    @classmethod
    def _required(cls, value):
        if value is None:
            raise ValueError("Give its name and what it gets patron data for")
        return value


class LibraryRecipientUpdate(_RecipientFields):
    """Only the fields sent are changed."""


class LibraryRecipientOut(BaseModel):
    recipient_id: str
    name: str
    purpose: str
    contact: str | None = None
    is_active: bool
    # Patrons who consent now; SIP2 accounts it runs.
    consenting: int
    accounts: list[str]
    # Whether anything names it, so it can only be taken out of use.
    in_use: bool
    created_at: datetime
    updated_at: datetime


class LibraryRecipientList(BaseModel):
    items: list[LibraryRecipientOut]


class LibraryConsentGive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_id: str
    how: ConsentMethod
    note: str | None = Field(default=None, max_length=1000)


class LibraryConsentWithdraw(BaseModel):
    model_config = ConfigDict(extra="forbid")

    how: ConsentMethod


class LibraryConsentOut(BaseModel):
    consent_id: str
    recipient_id: str
    recipient: str
    given_at: datetime
    given_by: str | None = None
    given_how: ConsentMethod
    given_how_label: str
    note: str | None = None
    withdrawn_at: datetime | None = None
    withdrawn_by: str | None = None
    withdrawn_how: ConsentMethod | None = None
    withdrawn_how_label: str | None = None


class LibraryDisclosureOut(BaseModel):
    disclosure_id: str
    at: datetime
    channel: Literal["sip2", "export"]
    # The library's day, for a SIP2 disclosure: those are logged by the day,
    # and ``at`` is its start.
    on: date | None = None
    # None: downloaded for the library's own use.
    recipient_id: str | None = None
    recipient: str | None = None
    # The SIP2 account, or the staff member who downloaded it.
    account: str | None = None
    by: str | None = None
    patron_id: str | None = None
    patron: str | None = None
    card_number: str | None = None
    patrons: int
    what: str


class LibraryDisclosureList(BaseModel):
    items: list[LibraryDisclosureOut]
    total: int


# ============================================================================
# Staff shown patrons' details (services/library_reads.py)
# ============================================================================

class LibraryPatronReadOut(BaseModel):
    read_id: str
    # The library's day: the log keeps no moment.
    day: date
    user_id: str | None = None
    # None: the member of staff was deleted.
    by: str | None = None
    # None: the patron was deleted.
    patron_id: str | None = None
    patron: str | None = None
    card_number: str | None = None
    what: str
    what_label: str
    times: int


class LibraryPatronReadList(BaseModel):
    items: list[LibraryPatronReadOut]
    total: int
    # How long the library keeps a day of the log; None: for good.
    kept_days: int | None = None


class LibraryPatronReadStaff(BaseModel):
    user_id: str
    name: str


class LibraryPatronReadStaffList(BaseModel):
    """The staff the log names, by name."""
    items: list[LibraryPatronReadStaff]


class LibraryPatronSharingRecipient(BaseModel):
    recipient_id: str
    name: str
    purpose: str
    is_active: bool
    # The consent in force, if any.
    consent: LibraryConsentOut | None = None


class LibraryPatronSharing(BaseModel):
    """A patron's consents, and what of their data went where."""
    recipients: list[LibraryPatronSharingRecipient]
    # Every consent, newest first, withdrawn ones too.
    history: list[LibraryConsentOut]
    # The latest disclosures about the patron (50), and how many there are.
    disclosures: list[LibraryDisclosureOut]
    disclosures_total: int

"""Interlibrary loan (Library): request and response models."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.connectors.core.ill_system import is_symbol
from app.models.ill import ILL_WEEKDAYS
from app.services.ill_search import FORMATS
from app.services.iso18626 import symbol_parts

LibraryKind = Literal["public", "school", "academic", "special", "other"]
# Whether readers may ask for things themselves (models/ill_requests.py IllSettings).
ReaderRequests = Literal["off", "review", "direct"]


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# ---------------------------------------------------------------------------
# The directory
# ---------------------------------------------------------------------------

class _LibraryFields(BaseModel):
    """Only the fields sent are changed."""
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    code: str | None = Field(default=None, max_length=20)
    kind: LibraryKind | None = None
    connector_instance_id: UUID | None = None
    branch_codes: list[str] | None = Field(default=None, max_length=50)
    outside: bool | None = None
    system_id: UUID | None = None
    symbol: str | None = Field(default=None, max_length=100)
    lends: bool | None = None
    borrows: bool | None = None
    is_active: bool | None = None
    contact_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    website: str | None = Field(default=None, max_length=500)
    street: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=60)
    postal_code: str | None = Field(default=None, max_length=20)
    courier_stop: str | None = Field(default=None, max_length=60)
    delivery_note: str | None = Field(default=None, max_length=500)
    hours: dict[str, str] | None = None
    lending_policy: str | None = Field(default=None, max_length=10000)
    # None: as the group says.
    loan_days: int | None = Field(default=None, ge=1, le=365)
    max_renewals: int | None = Field(default=None, ge=0, le=20)
    renewal_days: int | None = Field(default=None, ge=1, le=365)
    # With this many requests to see to, it is asked after the others.
    lend_at_once: int | None = Field(default=None, ge=1, le=500)
    formats_not_lent: list[str] | None = None
    notify: Literal["each", "daily", "never"] | None = None
    # None: as the group does.
    reader_requests: ReaderRequests | None = None
    email_readers: bool | None = None
    reader_limit: int | None = Field(default=None, ge=1, le=100)
    admin_note: str | None = Field(default=None, max_length=10000)

    @field_validator(
        "name", "code", "contact_name", "email", "phone", "website", "street", "city", "state", "postal_code",
        "courier_stop", "delivery_note", "lending_policy", "admin_note", "symbol", mode="before",
    )
    @classmethod
    def _blank(cls, value):
        return _strip(value)

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        if value is not None and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Give the library's email address, such as loans@example.org")
        return value

    @field_validator("symbol")
    @classmethod
    def _symbol(cls, value):
        if value is None:
            return None
        if not is_symbol(value):
            raise ValueError("Give a symbol's type and value with a colon between, such as ISIL:US-MB")
        return ":".join(symbol_parts(value))

    @field_validator("website")
    @classmethod
    def _website(cls, value):
        if value is not None and not re.match(r"https?://\S+$", value):
            raise ValueError("Give the website's whole address, starting https://")
        return value

    @field_validator("branch_codes")
    @classmethod
    def _codes(cls, value):
        if value is None:
            return None
        out: list[str] = []
        for code in (c.strip() for c in value):
            if len(code) > 60:
                raise ValueError("A code its copies are marked with can be at most 60 characters")
            if code and code.lower() not in {c.lower() for c in out}:
                out.append(code)
        return out

    @field_validator("hours")
    @classmethod
    def _hours(cls, value):
        if value is None:
            return None
        if set(value) - set(ILL_WEEKDAYS):
            raise ValueError("Give hours by day: mon, tue, wed, thu, fri, sat, sun")
        out = {day: str(value[day]).strip() for day in ILL_WEEKDAYS if str(value.get(day) or "").strip()}
        if any(len(v) > 60 for v in out.values()):
            raise ValueError("A day's hours can be at most 60 characters")
        return out

    @field_validator("formats_not_lent")
    @classmethod
    def _formats(cls, value):
        if value is not None and set(value) - set(FORMATS):
            raise ValueError("That isn't a format")
        return sorted(set(value)) if value is not None else None


class IllLibraryCreate(_LibraryFields):
    @model_validator(mode="after")
    def _required(self):
        if not self.name or not self.code:
            raise ValueError("Give the library's name and its code")
        return self


class IllLibraryUpdate(_LibraryFields):
    pass


class IllClosureOut(BaseModel):
    closure_id: str
    # None: every library is closed.
    library_id: str | None = None
    starts_on: date
    ends_on: date
    reason: str | None = None


class IllClosureCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    starts_on: date
    ends_on: date | None = None
    reason: str | None = Field(default=None, max_length=200)

    @field_validator("reason", mode="before")
    @classmethod
    def _blank(cls, value):
        return _strip(value)

    @model_validator(mode="after")
    def _dates(self):
        if self.ends_on is None:
            self.ends_on = self.starts_on
        if self.ends_on < self.starts_on:
            raise ValueError("It has to end on or after the day it starts")
        if (self.ends_on - self.starts_on).days > 366:
            raise ValueError("A closure can be at most a year long")
        return self


class IllStaffMember(BaseModel):
    user_id: str
    name: str
    email: str
    is_manager: bool


class IllStaffSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class Member(BaseModel):
        model_config = ConfigDict(extra="forbid")
        user_id: UUID
        is_manager: bool = False

    staff: list[Member] = Field(max_length=200)


class IllLibrarySummary(BaseModel):
    """A library in the directory."""
    library_id: str
    name: str
    code: str
    kind: LibraryKind
    city: str | None = None
    state: str | None = None
    lends: bool
    borrows: bool
    is_active: bool
    # It isn't one of the group.
    outside: bool
    # The last day it is closed, if it is closed today.
    closed_until: date | None = None
    # Whether its catalog is searched: it has a connection, which is on.
    searched: bool
    contact_name: str | None = None
    email: str | None = None
    phone: str | None = None
    courier_stop: str | None = None


class IllLibraryOut(IllLibrarySummary):
    connector_instance_id: str | None = None
    connection_name: str | None = None
    branch_codes: list[str]
    # The interlibrary loan system a library outside the group is reached
    # through, and the symbol other systems know this one by.
    system_id: str | None = None
    system_name: str | None = None
    symbol: str | None = None
    website: str | None = None
    street: str | None = None
    postal_code: str | None = None
    delivery_note: str | None = None
    hours: dict[str, str]
    lending_policy: str | None = None
    # How long it lends for, how often that can be renewed and for how long.
    # None: as the group says.
    loan_days: int | None = None
    max_renewals: int | None = None
    renewal_days: int | None = None
    # With this many requests to see to, it is asked after the others.
    lend_at_once: int | None = None
    formats_not_lent: list[str]
    # Whether it is emailed about its requests.
    notify: Literal["each", "daily", "never"]
    # What its readers may ask for themselves, how many things at once, and
    # whether they are emailed about it. None: as the group does.
    reader_requests: ReaderRequests | None = None
    email_readers: bool | None = None
    reader_limit: int | None = None
    # Whether its library system checks its readers' cards (SIP2).
    checks_cards: bool
    closures: list[IllClosureOut]
    # For those who run interlibrary loan or manage this library; else empty.
    staff: list[IllStaffMember]
    admin_note: str | None = None
    # What whoever asked may do.
    may_edit: bool
    may_manage: bool
    created_at: datetime
    updated_at: datetime


class IllLibraryList(BaseModel):
    items: list[IllLibrarySummary]
    # When every library is closed, now and to come.
    closures: list[IllClosureOut]


class IllMyLibrary(BaseModel):
    library_id: str
    name: str
    code: str
    is_manager: bool


class IllMe(BaseModel):
    # Runs interlibrary loan: may act for every library.
    everything: bool
    # Those whoever asked works for.
    libraries: list[IllMyLibrary]
    # There are libraries to borrow from: interlibrary loan has been set up.
    in_use: bool


class IllPerson(BaseModel):
    user_id: str
    name: str
    email: str


class IllPeople(BaseModel):
    items: list[IllPerson]


class IllDirectoryChange(BaseModel):
    column: str
    before: str
    after: str


class IllDirectoryRow(BaseModel):
    """A library a file adds or changes."""
    line: int
    code: str
    name: str
    what: Literal["add", "change"]
    changes: list[IllDirectoryChange]


class IllDirectoryProblem(BaseModel):
    line: int
    code: str | None = None
    message: str


class IllDirectoryLoad(BaseModel):
    """What loading a file of libraries did; or, with dry_run, would do."""
    dry_run: bool
    add: int
    change: int
    same: int
    rows: list[IllDirectoryRow]
    # Any, and nothing is changed.
    problems: list[IllDirectoryProblem]
    # Columns that aren't read.
    ignored: list[str]
    # Email addresses of people who aren't in the organization, so can't be on
    # a library's staff.
    strangers: list[str]


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------

class IllConnection(BaseModel):
    connector_instance_id: str
    name: str
    system: str
    system_label: str
    is_active: bool
    libraries: list[str]


class IllConnectionList(BaseModel):
    items: list[IllConnection]


ConnectionType = Literal["library-system", "ill-system"]


class IllConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # A library's own system, or another interlibrary loan system.
    type: ConnectionType
    name: str = Field(min_length=1, max_length=200)
    config: dict[str, Any]


class IllConnectionUpdate(BaseModel):
    """Only the fields sent are changed. A password that isn't sent, or is sent
    as it was read, is kept."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_active: bool | None = None
    config: dict[str, Any] | None = None


class IllConnectionOut(BaseModel):
    connector_instance_id: str
    type: ConnectionType
    name: str
    is_active: bool
    # Without its passwords: only whether there are any.
    config: dict[str, Any]


class IllCatalog(BaseModel):
    """A library system's catalog: whether it is in the shared one, and whether
    its connection works."""
    connector_instance_id: str
    name: str
    system_label: str
    is_active: bool
    libraries: list[str]
    # More than one library's, or only the copies marked with one's codes.
    divided: bool
    # Its system is asked; if not, what was copied is what is searched.
    asked: bool
    harvest: Literal["none", "oai", "url", "upload"]
    status: Literal["off", "waiting", "running", "done", "failed"]
    message: str | None = None
    # How many records have been read, if it is being copied; and how many are
    # in the shared catalog, with those that don't say what copies there are.
    read: int
    records: int
    without_copies: int
    # It is searched in the shared catalog.
    shared: bool
    finished_at: datetime | None = None
    succeeded_at: datetime | None = None
    next_at: datetime | None = None
    # Files waiting to be read.
    files: list[str]
    # Whether its connection worked when last tried. None: it hasn't been.
    works: bool | None = None
    check_message: str | None = None
    checked_at: datetime | None = None


class IllCatalogList(BaseModel):
    items: list[IllCatalog]


class IllTryConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any]
    # The connection being changed: what it keeps secret and wasn't sent
    # again is taken from it.
    connector_instance_id: UUID | None = None


class IllSystem(BaseModel):
    """An interlibrary loan system that loans are passed to, or come from."""
    connector_instance_id: str
    name: str
    kind: Literal["iso18626", "illiad", "openurl"]
    is_active: bool
    # The libraries reached through it.
    libraries: list[str]
    # Where it sends its messages, for ISO 18626.
    address: str | None = None
    # How many messages to it are waiting to be sent, and couldn't be.
    waiting: int
    failed: int


class IllSystemList(BaseModel):
    items: list[IllSystem]


class IllSystemTried(BaseModel):
    ok: bool
    message: str


class IllTryCards(BaseModel):
    ok: bool
    message: str


class IllTryResult(BaseModel):
    # The same of the server its readers' cards are checked with, if it has
    # one, and of where its catalog is copied from, if it is.
    cards: IllTryCards | None = None
    harvest: IllTryCards | None = None
    ok: bool
    message: str
    found: int | None = None
    read: int | None = None
    copies: int | None = None
    knows_availability: bool | None = None
    library_codes: list[str] = []
    sample: list[str] = []


# ---------------------------------------------------------------------------
# Searching
# ---------------------------------------------------------------------------

class IllHolding(BaseModel):
    library_id: str
    library: str
    code: str
    connection_id: str
    record_id: str | None = None
    call_number: str | None = None
    location: str | None = None
    copies: int
    available: int
    status: Literal["available", "out", "not_lent", "unknown"]
    # When the first of its copies is due back, if they are all out.
    due: date | None = None
    # Its library's system was asked. If not, whether it is in isn't known.
    checked: bool
    # When it was so, if its library's system can't be asked.
    as_of: datetime | None = None


class IllHoldings(BaseModel):
    holdings: list[IllHolding]


class IllTitle(BaseModel):
    key: str
    title: str
    subtitle: str | None = None
    author: str | None = None
    format: str
    format_label: str
    year: int | None = None
    first_year: int | None = None
    edition: str | None = None
    publisher: str | None = None
    language: str | None = None
    isbns: list[str]
    lccn: str | None = None
    oclc: str | None = None
    summary: str | None = None
    subjects: list[str]
    holdings: list[IllHolding]
    # How many libraries have it, and how many have it in.
    libraries: int
    available_at: int


class IllCatalogState(BaseModel):
    connection_id: str
    name: str
    # It is in the shared catalog: its system is asked only what is in.
    shared: bool
    state: Literal["searching", "found", "failed"]
    found: int
    shown: int
    message: str | None = None


class IllSearchResults(BaseModel):
    titles: list[IllTitle]
    total: int
    catalogs: list[IllCatalogState]
    searching: int
    # There are more titles than these.
    more: bool
    done: bool

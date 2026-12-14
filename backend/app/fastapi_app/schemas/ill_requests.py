"""Interlibrary loan (Library): request and response models for its requests."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.fastapi_app.schemas.ill import ReaderRequests, _strip
from app.services.ill_search import FORMATS, ONLINE_FORMATS

IllStatus = Literal[
    "review", "asking", "unfilled", "sending", "shipped", "received", "returned", "done", "cancelled", "lost",
]
IllRefusal = Literal[
    "not_on_shelf", "in_use", "not_lent", "not_owned", "poor_condition", "on_order", "closed", "other",
]
IllSide = Literal["borrower", "lender"]
IllActionName = Literal[
    "approve", "lenders", "cancel", "pass_on", "receive", "collect", "ask_renewal", "return", "will_send", "cannot", "ship",
    "renew", "refuse_renewal", "complete", "lost", "message", "undo",
]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def _blank(cls, value):
        return _strip(value)


# ---------------------------------------------------------------------------
# Who to ask
# ---------------------------------------------------------------------------

class IllLenderIn(_In):
    """A library that has it, as the search found."""
    library_id: UUID
    status: Literal["available", "out", "not_lent", "unknown"] = "unknown"
    call_number: str | None = Field(default=None, max_length=1000)
    location: str | None = Field(default=None, max_length=1000)


class IllRouteIn(_In):
    borrower_id: UUID
    format: str = "book"
    lenders: list[IllLenderIn] = Field(max_length=500)


class IllRouteLender(BaseModel):
    library_id: str
    name: str
    code: str
    status: Literal["available", "out", "not_lent", "unknown"]
    call_number: str | None = None
    location: str | None = None
    preferred: bool
    closed_until: date | None = None
    # Why it isn't asked, if it isn't.
    why: Literal["own", "not_lending", "blocked", "format", "not_lent", "limit"] | None = None


class IllRoute(BaseModel):
    lenders: list[IllRouteLender]
    left_out: list[IllRouteLender]


class IllLibraryName(BaseModel):
    library_id: str
    name: str
    code: str


class IllPreferences(BaseModel):
    # In the order it would rather ask them.
    preferred: list[IllLibraryName]
    blocked: list[IllLibraryName]
    may_edit: bool


class IllPreferencesSet(_In):
    preferred: list[UUID] = Field(max_length=500)
    blocked: list[UUID] = Field(max_length=500)


class IllSettingsOut(BaseModel):
    respond_days: int
    outside_days: int
    loan_days: int
    renewal_days: int
    max_renewals: int
    max_lenders: int
    spread_requests: bool
    # A search shows each edition of something by itself.
    editions_apart: bool
    forget_patron_days: int
    reader_pages: bool
    reader_requests: ReaderRequests
    reader_limit: int
    reader_note: str | None = None
    email_readers: bool
    # Where the readers' pages are.
    reader_address: str


class IllSettingsUpdate(_In):
    """Only the fields sent are changed."""
    respond_days: int | None = Field(default=None, ge=1, le=30)
    outside_days: int | None = Field(default=None, ge=1, le=30)
    loan_days: int | None = Field(default=None, ge=1, le=365)
    renewal_days: int | None = Field(default=None, ge=1, le=365)
    max_renewals: int | None = Field(default=None, ge=0, le=20)
    max_lenders: int | None = Field(default=None, ge=1, le=50)
    spread_requests: bool | None = None
    editions_apart: bool | None = None
    forget_patron_days: int | None = Field(default=None, ge=0, le=3650)
    reader_pages: bool | None = None
    reader_requests: ReaderRequests | None = None
    reader_limit: int | None = Field(default=None, ge=1, le=100)
    reader_note: str | None = Field(default=None, max_length=2000)
    email_readers: bool | None = None


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

class _ForWhom(_In):
    patron_name: str | None = Field(default=None, max_length=200)
    patron_barcode: str | None = Field(default=None, max_length=80)
    patron_email: str | None = Field(default=None, max_length=255)
    patron_phone: str | None = Field(default=None, max_length=50)
    needed_by: date | None = None
    note: str | None = Field(default=None, max_length=2000)
    staff_note: str | None = Field(default=None, max_length=5000)

    @field_validator("patron_email")
    @classmethod
    def _email(cls, value):
        if value is not None and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Give the reader's whole email address, or none")
        return value


class _Wanted(_In):
    """What is asked for, and who has it."""
    title: str = Field(max_length=1000)
    author: str | None = Field(default=None, max_length=500)
    format: str = "book"
    publisher: str | None = Field(default=None, max_length=500)
    year: int | None = Field(default=None, ge=0, le=9999)
    edition: str | None = Field(default=None, max_length=300)
    isbns: list[str] = Field(default=[], max_length=20)
    oclc: str | None = Field(default=None, max_length=40)
    lccn: str | None = Field(default=None, max_length=40)
    # The libraries that have it, to be asked in the best order.
    lenders: list[IllLenderIn] = Field(default=[], max_length=500)

    @field_validator("title")
    @classmethod
    def _title(cls, value):
        if not value:
            raise ValueError("Give the title")
        return value

    @field_validator("format")
    @classmethod
    def _format(cls, value):
        if value not in FORMATS or value in ONLINE_FORMATS:
            raise ValueError("That isn't something libraries can send each other")
        return value

    @field_validator("isbns")
    @classmethod
    def _isbns(cls, value):
        return [v[:20] for v in value]


class IllRequestCreate(_ForWhom, _Wanted):
    borrower_id: UUID
    # Ask the libraries in the order given.
    keep_order: bool = False


class IllRequestUpdate(_ForWhom):
    """Only the fields sent are changed. Who it is for, and the notes, by the
    library borrowing it; the rest by the one lending it."""
    due_on: date | None = None
    item_barcode: str | None = Field(default=None, max_length=80)


class IllAction(_In):
    """What goes with doing something to a request: none of it has to."""
    note: str | None = Field(default=None, max_length=2000)
    reason: IllRefusal | None = None
    due_on: date | None = None
    item_barcode: str | None = Field(default=None, max_length=80)
    # What a library outside the group calls it.
    outside_id: str | None = Field(default=None, max_length=255)
    # Which library someone who acts for both speaks for.
    side: IllSide | None = None
    lenders: list[IllLenderIn] | None = Field(default=None, max_length=500)
    keep_order: bool = False
    # What the request was when it was decided on: it is refused if it has
    # moved on since.
    status: IllStatus | None = None
    lender_id: UUID | None = None


class IllRequestRow(BaseModel):
    request_id: str
    number: int
    status: IllStatus
    title: str
    author: str | None = None
    format: str
    format_label: str
    year: int | None = None
    borrower: IllLibraryName
    # Who is being asked, or is lending it.
    lender: IllLibraryName | None = None
    # Who it is for: told only to the staff of the library borrowing it.
    patron_name: str | None = None
    # Whether whoever asked is told who it is for, and may change it.
    sees_reader: bool
    placed_by: Literal["staff", "patron"]
    # Its reader placed it, with a card and PIN their library's system knew.
    reader_checked: bool
    needed_by: date | None = None
    # The last day the library being asked has to answer.
    respond_by: date | None = None
    due_on: date | None = None
    overdue: bool
    call_number: str | None = None
    location: str | None = None
    renewal: Literal["asked", "yes", "no"] | None = None
    # There is a message someone hasn't read.
    unread: bool
    # Which of its libraries whoever asked acts for.
    sides: list[IllSide]
    # Which of those have something to do about it.
    to_do: list[IllSide]
    created_at: datetime
    updated_at: datetime


class IllRequestList(BaseModel):
    items: list[IllRequestRow]
    total: int


class IllCounts(BaseModel):
    """How many requests there are of each status, and need seeing to."""
    class Side(BaseModel):
        todo: int
        by_status: dict[str, int]

    borrowing: Side
    lending: Side


class IllAttemptOut(BaseModel):
    library: IllLibraryName
    status: Literal["queued", "asked", "yes", "no", "expired", "withdrawn"]
    call_number: str | None = None
    location: str | None = None
    asked_at: datetime | None = None
    respond_by: date | None = None
    answered_at: datetime | None = None
    reason: IllRefusal | None = None
    note: str | None = None


class IllEventOut(BaseModel):
    at: datetime
    what: str
    # The library that did it, or was asked; and who in it, if it is one's own.
    library: str | None = None
    who: str | None = None
    detail: dict[str, Any]


class IllMessageOut(BaseModel):
    message_id: str
    at: datetime
    # None: those who run interlibrary loan.
    library: str | None = None
    who: str | None = None
    side: IllSide | None = None
    body: str


class IllOutside(BaseModel):
    """A request to or from a library outside the group."""
    class Unsent(BaseModel):
        message_id: str
        # What its system wasn't told.
        what: str
        # It won't be tried again.
        failed: bool
        why: str | None = None

    # Which of the request's libraries that is.
    side: IllSide
    library: str
    # The system it is reached through: none, if it is by hand.
    how: Literal["iso18626", "illiad", "openurl"] | None = None
    system: str | None = None
    # What it is called there, and how it is getting on.
    number: str | None = None
    status: str | None = None
    # Where to ask for it there.
    link: str | None = None
    unsent: list[Unsent]


class IllRequestOut(IllRequestRow):
    publisher: str | None = None
    edition: str | None = None
    isbns: list[str]
    oclc: str | None = None
    lccn: str | None = None
    note: str | None = None
    item_barcode: str | None = None
    renewals: int
    collected_at: datetime | None = None
    shipped_at: datetime | None = None
    received_at: datetime | None = None
    returned_at: datetime | None = None
    closed_at: datetime | None = None
    # For the staff of the library borrowing it.
    patron_barcode: str | None = None
    patron_email: str | None = None
    patron_phone: str | None = None
    staff_note: str | None = None
    # Every library to ask: to the one lending it, only itself.
    attempts: list[IllAttemptOut]
    events: list[IllEventOut]
    messages: list[IllMessageOut]
    # When it would be due back, sent or renewed today.
    usual_due_on: date | None = None
    outside: IllOutside | None = None
    # What whoever asked may do.
    may: list[IllActionName]


# ---------------------------------------------------------------------------
# Printing, and reports
# ---------------------------------------------------------------------------

class IllSheet(BaseModel):
    key: str
    name: str
    per_sheet: int


class IllSheetList(BaseModel):
    items: list[IllSheet]


class IllPrint(_In):
    """Some requests, to print: the list of what to find, straps, or labels."""
    kind: Literal["list", "straps", "labels"]
    requests: list[UUID] = Field(min_length=1, max_length=300)
    paper: Literal["letter", "a4"] = "letter"
    # For labels: which sheet, and the first label of it to print on.
    sheet: str | None = Field(default=None, max_length=40)
    start_at: int = Field(default=1, ge=1, le=100)
    # For straps: say who each is for, of those whose borrowing library the
    # one printing is on the staff of.
    reader: bool = False


class IllReportAbout(BaseModel):
    key: str
    title: str
    about: str
    # Whether it is of a period, rather than as things are now.
    period: bool


class IllReportList(BaseModel):
    items: list[IllReportAbout]


class IllReportColumn(BaseModel):
    key: str
    label: str
    kind: Literal["text", "number", "days", "percent", "date"]


class IllReportOut(IllReportAbout):
    start: date
    end: date
    columns: list[IllReportColumn]
    # The first of them.
    rows: list[dict[str, Any]]
    totals: dict[str, Any] | None = None
    # How many there are.
    count: int

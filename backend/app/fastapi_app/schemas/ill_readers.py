"""Interlibrary loan (Library): request and response models for readers' pages."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.fastapi_app.schemas.ill_requests import IllStatus, _In, _Wanted


class ReaderLibrary(BaseModel):
    """A library, as readers are told of it."""
    library_id: str
    name: str
    city: str | None = None
    state: str | None = None
    phone: str | None = None
    email: str | None = None
    website: str | None = None
    # The last day it is closed, if it is closed today.
    closed_until: date | None = None
    # Whether its readers can ask for things here, and whether its system
    # checks their cards: then they give their PIN, and can sign in.
    requests: bool
    checks_cards: bool


class ReaderPages(BaseModel):
    name: str
    note: str | None = None
    libraries: list[ReaderLibrary]
    # The organization's own library has a public catalog, at /c/{org_slug}/library.
    library_catalog: bool = False


class ReaderSignIn(_In):
    library_id: UUID
    card: str = Field(min_length=1, max_length=80)
    pin: str = Field(min_length=1, max_length=80)


class ReaderSession(BaseModel):
    """Who is signed in, if anyone."""
    class Person(BaseModel):
        library_id: str
        library: str
        card: str
        name: str | None = None
        email: str | None = None
        phone: str | None = None

    reader: Person | None = None


class ReaderLinks(_In):
    email: str = Field(min_length=3, max_length=255)


class ReaderRequestCreate(_Wanted):
    """Something a reader asks their library for. Signed in, who they are is
    known; else they say."""
    library_id: UUID
    card: str | None = Field(default=None, max_length=80)
    pin: str | None = Field(default=None, max_length=80)
    name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    needed_by: date | None = None
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        if value is not None and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Give your whole email address")
        return value


class ReaderRequestOut(BaseModel):
    """A request, as its reader is told of it."""
    request_id: str
    number: int
    status: IllStatus
    title: str
    author: str | None = None
    format_label: str
    year: int | None = None
    # The reader's library.
    library: ReaderLibrary
    # The one it comes from, once one has said yes.
    lender: str | None = None
    needed_by: date | None = None
    due_on: date | None = None
    overdue: bool
    collected: bool
    renewal: Literal["asked", "yes", "no"] | None = None
    asked_at: datetime
    closed_at: datetime | None = None
    may: list[Literal["cancel", "renew"]]


class ReaderPlaced(BaseModel):
    request: ReaderRequestOut
    # What lets whoever asked look at it again.
    key: str
    # Whether they were emailed.
    emailed: bool


class ReaderRequestList(BaseModel):
    items: list[ReaderRequestOut]

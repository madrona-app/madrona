"""Madrona's own error log: what browsers send and what platform admins read."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class BrowserErrorReport(BaseModel):
    """A crash in a browser. Everything in it is checked or cut down on
    arrival (services/error_log.record_browser_error)."""

    kind: str | None = Field(default=None, max_length=200)
    message: str | None = Field(default=None, max_length=4000)
    stack: str | None = Field(default=None, max_length=20000)
    path: str | None = Field(default=None, max_length=2000)


class ErrorGroupOut(BaseModel):
    """One kind of error: every occurrence with the same fingerprint."""

    fingerprint: str
    source: str
    kind: str
    location: str | None = None
    route: str | None = None
    method: str | None = None
    count: int
    organizations: int
    first_seen: datetime
    last_seen: datetime
    release: str | None = None


class ErrorPage(BaseModel):
    limit: int
    offset: int
    has_more: bool


class ErrorGroupsResponse(BaseModel):
    items: list[ErrorGroupOut]
    total: int
    days: int
    retention_days: int
    alerts_to: int
    page: ErrorPage


class ErrorOccurrenceOut(BaseModel):
    id: UUID
    occurred_at: datetime
    source: str
    kind: str
    location: str | None = None
    route: str | None = None
    method: str | None = None
    message: str | None = None
    stack: str | None = None
    release: str | None = None
    request_id: str | None = None
    user_agent: str | None = None
    organization_id: UUID | None = None
    organization_name: str | None = None
    user_id: UUID | None = None
    alerted: bool


class ErrorOccurrencesResponse(BaseModel):
    fingerprint: str
    items: list[ErrorOccurrenceOut]
    total: int

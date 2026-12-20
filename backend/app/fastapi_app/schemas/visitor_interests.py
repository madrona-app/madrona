"""Visitor interests, as staff and the visitor read them (services/visitor_interests)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

InterestKind = Literal["creator", "style_period", "subject", "creation_place", "material", "exhibition"]


class InterestObjectOut(BaseModel):
    """An object that led to the interest, and how the visitor met it."""
    object_id: str
    object_number: str | None = None
    title: str | None = None
    how: Literal["asked", "scanned", "opened"]
    last_at: datetime


class InterestOut(BaseModel):
    kind: InterestKind
    label: str
    # The catalogue record, when the object is linked to one; a term typed on
    # the object has none.
    record_id: str | None = None
    object_count: int
    last_at: datetime
    objects: list[InterestObjectOut]


class InterestHighlightOut(BaseModel):
    kind: InterestKind
    label: str


class KeptPostedVisitorOut(BaseModel):
    """A visitor who asked to be kept posted."""
    visitor_id: str
    email: str
    display_name: str | None = None
    locale: str | None = None
    visit_count: int
    last_seen_at: datetime
    keep_posted_since: datetime | None = None


class KeptPostedVisitorRow(KeptPostedVisitorOut):
    highlights: list[InterestHighlightOut]


class KeptPostedVisitorList(BaseModel):
    total: int
    visitors: list[KeptPostedVisitorRow]


class KeptPostedVisitorDetail(KeptPostedVisitorOut):
    interests: list[InterestOut]


class VisitorSelfRequest(BaseModel):
    """A visitor asking about themselves: either the id and key from a summary
    email's link, or the session kept in their browser."""
    visitor_id: str | None = None
    key: str | None = None
    session_id: str | None = None


class VisitorOwnDataResponse(BaseModel):
    # False when nothing is kept: never recorded, or already erased.
    kept: bool
    keep_posted: bool
    visit_count: int
    history_months: int
    interests: list[InterestOut]

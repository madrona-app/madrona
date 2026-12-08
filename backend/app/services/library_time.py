"""The library's own clock: its time zone, and what day it is there.

A library counts its days where it is. A registration "ends on 30 November"
in the library's November, a block placed this evening starts today there,
and a loan is due at 23:59 of the library's last day. The server runs on
UTC, which in the Americas is already tomorrow every evening, so every
Library rule that turns on a date asks here rather than calling
``date.today()``.

The zone is the organization's IANA time zone (``organizations.timezone``);
one that is unset or unknown counts as UTC.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from app.models import Organization


def now() -> datetime:
    """The present moment, in UTC. Tests move it."""
    return datetime.now(timezone.utc)


def known_zone(name: str | None) -> str:
    """``name``, or "UTC" when it isn't a time zone we know."""
    try:
        ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return "UTC"
    return name or "UTC"


def zone_name(db: Session, org_id: UUID) -> str:
    """The library's IANA time zone, or "UTC" when it has none we know."""
    return known_zone(db.query(Organization.timezone).filter(Organization.organization_id == org_id).scalar())


def zone(db: Session, org_id: UUID) -> ZoneInfo:
    return ZoneInfo(zone_name(db, org_id))


def today(db: Session, org_id: UUID) -> date:
    """What day it is in the library."""
    return now().astimezone(zone(db, org_id)).date()


def day_text(day: date) -> str:
    """A day as people are told it: "December 21, 2026"."""
    return f"{day:%B} {day.day}, {day.year}"

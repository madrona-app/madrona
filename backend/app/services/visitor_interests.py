"""What a visitor is interested in, in the museum's own catalogue terms.

An interest is a creator, period, place, subject, material or exhibition that
the catalogue connects to an object the visitor scanned, opened or asked the
guide about. Nothing is read from the text of a conversation: "asked about"
means the object page the conversation started on. Library patrons and their
loans are a separate system and never part of this.

Interests are worked out when they are read, not stored. A corrected record
corrects them, an object taken off the public site takes its interests with
it, and erasing a visitor leaves none behind.

Only what the museum publishes is used: public objects, the fields it has made
public (services/public_object_fields.py) and public exhibitions. Staff and
the visitor see the same list, so a visitor can always read what is held.

Who can be seen: staff see the interests of visitors who asked to be kept
posted, and nobody else's. There is no score for a person; the order of the
list only puts what they asked about, and what is recent, first.

How long: what a visitor looked at is deleted once they have not been back for
a number of months the museum chooses (:data:`DEFAULT_MONTHS` unless set).
Their "keep me posted" choice outlives it, until they stop it or erase.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import CollectionObject
from app.models.visitor import Visit, VisitInteraction, Visitor

# Config key on the Guide app, in months.
MONTHS_KEY = "visitor_history_months"
DEFAULT_MONTHS = 24
MIN_MONTHS = 6
MAX_MONTHS = 60

ASKED, SCANNED, OPENED = "asked", "scanned", "opened"
_WAY_OF = {"agent_conversation": ASKED, "qr_scan": SCANNED, "object_view": OPENED}

# For the order of the list only; never returned. Asking says more than
# scanning, scanning more than opening, and half as much after six months.
_WEIGHT = {ASKED: 3.0, SCANNED: 2.0, OPENED: 1.0}
_HALF_LIFE = timedelta(days=180)

# Kinds in reading order, with the public field that governs each.
_PUBLIC_FIELD = {
    "creator": "creators",
    "style_period": "style_period",
    "subject": "subjects",
    "creation_place": "creation_place",
    "material": "materials",
    "exhibition": None,  # governed by the exhibition's own public flag
}
KINDS = tuple(_PUBLIC_FIELD)

_PER_KIND = 10
_OBJECTS_SHOWN = 10
_HIGHLIGHTS = 6

# "Unknown artist" and the like say nothing about what someone cares for.
_NOBODY = re.compile(r"^\W*(unknown|unidentified|anonymous|not known|n/?a)\b", re.IGNORECASE)


@dataclass(frozen=True)
class _Term:
    kind: str
    label: str
    record_id: uuid.UUID | None = None
    also: tuple[str, ...] = ()  # other names the same record goes by


@dataclass
class _Look:
    """The strongest way a visitor met an object, and when they last did."""

    object_id: uuid.UUID
    way: str
    last_at: datetime

    def strength(self, now: datetime) -> float:
        age = max(now - self.last_at, timedelta())
        return _WEIGHT[self.way] * 0.5 ** (age / _HALF_LIFE)


@dataclass
class _Interest:
    kind: str
    label: str
    record_id: uuid.UUID | None
    looks: dict[uuid.UUID, _Look] = field(default_factory=dict)


def interests_of(
    db: Session, organization_id: uuid.UUID, visitor_ids: Iterable[uuid.UUID], *, now: datetime | None = None,
) -> dict[uuid.UUID, list[dict]]:
    """Each visitor's interests, strongest first within each kind."""
    now = now or datetime.now(timezone.utc)
    visitor_ids = list(visitor_ids)
    looks = _looks(db, organization_id, visitor_ids)
    objects = _public_objects(db, organization_id, {lk.object_id for lks in looks.values() for lk in lks})
    terms = _terms(db, organization_id, objects)
    titles = _titles(db, organization_id, objects)

    out: dict[uuid.UUID, list[dict]] = {}
    for visitor_id in visitor_ids:
        seen = [lk for lk in looks.get(visitor_id, ()) if lk.object_id in objects]
        out[visitor_id] = [
            _payload(interest, objects, titles)
            for interest in _ranked(_gather(seen, terms), now)
        ]
    return out


def highlights(interests: list[dict]) -> list[dict]:
    """A few interests to stand for the rest: the first of each kind, then the
    second, so one object's materials don't crowd out an artist."""
    by_kind: dict[str, list[dict]] = defaultdict(list)
    for interest in interests:
        by_kind[interest["kind"]].append(interest)
    picked = []
    for rank in range(_PER_KIND):
        picked += [by_kind[k][rank] for k in KINDS if len(by_kind[k]) > rank]
    return [{"kind": i["kind"], "label": i["label"]} for i in picked[:_HIGHLIGHTS]]


# ── From what they looked at to the catalogue ───────────────────────────────


def _looks(db: Session, organization_id: uuid.UUID, visitor_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[_Look]]:
    if not visitor_ids:
        return {}
    rows = (
        db.query(
            Visit.visitor_id,
            VisitInteraction.entity_id,
            VisitInteraction.interaction_type,
            func.max(VisitInteraction.created_at),
        )
        .join(Visit, Visit.visit_id == VisitInteraction.visit_id)
        .filter(
            VisitInteraction.organization_id == organization_id,
            Visit.organization_id == organization_id,
            Visit.visitor_id.in_(visitor_ids),
            VisitInteraction.interaction_type.in_(_WAY_OF),
            VisitInteraction.entity_type == "collection_object",
            VisitInteraction.entity_id.isnot(None),
        )
        .group_by(Visit.visitor_id, VisitInteraction.entity_id, VisitInteraction.interaction_type)
        .all()
    )
    found: dict[tuple[uuid.UUID, uuid.UUID], _Look] = {}
    for visitor_id, object_id, interaction_type, last_at in rows:
        way = _WAY_OF[interaction_type]
        look = found.get((visitor_id, object_id))
        if look is None:
            found[visitor_id, object_id] = _Look(object_id, way, last_at)
            continue
        look.last_at = max(look.last_at, last_at)
        if _WEIGHT[way] > _WEIGHT[look.way]:
            look.way = way
    out: dict[uuid.UUID, list[_Look]] = defaultdict(list)
    for (visitor_id, _), look in found.items():
        out[visitor_id].append(look)
    return out


def _public_objects(db: Session, organization_id: uuid.UUID, object_ids: set[uuid.UUID]) -> dict[uuid.UUID, Any]:
    from app.services.discover_media import public_object_clauses

    if not object_ids:
        return {}
    rows = (
        db.query(
            CollectionObject.object_id,
            CollectionObject.object_number,
            CollectionObject.creators,
            CollectionObject.style_period,
            CollectionObject.subjects,
            CollectionObject.creation_place,
            CollectionObject.materials,
        )
        .filter(
            CollectionObject.organization_id == organization_id,
            CollectionObject.object_id.in_(object_ids),
            *public_object_clauses(db, organization_id),
        )
        .all()
    )
    return {row.object_id: row for row in rows}


def _titles(db: Session, organization_id: uuid.UUID, objects: dict[uuid.UUID, Any]) -> dict[uuid.UUID, str]:
    from app.services.visitor_insights import object_titles

    found = object_titles(db, organization_id, [str(object_id) for object_id in objects])
    return {uuid.UUID(object_id): title for object_id, title in found.items()}


def _terms(db: Session, organization_id: uuid.UUID, objects: dict[uuid.UUID, Any]) -> dict[uuid.UUID, list[_Term]]:
    """What the public catalogue says about each object.

    Two sources, because museums catalogue both ways: records the object is
    linked to (a constituent, an authority, an exhibition), and the terms typed
    on the object itself. A link comes first, so its record names the interest.
    """
    from app.services import public_object_fields as pof

    if not objects:
        return {}
    keys = pof.get_public_field_keys(db, organization_id)
    terms: dict[uuid.UUID, list[_Term]] = defaultdict(list)
    for object_id, term in _linked_terms(db, organization_id, list(objects)):
        terms[object_id].append(term)
    for object_id, obj in objects.items():
        terms[object_id] += _typed_terms(obj)

    def shown(term: _Term) -> bool:
        public_field = _PUBLIC_FIELD[term.kind]
        if public_field is not None and not pof.is_public(public_field, keys):
            return False
        return bool(term.label) and not _NOBODY.match(term.label)

    return {object_id: [t for t in found if shown(t)] for object_id, found in terms.items()}


def _linked_terms(db: Session, organization_id: uuid.UUID, object_ids: list[uuid.UUID]):
    """(object_id, term) for every record linked to the objects."""
    from app.models.authorities import (
        ObjectPlaceAuthority,
        ObjectStylePeriod,
        ObjectSubject,
        PlaceAuthority,
        StylePeriodAuthority,
        SubjectAuthority,
    )
    from app.models.contacts import Constituent, ConstituentXref
    from app.models.exhibit import Exhibition, ExhibitionObject
    from app.models.objects import ObjectMaterial
    from app.models.vocabulary import VocabularyTerm
    from app.serializers.uri_resolution import PUBLIC_CREATOR_ROLES

    # A donor or lender linked to the object is not its maker, and is private.
    for object_id, record_id, name, display_name, sort_name in (
        db.query(
            ConstituentXref.entity_id, Constituent.constituent_id,
            Constituent.name, Constituent.display_name, Constituent.sort_name,
        )
        .join(Constituent, Constituent.constituent_id == ConstituentXref.constituent_id)
        .filter(
            ConstituentXref.organization_id == organization_id,
            ConstituentXref.entity_type == "collection_object",
            ConstituentXref.entity_id.in_(object_ids),
            ConstituentXref.role.in_(PUBLIC_CREATOR_ROLES),
            Constituent.organization_id == organization_id,
            Constituent.is_active.is_(True),
        )
    ):
        names = tuple(n for n in (name, display_name, sort_name) if n)
        yield object_id, _Term("creator", display_name or name, record_id, names)

    def linked(kind, link, link_to, record, record_id, label, *only):
        rows = (
            db.query(link.object_id, record_id, label)
            .join(record, record_id == link_to)
            .filter(link.organization_id == organization_id, link.object_id.in_(object_ids), *only)
        )
        for object_id, found_id, text in rows:
            yield object_id, _Term(kind, text, found_id)

    yield from linked(
        "style_period", ObjectStylePeriod, ObjectStylePeriod.authority_id,
        StylePeriodAuthority, StylePeriodAuthority.authority_id, StylePeriodAuthority.preferred_term,
    )
    yield from linked(
        "subject", ObjectSubject, ObjectSubject.subject_authority_id,
        SubjectAuthority, SubjectAuthority.authority_id, SubjectAuthority.preferred_term,
    )
    # Where it was made. Where it was found is withheld to protect sites.
    yield from linked(
        "creation_place", ObjectPlaceAuthority, ObjectPlaceAuthority.place_authority_id,
        PlaceAuthority, PlaceAuthority.place_authority_id, PlaceAuthority.preferred_name,
        ObjectPlaceAuthority.role == "creation_place",
    )
    yield from linked(
        "material", ObjectMaterial, ObjectMaterial.vocabulary_term_id,
        VocabularyTerm, VocabularyTerm.term_id, VocabularyTerm.preferred_term,
    )
    yield from linked(
        "exhibition", ExhibitionObject, ExhibitionObject.exhibition_id,
        Exhibition, Exhibition.exhibition_id, Exhibition.title,
        Exhibition.is_public.is_(True),
    )


def _typed_terms(obj: Any) -> list[_Term]:
    """The terms typed on the object, as its public page shows them."""
    from app.services import public_object_fields as pof
    from app.services.discovery_service import extract_creators_list

    found = [("creator", name) for name in extract_creators_list(obj.creators)]
    found += [("subject", term) for term in pof.format_subjects(obj)]
    found += [("material", term) for term in _texts(obj.materials)]
    found += [("style_period", obj.style_period), ("creation_place", obj.creation_place)]
    return [_Term(kind, text.strip()) for kind, text in found if text and text.strip()]


def _texts(values: Any) -> list[str]:
    out = []
    for value in values if isinstance(values, list) else []:
        if isinstance(value, dict):
            value = value.get("value") or value.get("name") or value.get("term") or value.get("label")
        if isinstance(value, str):
            out.append(value)
    return out


# ── Putting a visitor's list together ───────────────────────────────────────


def _gather(looks: list[_Look], terms: dict[uuid.UUID, list[_Term]]) -> list[_Interest]:
    """One interest per record, with the objects that led to it.

    A term typed on one object joins the record another object links to when
    the names match, so "Claude Monet" is one interest, not two.
    """
    record_for: dict[tuple[str, str], uuid.UUID] = {}
    for look in looks:
        for term in terms.get(look.object_id, ()):
            if term.record_id is not None:
                for name in (term.label, *term.also):
                    record_for.setdefault((term.kind, name.strip().casefold()), term.record_id)

    found: dict[tuple, _Interest] = {}
    # Linked terms first, so a record's own name is the one shown.
    pairs = [(look, term) for look in looks for term in terms.get(look.object_id, ())]
    for look, term in sorted(pairs, key=lambda p: p[1].record_id is None):
        name = term.label.strip().casefold()
        record_id = term.record_id or record_for.get((term.kind, name))
        key = (term.kind, record_id or name)
        interest = found.setdefault(key, _Interest(term.kind, term.label.strip(), record_id))
        interest.looks[look.object_id] = look
    return list(found.values())


def _ranked(interests: list[_Interest], now: datetime) -> list[_Interest]:
    def order(interest: _Interest):
        strength = sum(look.strength(now) for look in interest.looks.values())
        return -strength, interest.label.casefold()

    out = []
    for kind in KINDS:
        out += sorted((i for i in interests if i.kind == kind), key=order)[:_PER_KIND]
    return out


def _payload(interest: _Interest, objects: dict[uuid.UUID, Any], titles: dict[uuid.UUID, str]) -> dict:
    looks = sorted(interest.looks.values(), key=lambda lk: lk.last_at, reverse=True)
    return {
        "kind": interest.kind,
        "label": interest.label,
        "record_id": str(interest.record_id) if interest.record_id else None,
        "object_count": len(looks),
        "last_at": looks[0].last_at,
        "objects": [
            {
                "object_id": str(look.object_id),
                "object_number": objects[look.object_id].object_number,
                "title": titles.get(look.object_id),
                "how": look.way,
                "last_at": look.last_at,
            }
            for look in looks[:_OBJECTS_SHOWN]
        ],
    }


# ── Who staff can see ───────────────────────────────────────────────────────


def _kept_posted(db: Session, organization_id: uuid.UUID):
    """Visitors who asked to be kept posted, and have not stopped it."""
    return db.query(Visitor).filter(
        Visitor.organization_id == organization_id,
        Visitor.email_consent.is_(True),
        Visitor.email.isnot(None),
    )


def list_visitors(db: Session, organization_id: uuid.UUID, *, limit: int, offset: int) -> dict:
    """Opted-in visitors, the most recent first, each with a few interests."""
    query = _kept_posted(db, organization_id)
    total = query.count()
    visitors = (
        query.order_by(Visitor.last_seen_at.desc(), Visitor.visitor_id).limit(limit).offset(offset).all()
    )
    interests = interests_of(db, organization_id, [v.visitor_id for v in visitors])
    return {
        "total": total,
        "visitors": [{**_about(v), "highlights": highlights(interests[v.visitor_id])} for v in visitors],
    }


def get_visitor(db: Session, organization_id: uuid.UUID, visitor_id: uuid.UUID) -> dict | None:
    """One opted-in visitor with all their interests, or None."""
    visitor = _kept_posted(db, organization_id).filter(Visitor.visitor_id == visitor_id).first()
    if visitor is None:
        return None
    return {**_about(visitor), "interests": interests_of(db, organization_id, [visitor_id])[visitor_id]}


def _about(visitor: Visitor) -> dict:
    return {
        "visitor_id": str(visitor.visitor_id),
        "email": visitor.email,
        "display_name": visitor.display_name,
        "locale": visitor.locale,
        "visit_count": visitor.visit_count,
        "last_seen_at": visitor.last_seen_at,
        "keep_posted_since": visitor.email_consent_at,
    }


def own_data(db: Session, organization_id: uuid.UUID, visitor: Visitor | None) -> dict:
    """What a visitor reads about themselves: the same list staff would see."""
    months = history_months(db, organization_id)
    if visitor is None:
        return {"kept": False, "keep_posted": False, "visit_count": 0, "history_months": months, "interests": []}
    return {
        "kept": True,
        "keep_posted": visitor.email_consent,
        "visit_count": visitor.visit_count,
        "history_months": months,
        "interests": interests_of(db, organization_id, [visitor.visitor_id])[visitor.visitor_id],
    }


# ── How long ────────────────────────────────────────────────────────────────


def months_from(config: dict | None) -> int:
    """The museum's choice, or the default if unset or out of range."""
    months = (config or {}).get(MONTHS_KEY)
    if isinstance(months, int) and not isinstance(months, bool) and MIN_MONTHS <= months <= MAX_MONTHS:
        return months
    return DEFAULT_MONTHS


def history_months(db: Session, organization_id: uuid.UUID) -> int:
    from app.services.guide_usage import get_guide_config

    return months_from(get_guide_config(organization_id, db))


def purge_expired(db: Session, *, now: datetime | None = None) -> int:
    """Delete what visitors looked at, once they have stayed away too long.

    Runs across organizations, so it needs the owner session. Commits per
    organization. Returns how many interactions were deleted.
    """
    now = now or datetime.now(timezone.utc)
    deleted = 0
    for (organization_id,) in db.query(Visitor.organization_id).distinct().all():
        cutoff = now - timedelta(days=history_months(db, organization_id) * 365.25 / 12)
        visits = (
            db.query(Visit.visit_id)
            .join(Visitor, Visitor.visitor_id == Visit.visitor_id)
            .filter(Visitor.organization_id == organization_id, Visitor.last_seen_at < cutoff)
        )
        deleted += (
            db.query(VisitInteraction)
            .filter(
                VisitInteraction.organization_id == organization_id,
                VisitInteraction.visit_id.in_(visits.scalar_subquery()),
            )
            .delete(synchronize_session=False)
        )
        db.commit()
    return deleted

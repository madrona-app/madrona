"""Visitor interests: what a visitor looked at, in catalogue terms.

A visitor scans a label, opens an object page or asks the guide about an
object. Their interests are the creators, periods, places, subjects, materials
and exhibitions the public catalogue connects to those objects. Staff see them
for visitors who asked to be kept posted and for nobody else; the visitor can
read the same list; and they go when the visitor stays away too long.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.models import CollectionObject, DiscoverConfig, ObjectTitle, Organization
from app.models.agent import Conversation
from app.models.authorities import ObjectPlaceAuthority, ObjectSubject, PlaceAuthority, SubjectAuthority
from app.models.contacts import Constituent, ConstituentXref
from app.models.exhibit import Exhibition, ExhibitionObject
from app.models.visitor import Visit, VisitInteraction, Visitor
from app.services import visitor_interests
from app.services.public_object_fields import DEFAULT_KEYS
from app.services.visitor_data import key_of
from tests.conftest import enable_app

SLUG = "test-org"
NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(get_settings(), "agent_enabled", True)


@pytest.fixture
def museum(auth_setup, db_session):
    client, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "discover")
    enable_app(db_session, oid, "guide", config={"widget_enabled": True})
    return SimpleNamespace(client=client, db=db_session, oid=oid)


def _object(museum, number, **fields):
    fields.setdefault("is_discoverable", True)
    obj = CollectionObject(organization_id=museum.oid, object_number=number, object_type="painting", **fields)
    museum.db.add(obj)
    museum.db.flush()
    museum.db.add(ObjectTitle(
        organization_id=museum.oid, object_id=obj.object_id, title=f"Title of {number}", is_preferred=True,
    ))
    museum.db.commit()
    return obj


def _visitor(museum, *looks, email=None, last_seen=NOW, token=None):
    """A visitor with one visit; looks are (interaction type, object, when)."""
    v = Visitor(
        organization_id=museum.oid, session_token=token or uuid.uuid4().hex, locale="en", last_seen_at=last_seen,
        email=email, email_consent=bool(email), email_consent_at=last_seen if email else None, visit_count=1,
    )
    museum.db.add(v)
    museum.db.flush()
    visit = Visit(organization_id=museum.oid, visitor_id=v.visitor_id, visit_type="digital")
    museum.db.add(visit)
    museum.db.flush()
    for how, obj, when in looks:
        museum.db.add(VisitInteraction(
            organization_id=museum.oid, visit_id=visit.visit_id, interaction_type=how,
            entity_type="collection_object", entity_id=obj.object_id, created_at=when,
        ))
    museum.db.commit()
    return v


def _interests(museum, visitor):
    return visitor_interests.interests_of(museum.db, museum.oid, [visitor.visitor_id], now=NOW)[visitor.visitor_id]


def _labels(interests, kind=None):
    return [i["label"] for i in interests if kind in (None, i["kind"])]


def _post(client, path, body):
    return client.post(f"/api/guide/{SLUG}/{path}", data=json.dumps(body), content_type="application/json")


# ── What counts as an interest ───────────────────────────────────────────────


def test_terms_typed_on_the_object(museum):
    obj = _object(
        museum, "A-1", creators=[{"name": "Claude Monet", "role": "artist"}], style_period="Impressionism",
        subjects=["harbours", {"term": "boats"}], creation_place="Le Havre", materials=[{"value": "oil paint"}],
    )
    found = _interests(museum, _visitor(museum, ("qr_scan", obj, NOW)))

    assert [(i["kind"], i["label"]) for i in found] == [
        ("creator", "Claude Monet"), ("style_period", "Impressionism"), ("subject", "boats"),
        ("subject", "harbours"), ("creation_place", "Le Havre"), ("material", "oil paint"),
    ]
    assert found[0]["record_id"] is None
    assert found[0]["object_count"] == 1
    assert found[0]["objects"] == [{
        "object_id": str(obj.object_id), "object_number": "A-1", "title": "Title of A-1",
        "how": "scanned", "last_at": NOW,
    }]


def test_linked_records_and_typed_names_are_one_interest(museum):
    """One museum links the artist's record on some objects and types the name
    on others; the visitor has one interest, named as the record names it."""
    monet = Constituent(organization_id=museum.oid, constituent_type="person", name="Monet, Claude",
                        display_name="Claude Monet (1840–1926)", sort_name="Claude Monet")
    boats = SubjectAuthority(organization_id=museum.oid, preferred_term="Boats")
    museum.db.add_all([monet, boats])
    museum.db.flush()
    linked, typed = _object(museum, "A-1"), _object(museum, "A-2", creators=[{"name": "claude monet"}], subjects=["boats"])
    museum.db.add_all([
        ConstituentXref(organization_id=museum.oid, constituent_id=monet.constituent_id, role="artist",
                        entity_type="collection_object", entity_id=linked.object_id),
        ObjectSubject(organization_id=museum.oid, object_id=linked.object_id, subject_authority_id=boats.authority_id),
    ])
    museum.db.commit()

    found = _interests(museum, _visitor(museum, ("object_view", typed, NOW), ("object_view", linked, NOW)))
    assert [(i["kind"], i["label"], i["record_id"], i["object_count"]) for i in found] == [
        ("creator", "Claude Monet (1840–1926)", str(monet.constituent_id), 2),
        ("subject", "Boats", str(boats.authority_id), 2),
    ]

    # Correct the record, and the interest is corrected.
    boats.preferred_term = "Sailing boats"
    museum.db.commit()
    assert _labels(_interests(museum, _visitor(museum, ("object_view", linked, NOW))), "subject") == ["Sailing boats"]


def test_private_links_stay_private(museum):
    """A donor is not a creator, a find site is withheld, and an exhibition the
    museum hasn't announced is not named."""
    obj = _object(museum, "A-1")
    donor = Constituent(organization_id=museum.oid, constituent_type="person", name="A Private Donor")
    gone = Constituent(organization_id=museum.oid, constituent_type="person", name="Retired Record", is_active=False)
    made, dug = (PlaceAuthority(organization_id=museum.oid, preferred_name=n) for n in ("Delft", "Secret Barrow"))
    shown = Exhibition(organization_id=museum.oid, title="Open Show", is_public=True)
    planned = Exhibition(organization_id=museum.oid, title="Unannounced Show", is_public=False)
    museum.db.add_all([donor, gone, made, dug, shown, planned])
    museum.db.flush()

    def xref(person, role):
        return ConstituentXref(organization_id=museum.oid, constituent_id=person.constituent_id, role=role,
                               entity_type="collection_object", entity_id=obj.object_id)

    def place(where, role):
        return ObjectPlaceAuthority(organization_id=museum.oid, object_id=obj.object_id,
                                    place_authority_id=where.place_authority_id, role=role)

    def show(exhibition):
        return ExhibitionObject(organization_id=museum.oid, exhibition_id=exhibition.exhibition_id,
                                object_id=obj.object_id)

    museum.db.add_all([
        xref(donor, "donor"), xref(gone, "artist"), place(made, "creation_place"), place(dug, "discovery_place"),
        show(shown), show(planned),
    ])
    museum.db.commit()

    assert _labels(_interests(museum, _visitor(museum, ("qr_scan", obj, NOW)))) == ["Delft", "Open Show"]


def test_only_public_objects_and_public_fields(museum):
    public = _object(museum, "A-1", creators=[{"name": "Ada"}], style_period="Modern")
    private = _object(museum, "A-2", creators=[{"name": "Unpublished Artist"}], is_discoverable=False)
    visitor = _visitor(museum, ("qr_scan", public, NOW), ("qr_scan", private, NOW))
    assert _labels(_interests(museum, visitor)) == ["Ada", "Modern"]

    museum.db.add(DiscoverConfig(
        organization_id=museum.oid, public_object_fields=sorted(DEFAULT_KEYS - {"creators"}),
    ))
    museum.db.commit()
    assert _labels(_interests(museum, visitor)) == ["Modern"]


def test_unknown_makers_are_not_an_interest(museum):
    obj = _object(museum, "A-1", creators=[{"name": "Unknown artist"}, {"name": "Anonymous"}], subjects=["cups"])
    assert _labels(_interests(museum, _visitor(museum, ("qr_scan", obj, NOW)))) == ["cups"]


def test_asking_and_recent_come_first(museum):
    asked, scanned, opened, old = (
        _object(museum, n, subjects=[n]) for n in ("asked", "scanned", "opened", "old")
    )
    visitor = _visitor(
        museum,
        ("object_view", opened, NOW), ("qr_scan", scanned, NOW),
        ("object_view", asked, NOW - timedelta(hours=1)), ("agent_conversation", asked, NOW),
        ("agent_conversation", old, NOW - timedelta(days=700)),
    )
    found = _interests(museum, visitor)
    assert _labels(found) == ["asked", "scanned", "opened", "old"]
    assert [i["objects"][0]["how"] for i in found] == ["asked", "scanned", "opened", "asked"]
    assert all("strength" not in i and "score" not in i for i in found)


def test_highlights_take_turns_between_kinds(museum):
    obj = _object(
        museum, "A-1", creators=[{"name": "Ada"}], subjects=list("abcdefgh"), materials=["oil paint", "canvas"],
    )
    picked = visitor_interests.highlights(_interests(museum, _visitor(museum, ("qr_scan", obj, NOW))))
    assert [h["label"] for h in picked] == ["Ada", "a", "canvas", "b", "oil paint", "c"]


# ── Asking the guide ─────────────────────────────────────────────────────────


def test_asking_about_an_object_is_recorded_and_outlasts_the_conversation(museum):
    obj = _object(museum, "A-1", creators=[{"name": "Ada"}])
    started = _post(museum.client, "conversations", {
        "session_id": "asker", "context_entity_type": "collection_object", "context_entity_id": str(obj.object_id),
    })
    assert started.status_code == 201, started.text
    museum.db.query(Conversation).filter(Conversation.organization_id == museum.oid).delete()
    museum.db.commit()

    visitor = museum.db.query(Visitor).filter_by(session_token="asker").one()
    found = _interests(museum, visitor)
    assert _labels(found) == ["Ada"]
    assert found[0]["objects"][0]["how"] == "asked"


def test_a_conversation_about_nothing_in_particular_is_no_interest(museum):
    assert _post(museum.client, "conversations", {"session_id": "chatter"}).status_code == 201
    visitor = museum.db.query(Visitor).filter_by(session_token="chatter").one()
    assert _interests(museum, visitor) == []


# ── Staff ────────────────────────────────────────────────────────────────────


def test_staff_see_only_visitors_who_asked_to_be_kept_posted(museum):
    obj = _object(museum, "A-1", creators=[{"name": "Ada"}])
    anonymous = _visitor(museum, ("qr_scan", obj, NOW))
    posted = _visitor(museum, ("qr_scan", obj, NOW), email="ada@example.com")

    listed = museum.client.get("/api/guide/insights/visitors/kept-posted").get_json()
    assert listed["total"] == 1
    assert [v["email"] for v in listed["visitors"]] == ["ada@example.com"]
    assert listed["visitors"][0]["highlights"] == [{"kind": "creator", "label": "Ada"}]

    one = museum.client.get(f"/api/guide/insights/visitors/kept-posted/{posted.visitor_id}")
    assert one.status_code == 200
    assert _labels(one.get_json()["interests"]) == ["Ada"]
    assert "session_token" not in one.text

    refused = museum.client.get(f"/api/guide/insights/visitors/kept-posted/{anonymous.visitor_id}")
    assert refused.status_code == 404

    # Changing their mind takes them off the list at once.
    link = {"visitor_id": str(posted.visitor_id), "key": key_of(posted.visitor_id)}
    assert _post(museum.client, "visitor/stop-emails", link).status_code == 200
    assert museum.client.get("/api/guide/insights/visitors/kept-posted").get_json() == {"total": 0, "visitors": []}
    assert museum.client.get(
        f"/api/guide/insights/visitors/kept-posted/{posted.visitor_id}").status_code == 404


def test_pages_of_visitors_newest_first(museum):
    for days in range(3):
        _visitor(museum, email=f"v{days}@example.com", last_seen=NOW - timedelta(days=days))
    page = museum.client.get("/api/guide/insights/visitors/kept-posted?limit=2&offset=1").get_json()
    assert page["total"] == 3
    assert [v["email"] for v in page["visitors"]] == ["v1@example.com", "v2@example.com"]


def test_another_museums_visitors_are_not_listed(museum):
    other = Organization(name="Other", slug="other-museum", status="active")
    museum.db.add(other)
    museum.db.flush()
    theirs = SimpleNamespace(db=museum.db, oid=other.organization_id)
    visitor = _visitor(theirs, ("qr_scan", _object(theirs, "B-1", subjects=["theirs"]), NOW), email="b@example.com")

    assert museum.client.get("/api/guide/insights/visitors/kept-posted").get_json()["total"] == 0
    assert museum.client.get(
        f"/api/guide/insights/visitors/kept-posted/{visitor.visitor_id}").status_code == 404
    assert visitor_interests.interests_of(museum.db, museum.oid, [visitor.visitor_id]) == {visitor.visitor_id: []}


def test_staff_who_cannot_manage_settings_are_refused(viewer_auth_setup, db_session):
    client, org, *_ = viewer_auth_setup
    enable_app(db_session, org.organization_id, "guide", config={"widget_enabled": True})
    assert client.get("/api/guide/insights/visitors/kept-posted").status_code == 403
    assert client.get(f"/api/guide/insights/visitors/kept-posted/{uuid.uuid4()}").status_code == 403


# ── The visitor ──────────────────────────────────────────────────────────────


def test_a_visitor_reads_their_own_by_session_or_by_link(museum):
    obj = _object(museum, "A-1", creators=[{"name": "Ada"}])
    visitor = _visitor(museum, ("qr_scan", obj, NOW), token="mine", email="me@example.com")

    by_session = _post(museum.client, "visitor/own-data", {"session_id": "mine"})
    by_link = _post(museum.client, "visitor/own-data", {
        "visitor_id": str(visitor.visitor_id), "key": key_of(visitor.visitor_id),
    })
    assert by_session.status_code == by_link.status_code == 200
    assert by_session.get_json() == by_link.get_json()
    body = by_session.get_json()
    assert (body["kept"], body["keep_posted"], body["history_months"]) == (True, True, 24)
    assert _labels(body["interests"]) == ["Ada"]
    # A link gets forwarded; the address it was sent to stays out of the page.
    assert "me@example.com" not in by_link.text

    # Reading is not a visit, so it doesn't keep the record alive.
    museum.db.refresh(visitor)
    assert visitor.last_seen_at == NOW


def test_reading_needs_the_right_key_and_finds_nothing_for_a_stranger(museum):
    visitor = _visitor(museum)
    other = _visitor(museum)
    forged = {"visitor_id": str(visitor.visitor_id), "key": key_of(other.visitor_id)}
    assert _post(museum.client, "visitor/own-data", forged).status_code == 403
    assert _post(museum.client, "visitor/own-data", {"visitor_id": str(visitor.visitor_id)}).status_code == 403
    assert _post(museum.client, "visitor/own-data", {}).status_code == 400

    nobody = _post(museum.client, "visitor/own-data", {"session_id": "never-seen"}).get_json()
    assert (nobody["kept"], nobody["interests"]) == (False, [])
    assert museum.db.query(Visitor).filter_by(session_token="never-seen").count() == 0


def test_reading_works_with_the_guide_off_and_erasing_leaves_nothing(museum):
    obj = _object(museum, "A-1", creators=[{"name": "Ada"}])
    visitor = _visitor(museum, ("qr_scan", obj, NOW), token="mine")
    link = {"visitor_id": str(visitor.visitor_id), "key": key_of(visitor.visitor_id)}
    from app.services.guide_usage import get_guide_org_app

    get_guide_org_app(museum.oid, museum.db).enabled = False
    museum.db.commit()

    assert _labels(_post(museum.client, "visitor/own-data", link).get_json()["interests"]) == ["Ada"]
    assert _post(museum.client, "visitor/erase", link).status_code == 200
    assert _post(museum.client, "visitor/own-data", link).get_json()["kept"] is False
    assert museum.db.query(VisitInteraction).filter_by(organization_id=museum.oid).count() == 0


def test_a_visitor_can_stop_being_kept_posted_from_the_guide(museum):
    """As easily as they asked for it: in the guide, without finding an email."""
    visitor = _visitor(museum, token="mine", email="me@example.com")
    assert _post(museum.client, "visitor/stop-emails", {"session_id": "mine"}).status_code == 200
    museum.db.refresh(visitor)
    assert (visitor.email, visitor.email_consent) == (None, False)
    assert _post(museum.client, "visitor/own-data", {"session_id": "mine"}).get_json()["keep_posted"] is False


# ── How long ─────────────────────────────────────────────────────────────────


def _looked_at(museum, visitor):
    return (
        museum.db.query(VisitInteraction)
        .join(Visit, Visit.visit_id == VisitInteraction.visit_id)
        .filter(Visit.visitor_id == visitor.visitor_id)
        .count()
    )


def test_what_they_looked_at_goes_after_two_years_away(museum):
    obj = _object(museum, "A-1", creators=[{"name": "Ada"}])
    long_ago = NOW - timedelta(days=3 * 365)
    away = _visitor(museum, ("qr_scan", obj, long_ago), email="away@example.com",
                    last_seen=NOW - timedelta(days=735))
    nearly = _visitor(museum, ("qr_scan", obj, long_ago), last_seen=NOW - timedelta(days=725))

    assert visitor_interests.purge_expired(museum.db, now=NOW) == 1
    assert (_looked_at(museum, away), _looked_at(museum, nearly)) == (0, 1)
    # They asked to be kept posted and haven't stopped it, so that stands.
    museum.db.refresh(away)
    assert (away.email, away.email_consent) == ("away@example.com", True)
    assert _interests(museum, away) == []


def test_each_museum_chooses_how_long(museum):
    other = Organization(name="Other", slug="other-museum", status="active")
    museum.db.add(other)
    museum.db.flush()
    theirs = SimpleNamespace(db=museum.db, oid=other.organization_id)
    months_ago = NOW - timedelta(days=300)
    mine = _visitor(museum, ("qr_scan", _object(museum, "A-1"), months_ago), last_seen=months_ago)
    not_mine = _visitor(theirs, ("qr_scan", _object(theirs, "B-1"), months_ago), last_seen=months_ago)

    saved = museum.client.put(
        "/api/guide/widget/settings", data=json.dumps({"enabled": True, "visitor_history_months": 6}),
        content_type="application/json",
    )
    assert saved.status_code == 200
    assert saved.get_json()["visitor_history_months"] == 6

    assert visitor_interests.purge_expired(museum.db, now=NOW) == 1
    assert (_looked_at(museum, mine), _looked_at(museum, not_mine)) == (0, 1)


def test_the_setting_has_a_default_and_limits_and_is_left_alone_when_not_sent(museum):
    def put(**body):
        return museum.client.put("/api/guide/widget/settings", data=json.dumps({"enabled": True, **body}),
                                 content_type="application/json")

    assert museum.client.get("/api/guide/widget/settings").get_json()["visitor_history_months"] == 24
    assert put(visitor_history_months=5).status_code == 422
    assert put(visitor_history_months=61).status_code == 422
    assert put(visitor_history_months=36).get_json()["visitor_history_months"] == 36
    assert put(welcome_message="Hello").get_json()["visitor_history_months"] == 36


def test_the_nightly_task_runs_on_the_owner_session(museum, monkeypatch):
    from contextlib import contextmanager

    from app.celery_app import celery_app
    from app.tasks.visitor import purge_expired_visitor_history_task

    @contextmanager
    def owner():
        yield museum.db

    monkeypatch.setattr("app.tasks.rls_helpers.admin_db_session", owner)
    then = datetime.now(timezone.utc) - timedelta(days=800)
    visitor = _visitor(museum, ("qr_scan", _object(museum, "A-1"), then), last_seen=then)

    assert purge_expired_visitor_history_task() == {"success": True, "deleted": 1}
    assert _looked_at(museum, visitor) == 0
    scheduled = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert purge_expired_visitor_history_task.name in scheduled

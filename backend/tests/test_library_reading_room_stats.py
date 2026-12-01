"""Reading-room statistics (services/library_reading_room_stats.py), by the
SAA/ACRL-RBMS measures: checkouts, user days, usage hours and users, counted
by the day each copy was handed out in the library's own time zone.

The library here is in New York, five hours behind UTC in November, so a
hand-out at 23:30 local is the next day in UTC: the counts must follow the
library's midnight, not UTC's.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from tests.conftest import AuthenticatedClient, enable_app


def _utc(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def _stats_url(org, start="2026-11-01", end="2026-11-30"):
    return f"/api/organizations/{org.organization_id}/library/requests/statistics?start={start}&end={end}"


def _send(client, method, url, body=None):
    return getattr(client, method)(url, data=json.dumps(body or {}), content_type="application/json")


def _set_timezone(db_session, org_id, name):
    from app.models import Organization

    db_session.query(Organization).filter(Organization.organization_id == org_id).update({"timezone": name})


def _library(db_session, org, *, timezone_name="America/New_York"):
    """Patrons, copies, requests, hand-outs and visits, at fixed times."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryPatron, LibraryPatronCategory, LibraryRequest,
        LibraryRequestUse, LibraryVisit, ShelvingLocation,
    )

    oid = org.organization_id
    _set_timezone(db_session, oid, timezone_name)
    staff = LibraryPatronCategory(organization_id=oid, name="Staff", associated=True)
    visiting = LibraryPatronCategory(organization_id=oid, name="Visiting researcher")
    main = ShelvingLocation(organization_id=oid, name="Main")
    annex = ShelvingLocation(organization_id=oid, name="Annex")
    db_session.add_all([staff, visiting, main, annex])
    db_session.flush()
    vault = ShelvingLocation(organization_id=oid, name="Vault", parent_id=main.location_id)
    db_session.add(vault)
    db_session.flush()

    def patron(name, category, registered, expires=None):
        p = LibraryPatron(organization_id=oid, family_name=name, registered_on=date.fromisoformat(registered),
                          expires_on=date.fromisoformat(expires) if expires else None,
                          category_id=category.patron_category_id if category else None)
        db_session.add(p)
        return p

    ada = patron("Ada", staff, "2025-01-01")
    ben = patron("Ben", visiting, "2026-11-10", "2027-11-09")
    cy = patron("Cy", None, "2026-01-01", "2026-06-30")
    dee = patron("Dee", None, "2026-11-20")
    db_session.flush()

    def copy(title, *, holding_at=None, own=None):
        record = BibRecord(organization_id=oid, title=title)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id,
                             location_id=holding_at.location_id if holding_at else None)
        db_session.add(holding)
        db_session.flush()
        item = BibItem(organization_id=oid, holding_id=holding.holding_id,
                       location_id=own.location_id if own else None)
        db_session.add(item)
        db_session.flush()
        return item

    herbal = copy("Herbal", holding_at=vault)
    atlas = copy("Atlas", holding_at=main, own=annex)
    psalter = copy("Psalter", holding_at=vault)

    def request(patron_, item, status, created, closed=None):
        r = LibraryRequest(organization_id=oid, patron_id=patron_.patron_id if patron_ else None,
                           item_id=item.item_id if item else None, status=status,
                           created_at=_utc(created), closed_at=_utc(closed) if closed else None)
        db_session.add(r)
        db_session.flush()
        return r

    def use(r, issued, returned=None):
        db_session.add(LibraryRequestUse(organization_id=oid, request_id=r.request_id, issued_at=_utc(issued),
                                         returned_at=_utc(returned) if returned else None))

    # 31 October, 23:30 in New York (still daylight time; 1 November in UTC): outside November.
    october = request(ada, herbal, "completed", "2026-10-31T20:00:00", "2026-11-01T03:45:00")
    use(october, "2026-11-01T03:30:00", "2026-11-01T03:40:00")
    # Ada: two hand-outs on 3 November (2 h, then 45 min after lunch), one on the 4th (1 h).
    first = request(ada, herbal, "completed", "2026-11-02T15:00:00", "2026-11-04T15:00:00")
    use(first, "2026-11-03T15:00:00", "2026-11-03T17:00:00")
    use(first, "2026-11-03T18:30:00", "2026-11-03T19:15:00")
    use(first, "2026-11-04T14:00:00", "2026-11-04T15:00:00")
    # Ben: 4 November twice (30 min, and 23:30-00:30 local, which is the 5th in UTC),
    # and 30 November at 23:30 local (1 December in UTC), 30 min.
    second = request(ben, atlas, "completed", "2026-11-04T15:00:00", "2026-12-01T04:45:00")
    use(second, "2026-11-04T16:00:00", "2026-11-04T16:30:00")
    use(second, "2026-11-05T04:30:00", "2026-11-05T05:30:00")
    use(second, "2026-12-01T04:30:00", "2026-12-01T05:00:00")
    # A patron since deleted, a copy since deleted, still out.
    gone = request(None, None, "in_use", "2026-11-10T14:00:00")
    use(gone, "2026-11-10T15:00:00")
    # Cancelled, never handed out.
    request(cy, psalter, "cancelled", "2026-11-05T15:00:00", "2026-11-05T16:00:00")

    def visit(patron_, signed_in, signed_out=None):
        db_session.add(LibraryVisit(organization_id=oid, patron_id=patron_.patron_id if patron_ else None,
                                    signed_in_at=_utc(signed_in),
                                    signed_out_at=_utc(signed_out) if signed_out else None))

    # Ada on 3 November, the day she was handed things: 9:30-12:10, out for
    # lunch, 13:20-14:30 local (160 + 70 minutes), one user day.
    visit(ada, "2026-11-03T14:30:00", "2026-11-03T17:10:00")
    visit(ada, "2026-11-03T18:20:00", "2026-11-03T19:30:00")
    # Ada on 10 November, 22:00 local until 01:00 the next day: counted to midnight, 120 minutes.
    visit(ada, "2026-11-11T03:00:00", "2026-11-11T06:00:00")
    # Dee, who was handed nothing: 25 November, 10:00-11:00 local.
    visit(dee, "2026-11-25T15:00:00", "2026-11-25T16:00:00")
    # A patron since deleted: 12 November, 30 minutes.
    visit(None, "2026-11-12T15:00:00", "2026-11-12T15:30:00")
    # Ben, 30 November at 23:00 local, still signed in.
    visit(ben, "2026-12-01T04:00:00")
    db_session.commit()
    return NS(staff=staff, visiting=visiting)


@pytest.fixture
def stats(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    made = _library(db_session, org)
    return NS(client=client, org=org, **vars(made))


def test_the_measures_for_a_month(stats):
    r = stats.client.get(_stats_url(stats.org))
    assert r.status_code == 200, r.get_json()
    got = r.get_json()
    assert (got["start"], got["end"], got["timezone"]) == ("2026-11-01", "2026-11-30", "America/New_York")
    assert got["totals"] == {
        "checkouts": 7,
        # Ada 3rd, 4th and 10th, Ben 4th and 30th, Dee 25th, the deleted patron's
        # request on the 10th and visit on the 12th.
        "user_days": 8,
        "unique_users": 5,
        "usage_hours": 5.75,  # 225 + 120 minutes; the copy still out is not counted
        "user_hours": 7.33,  # 230 + 120 + 60 + 30 minutes; Ben is still signed in
        "days_open": 6,
        "still_out": 1,
        "sign_ins": 6,
        "still_signed_in": 1,
        "internal_users": 1,
        "external_users": 4,
        "registered_users": 3,  # Ada, Ben, Dee; Cy's registration ended in June
        "new_registrations": 2,
        "returning_users": 1,
        "requests_placed": 4,
        "requests_finished": 2,
        "requests_cancelled": 1,
        "checkouts_per_user_day": 0.88,
        "user_days_per_day_open": 1.33,
        "user_days_per_user": 1.6,
        "average_use_minutes": 58,
        "average_visit_minutes": 110,  # 440 minutes over 4 timed user days
    }
    assert got["by_month"] == [
        {"month": "2026-11", "checkouts": 7, "user_days": 8, "unique_users": 5, "usage_hours": 5.75,
         "user_hours": 7.33},
    ]
    assert got["by_category"] == [
        {"category_id": str(stats.staff.patron_category_id), "category_name": "Staff", "associated": True,
         "patron_deleted": False, "checkouts": 3, "user_days": 3, "unique_users": 1, "usage_hours": 3.75,
         "user_hours": 5.83},
        {"category_id": str(stats.visiting.patron_category_id), "category_name": "Visiting researcher",
         "associated": False, "patron_deleted": False, "checkouts": 3, "user_days": 2, "unique_users": 1,
         "usage_hours": 2.0, "user_hours": 0.0},
        {"category_id": None, "category_name": None, "associated": False, "patron_deleted": False,
         "checkouts": 0, "user_days": 1, "unique_users": 1, "usage_hours": 0.0, "user_hours": 1.0},
        {"category_id": None, "category_name": None, "associated": False, "patron_deleted": True,
         "checkouts": 1, "user_days": 2, "unique_users": 2, "usage_hours": 0.0, "user_hours": 0.5},
    ]
    assert [(loc["location_path"], loc["copy_deleted"], loc["checkouts"]) for loc in got["by_location"]] == [
        ("Annex", False, 3), ("Main, Vault", False, 3), (None, True, 1),
    ]
    assert [(m["title"], m["checkouts"], m["unique_users"]) for m in got["most_used"]] == [
        ("Atlas", 3, 1), ("Herbal", 3, 1),
    ]


def test_days_follow_the_librarys_midnight(stats, db_session):
    # October in New York holds the hand-out at 23:30 on the 31st.
    october = stats.client.get(_stats_url(stats.org, "2026-10-01", "2026-10-31")).get_json()
    assert (october["totals"]["checkouts"], october["totals"]["user_days"]) == (1, 1)
    # In UTC the same hand-outs fall on other days.
    _set_timezone(db_session, stats.org.organization_id, "UTC")
    db_session.commit()
    utc = stats.client.get(_stats_url(stats.org)).get_json()
    assert utc["timezone"] == "UTC"
    # 1 November gains October's hand-out and 30 November loses Ben's hand-out
    # and visit (1 December in UTC); Ben's late hand-out on the 4th moves to the
    # 5th, and Ada's late visit on the 10th to the 11th, each a user day and a
    # day open of its own.
    assert (utc["totals"]["checkouts"], utc["totals"]["user_days"], utc["totals"]["days_open"]) == (7, 9, 8)
    assert (utc["totals"]["sign_ins"], utc["totals"]["still_signed_in"]) == (5, 0)


def test_a_year_by_month_and_an_empty_period(stats):
    year = stats.client.get(_stats_url(stats.org, "2026-01-01", "2026-12-31")).get_json()
    assert [(m["month"], m["checkouts"], m["user_days"]) for m in year["by_month"]] == [
        ("2026-10", 1, 1), ("2026-11", 7, 8),
    ]
    empty = stats.client.get(_stats_url(stats.org, "2027-01-01", "2027-01-31")).get_json()
    assert empty["totals"]["checkouts"] == 0 and empty["totals"]["usage_hours"] == 0.0
    assert empty["totals"]["checkouts_per_user_day"] is None and empty["totals"]["average_use_minutes"] is None
    assert (empty["by_month"], empty["by_category"], empty["by_location"], empty["most_used"]) == ([], [], [], [])
    assert empty["totals"]["registered_users"] == 3


def test_the_period_is_checked(stats):
    client, org = stats.client, stats.org
    r = client.get(_stats_url(org, "2026-11-30", "2026-11-01"))
    assert r.status_code == 422 and "cannot end before it starts" in json.dumps(r.get_json())
    r = client.get(_stats_url(org, "2010-01-01", "2026-01-01"))
    assert r.status_code == 422 and "ten years or less" in json.dumps(r.get_json())
    assert client.get(f"/api/organizations/{org.organization_id}/library/requests/statistics?start=2026-11-01").status_code == 422
    assert client.get(_stats_url(org, "2026-11-31", "2026-12-01")).status_code == 422


def test_another_librarys_hand_outs_are_not_counted(stats, db_session):
    from app.models import Organization

    other = Organization(name="Elsewhere", slug=f"else-{uuid4().hex[:8]}", status="active", is_demo=False)
    db_session.add(other)
    db_session.flush()
    _library(db_session, other)
    got = stats.client.get(_stats_url(stats.org)).get_json()
    assert (got["totals"]["checkouts"], got["totals"]["registered_users"]) == (7, 3)


def test_patrons_blocked_for_the_whole_period_are_not_registered_users(stats, db_session):
    from app.models import LibraryPatron, LibraryPatronBlock

    oid = stats.org.organization_id
    by_name = {p.family_name: p.patron_id for p in db_session.query(LibraryPatron).filter(
        LibraryPatron.organization_id == oid)}

    def block(name, starts, ends=None, lifted=None):
        db_session.add(LibraryPatronBlock(
            organization_id=oid, patron_id=by_name[name], reason="x", starts_on=date.fromisoformat(starts),
            ends_on=date.fromisoformat(ends) if ends else None, lifted_at=_utc(lifted) if lifted else None,
        ))

    # Ada: lifted at 01:00 on 1 December in New York, after the whole of November.
    block("Ada", "2026-10-01", lifted="2026-12-01T06:00:00")
    # Ben: lifted at 23:30 on 30 November in New York, so free for part of its last day;
    # and blocked from the 2nd, not the 1st.
    block("Ben", "2026-11-01", lifted="2026-12-01T04:30:00")
    block("Ben", "2026-11-02", "2026-11-30")
    # Dee: blocked since October, until lifted.
    block("Dee", "2026-10-01")
    db_session.commit()
    totals = stats.client.get(_stats_url(stats.org)).get_json()["totals"]
    # Only Ben; what they were handed, and their visits, are counted all the same.
    assert (totals["registered_users"], totals["checkouts"], totals["unique_users"]) == (1, 7, 5)
    # In UTC, Ben's block was lifted on 1 December: blocked all November.
    _set_timezone(db_session, oid, "UTC")
    db_session.commit()
    assert stats.client.get(_stats_url(stats.org)).get_json()["totals"]["registered_users"] == 0


def test_categories_say_whether_they_are_associated(stats):
    categories = f"/api/organizations/{stats.org.organization_id}/library/patron-categories"
    made = _send(stats.client, "post", categories, {"name": "Member", "associated": True}).get_json()
    assert made["associated"] is True
    assert _send(stats.client, "post", categories, {"name": "Guest"}).get_json()["associated"] is False
    url = f"{categories}/{made['patron_category_id']}"
    assert _send(stats.client, "patch", url, {"code": "M"}).get_json()["associated"] is True
    assert _send(stats.client, "patch", url, {"associated": False}).get_json()["associated"] is False
    assert _send(stats.client, "patch", url, {"associated": None}).status_code == 422
    listed = {c["name"]: c["associated"] for c in stats.client.get(categories).get_json()["items"]}
    assert listed == {"Guest": False, "Member": False, "Staff": True, "Visiting researcher": False}


def test_statistics_take_the_request_permission(auth_setup, client, db_session):
    from tests.test_api_library_authorities import TestPermissionsAndAppGate

    _, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    member = TestPermissionsAndAppGate()._member
    others = AuthenticatedClient(client, member(db_session, org, [
        "library.view", "library.edit", "library.patrons.view", "library.patrons.edit",
    ]))
    assert others.get(_stats_url(org)).status_code == 403
    looker = AuthenticatedClient(client, member(db_session, org, ["library.view", "library.circulation.view"]))
    assert looker.get(_stats_url(org)).status_code == 200
    enable_app(db_session, org.organization_id, "library", enabled=False)
    db_session.commit()
    r = looker.get(_stats_url(org))
    assert r.status_code == 403 and "app_not_enabled" in json.dumps(r.get_json())

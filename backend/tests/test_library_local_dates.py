"""Library days are the library's own (services/library_time.py).

A library in New York at 23:30 on 30 November: the server's clock, on UTC,
already says 1 December. Every rule that turns on a date must still say 30
November: registrations, blocks, requests, visits, loans, the paging list,
copy flags and the public catalog.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS

import pytest

from app.services import library_time
from tests.conftest import enable_app

# 23:30 on 30 November in New York (EST, five hours behind).
LATE_EVENING = datetime(2026, 12, 1, 4, 30, tzinfo=timezone.utc)
NOV_29, NOV_30, DEC_1 = date(2026, 11, 29), date(2026, 11, 30), date(2026, 12, 1)


def _send(client, method, url, body=None):
    return getattr(client, method)(url, data=json.dumps(body or {}), content_type="application/json")


def _ok(r, status=200):
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


@pytest.fixture
def ny(auth_setup, db_session, monkeypatch):
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryLoanPolicy, LibraryPatron, Organization,
    )

    client, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    monkeypatch.setattr(library_time, "now", lambda: LATE_EVENING)
    policy = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=2, loan_period_unit="weeks")
    db_session.add(policy)
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=policy.loan_policy_id))
    record = BibRecord(organization_id=oid, title="Almanac")
    db_session.add(record)
    db_session.flush()
    holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
    db_session.add(holding)
    db_session.flush()
    copies = [BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=f"D-{i}") for i in range(4)]
    # Registrations that end today in New York (tomorrow by UTC), and yesterday.
    last_day = LibraryPatron(organization_id=oid, family_name="Lastday", card_number="LD", email="ld@example.com",
                             registered_on=date(2026, 1, 1), expires_on=NOV_30)
    ended = LibraryPatron(organization_id=oid, family_name="Ended", card_number="EN",
                          registered_on=date(2026, 1, 1), expires_on=NOV_29)
    db_session.add_all([*copies, last_day, ended])
    db_session.commit()
    base = f"/api/organizations/{oid}/library"
    return NS(client=client, oid=oid, base=base, record=record, holding=holding, copies=copies,
              last_day=last_day, ended=ended)


def test_the_librarys_day(ny, db_session):
    assert library_time.today(db_session, ny.oid) == NOV_30
    assert library_time.zone_name(db_session, ny.oid) == "America/New_York"


def test_an_unknown_zone_counts_as_utc(ny, db_session):
    from app.models import Organization

    db_session.query(Organization).filter(Organization.organization_id == ny.oid).update({"timezone": "Mars/Olympus"})
    db_session.commit()
    assert library_time.zone_name(db_session, ny.oid) == "UTC"
    assert library_time.today(db_session, ny.oid) == DEC_1


def test_a_registration_is_current_on_its_last_day_there(ny):
    patrons = _ok(ny.client.get(f"{ny.base}/patrons"))["items"]
    assert {p["family_name"]: p["status"] for p in patrons} == {"Lastday": "current", "Ended": "expired"}
    made = _ok(_send(ny.client, "post", f"{ny.base}/patrons", {"family_name": "New"}), 201)
    assert made["registered_on"] == NOV_30.isoformat()


def test_renewing_counts_from_the_librarys_day(ny, db_session):
    from app.models import LibraryPatron, LibraryPatronCategory

    cat = LibraryPatronCategory(organization_id=ny.oid, name="Reader", registration_months=1)
    db_session.add(cat)
    db_session.flush()
    db_session.query(LibraryPatron).filter(LibraryPatron.patron_id == ny.ended.patron_id).update({"category_id": cat.patron_category_id})
    db_session.commit()
    renewed = _ok(_send(ny.client, "post", f"{ny.base}/patrons/{ny.ended.patron_id}/renew"))
    # Ended yesterday, so renewed from today there: 30 December, not 1 January.
    assert renewed["expires_on"] == "2026-12-30"


def test_a_block_placed_this_evening_starts_today_there(ny):
    url = f"{ny.base}/patrons/{ny.last_day.patron_id}/blocks"
    block = _ok(_send(ny.client, "post", url, {"reason": "Rule broken"}), 201)
    assert (block["starts_on"], block["state"]) == (NOV_30.isoformat(), "in_force")
    tomorrow = _ok(_send(ny.client, "post", url, {"reason": "Later", "starts_on": DEC_1.isoformat()}), 201)
    assert tomorrow["state"] == "upcoming"


def test_requests_visits_and_loans_go_by_the_librarys_day(ny):
    ok = {"card_number": "LD", "barcode": "D-0"}
    _ok(_send(ny.client, "post", f"{ny.base}/requests", ok), 201)
    r = _send(ny.client, "post", f"{ny.base}/requests", {"card_number": "EN", "barcode": "D-1"})
    assert r.status_code == 409 and "registration ended on November 29, 2026" in json.dumps(r.get_json())

    _ok(_send(ny.client, "post", f"{ny.base}/visits", {"card_number": "LD"}), 201)
    assert _send(ny.client, "post", f"{ny.base}/visits", {"card_number": "EN"}).status_code == 409

    _ok(_send(ny.client, "post", f"{ny.base}/loans", {"card_number": "LD", "barcode": "D-2"}), 201)
    assert _send(ny.client, "post", f"{ny.base}/loans", {"card_number": "EN", "barcode": "D-3"}).status_code == 409


def test_the_paging_list_is_todays_there(ny):
    _ok(_send(ny.client, "post", f"{ny.base}/requests", {"card_number": "LD", "barcode": "D-0", "needed_on": NOV_30.isoformat()}), 201)
    _ok(_send(ny.client, "post", f"{ny.base}/requests", {"card_number": "LD", "barcode": "D-1", "needed_on": DEC_1.isoformat()}), 201)
    paging = _ok(ny.client.get(f"{ny.base}/requests/paging"))
    assert paging["through"] == NOV_30.isoformat()
    assert [x["item"]["barcode"] for x in paging["items"]] == ["D-0"]


def test_a_flag_set_now_is_dated_today_there(ny):
    url = f"{ny.base}/records/{ny.record.bib_record_id}/holdings/{ny.holding.holding_id}/items/{ny.copies[0].item_id}"
    item = _ok(_send(ny.client, "patch", url, {"damaged": True, "damaged_reason": "Water"}))
    assert item["damaged_on"] == NOV_30.isoformat()


def test_the_public_catalog_goes_by_the_librarys_day(ny, db_session, client):
    from app.models import DiscoverConfig, LibrarySettings, Organization
    from app.services import library_patron_sessions as sessions

    enable_app(db_session, ny.oid, "discover")
    db_session.add(DiscoverConfig(organization_id=ny.oid, library_catalog_enabled=True))
    db_session.add(LibrarySettings(organization_id=ny.oid, catalog_accounts_enabled=True, catalog_requests_enabled=True))
    db_session.commit()
    slug = db_session.query(Organization.slug).filter(Organization.organization_id == ny.oid).scalar()
    token = sessions.issue_login_token(db_session, ny.last_day)
    db_session.commit()
    base = f"/api/discover/{slug}/library/patron"
    signed = client.post(f"{base}/sign-in/exchange", json={"token": token})
    assert signed.status_code == 200 and signed.json["patron"]["registration_current"] is True
    item = str(ny.copies[1].item_id)
    # Today there is not in the past; yesterday there is.
    r = client.post(f"{base}/requests", json={"item_id": item, "needed_on": NOV_29.isoformat()})
    assert r.status_code == 422
    assert client.post(f"{base}/requests", json={"item_id": item, "needed_on": NOV_30.isoformat()}).status_code == 201


def test_dates_left_to_the_database_layer_are_the_librarys_too(ny, db_session):
    """Rows made without the API (imports, scripts) default to the library's
    day as well."""
    from app.models import LibraryPatron, LibraryPatronBlock

    patron = LibraryPatron(organization_id=ny.oid, family_name="Imported")
    db_session.add(patron)
    db_session.flush()
    block = LibraryPatronBlock(organization_id=ny.oid, patron_id=patron.patron_id, reason="x")
    db_session.add(block)
    db_session.commit()
    assert (patron.registered_on, block.starts_on) == (NOV_30, NOV_30)

"""Loans declared lost automatically, and the notice that tells the patron
(services/library_lost.py, services/library_notices.py, tasks/library.py).

Invariants under test:
  * a loan still out its fine policy's ``lost_after_days`` after its due
    day, counted in the library's days, is declared lost as if by staff:
    fined for being late, charged for the copy and processing, the loan
    ended and the copy lost; and says it was declared lost automatically;
  * not a day before, not twice, not for loans under a policy without the
    days, not while the Library app is off; the policy as it is then
    counts; a run declares only so many, and the next goes on;
  * an open loan, at the desk and in the catalog, says the day it will be
    declared lost;
  * the lost notice, once on, tells the patron of a loan declared lost
    (automatically or by staff) once, within a week of it, with what they
    were charged and what is refunded if it comes back; not once the copy
    is found; an overdue notice says the day the loan will be counted as
    lost;
  * the settings and the fine policy's days validate.
"""
from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from app.services import library_lost
from tests.conftest import enable_app

ZONE = ZoneInfo("America/New_York")


@pytest.fixture
def email_on(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "email_enabled", True)


@pytest.fixture
def lib(auth_setup, client, db_session, email_on, mock_email_service):
    """A library in New York, its catalog open to patron accounts, with lost
    notices on. Standard loans (3 weeks) are fined 0.25 a day, and declared
    lost 30 days after they were due: the copy's replacement cost, else
    20.00, and 5.00 processing; the charge for the copy refunded if it comes
    back within 30 days. Free loans are under no fine policy. Field guide
    (G-1 costs 35.00, G-2 nothing), Canal letters (C-1, lent free). Ada has
    an email address, Ben none."""
    from app.models import (
        BibHolding, BibItem, BibRecord, DiscoverConfig, LibraryCirculationRule, LibraryFinePolicy,
        LibraryLoanPolicy, LibraryLoanType, LibraryPatron, LibrarySettings, Organization,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    enable_app(db_session, oid, "discover")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    db_session.add(DiscoverConfig(organization_id=oid, library_catalog_enabled=True))
    db_session.add(LibrarySettings(organization_id=oid, catalog_accounts_enabled=True, currency="USD",
                                   notices_lost=True))
    policy = LibraryFinePolicy(
        organization_id=oid, name="Daily", overdue_fine=Decimal("0.25"), lost_item_fee=Decimal("20.00"),
        lost_processing_fee=Decimal("5.00"), lost_refund_days=30, lost_after_days=30,
    )
    db_session.add(policy)
    db_session.flush()
    standard = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=3, loan_period_unit="weeks",
                                 max_renewals=2, fine_policy_id=policy.fine_policy_id)
    unfined = LibraryLoanPolicy(organization_id=oid, name="Unfined", loan_period=3, loan_period_unit="weeks")
    free = LibraryLoanType(organization_id=oid, name="Free")
    db_session.add_all([standard, unfined, free])
    db_session.flush()
    db_session.add_all([
        LibraryCirculationRule(organization_id=oid, loan_policy_id=standard.loan_policy_id),
        LibraryCirculationRule(organization_id=oid, loan_type_id=free.loan_type_id,
                               loan_policy_id=unfined.loan_policy_id),
    ])

    def title(name):
        record = BibRecord(organization_id=oid, title=name)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
        db_session.add(holding)
        db_session.flush()
        return record, holding

    guide, guide_h = title("Field guide")
    canal, canal_h = title("Canal letters")
    copies = NS(
        g1=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-1", copy_number="1",
                   replacement_cost=Decimal("35.00")),
        g2=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-2", copy_number="2"),
        c1=BibItem(organization_id=oid, holding_id=canal_h.holding_id, barcode="C-1", loan_type_id=free.loan_type_id),
    )
    db_session.add_all(vars(copies).values())
    people = NS(
        ada=LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                          email="ada@example.com"),
        ben=LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2"),
    )
    db_session.add_all(vars(people).values())
    db_session.commit()
    org_row = db_session.get(Organization, oid)
    return NS(staff=staff, client=client, db=db_session, oid=oid, org=org_row, base=f"/api/organizations/{oid}/library",
              public=f"/api/discover/{org_row.slug}/library/patron", policy=policy, guide=guide, copies=copies,
              mail=mock_email_service, **vars(people))


def _desk(lib, method, path, body=None, status=200, params=None):
    url = f"{lib.base}{path}"
    if method == "get":
        if params:
            url += "?" + "&".join(f"{k}={v}" for k, v in params.items())
        r = lib.staff.get(url)
    else:
        r = getattr(lib.staff, method)(url, data=json.dumps(body or {}), content_type="application/json")
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _said(body) -> str:
    return json.dumps(body, ensure_ascii=False)


def _today(lib) -> date:
    from app.services import library_time

    return library_time.today(lib.db, lib.oid)


def _local(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ZONE).astimezone(timezone.utc)


def _lend(lib, copy, patron, *, late_days: int) -> dict:
    """Lent, and due at the close of the day ``late_days`` days ago."""
    from app.models import LibraryLoan

    loan = _desk(lib, "post", "/loans", {"card_number": patron.card_number, "barcode": copy.barcode}, 201)
    due = _local(_today(lib) - timedelta(days=late_days), 23, 59)
    lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(loan["loan_id"])).update(
        {"due_at": due, "loaned_at": due - timedelta(weeks=3)},
    )
    lib.db.commit()
    return loan


def _loan(lib, loan):
    from app.models import LibraryLoan

    lib.db.expire_all()
    return lib.db.get(LibraryLoan, uuid.UUID(loan["loan_id"]))


def _age(lib, now: datetime | None = None):
    lib.db.expire_all()
    return library_lost.age(lib.db, lib.oid, now=now or datetime.now(timezone.utc))


def _policy(lib, **values):
    from app.models import LibraryFinePolicy

    lib.db.query(LibraryFinePolicy).filter(LibraryFinePolicy.fine_policy_id == lib.policy.fine_policy_id).update(values)
    lib.db.commit()


def _charges(lib, patron) -> dict:
    listing = _desk(lib, "get", "/fines/charges", params={"patron_id": str(patron.patron_id), "status": "all"})
    return {c["kind"]: c["amount"] for c in listing["items"]}


def _send(lib, now: datetime | None = None):
    from app.services import library_notices

    lib.db.expire_all()
    return library_notices.send(lib.db, lib.org, now=now or datetime.now(timezone.utc), scheduled=False)


def _notices(lib, **filters):
    from app.models import LibraryNotice

    lib.db.expire_all()
    q = lib.db.query(LibraryNotice).filter(LibraryNotice.organization_id == lib.oid)
    for k, v in filters.items():
        q = q.filter(getattr(LibraryNotice, k) == v)
    return q.order_by(LibraryNotice.created_at).all()


def _emails(lib):
    return [c.kwargs for c in lib.mail.send_email.call_args_list]


def _day(d: date) -> str:
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


# =============================================================================
# Declared lost automatically
# =============================================================================


class TestAging:
    def test_on_its_day_as_if_by_staff(self, lib):
        early = _lend(lib, lib.copies.g2, lib.ben, late_days=29)
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=30)
        now = datetime.now(timezone.utc)
        aged = _age(lib, now)
        assert [d.loan.loan_id for d in aged.declared] == [uuid.UUID(loan["loan_id"])]
        assert (aged.failed, aged.more) == (0, False)
        row = _loan(lib, loan)
        assert row.lost_at == row.returned_at == now
        assert row.lost_automatically is True and row.returned_by_id is None
        assert row.item.status == "lost"
        # 30 days late at 0.25, the copy's 35.00 and 5.00 processing.
        assert _charges(lib, lib.ada) == {"overdue": "7.50", "lost": "35.00", "lost_processing": "5.00"}
        assert _loan(lib, early).returned_at is None
        # Not twice.
        assert _age(lib).declared == []

    def test_counted_in_the_librarys_days(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=30)
        due_on = _today(lib) - timedelta(days=30)
        # Late on the 29th day after: not yet. Just past midnight on the
        # 30th, 29 days and minutes since it was due: lost.
        assert _age(lib, _local(due_on + timedelta(days=29), 23, 50)).declared == []
        assert len(_age(lib, _local(due_on + timedelta(days=30), 0, 30)).declared) == 1
        assert _loan(lib, loan).lost_at == _local(due_on + timedelta(days=30), 0, 30)

    def test_only_under_a_policy_that_says_so(self, lib):
        unfined = _lend(lib, lib.copies.c1, lib.ada, late_days=400)
        _policy(lib, lost_after_days=None)
        fined = _lend(lib, lib.copies.g1, lib.ada, late_days=400)
        assert _age(lib).declared == []
        assert lib.oid not in library_lost.org_ids_aging(lib.db)
        assert _loan(lib, unfined).returned_at is None and _loan(lib, fined).returned_at is None

    def test_the_policy_as_it_is_then(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=45)
        due_on = _today(lib) - timedelta(days=45)
        _policy(lib, lost_after_days=60)
        assert _desk(lib, "get", f"/loans/{loan['loan_id']}")["lost_on"] == (due_on + timedelta(days=60)).isoformat()
        assert _age(lib).declared == []
        _policy(lib, lost_after_days=40)
        assert len(_age(lib).declared) == 1

    def test_a_policy_that_charges_nothing_for_lost_copies(self, lib):
        _policy(lib, lost_item_fee=None, lost_processing_fee=None, charge_replacement_cost=False)
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=30)
        assert len(_age(lib).declared) == 1
        assert _loan(lib, loan).item.status == "lost"
        assert _charges(lib, lib.ada) == {"overdue": "7.50"}

    def test_found_after_refunds_as_usual(self, lib):
        _lend(lib, lib.copies.g1, lib.ada, late_days=31)
        _age(lib)
        back = _desk(lib, "post", "/loans/check-in", {"barcode": "G-1"})
        assert back["found"]["no_longer_owed"] == "35.00"
        assert _desk(lib, "get", f"/loans/{back['loan_id']}")["lost_automatically"] is True

    def test_a_run_declares_so_many_and_the_next_goes_on(self, lib, monkeypatch):
        monkeypatch.setattr(library_lost, "MAX_AGED_PER_RUN", 1)
        older = _lend(lib, lib.copies.g1, lib.ada, late_days=40)
        newer = _lend(lib, lib.copies.g2, lib.ben, late_days=35)
        first = _age(lib)
        assert ([d.loan.loan_id for d in first.declared], first.more) == ([uuid.UUID(older["loan_id"])], True)
        second = _age(lib)
        assert ([d.loan.loan_id for d in second.declared], second.more) == ([uuid.UUID(newer["loan_id"])], False)

    def test_scheduled_only_while_the_library_app_is_on(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=30)
        enable_app(lib.db, lib.oid, "library", enabled=False)
        lib.db.commit()
        library_lost.run_scheduled(lib.db)
        assert _loan(lib, loan).returned_at is None
        enable_app(lib.db, lib.oid, "library")
        lib.db.commit()
        totals = library_lost.run_scheduled(lib.db)
        assert totals["declared"] >= 1 and _loan(lib, loan).lost_automatically is True

    def test_the_task_runs_every_library_as_the_owner(self, lib, monkeypatch):
        from app.config import get_settings
        from app.tasks.library import age_library_loans_task

        # Not tied to email.
        monkeypatch.setattr(get_settings(), "email_enabled", False)
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=30)

        @contextmanager
        def _the_test_session():
            yield lib.db

        with patch("app.tasks.rls_helpers.admin_db_session", _the_test_session):
            totals = age_library_loans_task.run()
        assert totals["declared"] >= 1 and totals["failed"] == 0
        assert _loan(lib, loan).lost_automatically is True

    def test_open_loans_say_when_and_staff_losses_dont_say_automatically(self, lib):
        from app.services import library_patron_sessions as sessions

        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=3)
        lost_on = (_today(lib) - timedelta(days=3) + timedelta(days=30)).isoformat()
        out = _desk(lib, "get", f"/loans/{loan['loan_id']}")
        assert (out["lost_on"], out["lost_automatically"]) == (lost_on, False)
        unfined = _lend(lib, lib.copies.c1, lib.ada, late_days=3)
        assert _desk(lib, "get", f"/loans/{unfined['loan_id']}")["lost_on"] is None
        token = sessions.issue_login_token(lib.db, lib.ada)
        lib.db.commit()
        assert lib.client.post(f"{lib.public}/sign-in/exchange", json={"token": token}).status_code == 200
        mine = {mine["loan_id"]: mine for mine in lib.client.get(f"{lib.public}/loans").json["loans"]}
        assert (mine[loan["loan_id"]]["lost_on"], mine[unfined["loan_id"]]["lost_on"]) == (lost_on, None)
        declared = _desk(lib, "post", f"/loans/{loan['loan_id']}/lost")
        assert (declared["lost_automatically"], declared["lost_on"]) == (False, None)


# =============================================================================
# Notices
# =============================================================================


class TestLostNotices:
    def test_a_loan_declared_lost_automatically_is_billed_once(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=30)
        due_on = _today(lib) - timedelta(days=30)
        _age(lib)
        result = _send(lib)
        assert (result.sent, result.failed, result.no_address) == (1, 0, 0)
        [mail] = _emails(lib)
        assert mail["to"] == ["ada@example.com"]
        assert mail["subject"] == "Counted as lost at Test Organization"
        assert "These are now counted as lost." in mail["text"]
        assert f"- Field guide, copy 1 (was due {_day(due_on)})" in mail["text"]
        refund_by = _today(lib) + timedelta(days=30)
        said = (f"You have been charged $35.00 for the copy and $5.00 for processing. "
                f"If you bring it back by {_day(refund_by)}, $35.00 is refunded.")
        assert said in mail["text"] and said in mail["html"]
        assert "See what you owe in your library account:" in mail["text"]
        [notice] = _notices(lib)
        assert (notice.kind, notice.stage, notice.status, notice.about_on, notice.loan_id) == (
            "lost", 0, "sent", due_on, uuid.UUID(loan["loan_id"]),
        )
        assert _send(lib).sent == 0 and len(_emails(lib)) == 1

    def test_and_one_declared_lost_by_staff(self, lib):
        loan = _lend(lib, lib.copies.g2, lib.ada, late_days=2)
        _desk(lib, "post", f"/loans/{loan['loan_id']}/lost")
        _policy(lib, lost_refund_days=None, refund_processing_fee=True)
        assert _send(lib).sent == 1
        [mail] = _emails(lib)
        assert ("You have been charged $20.00 for the copy and $5.00 for processing. "
                "If you bring it back, $25.00 is refunded.") in mail["text"]

    def test_nothing_said_of_refunds_the_policy_doesnt_make(self, lib):
        _policy(lib, refund_lost_fee=False, lost_processing_fee=None)
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=2)
        _desk(lib, "post", f"/loans/{loan['loan_id']}/lost")
        _send(lib)
        [mail] = _emails(lib)
        assert "You have been charged $35.00 for the copy." in mail["text"]
        assert "refunded" not in mail["text"]

    def test_only_within_a_week_of_being_declared_lost(self, lib):
        from app.models import LibraryLoan

        old = _lend(lib, lib.copies.g1, lib.ada, late_days=40)
        recent = _lend(lib, lib.copies.g2, lib.ada, late_days=40)
        _age(lib)
        when = datetime.now(timezone.utc) - timedelta(days=8)
        lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(old["loan_id"])).update(
            {"lost_at": when, "returned_at": when},
        )
        lib.db.commit()
        assert _send(lib).sent == 1
        assert [n.loan_id for n in _notices(lib)] == [uuid.UUID(recent["loan_id"])]

    def test_not_once_the_copy_is_found(self, lib):
        _lend(lib, lib.copies.g1, lib.ada, late_days=30)
        _age(lib)
        lib.mail.send_email.return_value = False
        assert _send(lib).failed == 1
        _desk(lib, "post", "/loans/check-in", {"barcode": "G-1"})
        lib.mail.send_email.return_value = True
        assert _send(lib).sent == 0
        [notice] = _notices(lib)
        assert (notice.status, notice.last_error) == ("failed", "No longer needed: the copy was found.")
        assert len(_emails(lib)) == 1

    def test_a_patron_without_an_address_is_listed(self, lib):
        _lend(lib, lib.copies.g1, lib.ben, late_days=30)
        _age(lib)
        assert _send(lib).no_address == 1 and _emails(lib) == []
        listed = _desk(lib, "get", "/notices", params={"kind": "lost"})
        assert [(n["kind"], n["kind_label"], n["status"]) for n in listed["items"]] == [("lost", "Lost", "no_address")]
        assert _desk(lib, "get", "/notices", params={"kind": "overdue"})["items"] == []

    def test_off_until_the_library_turns_it_on(self, lib):
        from app.models import LibrarySettings

        lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update({"notices_lost": False})
        lib.db.commit()
        _lend(lib, lib.copies.g1, lib.ada, late_days=30)
        _age(lib)
        assert _send(lib).skipped == "off" and _notices(lib) == []

    def test_an_overdue_notice_says_when_it_will_be_counted_as_lost(self, lib):
        from app.models import LibrarySettings

        lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(
            {"notices_overdue_days": [1]},
        )
        lib.db.commit()
        _lend(lib, lib.copies.g1, lib.ada, late_days=1)
        _lend(lib, lib.copies.c1, lib.ada, late_days=1)
        assert _send(lib).sent == 2
        [mail] = _emails(lib)
        lost_on = _today(lib) - timedelta(days=1) + timedelta(days=30)
        said = f"If it isn't back before {_day(lost_on)}, it will be counted as lost and you will be charged for it."
        assert mail["text"].count("it will be counted as lost") == 1
        assert said in mail["text"]


# =============================================================================
# Settings and policies
# =============================================================================


class TestSettings:
    def test_the_lost_notice_setting(self, lib):
        assert _desk(lib, "get", "/settings")["notices_lost"] is True
        assert _desk(lib, "put", "/settings", {"notices_lost": False})["notices_lost"] is False
        refused = _desk(lib, "put", "/settings", {"notices_lost": None}, 422)
        assert "Say whether loans declared lost are notified" in _said(refused)

    def test_the_policys_days(self, lib):
        made = _desk(lib, "post", "/fine-policies", {
            "name": "Counted lost only", "charge_replacement_cost": False, "lost_after_days": 90,
        }, 201)
        assert (made["lost_after_days"], made["overdue_fine"], made["lost_item_fee"]) == (90, None, None)
        url = f"/fine-policies/{made['fine_policy_id']}"
        for bad in (0, 3651, "soon"):
            _desk(lib, "patch", url, {"lost_after_days": bad}, 422)
        refused = _desk(lib, "patch", url, {"lost_after_days": None}, 422)
        assert "would do nothing" in _said(refused)
        assert _desk(lib, "patch", url, {"lost_after_days": 45})["lost_after_days"] == 45
        listed = {p["name"]: p for p in _desk(lib, "get", "/fine-policies")["items"]}
        assert listed["Daily"]["lost_after_days"] == 30

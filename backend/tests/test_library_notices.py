"""Notices to patrons (services/library_notices.py, routers/library_notices.py,
tasks/library.py): emails when a copy is ready to collect, a loan is due
soon, or overdue.

Invariants under test:
  * each kind is off until the library turns it on, and nothing is made or
    sent while email is off for the server;
  * each notice is sent once: a hold once, a loan once per due day and
    stage (a renewed loan is told of its new day); a loan past several
    overdue days gets the latest only;
  * no courtesy notice for a loan lent on or after the day it would go, or
    counted in hours;
  * a patron's notices of one kind go in one email; no address → listed for
    the desk, not emailed;
  * a failed email is tried again, up to three times, while still true;
  * the schedule keeps to the library's sending hours; staff can send now;
  * the log is each library's own, and the email says only what it should.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import enable_app

ZONE = ZoneInfo("America/New_York")


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ZONE).astimezone(timezone.utc)


@pytest.fixture
def email_on(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "email_enabled", True)


@pytest.fixture
def lib(auth_setup, db_session, email_on, mock_email_service):
    """A library in New York lending for 3 weeks, renewable twice, with every
    notice on: copies ready, 3 days before due, 1 and 7 days overdue. Titles
    with copies; Ada and Cy have email addresses, Ben has none."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryLoanPolicy, LibraryPatron, LibrarySettings,
        Organization,
    )

    client, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    db_session.add(LibrarySettings(
        organization_id=oid, notices_hold_ready=True, notices_due_soon_days=3, notices_overdue_days=[1, 7],
        notices_footer="Open Tuesday to Saturday, 10 to 5. Telephone 555-0100.",
    ))
    standard = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=3, loan_period_unit="weeks",
                                 max_renewals=2)
    hourly = LibraryLoanPolicy(organization_id=oid, name="Two hours", loan_period=2, loan_period_unit="hours")
    db_session.add_all([standard, hourly])
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=standard.loan_policy_id))

    def title(name):
        record = BibRecord(organization_id=oid, title=name)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
        db_session.add(holding)
        db_session.flush()
        return record, holding

    guide, guide_h = title("Field guide")
    atlas, atlas_h = title("Atlas")
    canal, canal_h = title("Canal letters")
    copies = NS(
        g1=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-1", copy_number="1"),
        g2=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-2", copy_number="2"),
        a1=BibItem(organization_id=oid, holding_id=atlas_h.holding_id, barcode="A-1"),
        c1=BibItem(organization_id=oid, holding_id=canal_h.holding_id, barcode="C-1", enumeration="v.1"),
    )
    db_session.add_all(vars(copies).values())
    people = NS(
        ada=LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                          email="ada@example.com"),
        ben=LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2"),
        cy=LibraryPatron(organization_id=oid, family_name="Cruz", given_names="Cy", card_number="P-3",
                         email="cy@example.com"),
    )
    db_session.add_all(vars(people).values())
    db_session.commit()
    org_row = db_session.get(Organization, oid)
    return NS(client=client, db=db_session, oid=oid, org=org_row, base=f"/api/organizations/{oid}/library",
              copies=copies, guide=guide, atlas=atlas, canal=canal, hourly=hourly, mail=mock_email_service,
              **vars(people))


def _desk(lib, method, path, body=None, status=200):
    url = f"{lib.base}{path}"
    r = (lib.client.get(url) if method == "get"
         else getattr(lib.client, method)(url, data=json.dumps(body or {}), content_type="application/json"))
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _lend(lib, copy, patron):
    return _desk(lib, "post", "/loans", {"card_number": patron.card_number, "barcode": copy.barcode}, 201)


def _loan(lib, loan, *, due: datetime, lent: datetime | None = None):
    """Set a loan's due moment (and when it was lent)."""
    from app.models import LibraryLoan

    values = {"due_at": due}
    if lent is not None:
        values["loaned_at"] = lent
    lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(loan["loan_id"])).update(values)
    lib.db.commit()


def _send(lib, now: datetime, *, scheduled=False):
    from app.services import library_notices

    lib.db.expire_all()
    return library_notices.send(lib.db, lib.org, now=now, scheduled=scheduled)


def _notices(lib, **filters):
    from app.models import LibraryNotice

    lib.db.expire_all()
    q = lib.db.query(LibraryNotice).filter(LibraryNotice.organization_id == lib.oid)
    for k, v in filters.items():
        q = q.filter(getattr(LibraryNotice, k) == v)
    return q.order_by(LibraryNotice.created_at, LibraryNotice.title).all()


def _emails(lib):
    return [c.kwargs for c in lib.mail.send_email.call_args_list]


def _today(lib) -> date:
    from app.services import library_time

    return library_time.today(lib.db, lib.oid)


class TestDueSoon:
    def test_days_before_the_due_day_once(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        due = _at(today + timedelta(days=3), 23, 59)
        _loan(lib, loan, due=due, lent=_at(today - timedelta(days=18), 11))
        now = _at(today, 10)
        result = _send(lib, now)
        assert (result.sent, result.failed, result.no_address, result.skipped) == (1, 0, 0, None)
        [mail] = _emails(lib)
        assert mail["to"] == ["ada@example.com"] and mail["channel"] == "notifications"
        assert mail["subject"] == "Due back soon at Test Organization"
        assert "Dear Ada Okafor," in mail["text"]
        assert "Field guide, copy 1 (due " in mail["text"]
        assert "Open Tuesday to Saturday" in mail["text"] and "Open Tuesday to Saturday" in mail["html"]
        [notice] = _notices(lib)
        assert (notice.kind, notice.stage, notice.status, notice.about_on, notice.attempts) == (
            "due_soon", 0, "sent", due.astimezone(ZONE).date(), 1,
        )
        # Not again, that day or the next.
        assert _send(lib, now).sent == 0
        assert _send(lib, _at(today + timedelta(days=1), 10)).sent == 0
        assert len(_emails(lib)) == 1

    def test_not_too_early_and_not_for_a_loan_lent_that_late(self, lib):
        today = _today(lib)
        early = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, early, due=_at(today + timedelta(days=4), 23, 59), lent=_at(today - timedelta(days=17), 11))
        late = _lend(lib, lib.copies.a1, lib.cy)
        # Lent yesterday, due in two days: the notice day was before it was lent.
        _loan(lib, late, due=_at(today + timedelta(days=2), 23, 59), lent=_at(today - timedelta(days=1), 11))
        assert _send(lib, _at(today, 10)).sent == 0
        assert _notices(lib) == []

    def test_a_renewed_loan_is_told_of_its_new_day(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today + timedelta(days=2), 23, 59), lent=_at(today - timedelta(days=19), 11))
        assert _send(lib, _at(today, 10)).sent == 1
        _loan(lib, loan, due=_at(today + timedelta(days=24), 23, 59))
        assert _send(lib, _at(today + timedelta(days=21), 10)).sent == 1
        assert [n.about_on for n in _notices(lib, kind="due_soon")] == [today + timedelta(days=2), today + timedelta(days=24)]

    def test_not_for_loans_counted_in_hours(self, lib):
        from app.models import LibraryLoan

        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today + timedelta(days=2), 15), lent=_at(today - timedelta(days=9), 11))
        lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(loan["loan_id"])).update(
            {"loan_policy_id": lib.hourly.loan_policy_id})
        lib.db.commit()
        assert _send(lib, _at(today, 10)).sent == 0


class TestOverdue:
    def test_each_day_once_and_only_the_latest_reached(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        due_day = today - timedelta(days=1)
        _loan(lib, loan, due=_at(due_day, 23, 59), lent=_at(due_day - timedelta(days=21), 11))
        assert _send(lib, _at(today, 10)).sent == 1
        [first] = _notices(lib, kind="overdue")
        assert (first.stage, first.about_on) == (1, due_day)
        assert _emails(lib)[-1]["subject"] == "Overdue at Test Organization"
        assert "(was due " in _emails(lib)[-1]["text"]
        assert _send(lib, _at(today + timedelta(days=3), 10)).sent == 0
        assert _send(lib, _at(today + timedelta(days=6), 10)).sent == 1
        assert [n.stage for n in _notices(lib, kind="overdue")] == [1, 2]
        assert _send(lib, _at(today + timedelta(days=30), 10)).sent == 0

    def test_long_overdue_when_notices_start_gets_one(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        due_day = today - timedelta(days=20)
        _loan(lib, loan, due=_at(due_day, 23, 59), lent=_at(due_day - timedelta(days=21), 11))
        assert _send(lib, _at(today, 10)).sent == 1
        assert [n.stage for n in _notices(lib, kind="overdue")] == [2]

    def test_a_returned_loan_is_not_told(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=2), 23, 59), lent=_at(today - timedelta(days=23), 11))
        _desk(lib, "post", "/loans/check-in", {"barcode": "G-1"})
        assert _send(lib, _at(today, 10)).sent == 0


class TestHoldReady:
    def test_a_copy_put_aside_once(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.a1, lib.cy)
        _desk(lib, "post", "/holds", {"card_number": "P-1", "bib_record_id": str(lib.atlas.bib_record_id)}, 201)
        _desk(lib, "post", "/loans/check-in", {"barcode": "A-1"})
        result = _send(lib, _at(today, 10))
        assert result.sent == 1
        [notice] = _notices(lib, kind="hold_ready")
        assert notice.status == "sent" and notice.title == "Atlas" and notice.hold_id is not None
        mail = _emails(lib)[-1]
        assert mail["subject"] == "Ready for you at Test Organization"
        assert "Atlas (collect by " in mail["text"]
        assert _send(lib, _at(today, 11)).sent == 0
        assert loan["patron"]["display_name"] == "Cruz, Cy"

    def test_one_email_for_a_patrons_notices_of_a_kind(self, lib):
        today = _today(lib)
        for copy in (lib.copies.g1, lib.copies.c1):
            loan = _lend(lib, copy, lib.ada)
            _loan(lib, loan, due=_at(today + timedelta(days=3), 23, 59), lent=_at(today - timedelta(days=18), 11))
        loan = _lend(lib, lib.copies.a1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))
        result = _send(lib, _at(today, 10))
        assert result.sent == 3
        subjects = sorted(m["subject"] for m in _emails(lib))
        assert subjects == ["Due back soon at Test Organization", "Overdue at Test Organization"]
        soon = next(m for m in _emails(lib) if m["subject"].startswith("Due"))
        assert "Field guide, copy 1" in soon["text"] and "Canal letters, v.1" in soon["text"]
        assert len({n.batch_id for n in _notices(lib, kind="due_soon")}) == 1


class TestAddressesAndFailures:
    def test_no_address_is_listed_for_the_desk(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ben)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))
        result = _send(lib, _at(today, 10))
        assert (result.sent, result.no_address) == (0, 1)
        assert _emails(lib) == []
        [notice] = _notices(lib)
        assert notice.status == "no_address"
        listed = _desk(lib, "get", "/notices?status=no_address")
        assert [(n["patron"]["display_name"], n["kind_label"], n["status_label"]) for n in listed["items"]] == [
            ("Lund, Ben", "Overdue", "No email address"),
        ]
        # Not made again.
        assert _send(lib, _at(today, 11)).no_address == 0

    def test_a_failed_email_is_tried_again_up_to_three_times(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))
        lib.mail.send_email.return_value = False
        assert _send(lib, _at(today, 10)).failed == 1
        assert _send(lib, _at(today, 10, 15)).failed == 1
        lib.mail.send_email.side_effect = RuntimeError("SES down")
        assert _send(lib, _at(today, 10, 30)).failed == 1
        [notice] = _notices(lib)
        assert (notice.status, notice.attempts, notice.last_error) == ("failed", 3, "The email service failed.")
        lib.mail.send_email.side_effect = None
        lib.mail.send_email.return_value = True
        assert _send(lib, _at(today, 10, 45)).sent == 0
        assert lib.mail.send_email.call_count == 3

    def test_a_failure_no_longer_true_is_not_tried_again(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))
        lib.mail.send_email.return_value = False
        assert _send(lib, _at(today, 10)).failed == 1
        _desk(lib, "post", "/loans/check-in", {"barcode": "G-1"})
        lib.mail.send_email.return_value = True
        assert _send(lib, _at(today, 10, 15)).sent == 0
        [notice] = _notices(lib)
        assert notice.status == "failed" and notice.last_error.startswith("No longer needed")
        assert lib.mail.send_email.call_count == 1


class TestSwitchesAndHours:
    def test_each_kind_is_off_until_turned_on(self, lib):
        from app.models import LibrarySettings

        lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(
            {"notices_hold_ready": False, "notices_due_soon_days": None, "notices_overdue_days": []})
        lib.db.commit()
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))
        assert _send(lib, _at(today, 10)).skipped == "off"
        lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(
            {"notices_due_soon_days": 3})
        lib.db.commit()
        # Due soon is on, overdue isn't: an overdue loan is not told.
        assert _send(lib, _at(today, 10)).sent == 0

    def test_nothing_while_email_is_off(self, lib, monkeypatch):
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "email_enabled", False)
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))
        assert _send(lib, _at(today, 10)).skipped == "email_off"
        assert _notices(lib) == []
        listed = _desk(lib, "get", "/notices")
        assert (listed["email_enabled"], listed["notices_on"]) == (False, True)

    def test_the_schedule_keeps_to_the_librarys_hours(self, lib):
        from app.services import library_notices

        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))
        assert _send(lib, _at(today, 6, 45), scheduled=True).skipped == "quiet"
        assert _send(lib, _at(today, 21, 0), scheduled=True).skipped == "quiet"
        lib.db.expire_all()
        totals = library_notices.run_scheduled(lib.db, now=_at(today, 7, 0))
        assert totals["sent"] == 1 and totals["libraries"] >= 1

    def test_the_task_runs_every_library_as_the_owner(self, lib):
        from contextlib import contextmanager

        from app.tasks.library import send_library_notices_task

        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))

        @contextmanager
        def _the_test_session():
            yield lib.db

        with patch("app.tasks.rls_helpers.admin_db_session", _the_test_session), \
                patch("app.services.library_time.now", return_value=_at(today, 12)):
            totals = send_library_notices_task.run()
        assert totals["sent"] == 1

    def test_not_while_the_library_app_is_off(self, lib):
        from app.services import library_notices

        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))
        enable_app(lib.db, lib.oid, "library", enabled=False)
        lib.db.commit()
        library_notices.run_scheduled(lib.db, now=_at(today, 10))
        assert _notices(lib) == [] and _emails(lib) == []


class TestTheDesk:
    def test_send_now_whatever_the_hour(self, lib):
        today = _today(lib)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _loan(lib, loan, due=_at(today - timedelta(days=1), 23, 59), lent=_at(today - timedelta(days=22), 11))
        out = _desk(lib, "post", "/notices/send")
        assert (out["sent"], out["failed"], out["no_address"], out["skipped"]) == (1, 0, 0, None)
        listed = _desk(lib, "get", "/notices")
        [n] = listed["items"]
        assert (n["kind"], n["stage"], n["title"], n["item_label"], n["status"], n["status_label"]) == (
            "overdue", 1, "Field guide", "copy 1", "sent", "Sent",
        )
        assert n["loan_id"] == loan["loan_id"] and n["sent_at"] is not None
        assert (listed["email_enabled"], listed["notices_on"], listed["total"]) == (True, True, 1)
        by_patron = _desk(lib, "get", f"/notices?patron_id={lib.cy.patron_id}")
        assert by_patron["items"] == []
        assert _desk(lib, "get", "/notices?kind=hold_ready")["total"] == 0

    def test_the_settings(self, lib):
        settings = _desk(lib, "get", "/settings")
        assert (settings["notices_hold_ready"], settings["notices_due_soon_days"], settings["notices_overdue_days"]) == (
            True, 3, [1, 7],
        )
        out = _desk(lib, "put", "/settings", {"notices_overdue_days": [30, 7, 14], "notices_footer": "  "})
        assert (out["notices_overdue_days"], out["notices_footer"]) == ([7, 14, 30], None)
        assert _desk(lib, "put", "/settings", {"notices_overdue_days": [1, 2, 3, 4]}, 422)
        assert _desk(lib, "put", "/settings", {"notices_overdue_days": [7, 7]}, 422)
        assert _desk(lib, "put", "/settings", {"notices_overdue_days": [0]}, 422)
        assert _desk(lib, "put", "/settings", {"notices_due_soon_days": 15}, 422)
        assert _desk(lib, "put", "/settings", {"notices_hold_ready": None}, 422)
        off = _desk(lib, "put", "/settings", {"notices_due_soon_days": None, "notices_overdue_days": None})
        assert (off["notices_due_soon_days"], off["notices_overdue_days"]) == (None, [])

    def test_the_email_escapes_what_it_quotes(self, lib):
        from app.models import LibraryNotice
        from app.services import library_notices

        n = LibraryNotice(kind="overdue", stage=1, about_on=date(2026, 12, 1), title="<script>x</script> & co",
                          item_label=None, batch_id=uuid.uuid4(), status="queued")
        subject, html_body, text_body = library_notices.compose(
            "Hill & Dale", "overdue", [n], lib.ada, footer="<b>Hours</b>", account_url="https://example.org/a?b=1&c=2",
            can_renew=True,
        )
        assert subject == "Overdue at Hill & Dale"
        assert "<script>" not in html_body and "&lt;script&gt;" in html_body and "&lt;b&gt;Hours" in html_body
        assert 'href="https://example.org/a?b=1&amp;c=2"' in html_body
        assert "Tuesday, December 1, 2026" in text_body and "renew them" in text_body

"""Fines and charges (services/library_fines.py, routers/library_fines.py, and
the loan, hold and catalog routes that charge or stop on them).

Invariants under test:
  * overdue time is counted as the policy says: days after the due day, or
    hours and parts of hours; closed time not counted unless the policy
    counts it; nothing within the grace period, all of it after; never more
    than the policy's maximum for a loan, cancelled fines not counting;
  * a late loan is fined when it comes back or is renewed, once per due
    date, and never under a loan policy without a fine policy;
  * payments and waivers go oldest first and never past what is owed;
    cancelling is for unpaid charges only; the ledger adds up;
  * a patron owing the library's limit can't borrow, renew or place holds,
    at the desk or online, but can return; nor be deleted while owing;
  * the patron sees what they owe in the public catalog, and only theirs;
  * fine policies and settings validate, and a policy in use can't go.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from app.services import library_patron_sessions as sessions
from tests.conftest import enable_app

ZONE = ZoneInfo("America/New_York")


def _end_of(day: date) -> datetime:
    """A loan due on ``day``: 23:59 there."""
    return datetime.combine(day, time(23, 59), tzinfo=ZONE).astimezone(timezone.utc)


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library in New York with its catalog open to patron accounts and
    renewals and holds on. Standard loans (3 weeks, renewable twice) are
    fined 0.25 a day, at most 2.00; reference loans are not fined. Three
    titles with copies; three patrons."""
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
    db_session.add(LibrarySettings(
        organization_id=oid, catalog_accounts_enabled=True, catalog_renewals_enabled=True, catalog_holds_enabled=True,
        currency="GBP",
    ))
    daily = LibraryFinePolicy(organization_id=oid, name="Daily", overdue_fine=Decimal("0.25"),
                              max_overdue_fine=Decimal("2.00"))
    db_session.add(daily)
    db_session.flush()
    standard = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=3, loan_period_unit="weeks",
                                 max_renewals=2, fine_policy_id=daily.fine_policy_id)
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
    atlas, atlas_h = title("Atlas")
    canal, canal_h = title("Canal letters")
    copies = NS(
        g1=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-1", copy_number="1"),
        g2=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-2", copy_number="2"),
        a1=BibItem(organization_id=oid, holding_id=atlas_h.holding_id, barcode="A-1"),
        c1=BibItem(organization_id=oid, holding_id=canal_h.holding_id, barcode="C-1",
                   loan_type_id=free.loan_type_id),
    )
    db_session.add_all(vars(copies).values())
    people = NS(
        ada=LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                          email="ada@example.com"),
        ben=LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2",
                          email="ben@example.com"),
        cy=LibraryPatron(organization_id=oid, family_name="Cruz", given_names="Cy", card_number="P-3"),
    )
    db_session.add_all(vars(people).values())
    db_session.commit()
    slug = db_session.query(Organization.slug).filter(Organization.organization_id == oid).scalar()
    return NS(staff=staff, client=client, db=db_session, oid=oid, base=f"/api/organizations/{oid}/library",
              public=f"/api/discover/{slug}/library/patron", daily=daily, standard=standard,
              copies=copies, guide=guide, atlas=atlas, canal=canal, **vars(people))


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
    """A refusal's whole body, as text: where the message sits varies."""
    return json.dumps(body, ensure_ascii=False)


def _lend(lib, copy, patron):
    return _desk(lib, "post", "/loans", {"card_number": patron.card_number, "barcode": copy.barcode}, 201)


def _due(lib, loan, due: datetime):
    """Make a loan due at ``due``, lent three weeks before."""
    from app.models import LibraryLoan

    lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(loan["loan_id"])).update(
        {"due_at": due, "loaned_at": due - timedelta(weeks=3)},
    )
    lib.db.commit()


def _today(lib) -> date:
    from app.services import library_time

    return library_time.today(lib.db, lib.oid)


def _late(lib, copy, patron, days: int) -> dict:
    """A loan of ``copy`` to ``patron`` due ``days`` days ago."""
    loan = _lend(lib, copy, patron)
    _due(lib, loan, _end_of(_today(lib) - timedelta(days=days)))
    return loan


def _check_in(lib, copy) -> dict:
    return _desk(lib, "post", "/loans/check-in", {"barcode": copy.barcode})


def _charges(lib, patron=None, **params):
    if patron is not None:
        params["patron_id"] = str(patron.patron_id)
    return _desk(lib, "get", "/fines/charges", params=params)


def _charge(lib, patron, amount, description="Replacement card", status=201, **extra):
    return _desk(lib, "post", "/fines/charges", {
        "card_number": patron.card_number, "amount": amount, "description": description, **extra,
    }, status)


def _set(lib, **values):
    from app.models import LibrarySettings

    lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(values)
    lib.db.commit()


# =============================================================================
# Counting overdue time
# =============================================================================


def _policy(**kw):
    from app.models import LibraryFinePolicy

    values = {"overdue_fine": Decimal("0.25"), "overdue_fine_unit": "day", "grace_period": 0,
              "max_overdue_fine": None, "count_closed_days": False, **kw}
    return LibraryFinePolicy(name="Test", **values)


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ZONE)


MONDAY = date(2026, 11, 30)


class TestCounting:
    def test_days_after_the_due_day_up_to_the_day_it_came_back(self):
        from app.services.library_calendar import Calendar
        from app.services.library_fines import overdue_units

        due = _at(MONDAY, 23, 59)
        p, cal = _policy(), Calendar()
        assert overdue_units(p, due, due + timedelta(seconds=30), ZONE, cal) == 0
        assert overdue_units(p, due, _at(MONDAY + timedelta(days=1), 9), ZONE, cal) == 1
        assert overdue_units(p, due, _at(MONDAY + timedelta(days=4), 17), ZONE, cal) == 4
        assert overdue_units(p, due, due - timedelta(hours=1), ZONE, cal) == 0

    def test_closed_days_are_not_days_unless_the_policy_counts_them(self):
        from app.services.library_calendar import Calendar, Closure
        from app.services.library_fines import overdue_units

        # Closed Wednesdays, and Thursday the 3rd for a holiday.
        cal = Calendar(closed_weekdays=frozenset({3}),
                       closures=(Closure("Holiday", MONDAY + timedelta(days=3), MONDAY + timedelta(days=3), False),))
        due, back = _at(MONDAY, 23, 59), _at(MONDAY + timedelta(days=4), 10)  # Friday
        assert overdue_units(_policy(), due, back, ZONE, cal) == 2  # Tuesday, Friday
        assert overdue_units(_policy(count_closed_days=True), due, back, ZONE, cal) == 4

    def test_hours_and_parts_of_hours(self):
        from app.services.library_calendar import Calendar
        from app.services.library_fines import overdue_units

        p, due = _policy(overdue_fine_unit="hour"), _at(MONDAY, 14)
        assert overdue_units(p, due, due, ZONE, Calendar()) == 0
        assert overdue_units(p, due, due + timedelta(minutes=1), ZONE, Calendar()) == 1
        assert overdue_units(p, due, due + timedelta(hours=2, minutes=30), ZONE, Calendar()) == 3
        assert overdue_units(p, due, due + timedelta(hours=3), ZONE, Calendar()) == 3

    def test_the_hours_of_a_closed_day_are_not_counted(self):
        from app.services.library_calendar import Calendar
        from app.services.library_fines import overdue_units

        sunday_closed = Calendar(closed_weekdays=frozenset({7}))
        saturday = MONDAY - timedelta(days=2)
        due, back = _at(saturday, 22), _at(MONDAY, 1)  # 27 hours, 24 of them Sunday
        p = _policy(overdue_fine_unit="hour")
        assert overdue_units(p, due, back, ZONE, sunday_closed) == 3
        assert overdue_units(_policy(overdue_fine_unit="hour", count_closed_days=True), due, back, ZONE,
                             sunday_closed) == 27

    def test_nothing_within_the_grace_period_and_all_of_it_after(self):
        from app.services.library_calendar import Calendar
        from app.services.library_fines import overdue_fine

        p, due = _policy(grace_period=2), _at(MONDAY, 23, 59)
        within = overdue_fine(p, due, _at(MONDAY + timedelta(days=2), 9), ZONE, Calendar())
        assert (within.units, within.amount) == (2, Decimal("0.00"))
        after = overdue_fine(p, due, _at(MONDAY + timedelta(days=3), 9), ZONE, Calendar())
        assert (after.units, after.amount) == (3, Decimal("0.75"))

    def test_never_more_than_the_maximum_for_a_loan(self):
        from app.services.library_calendar import Calendar
        from app.services.library_fines import overdue_fine

        p, due = _policy(max_overdue_fine=Decimal("1.00")), _at(MONDAY, 23, 59)
        back = _at(MONDAY + timedelta(days=30), 9)
        assert overdue_fine(p, due, back, ZONE, Calendar()).amount == Decimal("1.00")
        assert overdue_fine(p, due, back, ZONE, Calendar(), already=Decimal("0.60")).amount == Decimal("0.40")
        assert overdue_fine(p, due, back, ZONE, Calendar(), already=Decimal("1.00")).amount == Decimal("0.00")

    def test_money_is_written_in_the_currency(self):
        from app.services.library_fines import format_money

        assert format_money(Decimal("1234.5"), "USD") == "$1,234.50"
        assert format_money(Decimal("0.25"), "GBP") == "£0.25"
        assert format_money(Decimal("3"), "SEK") == "3.00 SEK"


# =============================================================================
# Charging overdue fines
# =============================================================================


class TestCharging:
    def test_a_late_copy_is_fined_when_it_comes_back_once(self, lib):
        _late(lib, lib.copies.g1, lib.ada, 5)
        back = _check_in(lib, lib.copies.g1)
        ledger = _charges(lib, lib.ada)
        assert ledger["balance"] == "1.25" and ledger["currency"] == "GBP"
        [charge] = ledger["items"]
        assert back["charged"] == {
            "amount": "1.25", "units": 5, "unit": "day", "currency": "GBP", "charge_id": charge["charge_id"],
        }
        assert charge["kind"] == "overdue" and charge["description"] == "5 days overdue"
        assert charge["title"] == "Field guide" and charge["item_label"] == "copy 1" and charge["barcode"] == "G-1"
        assert charge["outstanding"] == "1.25" and charge["status"] == "owed"

    def test_on_time_or_unfined_loans_are_not_fined(self, lib):
        _lend(lib, lib.copies.g1, lib.ada)
        assert _check_in(lib, lib.copies.g1)["charged"] is None
        _late(lib, lib.copies.c1, lib.ada, 5)  # lent under the unfined policy
        assert _check_in(lib, lib.copies.c1)["charged"] is None
        assert _charges(lib, lib.ada)["items"] == []

    def test_the_loan_says_what_it_would_be_fined_now(self, lib):
        _late(lib, lib.copies.g1, lib.ada, 3)
        [loan] = _desk(lib, "get", "/loans")["items"]
        assert loan["fine_so_far"] == {"amount": "0.75", "units": 3, "unit": "day", "currency": "GBP",
                                       "charge_id": None}
        assert _charges(lib, lib.ada)["items"] == []  # nothing owed until it comes back

    def test_a_late_renewal_is_fined_first_and_the_new_due_date_counts_after(self, lib):
        loan = _late(lib, lib.copies.g1, lib.ada, 4)
        renewed = _desk(lib, "post", f"/loans/{loan['loan_id']}/renew")
        assert renewed["charged"]["amount"] == "1.00" and renewed["fine_so_far"] is None
        # Back before the new due date: nothing more.
        assert _check_in(lib, lib.copies.g1)["charged"] is None
        assert _charges(lib, lib.ada)["balance"] == "1.00"
        # Again, missing the new due date too: fined again, up to the maximum.
        loan = _late(lib, lib.copies.g2, lib.ada, 4)
        assert _desk(lib, "post", f"/loans/{loan['loan_id']}/renew")["charged"]["amount"] == "1.00"
        _due(lib, loan, _end_of(_today(lib) - timedelta(days=6)))
        assert _check_in(lib, lib.copies.g2)["charged"]["amount"] == "1.00"  # 1.50, but only 1.00 left

    def test_a_cancelled_fine_does_not_count_towards_the_maximum(self, lib):
        loan = _late(lib, lib.copies.g1, lib.ada, 8)
        charge = _desk(lib, "post", f"/loans/{loan['loan_id']}/renew")["charged"]
        assert charge["amount"] == "2.00"
        _desk(lib, "post", f"/fines/charges/{charge['charge_id']}/cancel", {"reason": "Library was flooded"})
        _due(lib, loan, _end_of(_today(lib) - timedelta(days=2)))
        assert _check_in(lib, lib.copies.g1)["charged"]["amount"] == "0.50"

    def test_changing_the_policy_changes_only_later_fines(self, lib):
        _late(lib, lib.copies.g1, lib.ada, 2)
        _check_in(lib, lib.copies.g1)
        _desk(lib, "patch", f"/fine-policies/{lib.daily.fine_policy_id}", {"overdue_fine": "1.00"})
        _late(lib, lib.copies.g2, lib.ada, 1)
        _check_in(lib, lib.copies.g2)
        amounts = sorted(c["amount"] for c in _charges(lib, lib.ada)["items"])
        assert amounts == ["0.50", "1.00"]


# =============================================================================
# Paying, waiving, cancelling
# =============================================================================


class TestPaying:
    def _owing(self, lib):
        """Ada owes 1.25 (an overdue fine, first) and 3.00 (a card)."""
        _late(lib, lib.copies.g1, lib.ada, 5)
        _check_in(lib, lib.copies.g1)
        card = _charge(lib, lib.ada, "3.00")
        return card

    def test_a_payment_goes_oldest_first_and_is_one_receipt(self, lib):
        card = self._owing(lib)
        paid = _desk(lib, "post", "/fines/pay", {
            "patron_id": str(lib.ada.patron_id), "amount": "2.00", "method": "cash", "reference": "R-17",
        }, 201)
        assert paid["amount"] == "2.00" and paid["balance"] == "2.25" and paid["currency"] == "GBP"
        fine, card_now = paid["charges"]
        assert (fine["outstanding"], fine["paid"], fine["status"]) == ("0.00", "1.25", "settled")
        assert (card_now["charge_id"], card_now["outstanding"], card_now["paid"]) == (card["charge_id"], "2.25", "0.75")
        assert {a["batch_id"] for c in paid["charges"] for a in c["actions"]} == {paid["batch_id"]}
        assert card_now["actions"][0]["method_label"] == "Cash" and card_now["actions"][0]["reference"] == "R-17"

    def test_paying_chosen_charges_only(self, lib):
        card = self._owing(lib)
        paid = _desk(lib, "post", "/fines/pay", {
            "patron_id": str(lib.ada.patron_id), "charge_ids": [card["charge_id"]], "amount": "3.00", "method": "card",
        }, 201)
        assert [c["charge_id"] for c in paid["charges"]] == [card["charge_id"]] and paid["balance"] == "1.25"

    def test_never_more_than_is_owed(self, lib):
        card = self._owing(lib)
        body = {"patron_id": str(lib.ada.patron_id), "method": "cash"}
        too_much = _desk(lib, "post", "/fines/pay", {**body, "amount": "4.26"}, 422)
        assert "£4.25" in _said(too_much)
        _desk(lib, "post", "/fines/pay", {**body, "charge_ids": [card["charge_id"]], "amount": "3.01"}, 422)
        _desk(lib, "post", "/fines/pay", {**body, "amount": "4.25"}, 201)
        assert "Nothing is owed" in _said(_desk(lib, "post", "/fines/pay", {**body, "amount": "1"}, 409))
        settled = _desk(lib, "post", "/fines/pay", {**body, "charge_ids": [card["charge_id"]], "amount": "1"}, 409)
        assert "settled already" in _said(settled)

    def test_only_the_patrons_own_charges(self, lib):
        card = self._owing(lib)
        _desk(lib, "post", "/fines/pay", {
            "patron_id": str(lib.ben.patron_id), "charge_ids": [card["charge_id"]], "amount": "1", "method": "cash",
        }, 422)

    def test_amounts_are_money(self, lib):
        self._owing(lib)
        # Including what Decimal reads but no ledger can keep: answered, not
        # an error from rounding a number with too many digits to the cent.
        for amount in ("0", "-1", "1.005", "abc", True, "NaN", "Infinity", "1e999999", "1e-999999", "100000000"):
            _desk(lib, "post", "/fines/pay", {"patron_id": str(lib.ada.patron_id), "amount": amount, "method": "cash"},
                  422)

    def test_waiving_all_or_part_says_why(self, lib):
        self._owing(lib)
        _desk(lib, "post", "/fines/waive", {"patron_id": str(lib.ada.patron_id), "reason": " "}, 422)
        part = _desk(lib, "post", "/fines/waive", {
            "patron_id": str(lib.ada.patron_id), "amount": "1.00", "reason": "First time",
        }, 201)
        assert part["balance"] == "3.25" and part["charges"][0]["waived"] == "1.00"
        rest = _desk(lib, "post", "/fines/waive", {"patron_id": str(lib.ada.patron_id), "reason": "Hardship"}, 201)
        assert rest["amount"] == "3.25" and rest["balance"] == "0.00"

    def test_a_charge_made_in_error_is_cancelled_unless_paid(self, lib):
        card = self._owing(lib)
        cancelled = _desk(lib, "post", f"/fines/charges/{card['charge_id']}/cancel", {"reason": "Wrong patron"})
        assert (cancelled["outstanding"], cancelled["cancelled"], cancelled["status"]) == ("0.00", "3.00", "settled")
        assert cancelled["actions"][0]["note"] == "Wrong patron"
        _desk(lib, "post", f"/fines/charges/{card['charge_id']}/cancel", {"reason": "Again"}, 409)
        other = _charge(lib, lib.ada, "2.00")
        _desk(lib, "post", "/fines/pay", {
            "patron_id": str(lib.ada.patron_id), "charge_ids": [other["charge_id"]], "amount": "0.50", "method": "cash",
        }, 201)
        refused = _desk(lib, "post", f"/fines/charges/{other['charge_id']}/cancel", {"reason": "Oops"}, 409)
        assert "Waive the rest" in _said(refused)

    def test_charging_by_hand(self, lib):
        charge = _charge(lib, lib.ben, "4.5", "Damaged cover", barcode="A-1")
        assert (charge["kind"], charge["description"], charge["amount"]) == ("manual", "Damaged cover", "4.50")
        assert charge["title"] == "Atlas" and charge["barcode"] == "A-1" and charge["patron"]["card_number"] == "P-2"
        _charge(lib, lib.ben, "1", " ", status=422)
        _charge(lib, lib.ben, "1", barcode="NOPE", status=400)
        _desk(lib, "post", "/fines/charges", {"card_number": "NOPE", "amount": "1", "description": "x"}, 400)

    def test_the_ledger_and_the_takings_add_up(self, lib):
        self._owing(lib)
        _charge(lib, lib.ben, "2.00", "Photocopies")
        _desk(lib, "post", "/fines/pay", {"patron_id": str(lib.ada.patron_id), "amount": "1.25", "method": "cash"}, 201)
        _desk(lib, "post", "/fines/pay", {"patron_id": str(lib.ben.patron_id), "amount": "2.00", "method": "card"}, 201)
        _desk(lib, "post", "/fines/waive", {"patron_id": str(lib.ada.patron_id), "amount": "0.50", "reason": "x"}, 201)
        owed = _charges(lib)
        assert owed["total"] == 1 and owed["outstanding_total"] == "2.50"
        assert _charges(lib, status="settled")["total"] == 2
        assert _charges(lib, status="all", q="Photo")["total"] == 1
        assert _charges(lib, status="all", kind="overdue")["total"] == 1
        report = _desk(lib, "get", "/fines/transactions")
        assert report["total"] == 3 and report["currency"] == "GBP"
        assert report["totals"] == {
            "payments": "3.25", "waivers": "0.50", "cancellations": "0.00", "charged": "6.25",
            "found": "0.00", "refunds": "0.00", "set_off": "0.00",
            "by_method": {"cash": "1.25", "card": "2.00", "cheque": "0.00", "other": "0.00"},
            "refunds_by_method": {"cash": "0.00", "card": "0.00", "cheque": "0.00", "other": "0.00"},
        }
        by_card = _desk(lib, "get", "/fines/transactions", params={"method": "card"})
        assert by_card["items"][0]["patron"]["card_number"] == "P-2"
        yesterday = (_today(lib) - timedelta(days=1)).isoformat()
        assert _desk(lib, "get", "/fines/transactions", params={"start": yesterday, "end": yesterday})["total"] == 0
        _desk(lib, "get", "/fines/transactions", status=422, params={"start": _today(lib).isoformat(), "end": yesterday})


# =============================================================================
# The limit
# =============================================================================


class TestLimit:
    def test_owing_the_limit_stops_borrowing_renewing_and_holds_not_returning(self, lib):
        _set(lib, fines_limit=Decimal("5.00"))
        loan = _lend(lib, lib.copies.g1, lib.ada)
        card = _charge(lib, lib.ada, "5.00")
        refused = _desk(lib, "post", "/loans", {"card_number": "P-1", "barcode": "A-1"}, 409)
        assert "owes £5.00" in _said(refused) and "limit of £5.00" in _said(refused)
        assert "owes £5.00" in _said(_desk(lib, "post", f"/loans/{loan['loan_id']}/renew", status=409))
        hold = _desk(lib, "post", "/holds", {"card_number": "P-1", "bib_record_id": str(lib.atlas.bib_record_id)}, 409)
        assert "place holds" in _said(hold)
        _check_in(lib, lib.copies.g1)
        _desk(lib, "post", "/fines/pay", {
            "patron_id": str(lib.ada.patron_id), "charge_ids": [card["charge_id"]], "amount": "0.01", "method": "cash",
        }, 201)
        _lend(lib, lib.copies.a1, lib.ada)

    def test_no_limit_no_stop(self, lib):
        _charge(lib, lib.ada, "500.00")
        _lend(lib, lib.copies.g1, lib.ada)

    def test_a_patron_who_owes_cannot_be_deleted(self, lib):
        card = _charge(lib, lib.cy, "1.00")
        refused = _desk(lib, "delete", f"/patrons/{lib.cy.patron_id}", status=409)
        assert "owes £1.00" in _said(refused)
        _desk(lib, "post", f"/fines/charges/{card['charge_id']}/cancel", {"reason": "Mistake"})
        _desk(lib, "delete", f"/patrons/{lib.cy.patron_id}")
        # The ledger keeps the charge, without them.
        [kept] = _charges(lib, status="all")["items"]
        assert kept["patron"] is None and kept["cancelled"] == "1.00"


# =============================================================================
# In the public catalog
# =============================================================================


def _sign_in(lib, patron):
    token = sessions.issue_login_token(lib.db, patron)
    lib.db.commit()
    res = lib.client.post(f"{lib.public}/sign-in/exchange", json={"token": token})
    assert res.status_code == 200, res.json


class TestPublic:
    def test_the_patron_sees_what_they_owe_and_only_theirs(self, lib):
        _late(lib, lib.copies.g1, lib.ada, 2)
        _check_in(lib, lib.copies.g1)
        _charge(lib, lib.ada, "3.00", "Replacement card")
        paid = _charge(lib, lib.ada, "1.00", "Photocopies")
        _desk(lib, "post", "/fines/pay", {
            "patron_id": str(lib.ada.patron_id), "charge_ids": [paid["charge_id"]], "amount": "1.00", "method": "cash",
        }, 201)
        _charge(lib, lib.ben, "9.00", "Not Ada's")
        _sign_in(lib, lib.ada)
        res = lib.client.get(f"{lib.public}/charges")
        assert res.status_code == 200, res.json
        out = res.json
        assert out["currency"] == "GBP" and out["balance"] == "3.50" and out["limit"] is None
        assert [(c["label"], c["description"], c["outstanding"]) for c in out["charges"]] == [
            ("Overdue fine", "2 days overdue", "0.50"), ("Charge", "Replacement card", "3.00"),
        ]
        assert out["charges"][0]["title"] == "Field guide"

    def test_signed_out_sees_nothing(self, lib):
        assert lib.client.get(f"{lib.public}/charges").status_code == 401

    def test_owing_the_limit_is_said_to_the_patron(self, lib):
        _set(lib, fines_limit=Decimal("2.00"))
        _lend(lib, lib.copies.g1, lib.ada)
        _charge(lib, lib.ada, "2.00")
        _sign_in(lib, lib.ada)
        loans = lib.client.get(f"{lib.public}/loans").json
        assert loans["cannot_renew"] == "You owe the library £2.00. Please pay at the library before you renew loans."
        holds = lib.client.get(f"{lib.public}/holds").json
        assert holds["cannot_hold"].startswith("You owe the library £2.00.")
        res = lib.client.post(f"{lib.public}/holds", json={"bib_record_id": str(lib.atlas.bib_record_id)})
        assert res.status_code == 409 and "You owe the library" in res.json["error"]["message"]


# =============================================================================
# Fine policies and settings
# =============================================================================


class TestPolicies:
    def test_adding_changing_and_listing(self, lib):
        made = _desk(lib, "post", "/fine-policies", {
            "name": "Hourly", "overdue_fine": "0.5", "overdue_fine_unit": "hour", "grace_period": 1,
        }, 201)
        assert (made["overdue_fine"], made["max_overdue_fine"], made["count_closed_days"]) == ("0.50", None, False)
        _desk(lib, "post", "/fine-policies", {"name": "hourly", "overdue_fine": "1"}, 409)
        # No fine for being late: a policy for lost copies only.
        assert _desk(lib, "post", "/fine-policies", {"name": "No fine"}, 201)["overdue_fine"] is None
        _desk(lib, "post", "/fine-policies", {"name": "Nothing", "charge_replacement_cost": False}, 422)
        _desk(lib, "post", "/fine-policies", {"name": "Odd", "overdue_fine": "0.001"}, 422)
        changed = _desk(lib, "patch", f"/fine-policies/{made['fine_policy_id']}", {"max_overdue_fine": "10"})
        assert changed["max_overdue_fine"] == "10.00"
        cleared = _desk(lib, "patch", f"/fine-policies/{made['fine_policy_id']}", {"max_overdue_fine": None})
        assert cleared["max_overdue_fine"] is None
        # No fine for being late: it still charges for lost copies.
        unfined = _desk(lib, "patch", f"/fine-policies/{made['fine_policy_id']}", {"overdue_fine": None})
        assert unfined["overdue_fine"] is None and unfined["charge_replacement_cost"] is True
        # Nor for lost copies: it would charge nothing.
        nothing = _desk(lib, "patch", f"/fine-policies/{made['fine_policy_id']}", {"charge_replacement_cost": False}, 422)
        assert "would do nothing" in _said(nothing)
        listed = _desk(lib, "get", "/fine-policies")
        assert listed["currency"] == "GBP"
        assert {p["name"]: p["loan_policy_count"] for p in listed["items"]} == {"Daily": 1, "Hourly": 0, "No fine": 0}

    def test_a_loan_policy_names_one_of_the_librarys_own(self, lib):
        from app.models import LibraryFinePolicy, Organization

        other_org = Organization(name="Elsewhere", slug=f"elsewhere-{uuid.uuid4().hex[:8]}", status="active", is_demo=False)
        lib.db.add(other_org)
        lib.db.flush()
        theirs = LibraryFinePolicy(organization_id=other_org.organization_id, name="Theirs", overdue_fine=Decimal("1"))
        lib.db.add(theirs)
        lib.db.commit()
        made = _desk(lib, "post", "/loan-policies", {
            "name": "Short", "loan_period": 2, "loan_period_unit": "days", "fine_policy_id": str(lib.daily.fine_policy_id),
        }, 201)
        assert made["fine_policy"] == {"id": str(lib.daily.fine_policy_id), "name": "Daily"}
        _desk(lib, "patch", f"/loan-policies/{made['loan_policy_id']}",
              {"fine_policy_id": str(theirs.fine_policy_id)}, 422)
        unfined = _desk(lib, "patch", f"/loan-policies/{made['loan_policy_id']}", {"fine_policy_id": ""})
        assert unfined["fine_policy"] is None

    def test_a_policy_in_use_cannot_be_deleted(self, lib):
        refused = _desk(lib, "delete", f"/fine-policies/{lib.daily.fine_policy_id}", status=409)
        assert "1 loan policy names it" in _said(refused)
        _desk(lib, "patch", f"/loan-policies/{lib.standard.loan_policy_id}", {"fine_policy_id": None})
        _desk(lib, "delete", f"/fine-policies/{lib.daily.fine_policy_id}")

    def test_currency_and_limit_settings(self, lib):
        out = _desk(lib, "put", "/settings", {"currency": "eur", "fines_limit": "7.5"})
        assert (out["currency"], out["fines_limit"]) == ("EUR", "7.50")
        for bad in ({"currency": "EURO"}, {"currency": None}, {"fines_limit": "0"}, {"fines_limit": "lots"}):
            _desk(lib, "put", "/settings", bad, 422)
        assert _desk(lib, "put", "/settings", {"fines_limit": None})["fines_limit"] is None

    def test_changes_to_fine_policies_are_in_their_history(self, lib, db_session):
        from tests.test_entity_audit_child_rows import _diffs, _events

        _desk(lib, "patch", f"/fine-policies/{lib.daily.fine_policy_id}", {"grace_period": 2})
        (updated,) = _events(db_session, lib.oid, "library_fine_policy", str(lib.daily.fine_policy_id), "updated")
        assert _diffs(updated) == {"grace_period": (0, 2)}
        _desk(lib, "patch", f"/loan-policies/{lib.standard.loan_policy_id}", {"fine_policy_id": None})
        (unfined,) = _events(db_session, lib.oid, "library_loan_policy", str(lib.standard.loan_policy_id), "updated")
        assert _diffs(unfined)["fine_policy_id"] == ("Daily", None)

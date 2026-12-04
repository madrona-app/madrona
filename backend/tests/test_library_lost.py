"""Lost copies (services/library_lost.py, the loan, fine and item routes that
declare, find and refund them, and the SIP2 check-in of a found copy).

Invariants under test:
  * declaring a loan lost fines it for being late until then, charges for
    the copy (its replacement cost if the policy charges those and it has
    one, else the policy's lost-item fee) and processing, ends the loan and
    marks the copy lost; a loan under no fine policy is charged nothing; a
    closed loan can't be declared lost, or renewed once lost;
  * a lost copy stays lost until it is checked in: no status by hand, no
    lending; it may still be withdrawn;
  * checking in a lost copy finds it: within the refund days (or with
    none), the charges the policy refunds are no longer owed and what was
    paid on them is owed back; waivers and overdue fines stand; later than
    that, everything stands; the policy as it is then counts; the copy goes
    back on the shelf, or to a hold;
  * money owed back is given back oldest first, never more than is owed
    back, and adds up in the takings; a patron owed money can't be deleted;
  * money owed back may instead be put towards what the patron owes (a
    set-off): oldest first on each side, never more than either, one batch
    of a refund and a payment by set-off, left out of the money that
    changed hands; only by staff who manage circulation; what was set off
    on a lost copy is owed back again when it is found;
  * the patron sees in the catalog what they are owed back, and a
    self-check machine tells them;
  * fine policies may charge only for lost copies, and must charge
    something; copies' replacement costs validate.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from app.services import library_lost
from tests.conftest import enable_app

ZONE = ZoneInfo("America/New_York")
DATE = "20261206    101500"


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library in New York, its catalog open to patron accounts. Standard
    loans (3 weeks) are fined 0.25 a day; lost copies are charged their
    replacement cost, else 20.00, and 5.00 processing; the charge for the
    copy is refunded if it comes back within 30 days, the processing fee
    not. Free loans are under no fine policy. Field guide (G-1 costs 35.00,
    G-2 nothing), Canal letters (C-1, lent free). Ada, Ben."""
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
    db_session.add(LibrarySettings(organization_id=oid, catalog_accounts_enabled=True, currency="USD"))
    policy = LibraryFinePolicy(
        organization_id=oid, name="Daily", overdue_fine=Decimal("0.25"), lost_item_fee=Decimal("20.00"),
        lost_processing_fee=Decimal("5.00"), lost_refund_days=30,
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
    slug = db_session.query(Organization.slug).filter(Organization.organization_id == oid).scalar()
    return NS(staff=staff, client=client, db=db_session, oid=oid, base=f"/api/organizations/{oid}/library",
              public=f"/api/discover/{slug}/library/patron", policy=policy, standard=standard,
              guide=guide, guide_h=guide_h, canal=canal, copies=copies, **vars(people))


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


def _today(lib) -> date:
    from app.services import library_time

    return library_time.today(lib.db, lib.oid)


def _end_of(day: date) -> datetime:
    return datetime.combine(day, time(23, 59), tzinfo=ZONE).astimezone(timezone.utc)


def _lend(lib, copy, patron, *, late_days: int | None = None) -> dict:
    from app.models import LibraryLoan

    loan = _desk(lib, "post", "/loans", {"card_number": patron.card_number, "barcode": copy.barcode}, 201)
    if late_days is not None:
        due = _end_of(_today(lib) - timedelta(days=late_days))
        lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(loan["loan_id"])).update(
            {"due_at": due, "loaned_at": due - timedelta(weeks=3)},
        )
        lib.db.commit()
    return loan


def _lost(lib, loan, status=200) -> dict:
    return _desk(lib, "post", f"/loans/{loan['loan_id']}/lost", status=status)


def _back(lib, copy, status=200) -> dict:
    return _desk(lib, "post", "/loans/check-in", {"barcode": copy.barcode}, status)


def _charges(lib, patron, **params) -> dict:
    return _desk(lib, "get", "/fines/charges", params={"patron_id": str(patron.patron_id), "status": "all", **params})


def _by_kind(listing) -> dict:
    return {c["kind"]: c for c in listing["items"]}


def _days_ago(lib, loan, days: int):
    """Declared lost ``days`` days ago."""
    from app.models import LibraryLoan

    when = datetime.now(timezone.utc) - timedelta(days=days)
    lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(loan["loan_id"])).update(
        {"lost_at": when, "returned_at": when, "loaned_at": when - timedelta(weeks=4), "due_at": when - timedelta(days=7)},
    )
    lib.db.commit()


def _policy(lib, **values):
    from app.models import LibraryFinePolicy

    lib.db.query(LibraryFinePolicy).filter(LibraryFinePolicy.fine_policy_id == lib.policy.fine_policy_id).update(values)
    lib.db.commit()


# =============================================================================
# What a lost copy is charged
# =============================================================================


def _fees(policy, cost=None, patron=True):
    from app.models import BibItem, LibraryLoan, LibraryLoanPolicy

    loan = LibraryLoan(patron_id=uuid.uuid4() if patron else None)
    loan.loan_policy = LibraryLoanPolicy(name="P")
    loan.loan_policy.fine_policy = policy
    loan.item = BibItem(replacement_cost=Decimal(cost) if cost else None)
    return library_lost.fees(loan)


def _fine_policy(**kw):
    from app.models import LibraryFinePolicy

    values = {"overdue_fine": None, "charge_replacement_cost": True, "lost_item_fee": None, "lost_processing_fee": None,
              **kw}
    return LibraryFinePolicy(name="T", **values)


class TestFees:
    def test_the_copys_cost_else_the_policys_fee(self):
        policy = _fine_policy(lost_item_fee=Decimal("20"), lost_processing_fee=Decimal("5"))
        assert _fees(policy, "35.5") == library_lost.LostFees(Decimal("35.50"), True, Decimal("5.00"))
        assert _fees(policy) == library_lost.LostFees(Decimal("20.00"), False, Decimal("5.00"))

    def test_a_set_fee_whatever_the_copy_costs(self):
        policy = _fine_policy(charge_replacement_cost=False, lost_item_fee=Decimal("15"))
        assert _fees(policy, "35") == library_lost.LostFees(Decimal("15.00"), False, None)

    def test_nothing_to_charge(self):
        assert _fees(_fine_policy()) is None
        assert _fees(_fine_policy(charge_replacement_cost=False), "35") is None
        assert _fees(None, "35") is None
        # A deleted patron is charged nothing.
        assert _fees(_fine_policy(lost_item_fee=Decimal("20")), patron=False) is None

    def test_processing_only(self):
        assert _fees(_fine_policy(lost_processing_fee=Decimal("2"))) == library_lost.LostFees(None, False, Decimal("2.00"))


# =============================================================================
# Declaring lost
# =============================================================================


class TestDeclaring:
    def test_an_open_loan_says_what_it_would_charge(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        assert loan["lost_fees"] == {
            "for_copy": "35.00", "from_copy": True, "processing": "5.00",
            "refunds_copy": True, "refunds_processing": False, "refund_days": 30, "currency": "USD",
        }
        other = _lend(lib, lib.copies.g2, lib.ada)
        assert (other["lost_fees"]["for_copy"], other["lost_fees"]["from_copy"]) == ("20.00", False)
        assert _lend(lib, lib.copies.c1, lib.ada)["lost_fees"] is None

    def test_a_late_loan_declared_lost(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=4)
        out = _lost(lib, loan)
        assert out["charged"]["amount"] == "1.00" and out["charged"]["units"] == 4
        assert [(c["kind"], c["kind_label"], c["amount"]) for c in out["charged_lost"]] == [
            ("lost", "Lost copy", "35.00"), ("lost_processing", "Processing fee", "5.00"),
        ]
        assert out["lost_at"] is not None and out["lost_at"] == out["returned_at"]
        assert out["found_at"] is None and out["overdue"] is False and out["lost_fees"] is None
        assert out["fine_so_far"] is None

        from app.models import BibItem
        lib.db.expire_all()
        assert lib.db.get(BibItem, lib.copies.g1.item_id).status == "lost"
        ledger = _charges(lib, lib.ada)
        assert ledger["balance"] == "41.00" and ledger["refund_due"] == "0.00"
        lost = _by_kind(ledger)["lost"]
        assert (lost["description"], lost["title"], lost["item_label"]) == ("Replacement cost", "Field guide", "copy 1")
        # It is no longer on loan, or overdue; it is lost.
        assert _desk(lib, "get", "/loans", params={"status": "open"})["total"] == 0
        assert _desk(lib, "get", "/loans", params={"status": "overdue"})["total"] == 0
        assert [x["loan_id"] for x in _desk(lib, "get", "/loans", params={"status": "lost"})["items"]] == [loan["loan_id"]]
        assert _desk(lib, "get", "/loans", params={"status": "returned"})["total"] == 1

    def test_under_no_fine_policy_nothing_is_charged(self, lib):
        loan = _lend(lib, lib.copies.c1, lib.ben, late_days=3)
        out = _lost(lib, loan)
        assert out["charged"] is None and out["charged_lost"] == []
        assert _charges(lib, lib.ben)["total"] == 0

    def test_only_an_open_loan(self, lib):
        loan = _lend(lib, lib.copies.g2, lib.ada)
        _lost(lib, loan)
        again = _lost(lib, loan, 409)
        assert "ended when the copy was declared lost" in _said(again)
        renewed = _desk(lib, "post", f"/loans/{loan['loan_id']}/renew", status=409)
        assert "declared lost" in _said(renewed)
        returned = _lend(lib, lib.copies.g1, lib.ada)
        _back(lib, lib.copies.g1)
        assert "checked in" in _said(_lost(lib, returned, 409))
        _desk(lib, "post", f"/loans/{uuid.uuid4()}/lost", status=404)

    def test_a_lost_copy_stays_lost_until_it_is_checked_in(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _lost(lib, loan)
        item_url = f"/records/{lib.guide.bib_record_id}/holdings/{lib.guide_h.holding_id}/items/{lib.copies.g1.item_id}"
        refused = _desk(lib, "patch", item_url, {"status": "available"}, 409)
        assert "declared lost on a loan" in _said(refused)
        _desk(lib, "patch", item_url, {"status": "missing"}, 409)
        # Saving it as it is, or withdrawing it, is fine.
        assert _desk(lib, "patch", item_url, {"status": "lost", "barcode": "G-1"})["status"] == "lost"
        assert _desk(lib, "patch", item_url, {"withdrawn": True, "withdrawn_reason": "Not coming back"})["withdrawn"]
        # And it isn't lent.
        lent = _desk(lib, "post", "/loans", {"card_number": "P-2", "barcode": "G-1"}, 409)
        assert "Lost" in _said(lent)


# =============================================================================
# Found
# =============================================================================


class TestFound:
    def test_back_in_time_unpaid(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=2)
        _lost(lib, loan)
        out = _back(lib, lib.copies.g1)
        assert out["found"] == {
            "in_time": True, "no_longer_owed": "35.00", "refund_due": "0.00", "currency": "USD",
            "kept": [{"charge_id": out["found"]["kept"][0]["charge_id"], "kind": "lost_processing",
                      "kind_label": "Processing fee", "amount": "5.00", "currency": "USD"}],
        }
        assert out["found_at"] is not None and out["put_aside_for"] is None
        ledger = _charges(lib, lib.ada)
        # The overdue fine and the processing fee stand.
        assert ledger["balance"] == "5.50" and ledger["refund_due"] == "0.00"
        lost = _by_kind(ledger)["lost"]
        assert (lost["outstanding"], lost["found"], lost["status"]) == ("0.00", "35.00", "settled")
        assert [a["kind_label"] for a in lost["actions"]] == ["Copy came back"]

        from app.models import BibItem
        lib.db.expire_all()
        assert lib.db.get(BibItem, lib.copies.g1.item_id).status == "available"
        assert _desk(lib, "get", "/loans", params={"status": "lost"})["total"] == 0
        # Back on the shelf: it lends, and checking it in again is refused.
        _back(lib, lib.copies.g1, 409)
        _lend(lib, lib.copies.g1, lib.ben)

    def test_paid_and_waived_then_found(self, lib):
        loan = _lend(lib, lib.copies.g2, lib.ada)
        out = _lost(lib, loan)
        lost_id = next(c["charge_id"] for c in out["charged_lost"] if c["kind"] == "lost")
        pid = str(lib.ada.patron_id)
        _desk(lib, "post", "/fines/pay", {"patron_id": pid, "charge_ids": [lost_id], "amount": "8", "method": "cash"}, 201)
        _desk(lib, "post", "/fines/waive", {"patron_id": pid, "charge_ids": [lost_id], "amount": "2",
                                            "reason": "Hardship"}, 201)
        found = _back(lib, lib.copies.g2)["found"]
        assert (found["no_longer_owed"], found["refund_due"]) == ("10.00", "8.00")
        ledger = _charges(lib, lib.ada)
        assert (ledger["balance"], ledger["refund_due"]) == ("5.00", "8.00")
        lost = _by_kind(ledger)["lost"]
        assert (lost["paid"], lost["waived"], lost["found"], lost["refund_due"], lost["refunded"]) == (
            "8.00", "2.00", "10.00", "8.00", "0.00",
        )
        owed_back = _desk(lib, "get", "/fines/charges", params={"status": "refund_due"})
        assert [c["charge_id"] for c in owed_back["items"]] == [lost_id]
        assert (owed_back["refund_due_total"], owed_back["outstanding_total"]) == ("8.00", "0.00")

        # Giving it back: never more than is owed back, then part, then the rest.
        too_much = _desk(lib, "post", "/fines/refund", {"patron_id": pid, "amount": "9", "method": "cash"}, 422)
        assert "$8.00" in _said(too_much)
        part = _desk(lib, "post", "/fines/refund", {"patron_id": pid, "amount": "3", "method": "cash",
                                                    "reference": "R-1"}, 201)
        assert (part["kind"], part["amount"], part["refund_due"], part["balance"]) == ("refund", "3.00", "5.00", "5.00")
        rest = _desk(lib, "post", "/fines/refund", {"patron_id": pid, "method": "card"}, 201)
        assert (rest["amount"], rest["refund_due"]) == ("5.00", "0.00")
        assert "Nothing is owed back" in _said(_desk(lib, "post", "/fines/refund", {"patron_id": pid, "method": "cash"}, 409))
        lost = _by_kind(_charges(lib, lib.ada))["lost"]
        assert (lost["refund_due"], lost["refunded"]) == ("0.00", "8.00")
        assert [a["kind"] for a in lost["actions"]] == ["payment", "waiver", "found", "refund", "refund"]

        report = _desk(lib, "get", "/fines/transactions")
        totals = report["totals"]
        assert (totals["payments"], totals["waivers"], totals["found"], totals["refunds"]) == (
            "8.00", "2.00", "10.00", "8.00",
        )
        assert totals["refunds_by_method"] == {"cash": "3.00", "card": "5.00", "cheque": "0.00", "other": "0.00"}
        assert totals["by_method"]["cash"] == "8.00"
        refunds = _desk(lib, "get", "/fines/transactions", params={"kind": "refund"})
        assert refunds["total"] == 2 and refunds["items"][0]["kind_label"] == "Refunded"

    def test_a_refund_says_how_it_was_given(self, lib):
        pid = str(lib.ada.patron_id)
        _desk(lib, "post", "/fines/refund", {"patron_id": pid, "method": "bitcoin"}, 422)
        _desk(lib, "post", "/fines/refund", {"patron_id": pid}, 422)
        assert "Nothing is owed back." in _said(_desk(lib, "post", "/fines/refund", {"patron_id": pid, "method": "cash"}, 409))

    def test_too_late_for_a_refund(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _lost(lib, loan)
        _days_ago(lib, loan, 31)
        out = _back(lib, lib.copies.g1)
        found = out["found"]
        assert found["in_time"] is False and found["no_longer_owed"] == "0.00"
        assert {c["kind"] for c in found["kept"]} == {"lost", "lost_processing"}
        assert _charges(lib, lib.ada)["balance"] == "40.00"
        assert out["found_at"] is not None

    def test_within_the_days_counted_in_the_librarys_days(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _lost(lib, loan)
        _days_ago(lib, loan, 30)
        assert _back(lib, lib.copies.g1)["found"]["in_time"] is True

    def test_whenever_it_comes_back_and_the_processing_fee_too(self, lib):
        _policy(lib, lost_refund_days=None, refund_processing_fee=True)
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _lost(lib, loan)
        _days_ago(lib, loan, 400)
        found = _back(lib, lib.copies.g1)["found"]
        assert (found["in_time"], found["no_longer_owed"], found["kept"]) == (True, "40.00", [])
        assert _charges(lib, lib.ada)["balance"] == "0.00"

    def test_the_policy_as_it_is_when_the_copy_comes_back(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _lost(lib, loan)
        _policy(lib, refund_lost_fee=False)
        found = _back(lib, lib.copies.g1)["found"]
        assert found["no_longer_owed"] == "0.00" and len(found["kept"]) == 2

    def test_checked_in_by_its_loan(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _lost(lib, loan)
        out = _desk(lib, "post", f"/loans/{loan['loan_id']}/check-in")
        assert out["found"]["no_longer_owed"] == "35.00"
        assert "checked in already" in _said(_desk(lib, "post", f"/loans/{loan['loan_id']}/check-in", status=409))

    def test_found_for_a_waiting_hold(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _lend(lib, lib.copies.g2, lib.ada)
        _lost(lib, loan)
        hold = _desk(lib, "post", "/holds", {"card_number": "P-2", "bib_record_id": str(lib.guide.bib_record_id)}, 201)
        out = _back(lib, lib.copies.g1)
        assert out["put_aside_for"]["hold_id"] == hold["hold_id"]

        from app.models import BibItem
        lib.db.expire_all()
        assert lib.db.get(BibItem, lib.copies.g1.item_id).status == "awaiting_pickup"

    def test_a_copy_lost_off_the_shelf_isnt_found_by_checking_in(self, lib):
        item_url = f"/records/{lib.guide.bib_record_id}/holdings/{lib.guide_h.holding_id}/items/{lib.copies.g2.item_id}"
        _desk(lib, "patch", item_url, {"status": "lost"})
        assert "This copy isn't on loan" in _said(_back(lib, lib.copies.g2, 409))
        assert _desk(lib, "patch", item_url, {"status": "available"})["status"] == "available"


# =============================================================================
# Setting off what is owed back against what is owed
# =============================================================================


class TestSettingOff:
    def _both_ways(self, lib) -> NS:
        """Ada paid 20.00 for G-2, lost, which came back: 20.00 is owed back
        to her. She owes its 5.00 processing fee, and 3.00 for a card."""
        out = _lost(lib, _lend(lib, lib.copies.g2, lib.ada))
        ids = {c["kind"]: c["charge_id"] for c in out["charged_lost"]}
        pid = str(lib.ada.patron_id)
        _desk(lib, "post", "/fines/pay", {"patron_id": pid, "charge_ids": [ids["lost"]], "amount": "20",
                                          "method": "cash"}, 201)
        _back(lib, lib.copies.g2)
        card = _desk(lib, "post", "/fines/charges", {"patron_id": pid, "amount": "3.00",
                                                     "description": "Replacement card"}, 201)
        ledger = _charges(lib, lib.ada)
        assert (ledger["balance"], ledger["refund_due"]) == ("8.00", "20.00")
        return NS(pid=pid, lost=ids["lost"], processing=ids["lost_processing"], card=card["charge_id"])

    def test_what_is_owed_back_pays_what_is_owed(self, lib):
        both = self._both_ways(lib)
        out = _desk(lib, "post", "/fines/set-off", {"patron_id": both.pid}, 201)
        assert (out["kind"], out["amount"], out["balance"], out["refund_due"]) == ("set_off", "8.00", "0.00", "12.00")
        by_id = {c["charge_id"]: c for c in out["charges"]}
        assert set(by_id) == {both.lost, both.processing, both.card}
        assert (by_id[both.lost]["refund_due"], by_id[both.lost]["refunded"]) == ("12.00", "8.00")
        for charge_id, paid in ((both.processing, "5.00"), (both.card, "3.00")):
            assert (by_id[charge_id]["outstanding"], by_id[charge_id]["paid"], by_id[charge_id]["status"]) == (
                "0.00", paid, "settled",
            )
        batch = [a for c in out["charges"] for a in c["actions"] if a["batch_id"] == out["batch_id"]]
        assert sorted((a["kind"], a["method"], a["method_label"], a["amount"], a["reference"]) for a in batch) == [
            ("payment", "set_off", "Set-off", "3.00", None),
            ("payment", "set_off", "Set-off", "5.00", None),
            ("refund", "set_off", "Set-off", "8.00", None),
        ]
        # Nothing more to set off; the rest is given back.
        assert "Nothing is owed." in _said(_desk(lib, "post", "/fines/set-off", {"patron_id": both.pid}, 409))
        _desk(lib, "post", "/fines/refund", {"patron_id": both.pid, "method": "cash"}, 201)

        # Only money that changed hands is among payments and refunds.
        report = _desk(lib, "get", "/fines/transactions")
        totals = report["totals"]
        assert (totals["payments"], totals["refunds"], totals["set_off"]) == ("20.00", "12.00", "8.00")
        assert totals["by_method"] == {"cash": "20.00", "card": "0.00", "cheque": "0.00", "other": "0.00"}
        assert totals["refunds_by_method"] == {"cash": "12.00", "card": "0.00", "cheque": "0.00", "other": "0.00"}
        set_offs = _desk(lib, "get", "/fines/transactions", params={"method": "set_off"})
        assert set_offs["total"] == 3
        assert {(t["kind_label"], t["method_label"]) for t in set_offs["items"]} == {
            ("Paid", "Set-off"), ("Refunded", "Set-off"),
        }

    def test_part_of_it_towards_the_charges_chosen(self, lib):
        both = self._both_ways(lib)
        chosen = {"patron_id": both.pid, "charge_ids": [both.card]}
        assert "$3.00" in _said(_desk(lib, "post", "/fines/set-off", {**chosen, "amount": "3.01"}, 422))
        out = _desk(lib, "post", "/fines/set-off", {**chosen, "amount": "2", "note": "Agreed at the desk"}, 201)
        assert (out["amount"], out["balance"], out["refund_due"]) == ("2.00", "6.00", "18.00")
        assert [c["charge_id"] for c in out["charges"]] == [both.lost, both.card]
        assert {a["note"] for c in out["charges"] for a in c["actions"] if a["batch_id"] == out["batch_id"]} == {
            "Agreed at the desk",
        }
        # Never more than is owed back, nor more than is owed.
        assert "more than is owed back to them ($18.00)" in _said(
            _desk(lib, "post", "/fines/set-off", {"patron_id": both.pid, "amount": "25"}, 422),
        )
        assert "more than is owed on those charges ($6.00)" in _said(
            _desk(lib, "post", "/fines/set-off", {"patron_id": both.pid, "amount": "7"}, 422),
        )
        for amount in ("0", "-1", "1.005", "abc"):
            _desk(lib, "post", "/fines/set-off", {"patron_id": both.pid, "amount": amount}, 422)
        # It moves no money, so it takes no method; and a payment can't claim to be one.
        _desk(lib, "post", "/fines/set-off", {"patron_id": both.pid, "method": "cash"}, 422)
        _desk(lib, "post", "/fines/pay", {"patron_id": both.pid, "amount": "1", "method": "set_off"}, 422)
        _desk(lib, "post", "/fines/refund", {"patron_id": both.pid, "method": "set_off"}, 422)
        ledger = _charges(lib, lib.ada)
        assert (ledger["balance"], ledger["refund_due"]) == ("6.00", "18.00")

    def test_only_with_something_each_way(self, lib):
        ben = str(lib.ben.patron_id)
        assert "Nothing is owed back to them." in _said(_desk(lib, "post", "/fines/set-off", {"patron_id": ben}, 409))
        bens = _desk(lib, "post", "/fines/charges", {"patron_id": ben, "amount": "1.00",
                                                     "description": "Photocopies"}, 201)
        assert "Nothing is owed back to them." in _said(_desk(lib, "post", "/fines/set-off", {"patron_id": ben}, 409))

        both = self._both_ways(lib)
        refused = _desk(lib, "post", "/fines/set-off", {"patron_id": both.pid, "charge_ids": [bens["charge_id"]]}, 422)
        assert "isn't this patron's" in _said(refused)
        _desk(lib, "post", "/fines/waive", {"patron_id": both.pid, "reason": "Hardship"}, 201)
        assert "Nothing is owed." in _said(_desk(lib, "post", "/fines/set-off", {"patron_id": both.pid}, 409))
        settled = _desk(lib, "post", "/fines/set-off", {"patron_id": both.pid, "charge_ids": [both.card]}, 409)
        assert "settled already" in _said(settled)
        assert "Patron not found" in _said(_desk(lib, "post", "/fines/set-off", {"patron_id": str(uuid.uuid4())}, 400))

    def test_only_by_staff_who_manage_circulation(self, lib):
        from app.models import Organization
        from tests.conftest import AuthenticatedClient
        from tests.test_library_requests import _member

        both = self._both_ways(lib)
        org = lib.db.get(Organization, lib.oid)
        url = f"{lib.base}/fines/set-off"
        body = json.dumps({"patron_id": both.pid})
        desk = AuthenticatedClient(lib.client, _member(lib.db, org, [
            "library.view", "library.circulation.view", "library.circulation.edit",
        ]))
        assert desk.post(url, data=body, content_type="application/json").status_code == 403
        manager = AuthenticatedClient(lib.client, _member(lib.db, org, [
            "library.view", "library.circulation.view", "library.circulation.edit", "library.circulation.manage",
        ]))
        assert manager.post(url, data=body, content_type="application/json").status_code == 201

    def test_set_off_on_a_lost_copy_is_owed_back_when_it_is_found(self, lib):
        both = self._both_ways(lib)
        g1 = _lost(lib, _lend(lib, lib.copies.g1, lib.ada))
        g1_lost = next(c["charge_id"] for c in g1["charged_lost"] if c["kind"] == "lost")
        out = _desk(lib, "post", "/fines/set-off", {"patron_id": both.pid, "charge_ids": [g1_lost]}, 201)
        assert (out["amount"], out["refund_due"]) == ("20.00", "0.00")
        found = _back(lib, lib.copies.g1)["found"]
        # The 35.00 copy: 15.00 still owed no longer is, and the 20.00 set off on it is owed back.
        assert (found["no_longer_owed"], found["refund_due"]) == ("15.00", "20.00")
        assert _charges(lib, lib.ada)["refund_due"] == "20.00"

    def test_the_database_keeps_set_offs_to_payments_and_refunds(self, lib):
        from sqlalchemy.exc import IntegrityError

        from app.models import LibraryChargeAction

        both = self._both_ways(lib)
        for kind in ("waiver", "cancellation", "found"):
            with pytest.raises(IntegrityError):
                with lib.db.begin_nested():
                    lib.db.add(LibraryChargeAction(
                        organization_id=lib.oid, charge_id=uuid.UUID(both.card), kind=kind, amount=Decimal("1"),
                        method="set_off", note="x", batch_id=uuid.uuid4(),
                    ))
                    lib.db.flush()


# =============================================================================
# The patron
# =============================================================================


class TestPatron:
    def test_not_deleted_while_owed_money_back(self, lib):
        loan = _lend(lib, lib.copies.g2, lib.ben)
        out = _lost(lib, loan)
        pid = str(lib.ben.patron_id)
        _desk(lib, "post", "/fines/pay", {"patron_id": pid, "amount": "25", "method": "cash"}, 201)
        _back(lib, lib.copies.g2)
        refused = _desk(lib, "delete", f"/patrons/{pid}", status=409)
        assert "The library owes this patron $20.00 back; give it back first" in _said(refused)
        _desk(lib, "post", "/fines/refund", {"patron_id": pid, "method": "cash"}, 201)
        _desk(lib, "delete", f"/patrons/{pid}")
        assert out["charged_lost"]

    def test_the_catalog_says_what_they_are_owed_back(self, lib):
        from app.services import library_patron_sessions as sessions

        loan = _lend(lib, lib.copies.g2, lib.ada)
        _lost(lib, loan)
        _desk(lib, "post", "/fines/pay", {"patron_id": str(lib.ada.patron_id), "amount": "25", "method": "card"}, 201)
        token = sessions.issue_login_token(lib.db, lib.ada)
        lib.db.commit()
        assert lib.client.post(f"{lib.public}/sign-in/exchange", json={"token": token}).status_code == 200
        mine = lib.client.get(f"{lib.public}/charges").json
        assert (mine["refund_due"], mine["balance"]) == ("0.00", "0.00")
        _back(lib, lib.copies.g2)
        mine = lib.client.get(f"{lib.public}/charges").json
        # The 25.00 paid both; the 20.00 for the copy is owed back.
        assert (mine["refund_due"], mine["balance"], mine["charges"]) == ("20.00", "0.00", [])


# =============================================================================
# Self-check
# =============================================================================


class TestSelfCheck:
    def _server(self, lib):
        from contextlib import contextmanager

        from app.models import LibrarySelfCheckAccount
        from app.services import library_self_check
        from app.sip2.handlers import Connection, Handler
        from app.sip2.server import Sip2Server, _SignInLimit

        account = LibrarySelfCheckAccount(organization_id=lib.oid, name="Returns", requires_pin=False,
                                          login=library_self_check.new_login(lib.db))
        password = library_self_check.set_new_password(account)
        lib.db.add(account)
        lib.db.commit()

        @contextmanager
        def sessions():
            yield lib.db

        server = Sip2Server(Handler(sessions), sign_in_limit=_SignInLimit())
        conn = Connection(address="192.0.2.10")
        out, _ = server.respond(conn, f"9300CN{account.login}|CO{password}|CPDoor|".encode())
        assert out.decode().startswith("941")
        return server, conn

    def _checkin(self, server, conn, barcode) -> str:
        out, _ = server.respond(conn, f"09N{DATE}{DATE}APDoor|AOx|AB{barcode}|ACx|".encode())
        return out.decode()

    def test_a_found_copy_at_a_machine(self, lib):
        server, conn = self._server(lib)
        paid = _lend(lib, lib.copies.g2, lib.ada)
        _lost(lib, paid)
        _desk(lib, "post", "/fines/pay", {"patron_id": str(lib.ada.patron_id), "amount": "25", "method": "cash"}, 201)
        answer = self._checkin(server, conn, "G-2")
        assert answer.startswith("101") and "The library owes you $20.00 back: please ask at the desk." in answer

        unpaid = _lend(lib, lib.copies.g1, lib.ben)
        _lost(lib, unpaid)
        _desk(lib, "post", "/holds", {"card_number": "P-1", "bib_record_id": str(lib.guide.bib_record_id)}, 201)
        answer = self._checkin(server, conn, "G-1")
        assert "$35.00 is no longer owed." in answer
        assert "someone is waiting for it" in answer and "CV01" in answer
        # Never a name.
        assert "Okafor" not in answer and "Lund" not in answer


# =============================================================================
# Policies and copies
# =============================================================================


class TestPolicies:
    def test_a_policy_for_lost_copies_only(self, lib):
        made = _desk(lib, "post", "/fine-policies", {
            "name": "Fine-free", "lost_item_fee": "25", "lost_processing_fee": "3.5", "lost_refund_days": 60,
            "refund_processing_fee": True,
        }, 201)
        assert {k: made[k] for k in (
            "overdue_fine", "charge_replacement_cost", "lost_item_fee", "lost_processing_fee", "refund_lost_fee",
            "refund_processing_fee", "lost_refund_days",
        )} == {
            "overdue_fine": None, "charge_replacement_cost": True, "lost_item_fee": "25.00",
            "lost_processing_fee": "3.50", "refund_lost_fee": True, "refund_processing_fee": True,
            "lost_refund_days": 60,
        }
        nothing = _desk(lib, "post", "/fine-policies", {"name": "Nothing", "charge_replacement_cost": False}, 422)
        assert "would do nothing" in _said(nothing)
        for bad in ({"lost_item_fee": "0"}, {"lost_processing_fee": "-1"}, {"lost_refund_days": 0},
                    {"lost_refund_days": 4000}, {"refund_lost_fee": None}):
            _desk(lib, "patch", f"/fine-policies/{made['fine_policy_id']}", bad, 422)
        cleared = _desk(lib, "patch", f"/fine-policies/{made['fine_policy_id']}", {"lost_refund_days": None})
        assert cleared["lost_refund_days"] is None

    def test_a_fine_free_policy_doesnt_fine_late_loans(self, lib):
        _policy(lib, overdue_fine=None)
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=5)
        assert _desk(lib, "get", f"/loans/{loan['loan_id']}")["fine_so_far"] is None
        assert _back(lib, lib.copies.g1)["charged"] is None
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=5)
        out = _lost(lib, loan)
        assert out["charged"] is None and [c["amount"] for c in out["charged_lost"]] == ["35.00", "5.00"]

    def test_a_copys_replacement_cost(self, lib):
        url = f"/records/{lib.guide.bib_record_id}/holdings/{lib.guide_h.holding_id}/items"
        made = _desk(lib, "post", url, {"barcode": "G-3", "replacement_cost": "42.5"}, 201)
        assert made["replacement_cost"] == "42.50"
        item_url = f"{url}/{made['item_id']}"
        assert _desk(lib, "patch", item_url, {"replacement_cost": ""})["replacement_cost"] is None
        for bad in ("0", "-3", "1.001", "lots"):
            _desk(lib, "patch", item_url, {"replacement_cost": bad}, 422)
        assert _desk(lib, "patch", item_url, {"replacement_cost": 12})["replacement_cost"] == "12.00"

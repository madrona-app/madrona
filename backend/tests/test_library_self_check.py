"""Self-check machines over SIP2 (app/sip2/) and their accounts
(routers/library_self_check.py, services/library_self_check.py).

Invariants under test:
  * a machine signs in with its account's login and password, only while
    the account is in use, from its allowed networks, with Library on; until
    then it may only ask for the status; failed sign-ins close the
    connection and, per address, stop being checked;
  * every message is about the account's library, and does only what the
    account may do (lend, take returns, take payments);
  * where a PIN is required, lending, renewing, payments and the patron's
    details need the right one, and wrong ones lock it as in the catalog;
    contact details go only to an account that shares them;
  * lending, renewing and taking back follow the desk's rules, said to the
    patron: never another patron's name, a policy's, or a block's reason;
    loans name the machine;
  * item information never says who has a copy;
  * error detection, resending and unreadable messages work as SIP2 says,
    over a real connection too;
  * an account's password is shown once, kept as a hash, and a new one
    replaces it; logins are unique on the server.
"""
from __future__ import annotations

import asyncio
import json
import re
import socket
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from app.services import library_patron_pins as pins
from app.services import library_self_check
from app.sip2 import handlers as sip_handlers
from app.sip2.handlers import Connection, Handler
from app.sip2.protocol import checksum, sip_datetime
from app.sip2.server import Sip2Server, _SignInLimit
from tests.conftest import enable_app

ZONE = ZoneInfo("America/New_York")
DATE = "20261206    101500"
BLANK_DATE = " " * 18

# Fixed-field lengths of the answers.
_FIXED = {"94": 1, "98": 34, "24": 35, "64": 59, "12": 22, "30": 22, "10": 22, "66": 27, "18": 24, "36": 19,
          "38": 19, "16": 20, "20": 19, "26": 35, "96": 0}


class Answer:
    def __init__(self, data: bytes | None, close: bool):
        self.raw, self.close = data, close
        self.code = self.fixed = None
        self.fields: list[tuple[str, str]] = []
        self.sequence = None
        if data is None:
            return
        text = data.decode("utf-8").rstrip("\r")
        trailer = re.search(r"(?:AY(\d))?AZ([0-9A-F]{4})$", text)
        if trailer:
            assert checksum(text[: trailer.start(2)].encode()) == trailer.group(2)
            self.sequence = trailer.group(1)
            text = text[: trailer.start()]
        self.code = text[:2]
        n = _FIXED[self.code]
        self.fixed = text[2: 2 + n]
        self.fields = [(p[:2], p[2:]) for p in text[2 + n:].split("|") if len(p) >= 2]

    def get(self, tag):
        return next((v for t, v in self.fields if t == tag), None)

    def all(self, tag):
        return [v for t, v in self.fields if t == tag]


@pytest.fixture
def lib(auth_setup, client, db_session, monkeypatch):
    """A library in New York lending for 3 weeks, renewable twice, fined
    0.25 a day; patrons owing 5.00 or more can't borrow. A machine "Front
    door" that lends and takes returns, needing PINs. Ada (PIN 2468), Ben
    (PIN 1357), Cy (no PIN). Field guide (G-1, G-2), Atlas (library use
    only)."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryFinePolicy, LibraryLoanPolicy,
        LibraryPatron, LibrarySelfCheckAccount, LibrarySettings, Organization,
    )

    monkeypatch.setattr(sip_handlers, "FAILED_SIGN_IN_DELAY_SECONDS", 0)
    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    db_session.add(LibrarySettings(organization_id=oid, fines_limit=Decimal("5.00")))
    daily = LibraryFinePolicy(organization_id=oid, name="Daily", overdue_fine=Decimal("0.25"))
    db_session.add(daily)
    db_session.flush()
    standard = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=3, loan_period_unit="weeks",
                                 max_renewals=2, fine_policy_id=daily.fine_policy_id, holds_allowed=True)
    db_session.add(standard)
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=standard.loan_policy_id))

    def title(name):
        record = BibRecord(organization_id=oid, title=name)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id, call_number="QH1")
        db_session.add(holding)
        db_session.flush()
        return record, holding

    guide, guide_h = title("Field guide")
    atlas, atlas_h = title("Atlas")
    copies = NS(
        g1=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-1"),
        g2=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-2"),
        a1=BibItem(organization_id=oid, holding_id=atlas_h.holding_id, barcode="A-1", not_for_loan=True),
    )
    db_session.add_all(vars(copies).values())
    people = NS(
        ada=LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                          email="ada@example.com", phone="555-0101", address="1 High St"),
        ben=LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2"),
        cy=LibraryPatron(organization_id=oid, family_name="Cruz", given_names="Cy", card_number="P-3"),
    )
    db_session.add_all(vars(people).values())
    db_session.flush()
    now = datetime.now(timezone.utc)
    pins.set_pin(people.ada, "2468", now)
    pins.set_pin(people.ben, "1357", now)
    account = LibrarySelfCheckAccount(organization_id=oid, name="Front door", login=library_self_check.new_login(db_session))
    password = library_self_check.set_new_password(account)
    db_session.add(account)
    db_session.commit()

    @contextmanager
    def sessions():
        yield db_session

    server = Sip2Server(Handler(sessions), sign_in_limit=_SignInLimit())
    slug = db_session.query(Organization.slug).filter(Organization.organization_id == oid).scalar()
    return NS(staff=staff, client=client, db=db_session, oid=oid, slug=slug, base=f"/api/organizations/{oid}/library",
              server=server, sessions=sessions, account=account, login=account.login, password=password,
              standard=standard, guide=guide, atlas=atlas, copies=copies, **vars(people))


def _send(lib, text: str, conn: Connection | None = None, seq: str | None = None) -> Answer:
    data = text.encode("utf-8")
    if seq is not None:
        data += f"AY{seq}AZ".encode()
        data += checksum(data).encode()
    out, close = lib.server.respond(conn or lib.conn, data)
    return Answer(out, close)


def _signed_in(lib, address: str = "192.0.2.10") -> Connection:
    conn = Connection(address=address)
    answer = _send(lib, f"9300CN{lib.login}|CO{lib.password}|CPFront|", conn)
    assert answer.fixed == "1", answer.raw
    lib.conn = conn
    return conn


def _set(lib, model, row_id, **values):
    pk = list(model.__table__.primary_key.columns)[0]
    lib.db.query(model).filter(pk == row_id).update(values)
    lib.db.commit()


def _account(lib, **values):
    from app.models import LibrarySelfCheckAccount

    _set(lib, LibrarySelfCheckAccount, lib.account.self_check_account_id, **values)


def _checkout(lib, card, barcode, pin=None, *, renew_policy="N", cancel=False):
    text = f"11{renew_policy}N{DATE}{BLANK_DATE}AOx|AA{card}|AB{barcode}|ACx|"
    if pin is not None:
        text += f"AD{pin}|"
    if cancel:
        text += "BIY|"
    return _send(lib, text)


def _checkin(lib, barcode):
    return _send(lib, f"09N{DATE}{DATE}APDesk|AOx|AB{barcode}|ACx|")


def _info(lib, card, pin=None, summary=" " * 10):
    text = f"63001{DATE}{summary}AOx|AA{card}|"
    if pin is not None:
        text += f"AD{pin}|"
    return _send(lib, text)


def _loan(lib, copy):
    from app.models import LibraryLoan

    lib.db.expire_all()
    return lib.db.query(LibraryLoan).filter(LibraryLoan.item_id == copy.item_id).order_by(LibraryLoan.loaned_at.desc()).first()


def _desk(lib, method, path, body=None, status=200):
    if method == "get":
        r = lib.staff.get(f"{lib.base}{path}")
    else:
        r = getattr(lib.staff, method)(f"{lib.base}{path}", data=json.dumps(body or {}),
                                       content_type="application/json")
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


# =============================================================================
# Signing in
# =============================================================================


class TestSigningIn:
    def test_with_the_accounts_login_and_password(self, lib):
        from app.models import LibrarySelfCheckAccount

        _signed_in(lib)
        account = lib.db.query(LibrarySelfCheckAccount).one()
        assert account.last_signed_in_from == "192.0.2.10" and account.last_signed_in_at is not None

    def test_the_login_in_any_case(self, lib):
        conn = Connection(address="192.0.2.10")
        assert _send(lib, f"9300CN{lib.login.upper()}|CO{lib.password}|", conn).fixed == "1"

    def test_wrong_passwords_and_unknown_logins_are_one_answer_then_the_end(self, lib):
        conn = Connection(address="192.0.2.10")
        first = _send(lib, f"9300CN{lib.login}|COwrong|", conn)
        second = _send(lib, "9300CNscnobody0000|COwrong|", conn)
        third = _send(lib, f"9300CN{lib.login}|CO{lib.password}x|", conn)
        assert [a.fixed for a in (first, second, third)] == ["0", "0", "0"]
        assert (first.close, second.close, third.close) == (False, False, True)
        assert conn.account_id is None

    def test_too_many_failures_from_one_address_stop_being_checked(self, lib):
        for _ in range(10):
            _send(lib, f"9300CN{lib.login}|COwrong|", Connection(address="198.51.100.7"))
        answer = _send(lib, f"9300CN{lib.login}|CO{lib.password}|", Connection(address="198.51.100.7"))
        assert (answer.fixed, answer.close) == ("0", True)
        # Another address is unaffected.
        assert _send(lib, f"9300CN{lib.login}|CO{lib.password}|", Connection(address="192.0.2.10")).fixed == "1"

    def test_only_from_its_networks(self, lib):
        _account(lib, allowed_networks=["192.0.2.0/24", "2001:db8::/32"])
        assert _send(lib, f"9300CN{lib.login}|CO{lib.password}|", Connection(address="203.0.113.5")).fixed == "0"
        assert _send(lib, f"9300CN{lib.login}|CO{lib.password}|", Connection(address="192.0.2.77")).fixed == "1"
        assert _send(lib, f"9300CN{lib.login}|CO{lib.password}|", Connection(address="2001:db8::5")).fixed == "1"
        assert _send(lib, f"9300CN{lib.login}|CO{lib.password}|", Connection(address="::ffff:192.0.2.9")).fixed == "1"

    def test_not_while_out_of_use_or_without_library(self, lib):
        _account(lib, is_active=False)
        assert _send(lib, f"9300CN{lib.login}|CO{lib.password}|", Connection(address="192.0.2.10")).fixed == "0"
        _account(lib, is_active=True)
        conn = _signed_in(lib)
        enable_app(lib.db, lib.oid, "library", enabled=False)
        lib.db.commit()
        # Signed in already: its next message ends the connection.
        answer = _send(lib, "9900302.00", conn)
        assert (answer.raw, answer.close) == (None, True)
        assert _send(lib, f"9300CN{lib.login}|CO{lib.password}|", Connection(address="192.0.2.10")).fixed == "0"

    def test_before_signing_in_only_the_status(self, lib):
        conn = Connection(address="192.0.2.10")
        status = _send(lib, "9900302.00", conn)
        assert status.code == "98" and status.fixed[:6] == "YNNNNN"
        assert status.get("BX") == "NNNNYYYNNNNNNNNN" and status.get("AF") == "Sign in first."
        answer = _send(lib, f"63001{DATE}{' ' * 10}AOx|AAP-1|AD2468|", conn)
        assert (answer.raw, answer.close) == (None, True)


# =============================================================================
# Status
# =============================================================================


class TestStatus:
    def test_what_the_account_may_do(self, lib):
        _signed_in(lib)
        status = _send(lib, "9900302.00")
        assert status.fixed[:6] == "YYYYNN" and status.fixed[-4:] == "2.00"
        assert status.get("AO") == lib.slug and status.get("AN") == "Front door"
        assert status.get("BX") == "YYYYYYYYYNYNNNYY"
        _account(lib, may_lend=False, may_take_payments=True, institution_id="Main Library")
        status = _send(lib, "9900302.00")
        assert status.fixed[:6] == "YYNNNN"
        assert status.get("BX") == "YNYNYYYYYYYNNNNN" and status.get("AO") == "Main Library"

    def test_the_marc_organization_code_names_the_library(self, lib):
        from app.models import LibrarySettings

        _set(lib, LibrarySettings, lib.oid, marc_org_code="XxLib")
        _signed_in(lib)
        assert _send(lib, "9900302.00").get("AO") == "XxLib"


# =============================================================================
# Patrons
# =============================================================================


class TestPatrons:
    def test_with_the_right_pin_everything_they_have(self, lib):
        _signed_in(lib)
        from app.models import LibraryLoan

        _checkout(lib, "P-1", "G-1", "2468")
        due = datetime.now(timezone.utc) - timedelta(days=2)
        _set(lib, LibraryLoan, _loan(lib, lib.copies.g1).loan_id, due_at=due, loaned_at=due - timedelta(weeks=3))
        info = _info(lib, "P-1", "2468", summary="  Y       ")
        assert info.code == "64"
        assert info.fixed[35:] == "0000" "0001" "0001" "0000" "0000" "0000"
        assert (info.get("AE"), info.get("BL"), info.get("CQ")) == ("Ada Okafor", "Y", "Y")
        assert info.all("AU") == ["G-1"] and info.get("AT") is None
        assert (info.get("BH"), info.get("BV"), info.get("CC")) == ("USD", "0.00", "5.00")
        assert info.get("BE") is None and info.get("BD") is None
        overdue = _info(lib, "P-1", "2468", summary=" Y        ")
        assert overdue.all("AT") == ["G-1"]

    def test_a_wrong_pin_tells_nothing_and_counts(self, lib):
        _signed_in(lib)
        info = _info(lib, "P-1", "0000", summary="  Y       ")
        assert (info.get("BL"), info.get("CQ"), info.get("AE")) == ("Y", "N", "")
        assert info.fixed[35:] == "0" * 24 and info.get("AU") is None and info.get("BV") is None
        assert info.get("AF") == "That PIN isn't right. Please try again, or ask at the desk."
        lib.db.expire_all()
        assert lib.db.get(type(lib.ada), lib.ada.patron_id).pin_failures == 1

    def test_no_pin_given(self, lib):
        _signed_in(lib)
        info = _info(lib, "P-1")
        assert (info.get("CQ"), info.get("AE"), info.get("AF")) == ("N", "", "Please enter your PIN.")

    def test_an_unknown_card(self, lib):
        _signed_in(lib)
        info = _info(lib, "NOBODY", "2468")
        assert (info.get("BL"), info.get("CQ")) == ("N", "N")
        assert info.get("AF") == "This card isn't known here. Please ask at the desk."

    def test_where_no_pin_is_required(self, lib):
        _account(lib, requires_pin=False)
        _signed_in(lib)
        info = _info(lib, "P-3")
        assert (info.get("AE"), info.get("CQ")) == ("Cy Cruz", "N")
        # A proxy server checking a PIN still learns whether it is right.
        assert _info(lib, "P-1", "2468").get("CQ") == "Y"
        assert _info(lib, "P-1", "0000").get("CQ") == "N"

    def test_contact_details_only_where_shared(self, lib):
        _account(lib, shares_contact=True)
        _signed_in(lib)
        info = _info(lib, "P-1", "2468")
        assert (info.get("BD"), info.get("BE"), info.get("BF")) == ("1 High St", "ada@example.com", "555-0101")

    def test_a_block_says_the_librarys_message_never_its_reason(self, lib):
        from app.models import LibraryPatronBlock

        lib.db.add(LibraryPatronBlock(organization_id=lib.oid, patron_id=lib.ada.patron_id,
                                      reason="Tore a map", message="Please see the librarian"))
        lib.db.commit()
        _signed_in(lib)
        status = _send(lib, f"23001{DATE}AOx|AAP-1|AD2468|")
        assert status.code == "24" and status.fixed[:14] == "YY Y          "
        assert status.get("AF") == "You can't borrow. Please see the librarian"
        assert "Tore a map" not in status.raw.decode()

    def test_owing_the_limit(self, lib):
        from app.services import library_fines

        library_fines.add_charge(lib.db, lib.oid, lib.ada, amount=Decimal("6.00"), description="Lost card",
                                 item=None, user_id=None, now=datetime.now(timezone.utc))
        lib.db.commit()
        _signed_in(lib)
        status = _send(lib, f"23001{DATE}AOx|AAP-1|AD2468|")
        assert status.fixed[:14] == "YY Y      Y   " and status.get("BV") == "6.00"
        assert status.get("AF") == "You owe the library $6.00. Please pay at the library before you borrow."

    def test_ending_the_session(self, lib):
        _signed_in(lib)
        answer = _send(lib, f"35{DATE}AOx|AAP-1|")
        assert answer.code == "36" and answer.fixed[0] == "Y"


# =============================================================================
# Lending and renewing
# =============================================================================


class TestLending:
    def test_a_loan_due_by_the_rules_naming_the_machine(self, lib):
        _signed_in(lib)
        answer = _checkout(lib, "P-1", "G-1", "2468")
        assert answer.code == "12" and answer.fixed[:4] == "1NUY", answer.raw
        loan = _loan(lib, lib.copies.g1)
        assert answer.get("AH") == sip_datetime(loan.due_at, ZONE)
        assert (answer.get("AJ"), answer.get("AA"), answer.get("AB")) == ("Field guide", "P-1", "G-1")
        assert answer.get("CK") == "001" and answer.get("AF").startswith("Due back ")
        assert loan.lent_at_self_check_id == lib.account.self_check_account_id and loan.loaned_by_id is None
        listed = _desk(lib, "get", f"/loans/{loan.loan_id}")
        assert (listed["lent_at_self_check"], listed["loaned_by"]) == ("Front door", None)

    def test_the_pin_is_needed(self, lib):
        _signed_in(lib)
        assert _checkout(lib, "P-1", "G-1").get("AF") == "Please enter your PIN."
        refused = _checkout(lib, "P-1", "G-1", "0000")
        assert refused.fixed[:4] == "0NUN" and refused.get("AF").startswith("That PIN isn't right")
        assert _loan(lib, lib.copies.g1) is None

    def test_wrong_pins_lock_it(self, lib):
        _signed_in(lib)
        for _ in range(pins.MAX_FAILURES):
            _checkout(lib, "P-1", "G-1", "0000")
        locked = _checkout(lib, "P-1", "G-1", "2468")
        assert locked.get("AF") == "Too many wrong PINs. Try again in 15 minutes, or ask at the desk."

    def test_in_the_patrons_words(self, lib):
        from app.models import LibraryHold

        _signed_in(lib)
        library_use = _checkout(lib, "P-1", "A-1", "2468")
        assert library_use.get("AF") == "This item can't be borrowed. Please ask at the desk."
        assert _checkout(lib, "P-1", "NOPE", "2468").get("AF") == "This item isn't known here. Please take it to the desk."
        _checkout(lib, "P-2", "G-1", "1357")
        taken = _checkout(lib, "P-1", "G-1", "2468")
        assert taken.get("AF") == "This item is on loan already. Please take it to the desk."
        _checkin(lib, "G-1")
        # On the hold shelf for Ben: Ada isn't told whose.
        _desk(lib, "post", "/holds", {"card_number": "P-2", "bib_record_id": str(lib.guide.bib_record_id)}, 201)
        _desk(lib, "post", "/holds/put-aside", {"barcode": "G-2"}, 200)
        held = _checkout(lib, "P-1", "G-2", "2468")
        assert held.get("AF") == "This item is being kept for someone else. Please take it to the desk."
        assert "Lund" not in held.raw.decode() and "Ben" not in held.raw.decode()
        # Ben collects it.
        assert _checkout(lib, "P-2", "G-2", "1357").fixed[0] == "1"
        lib.db.expire_all()
        assert lib.db.query(LibraryHold).one().status == "fulfilled"

    def test_the_policys_name_is_never_said(self, lib):
        from app.models import LibraryLoanPolicy

        _set(lib, LibraryLoanPolicy, lib.standard.loan_policy_id, max_loans=1)
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        refused = _checkout(lib, "P-1", "G-2", "2468")
        assert refused.get("AF") == "You have 1 item like this on loan already, as many as the library lends at once."
        assert "Standard" not in refused.raw.decode()

    def test_the_same_item_again_renews_it_when_asked(self, lib):
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        assert _checkout(lib, "P-1", "G-1", "2468").get("AF") == "You have this item already."
        renewed = _checkout(lib, "P-1", "G-1", "2468", renew_policy="Y")
        assert renewed.fixed[:2] == "1Y" and renewed.get("AF").startswith("Renewed. Due back")
        assert _loan(lib, lib.copies.g1).renewals == 1
        from app.models import LibraryLoanRenewal

        assert [r.via for r in lib.db.query(LibraryLoanRenewal).all()] == ["self_check"]

    def test_a_cancelled_checkout_goes_straight_back(self, lib):
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        cancelled = _checkout(lib, "P-1", "G-1", "2468", cancel=True)
        assert cancelled.fixed[:4] == "1NUN" and cancelled.get("AF") == "The loan is cancelled."
        loan = _loan(lib, lib.copies.g1)
        assert loan.returned_at is not None and loan.returned_at_self_check_id == lib.account.self_check_account_id
        lib.db.refresh(lib.copies.g1)
        assert lib.copies.g1.status == "available"
        assert _checkout(lib, "P-1", "G-2", "2468", cancel=True).get("AF").startswith("There is no loan")

    def test_not_by_a_machine_that_doesnt_lend(self, lib):
        _account(lib, may_lend=False)
        _signed_in(lib)
        assert _checkout(lib, "P-1", "G-1", "2468").get("AF") == "This machine doesn't lend. Please ask at the desk."
        assert _send(lib, f"29NN{DATE}{BLANK_DATE}AOx|AAP-1|AD2468|ABG-1|").fixed[0] == "0"
        assert _send(lib, f"65{DATE}AOx|AAP-1|AD2468|").fixed[0] == "0"

    def test_renewing(self, lib):
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        renewed = _send(lib, f"29NN{DATE}{BLANK_DATE}AOx|AAP-1|AD2468|ABG-1|")
        assert renewed.code == "30" and renewed.fixed[:2] == "1Y"
        loan = _loan(lib, lib.copies.g1)
        assert renewed.get("AH") == sip_datetime(loan.due_at, ZONE)
        # Recorded as renewed at this machine (counted in the statistics).
        from app.models import LibraryLoanRenewal

        renewal = lib.db.query(LibraryLoanRenewal).filter(LibraryLoanRenewal.loan_id == loan.loan_id).one()
        assert (renewal.via, renewal.self_check_account_id, renewal.renewed_by_id, renewal.due_after) == (
            "self_check", lib.account.self_check_account_id, None, loan.due_at,
        )
        not_theirs = _send(lib, f"29NN{DATE}{BLANK_DATE}AOx|AAP-2|AD1357|ABG-1|")
        assert not_theirs.get("AF") == "You don't have this item on loan."

    def test_renewing_all_says_which_couldnt_be(self, lib):
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        _desk(lib, "post", "/loans", {"card_number": "P-1", "barcode": "G-2"}, 201)
        # Ben waits for the title, so neither copy can be renewed.
        _desk(lib, "post", "/holds", {"card_number": "P-2", "bib_record_id": str(lib.guide.bib_record_id)}, 201)
        answer = _send(lib, f"65{DATE}AOx|AAP-1|AD2468|")
        assert answer.code == "66" and answer.fixed[:9] == "100000002"
        assert sorted(answer.all("BN")) == ["G-1", "G-2"] and answer.all("BM") == []
        assert answer.get("AF") == "Renewed 0; 2 couldn't be. Someone else is waiting for this title, so it can't be renewed."


# =============================================================================
# Taking back
# =============================================================================


class TestReturns:
    def test_a_return_naming_the_machine(self, lib):
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        answer = _checkin(lib, "G-1")
        assert answer.code == "10" and answer.fixed[:4] == "1YUN", answer.raw
        assert (answer.get("AJ"), answer.get("CS"), answer.get("AF")) == ("Field guide", "QH1", "Thank you.")
        loan = _loan(lib, lib.copies.g1)
        assert loan.returned_at is not None and loan.returned_at_self_check_id == lib.account.self_check_account_id
        assert (loan.lent_via, loan.returned_via) == ("self_check", "self_check")
        assert _desk(lib, "get", f"/loans/{loan.loan_id}")["returned_at_self_check"] == "Front door"

    def test_late_it_is_fined(self, lib):
        from app.models import LibraryLoan

        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        loan = _loan(lib, lib.copies.g1)
        due = datetime.now(timezone.utc) - timedelta(days=4, hours=1)
        _set(lib, LibraryLoan, loan.loan_id, due_at=due, loaned_at=due - timedelta(weeks=3))
        answer = _checkin(lib, "G-1")
        assert answer.fixed[0] == "1"
        assert re.fullmatch(r"Thank you\. A fine of \$\d\.\d\d was charged: \d days overdue\.", answer.get("AF"))

    def test_wanted_by_a_hold_it_is_set_aside(self, lib):
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        _desk(lib, "post", "/holds", {"card_number": "P-2", "item_id": str(lib.copies.g1.item_id)}, 201)
        answer = _checkin(lib, "G-1")
        assert answer.fixed[:4] == "1YUY" and answer.get("CV") == "01"
        assert answer.get("AF") == "Thank you. Please leave this item at the desk: someone is waiting for it."
        assert "Lund" not in answer.raw.decode()

    def test_an_item_not_on_loan(self, lib):
        _signed_in(lib)
        answer = _checkin(lib, "G-2")
        assert answer.fixed[:4] == "0YUY" and answer.get("CV") == "99"
        assert answer.get("AF") == "This item wasn't on loan. Please leave it at the desk."
        assert _checkin(lib, "NOPE").get("AF") == "This item isn't known here. Please take it to the desk."

    def test_not_by_a_machine_that_doesnt_take_returns(self, lib):
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        _account(lib, may_take_returns=False)
        assert _checkin(lib, "G-1").get("AF") == "This machine doesn't take returns. Please take items to the desk."
        assert _loan(lib, lib.copies.g1).returned_at is None


# =============================================================================
# Items
# =============================================================================


class TestItems:
    def test_on_the_shelf_and_on_loan_never_to_whom(self, lib):
        _signed_in(lib)
        shelf = _send(lib, f"17{DATE}AOx|ABG-1|")
        assert shelf.code == "18" and shelf.fixed[:6] == "030001"
        assert (shelf.get("AJ"), shelf.get("AH"), shelf.get("CF")) == ("Field guide", None, None)
        _checkout(lib, "P-1", "G-1", "2468")
        _desk(lib, "post", "/holds", {"card_number": "P-2", "bib_record_id": str(lib.guide.bib_record_id)}, 201)
        out = _send(lib, f"17{DATE}AOx|ABG-1|")
        assert out.fixed[:2] == "04" and out.get("AH") == sip_datetime(_loan(lib, lib.copies.g1).due_at, ZONE)
        assert out.get("CF") == "0001"
        assert "P-1" not in out.raw.decode() and "Okafor" not in out.raw.decode()

    def test_an_unknown_item(self, lib):
        _signed_in(lib)
        answer = _send(lib, f"17{DATE}AOx|ABNOPE|")
        assert answer.fixed[:2] == "01" and answer.get("AF") == "This item isn't known here. Please take it to the desk."

    def test_what_isnt_offered(self, lib):
        _signed_in(lib)
        hold = _send(lib, f"15+{DATE}AOx|AAP-1|ABG-1|")
        assert hold.code == "16" and hold.fixed[0] == "0"
        assert _send(lib, f"19{DATE}AOx|ABG-1|").fixed[0] == "0"
        enable = _send(lib, f"25{DATE}AOx|AAP-1|AD2468|")
        assert enable.code == "26" and enable.get("BL") == "Y"


# =============================================================================
# Blocking a card
# =============================================================================


class TestBlocking:
    def test_a_card_kept_blocks_the_patron(self, lib):
        from app.models import LibraryPatronBlock

        _signed_in(lib)
        answer = _send(lib, f"01Y{DATE}AOx|ALCard damaged|AAP-1|")
        assert answer.code == "24" and answer.fixed[:14] == "YY Y          "
        block = lib.db.query(LibraryPatronBlock).one()
        assert block.reason == "Front door kept the card: Card damaged"
        assert block.message == "Please see the library staff about your card."
        assert _checkout(lib, "P-1", "G-1", "2468").get("AF") == \
            "You can't borrow. Please see the library staff about your card."

    def test_only_by_a_machine_that_lends(self, lib):
        from app.models import LibraryPatronBlock

        _account(lib, may_lend=False)
        _signed_in(lib)
        _send(lib, f"01Y{DATE}AOx|AAP-1|")
        assert lib.db.query(LibraryPatronBlock).count() == 0


# =============================================================================
# Payments
# =============================================================================


class TestPayments:
    def _owe(self, lib, *amounts):
        from app.services import library_fines

        now = datetime.now(timezone.utc)
        charges = []
        for i, amount in enumerate(amounts):
            charges.append(library_fines.add_charge(
                lib.db, lib.oid, lib.ada, amount=Decimal(amount), description=f"Charge {i}",
                item=None, user_id=None, now=now + timedelta(seconds=i),
            ))
        lib.db.commit()
        return charges

    def _pay(self, lib, amount, *, pin="2468", payment_type="01", currency="USD", fee=None, transaction="T-9"):
        text = f"37{DATE}01{payment_type}{currency}BV{amount}|AOx|AAP-1|AD{pin}|BK{transaction}|"
        if fee:
            text += f"CG{fee}|"
        return _send(lib, text)

    def test_only_by_a_machine_that_takes_payments(self, lib):
        self._owe(lib, "2.00")
        _signed_in(lib)
        answer = self._pay(lib, "1.00")
        assert answer.code == "38" and answer.fixed[0] == "N"
        assert answer.get("AF") == "This machine doesn't take payments. Please pay at the desk."

    def test_oldest_first_recorded_as_at_the_machine(self, lib):
        from app.models import LibraryChargeAction

        first, second = self._owe(lib, "2.00", "3.00")
        _account(lib, may_take_payments=True)
        _signed_in(lib)
        answer = self._pay(lib, "2.50")
        assert answer.fixed[0] == "Y" and answer.get("BK") == "T-9"
        assert answer.get("AF") == "Thank you. You now owe $2.50."
        actions = lib.db.query(LibraryChargeAction).order_by(LibraryChargeAction.amount.desc()).all()
        assert [(a.charge_id, a.amount, a.method, a.reference, a.note, a.created_by_id) for a in actions] == [
            (first.charge_id, Decimal("2.00"), "card", "T-9", "Paid at Front door", None),
            (second.charge_id, Decimal("0.50"), "card", "T-9", "Paid at Front door", None),
        ]

    def test_one_charge_cash_and_all_of_it(self, lib):
        first, second = self._owe(lib, "2.00", "3.00")
        _account(lib, may_take_payments=True)
        _signed_in(lib)
        answer = self._pay(lib, "3.00", payment_type="00", fee=second.charge_id)
        assert answer.fixed[0] == "Y" and answer.get("AF") == "Thank you. You now owe $2.00."

    def test_refusals(self, lib):
        self._owe(lib, "2.00")
        _account(lib, may_take_payments=True)
        _signed_in(lib)
        assert self._pay(lib, "5.00").get("AF") == "That's more than is owed on that charge ($2.00)."
        assert self._pay(lib, "1.00", currency="EUR").get("AF") == "Payments here are in USD."
        assert self._pay(lib, "lots").get("AF") == "The amount couldn't be read. Please ask at the desk."
        # Decimal reads these; none is an amount. Answered, and the
        # connection stays open.
        for not_an_amount in ("NaN", "sNaN", "Infinity", "-Infinity", "1e999999"):
            answer = self._pay(lib, not_an_amount)
            assert (answer.code, answer.fixed[0], answer.close) == ("38", "N", False), not_an_amount
            assert answer.get("AF") == "The amount couldn't be read. Please ask at the desk.", not_an_amount
        assert self._pay(lib, "1e20").get("AF") == "That's more than is owed on that charge ($2.00)."
        assert self._pay(lib, "1.00", pin="0000").get("AF").startswith("That PIN isn't right")
        assert self._pay(lib, "1.00", fee="not-a-charge").get("AF") == "That charge isn't known here. Please ask at the desk."
        assert self._pay(lib, "1.00", fee=str(uuid.uuid4())).fixed[0] == "N"


# =============================================================================
# The wire
# =============================================================================


class TestTheWire:
    def test_error_detection_is_answered_in_kind(self, lib):
        conn = Connection(address="192.0.2.10")
        login = _send(lib, f"9300CN{lib.login}|CO{lib.password}|", conn, seq="2")
        assert (login.fixed, login.sequence) == ("1", "2")
        status = _send(lib, "9900302.00", conn, seq="3")
        assert status.sequence == "3"
        assert _send(lib, "9900302.00", conn).sequence is None

    def test_a_garbled_message_is_asked_for_again(self, lib):
        conn = _signed_in(lib)
        answer = Answer(*lib.server.respond(conn, b"9900302.00AY1AZFCA6"))
        assert answer.code == "96" and not answer.close

    def test_the_last_answer_again(self, lib):
        conn = _signed_in(lib)
        status = _send(lib, "9900302.00", conn)
        again = _send(lib, "97", conn)
        assert again.raw == status.raw

    def test_what_isnt_sip2_ends_the_connection(self, lib):
        conn = _signed_in(lib)
        answer = Answer(*lib.server.respond(conn, b"GET / HTTP/1.1"))
        assert (answer.raw, answer.close) == (None, True)

    def test_the_accounts_character_set(self, lib):
        from app.models import BibRecord

        _set(lib, BibRecord, lib.guide.bib_record_id, title="Guide des forêts")
        _account(lib, encoding="cp850")
        conn = _signed_in(lib)
        data, _ = lib.server.respond(conn, b"17" + f"{DATE}AOx|ABG-1|".encode("cp850"))
        assert "AJGuide des forêts|".encode("cp850") in data

    def test_over_a_real_connection(self, lib):
        server = Sip2Server(Handler(lib.sessions), idle_seconds=2)
        loop = asyncio.new_event_loop()
        ready = threading.Event()
        state = {}

        def run():
            asyncio.set_event_loop(loop)
            state["server"] = loop.run_until_complete(server.start("127.0.0.1", 0))
            state["port"] = state["server"].sockets[0].getsockname()[1]
            ready.set()
            loop.run_forever()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        assert ready.wait(5)

        def read(sock) -> bytes:
            data = b""
            while not data.endswith(b"\r"):
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            return data

        try:
            with socket.create_connection(("127.0.0.1", state["port"]), timeout=5) as sock:
                sock.sendall(f"9300CN{lib.login}|CO{lib.password}|CPFront|\r\n".encode())
                assert read(sock) == b"941\r"
                sock.sendall(b"9900302.00AY1AZFCA5\r")
                status = Answer(read(sock), False)
                assert status.code == "98" and status.sequence == "1"
                sock.sendall(f"11NN{DATE}{BLANK_DATE}AOx|AAP-1|ABG-1|AD2468|\r".encode())
                assert Answer(read(sock), False).fixed[0] == "1"
            # A connection left quiet is closed.
            with socket.create_connection(("127.0.0.1", state["port"]), timeout=5) as sock:
                started = time.monotonic()
                assert sock.recv(10) == b""
                assert time.monotonic() - started < 4.5
            # So is one sending a message too long.
            with socket.create_connection(("127.0.0.1", state["port"]), timeout=5) as sock:
                sock.sendall(b"9" * 5000)
                assert sock.recv(10) == b""
        finally:
            loop.call_soon_threadsafe(state["server"].close)
            loop.call_soon_threadsafe(loop.stop)
            thread.join(5)
        assert _loan(lib, lib.copies.g1).lent_at_self_check_id == lib.account.self_check_account_id


# =============================================================================
# Accounts
# =============================================================================


class TestAccounts:
    def test_adding_one_shows_its_password_once(self, lib):
        from app.models import LibrarySelfCheckAccount

        made = _desk(lib, "post", "/self-check", {
            "name": "Payment kiosk", "may_lend": False, "may_take_returns": False, "may_take_payments": True,
            "allowed_networks": ["192.0.2.7", " 198.51.100.0/24 ", ""], "encoding": "cp850",
        }, 201)
        assert re.fullmatch(r"sc[a-z0-9]{10}", made["login"]) and re.fullmatch(r"[A-Za-z0-9]{24}", made["password"])
        assert made["allowed_networks"] == ["192.0.2.7/32", "198.51.100.0/24"]
        assert (made["may_lend"], made["may_take_payments"], made["requires_pin"], made["shares_contact"]) == \
            (False, True, True, False)
        assert made["institution_sent"] == lib.slug
        listed = _desk(lib, "get", "/self-check")
        assert [a["name"] for a in listed["items"]] == ["Front door", "Payment kiosk"]
        assert "password" not in json.dumps(listed) and "$2b$" not in json.dumps(listed)
        assert listed["server"] == {"address": None, "port": 6001, "tls": False}
        stored = lib.db.query(LibrarySelfCheckAccount).filter(
            LibrarySelfCheckAccount.login == made["login"]).one()
        assert made["password"] not in stored.password_hash
        conn = Connection(address="192.0.2.7")
        assert _send(lib, f"9300CN{made['login']}|CO{made['password']}|", conn).fixed == "1"

    def test_names_and_networks_are_checked(self, lib):
        r = lib.staff.post(f"{lib.base}/self-check", data=json.dumps({"name": "front DOOR"}),
                           content_type="application/json")
        assert r.status_code == 409
        r = lib.staff.post(f"{lib.base}/self-check", data=json.dumps({"name": "Kiosk", "allowed_networks": ["lobby"]}),
                           content_type="application/json")
        assert r.status_code == 422 and "“lobby” is not an address or a network" in json.dumps(r.get_json(), ensure_ascii=False)
        r = lib.staff.post(f"{lib.base}/self-check", data=json.dumps({"name": "Kiosk", "institution_id": "A|B"}),
                           content_type="application/json")
        assert r.status_code == 422

    def test_a_new_password_replaces_the_old(self, lib):
        account_id = lib.account.self_check_account_id
        fresh = _desk(lib, "post", f"/self-check/{account_id}/password")
        assert fresh["login"] == lib.login and fresh["password"] != lib.password
        assert _send(lib, f"9300CN{lib.login}|CO{lib.password}|", Connection(address="192.0.2.10")).fixed == "0"
        assert _send(lib, f"9300CN{lib.login}|CO{fresh['password']}|", Connection(address="192.0.2.10")).fixed == "1"

    def test_changing_and_taking_out_of_use(self, lib):
        account_id = lib.account.self_check_account_id
        conn = _signed_in(lib)
        changed = _desk(lib, "patch", f"/self-check/{account_id}", {"name": "Lobby", "is_active": False,
                                                                     "institution_id": "Main"})
        assert (changed["name"], changed["is_active"], changed["institution_sent"]) == ("Lobby", False, "Main")
        answer = _send(lib, "9900302.00", conn)
        assert (answer.raw, answer.close) == (None, True)
        r = lib.staff.patch(f"{lib.base}/self-check/{account_id}", data=json.dumps({"may_lend": None}),
                            content_type="application/json")
        assert r.status_code == 422

    def test_removing_one_keeps_its_loans(self, lib):
        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        _desk(lib, "delete", f"/self-check/{lib.account.self_check_account_id}")
        loan = _loan(lib, lib.copies.g1)
        assert loan is not None and loan.lent_at_self_check_id is None and loan.returned_at is None

    def test_another_librarys_account(self, lib, db_session):
        from app.models import LibrarySelfCheckAccount, Organization

        other = Organization(name="Elsewhere", slug="elsewhere-sip", status="active", is_demo=False)
        db_session.add(other)
        db_session.flush()
        theirs = LibrarySelfCheckAccount(organization_id=other.organization_id, name="Theirs",
                                         login=library_self_check.new_login(db_session), password_hash="x")
        db_session.add(theirs)
        db_session.commit()
        assert lib.staff.delete(f"{lib.base}/self-check/{theirs.self_check_account_id}").status_code == 404
        assert [a["name"] for a in _desk(lib, "get", "/self-check")["items"]] == ["Front door"]

    def test_changes_are_in_the_history_without_the_password(self, lib):
        from app.models import EntityAuditEvent

        account_id = lib.account.self_check_account_id
        _desk(lib, "patch", f"/self-check/{account_id}", {"may_take_payments": True})
        _desk(lib, "post", f"/self-check/{account_id}/password")
        lib.db.expire_all()
        events = lib.db.query(EntityAuditEvent).filter(
            EntityAuditEvent.entity_type == "library_self_check_account", EntityAuditEvent.entity_id == account_id,
        ).all()
        summaries = {e.summary for e in events if e.change_type == "updated"}
        assert {"Updated may_take_payments", "Updated password"} <= summaries
        stored = json.dumps([[d.old_value, d.new_value] for e in events for d in e.field_diffs], default=str)
        assert "$2b$" not in stored

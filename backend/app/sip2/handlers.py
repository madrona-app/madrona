"""What the SIP2 server answers each message with (app/sip2/server.py reads
and writes the connection; app/sip2/protocol.py the wire format).

A machine signs in first (93) with its self-check account's login and
password (services/library_self_check.py); until it has, it may only ask
for the server's status (99) and for the last answer again (97), and
anything else ends the connection. Then every message is about that
account's library, and does only what the account may do:

  23 patron status, 63 patron information, 35 end session      always
  11 check out, 29 renew, 65 renew all, 01 block patron         may_lend
  09 check in                                                  may_take_returns
  37 fee paid                                                  may_take_payments
  17 item information, 99 status, 97 resend                    always
  15 hold, 19 item status update, 25 patron enable             not offered

The patron is found by their card number (AA). Where the account requires a
PIN (``requires_pin``), lending, renewing and payments need the patron's
PIN (AD) and the patron's details are told only with it; wrong PINs count
towards locking it, as in the catalog (services/library_patron_pins.py).
Contact details go only to an account that ``shares_contact``.

An account another organization runs (``recipient_id``) is told nothing of
a patron who hasn't consented to their data going to it, not even that the
card is valid: it is answered as for an unknown card, and can't act for
them. Messages about a patron who has are logged as disclosures, by the
day (services/library_sharing.py).

Everything follows the desk's rules (services/library_desk.py,
services/library_loans.py, services/library_fines.py), said to the patron in
their own words (AF, the screen message): never another patron's name, a
policy's, or a block's staff reason. Item information never says who has a
copy. A copy declared lost that is checked in has been found, and its
charges refunded as the policy says (services/library_lost.py); money owed
back is given back at the desk.

Each message is its own transaction on the owner connection (BYPASSRLS),
like the rest of the public surface, so every query is scoped to the
account's organization here.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import (
    BibHolding,
    BibItem,
    LibraryCharge,
    LibraryHold,
    LibraryLoan,
    LibraryPatron,
    LibraryPatronBlock,
    LibrarySelfCheckAccount,
    Organization,
)
from app.services import (
    library_desk,
    library_fines,
    library_holdings,
    library_loans,
    library_patron_pins,
    library_patrons,
    library_self_check,
    library_sharing,
    library_time,
)
from app.services.discovery_service import public_app_on
from app.services.library_locations import location_paths
from app.sip2.protocol import Message, Reply, sip_datetime, yes_no

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "2.00"
#: Failed sign-ins on one connection before it is closed.
MAX_FAILED_SIGN_INS = 3
#: How long a failed sign-in waits before its answer.
FAILED_SIGN_IN_DELAY_SECONDS = 1.0
#: A checkout the machine cancels (it couldn't unlock the item) is checked
#: back in if it was made this recently, on this machine.
CANCEL_WITHIN = timedelta(minutes=15)
#: The most items listed in one patron information answer.
MAX_LISTED = 50

_UNKNOWN_CARD = "This card isn't known here. Please ask at the desk."
_UNKNOWN_ITEM = "This item isn't known here. Please take it to the desk."
_WRONG_PIN = "That PIN isn't right. Please try again, or ask at the desk."
_PIN_NEEDED = "Please enter your PIN."

# SIP2 circulation status of a copy (item information, 18).
_CIRCULATION_STATUS = {
    "available": "03",
    "checked_out": "04",
    "in_processing": "06",
    "awaiting_pickup": "08",
    "in_transit": "10",
    "lost": "12",
    "missing": "13",
}
# SIP2 media type of a copy (CK), by its record's type.
_MEDIA_TYPES = {"book": "001", "large_print": "001", "braille": "001", "pamphlet": "001", "serial": "002",
                "audio": "006", "video": "005"}
# Fee paid (37): the payment type, as a payment method.
_PAYMENT_METHODS = {"00": "cash", "01": "card", "02": "card"}


@dataclass
class Connection:
    """One machine's connection: who it signed in as, and what it was told
    last (to send again when it asks)."""

    address: str
    account_id: UUID | None = None
    org_id: UUID | None = None
    encoding: str = "utf-8"
    failed_sign_ins: int = 0
    last_reply: bytes | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class Outcome:
    """What to send, and whether to close the connection after it."""

    reply: Reply | None
    close: bool = False


Sessions = Callable[[], AbstractContextManager[Session]]


class Handler:
    """Answers messages. ``sessions`` gives a database session for one
    message; ``clock`` the time now (the tests stop it)."""

    def __init__(self, sessions: Sessions, clock: Callable[[], datetime] | None = None):
        self.sessions = sessions
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    def handle(self, conn: Connection, message: Message) -> Outcome:
        if message.code == "93":
            return self._login(conn, message)
        if conn.account_id is None:
            if message.code == "99":
                return Outcome(self._status_before_sign_in())
            logger.info("SIP2 %s: message %s before signing in; closing", conn.address, message.code)
            return Outcome(None, close=True)
        handler = {
            "99": self._status,
            "23": self._patron_status,
            "63": self._patron_information,
            "35": self._end_session,
            "11": self._checkout,
            "09": self._checkin,
            "29": self._renew,
            "65": self._renew_all,
            "17": self._item_information,
            "37": self._fee_paid,
            "01": self._block_patron,
            "15": self._hold,
            "19": self._item_status_update,
            "25": self._patron_enable,
        }.get(message.code)
        if handler is None:
            return Outcome(None)
        with self.sessions() as db:
            account = db.query(LibrarySelfCheckAccount).filter(
                LibrarySelfCheckAccount.self_check_account_id == conn.account_id,
            ).first()
            if account is None or not account.is_active or not public_app_on(db, account.organization_id, "library"):
                # Deleted or taken out of use since it signed in, or the
                # library's organization no longer has Library on.
                logger.info("SIP2 %s: account no longer in use; closing", conn.address)
                return Outcome(None, close=True)
            ctx = _Context(db, account, self.clock())
            reply = handler(ctx, message)
            for patron_id in ctx.disclosed:
                library_sharing.log_sip2(db, account, patron_id, message.code, ctx.now)
            db.commit()
            return Outcome(reply)

    # ------------------------------------------------------------------
    # Signing in, and the server's status
    # ------------------------------------------------------------------

    def _login(self, conn: Connection, message: Message) -> Outcome:
        with self.sessions() as db:
            account = library_self_check.sign_in(
                db, message.get("CN"), message.get("CO"), conn.address, self.clock(),
            )
            if account is not None:
                conn.account_id = account.self_check_account_id
                conn.org_id = account.organization_id
                conn.encoding = account.encoding
                conn.failed_sign_ins = 0
                db.commit()
                logger.info("SIP2 %s: signed in as %s", conn.address, account.name)
                return Outcome(Reply("94", "1"))
        conn.account_id = conn.org_id = None
        conn.failed_sign_ins += 1
        logger.info("SIP2 %s: sign-in refused", conn.address)
        time.sleep(FAILED_SIGN_IN_DELAY_SECONDS)
        return Outcome(Reply("94", "0"), close=conn.failed_sign_ins >= MAX_FAILED_SIGN_INS)

    def _status_before_sign_in(self) -> Reply:
        now = self.clock()
        reply = Reply("98", "YNNNNN" + "030003" + sip_datetime(now, timezone.utc) + PROTOCOL_VERSION)
        reply.add("AO", "", always=True)
        reply.add("BX", _supported(None))
        reply.add("AF", "Sign in first.")
        return reply

    def _status(self, ctx: _Context, message: Message) -> Reply:
        account = ctx.account
        fixed = (
            "Y"                                  # on-line
            + yes_no(account.may_take_returns)   # checkin ok
            + yes_no(account.may_lend)           # checkout ok
            + yes_no(account.may_lend)           # ACS renewal policy
            + "N"                                # status update ok
            + "N"                                # off-line ok
            + "030"                              # timeout period
            + "003"                              # retries allowed
            + ctx.date()
            + PROTOCOL_VERSION
        )
        reply = Reply("98", fixed)
        reply.add("AO", ctx.institution(), always=True)
        reply.add("AM", ctx.library_name())
        reply.add("BX", _supported(account))
        reply.add("AN", account.name)
        return reply

    # ------------------------------------------------------------------
    # Patrons
    # ------------------------------------------------------------------

    def _patron_status(self, ctx: _Context, message: Message) -> Reply:
        found = ctx.patron(message)
        reply = Reply("24", found.status_flags() + _language(message) + ctx.date())
        reply.add("AO", ctx.institution(), always=True)
        reply.add("AA", message.get("AA") or "", always=True)
        reply.add("AE", found.name() if found.may_see else "", always=True)
        reply.add("BL", yes_no(found.patron is not None))
        reply.add("CQ", yes_no(found.pin_ok))
        if found.may_see:
            reply.add("BH", ctx.currency())
            reply.add("BV", str(found.owed()))
        reply.add("AF", found.screen_message())
        return reply

    def _patron_information(self, ctx: _Context, message: Message) -> Reply:
        found = ctx.patron(message)
        summary = (message.fixed.get("summary") or "").ljust(10)
        lists = _PatronLists(ctx, found.patron) if found.may_see else _PatronLists.empty()
        fixed = (
            found.status_flags() + _language(message) + ctx.date()
            + f"{len(lists.ready):04d}{len(lists.overdue):04d}{len(lists.loans):04d}"
            + f"{len(lists.charges):04d}{0:04d}{len(lists.waiting):04d}"
        )
        reply = Reply("64", fixed)
        reply.add("AO", ctx.institution(), always=True)
        reply.add("AA", message.get("AA") or "", always=True)
        reply.add("AE", found.name() if found.may_see else "", always=True)
        if found.may_see and found.patron.category is not None and found.patron.category.max_holds is not None:
            reply.add("BZ", f"{found.patron.category.max_holds:04d}")
        reply.add("BL", yes_no(found.patron is not None))
        reply.add("CQ", yes_no(found.pin_ok))
        if found.may_see:
            reply.add("BH", ctx.currency())
            reply.add("BV", str(found.owed()))
            limit = library_fines.terms(ctx.db, ctx.org_id).limit
            if limit is not None:
                reply.add("CC", str(library_fines.money(limit)))
            # The one list the machine asked for (the first Y in the summary).
            wanted = summary.find("Y")
            items = {
                0: ("AS", lists.ready),
                1: ("AT", lists.overdue),
                2: ("AU", lists.loans),
                3: ("AV", lists.charges),
                5: ("CD", lists.waiting),
            }.get(wanted)
            if items is not None:
                tag, values = items
                start, end = _range(message, len(values))
                for value in values[start:end]:
                    reply.add(tag, value)
            if ctx.account.shares_contact:
                reply.add("BD", found.patron.address)
                reply.add("BE", found.patron.email)
                reply.add("BF", found.patron.phone)
        reply.add("AF", found.screen_message())
        return reply

    def _end_session(self, ctx: _Context, message: Message) -> Reply:
        reply = Reply("36", "Y" + ctx.date())
        reply.add("AO", ctx.institution(), always=True)
        reply.add("AA", message.get("AA") or "", always=True)
        reply.add("AF", "Thank you. Goodbye.")
        return reply

    def _block_patron(self, ctx: _Context, message: Message) -> Reply:
        """The machine found something wrong with the card, and may have kept
        it: the patron is blocked until staff see them."""
        found = ctx.patron(message, check_pin=False)
        if ctx.account.may_lend and found.patron is not None:
            said = (message.get("AL") or "").strip()
            kept = "kept the card" if message.flag("card_retained") else "refused the card"
            ctx.db.add(LibraryPatronBlock(
                organization_id=ctx.org_id,
                patron_id=found.patron.patron_id,
                reason=f"{ctx.account.name} {kept}" + (f": {said}" if said else "."),
                message="Please see the library staff about your card.",
                starts_on=ctx.today(),
            ))
            ctx.db.flush()
            ctx.db.refresh(found.patron)
            logger.info("SIP2: %s blocked a patron", ctx.account.name)
        # The machine's own doing: it is told the patron's standing, not who
        # they are.
        found.may_see = found.patron is not None
        reply = Reply("24", found.status_flags() + "000" + ctx.date())
        reply.add("AO", ctx.institution(), always=True)
        reply.add("AA", message.get("AA") or "", always=True)
        reply.add("AE", "", always=True)
        reply.add("BL", yes_no(found.patron is not None))
        return reply

    def _patron_enable(self, ctx: _Context, message: Message) -> Reply:
        """Not offered: a block is lifted by staff. Says the patron's status."""
        found = ctx.patron(message)
        reply = Reply("26", found.status_flags() + _language(message) + ctx.date())
        reply.add("AO", ctx.institution(), always=True)
        reply.add("AA", message.get("AA") or "", always=True)
        reply.add("AE", found.name() if found.may_see else "", always=True)
        reply.add("BL", yes_no(found.patron is not None))
        reply.add("CQ", yes_no(found.pin_ok))
        reply.add("AF", "Please ask at the desk.")
        return reply

    # ------------------------------------------------------------------
    # Lending, renewing, taking back
    # ------------------------------------------------------------------

    def _checkout(self, ctx: _Context, message: Message) -> Reply:
        barcode = message.get("AB") or ""
        reply = _CheckoutReply(ctx, message, barcode)
        if not ctx.account.may_lend:
            return reply.refused("This machine doesn't lend. Please ask at the desk.")
        found = ctx.patron(message)
        if found.patron is None:
            return reply.refused(_UNKNOWN_CARD)
        if not found.may_act:
            return reply.refused(found.pin_problem())
        item = ctx.item(barcode)
        if item is None:
            return reply.refused(_UNKNOWN_ITEM)
        reply.item = item
        open_loan = ctx.open_loan(item, lock=True)
        if message.get("BI", "").upper() == "Y":
            return self._cancel_checkout(ctx, reply, found.patron, open_loan)
        if open_loan is not None:
            if open_loan.patron_id != found.patron.patron_id:
                return reply.refused(library_desk.ON_LOAN_TO_PATRON)
            if not message.flag("sc_renewal_policy"):
                return reply.refused("You have this item already.")
            return self._renew_loan(ctx, reply, open_loan)
        try:
            lent = library_desk.lend(
                ctx.db, ctx.org_id, found.patron, item, user_id=None, now=ctx.now,
                self_check_id=ctx.account.self_check_account_id, to_patron=True,
            )
        except library_loans.LoanRefused as exc:
            return reply.refused(str(exc))
        except IntegrityError:
            ctx.db.rollback()
            return reply.refused(library_desk.ON_LOAN_TO_PATRON)
        logger.info("SIP2: %s lent a copy", ctx.account.name)
        return reply.lent(lent.loan, renewed=False)

    def _cancel_checkout(self, ctx: _Context, reply: _CheckoutReply, patron: LibraryPatron,
                         loan: LibraryLoan | None) -> Reply:
        """The machine couldn't unlock the item after lending it: the loan is
        checked straight back in, if it is this patron's, made here moments
        ago."""
        if (
            loan is None or loan.patron_id != patron.patron_id
            or loan.lent_at_self_check_id != ctx.account.self_check_account_id
            or ctx.now - loan.loaned_at > CANCEL_WITHIN
        ):
            return reply.refused("There is no loan of this item here to cancel. Please ask at the desk.")
        library_desk.take_back(
            ctx.db, ctx.org_id, loan, user_id=None, now=ctx.now, self_check_id=ctx.account.self_check_account_id,
        )
        return reply.cancelled()

    def _renew_loan(self, ctx: _Context, reply: _CheckoutReply | _RenewReply, loan: LibraryLoan) -> Reply:
        try:
            charge = library_loans.renew(
                ctx.db, ctx.org_id, loan, now=ctx.now, today=ctx.today(), zone=ctx.zone(),
                calendar=ctx.calendar(), online=True, self_check_id=ctx.account.self_check_account_id,
            )
        except library_loans.LoanRefused as exc:
            return reply.refused(str(exc))
        return reply.lent(loan, renewed=True, charge=charge)

    def _renew(self, ctx: _Context, message: Message) -> Reply:
        barcode = message.get("AB") or ""
        reply = _RenewReply(ctx, message, barcode)
        if not ctx.account.may_lend:
            return reply.refused("This machine doesn't renew loans. Please ask at the desk.")
        found = ctx.patron(message)
        if found.patron is None:
            return reply.refused(_UNKNOWN_CARD)
        if not found.may_act:
            return reply.refused(found.pin_problem())
        item = ctx.item(barcode)
        if item is None:
            return reply.refused(_UNKNOWN_ITEM)
        reply.item = item
        loan = ctx.open_loan(item, lock=True)
        if loan is None or loan.patron_id != found.patron.patron_id:
            return reply.refused("You don't have this item on loan.")
        return self._renew_loan(ctx, reply, loan)

    def _renew_all(self, ctx: _Context, message: Message) -> Reply:
        renewed: list[str] = []
        unrenewed: list[str] = []

        def answer(ok: bool, said: str) -> Reply:
            reply = Reply("66", ("1" if ok else "0") + f"{len(renewed):04d}{len(unrenewed):04d}" + ctx.date())
            reply.add("AO", ctx.institution(), always=True)
            for barcode in renewed:
                reply.add("BM", barcode)
            for barcode in unrenewed:
                reply.add("BN", barcode)
            reply.add("AF", said)
            return reply

        if not ctx.account.may_lend:
            return answer(False, "This machine doesn't renew loans. Please ask at the desk.")
        found = ctx.patron(message)
        if found.patron is None:
            return answer(False, _UNKNOWN_CARD)
        if not found.may_act:
            return answer(False, found.pin_problem())
        loans = ctx.db.query(LibraryLoan).filter(
            LibraryLoan.organization_id == ctx.org_id,
            LibraryLoan.patron_id == found.patron.patron_id,
            LibraryLoan.returned_at.is_(None),
        ).order_by(LibraryLoan.due_at, LibraryLoan.loan_id).with_for_update(of=LibraryLoan).all()
        problems = []
        for loan in loans:
            label = (loan.item.barcode if loan.item is not None else None) or str(loan.loan_id)
            try:
                library_loans.renew(
                    ctx.db, ctx.org_id, loan, now=ctx.now, today=ctx.today(), zone=ctx.zone(),
                    calendar=ctx.calendar(), online=True, self_check_id=ctx.account.self_check_account_id,
                )
            except library_loans.LoanRefused as exc:
                unrenewed.append(label)
                problems.append(str(exc))
                continue
            renewed.append(label)
        if not loans:
            said = "You have nothing on loan."
        elif not unrenewed:
            said = f"Renewed {len(renewed)} item{'s' if len(renewed) != 1 else ''}."
        else:
            said = (f"Renewed {len(renewed)}; {len(unrenewed)} couldn't be. "
                    + (problems[0] if len(set(problems)) == 1 else "Please ask at the desk."))
        return answer(True, said)

    def _checkin(self, ctx: _Context, message: Message) -> Reply:
        barcode = message.get("AB") or ""

        def answer(ok: bool, said: str, item: BibItem | None = None, *, alert: bool = False,
                   alert_type: str | None = None) -> Reply:
            fixed = ("1" if ok else "0") + "Y" + "U" + yes_no(alert) + ctx.date()
            reply = Reply("10", fixed)
            reply.add("AO", ctx.institution(), always=True)
            reply.add("AB", barcode, always=True)
            reply.add("AQ", ctx.permanent_location(item) if item is not None else "", always=True)
            if item is not None:
                reply.add("AJ", ctx.title(item))
                reply.add("CK", ctx.media_type(item))
                reply.add("CS", ctx.call_number(item))
            reply.add("CV", alert_type)
            reply.add("AF", said)
            return reply

        if not ctx.account.may_take_returns:
            return answer(False, "This machine doesn't take returns. Please take items to the desk.")
        item = ctx.item(barcode)
        if item is None:
            return answer(False, _UNKNOWN_ITEM, alert=True, alert_type="99")
        loan = ctx.open_loan(item, lock=True)
        if loan is None:
            lost = ctx.lost_loan(item, lock=True)
            if lost is not None:
                return self._checkin_found(ctx, lost, item, answer)
            return answer(False, "This item wasn't on loan. Please leave it at the desk.", item,
                          alert=True, alert_type="99")
        back = library_desk.take_back(
            ctx.db, ctx.org_id, loan, user_id=None, now=ctx.now, self_check_id=ctx.account.self_check_account_id,
        )
        said = ["Thank you."]
        if back.charge is not None:
            said.append(
                f"A fine of {library_fines.format_money(back.charge.amount, ctx.currency())} was charged: "
                f"{library_fines.describe_overdue(back.charge.overdue_units, back.charge.overdue_unit)}."
            )
        logger.info("SIP2: %s took a copy back", ctx.account.name)
        if back.hold is not None:
            said.append("Please leave this item at the desk: someone is waiting for it.")
            return answer(True, " ".join(said), item, alert=True, alert_type="01")
        return answer(True, " ".join(said), item)

    def _checkin_found(self, ctx: _Context, loan: LibraryLoan, item: BibItem, answer) -> Reply:
        """A copy declared lost, back: refund as the policy says. Money owed
        back is given back at the desk, not by the machine."""
        back = library_desk.take_back_lost(ctx.db, ctx.org_id, loan, user_id=None, now=ctx.now)
        found = back.found
        said = ["Thank you."]
        if found.refund_due > 0:
            said.append(
                f"This item was charged as lost. The library owes you "
                f"{library_fines.format_money(found.refund_due, ctx.currency())} back: please ask at the desk."
            )
        elif found.no_longer_owed > 0:
            said.append(
                f"This item was charged as lost; "
                f"{library_fines.format_money(found.no_longer_owed, ctx.currency())} is no longer owed."
            )
        logger.info("SIP2: %s took back a copy declared lost", ctx.account.name)
        if back.hold is not None:
            said.append("Please leave this item at the desk: someone is waiting for it.")
            return answer(True, " ".join(said), item, alert=True, alert_type="01")
        return answer(True, " ".join(said), item)

    # ------------------------------------------------------------------
    # Items
    # ------------------------------------------------------------------

    def _item_information(self, ctx: _Context, message: Message) -> Reply:
        barcode = message.get("AB") or ""
        item = ctx.item(barcode)
        if item is None:
            reply = Reply("18", "01" + "00" + "01" + ctx.date())
            reply.add("AB", barcode, always=True)
            reply.add("AJ", "", always=True)
            reply.add("AF", _UNKNOWN_ITEM)
            return reply
        status = "01" if item.withdrawn else _CIRCULATION_STATUS.get(item.status, "01")
        reply = Reply("18", status + "00" + "01" + ctx.date())
        record_id = item.holding.bib_record_id if item.holding is not None else None
        waiting = ctx.db.query(func.count(LibraryHold.hold_id)).filter(
            LibraryHold.organization_id == ctx.org_id,
            LibraryHold.bib_record_id == record_id,
            LibraryHold.status == "waiting",
        ).scalar() if record_id is not None else 0
        if waiting:
            reply.add("CF", f"{waiting:04d}")
        loan = ctx.open_loan(item)
        if loan is not None:
            reply.add("AH", sip_datetime(loan.due_at, ctx.zone()))
        if item.status == "awaiting_pickup":
            ready = ctx.db.query(LibraryHold).filter(
                LibraryHold.organization_id == ctx.org_id, LibraryHold.item_id == item.item_id,
                LibraryHold.status == "ready",
            ).first()
            if ready is not None and ready.pickup_by is not None:
                reply.add("CM", ready.pickup_by.strftime("%Y%m%d") + "    235959")
        reply.add("AB", barcode, always=True)
        reply.add("AJ", ctx.title(item), always=True)
        reply.add("BG", ctx.institution())
        reply.add("CK", ctx.media_type(item))
        reply.add("AQ", ctx.permanent_location(item))
        reply.add("AP", ctx.current_location(item))
        return reply

    def _item_status_update(self, ctx: _Context, message: Message) -> Reply:
        reply = Reply("20", "0" + ctx.date())
        reply.add("AB", message.get("AB") or "", always=True)
        reply.add("AF", "Item details are changed at the library.")
        return reply

    def _hold(self, ctx: _Context, message: Message) -> Reply:
        reply = Reply("16", "0" + "N" + ctx.date())
        reply.add("AO", ctx.institution(), always=True)
        reply.add("AA", message.get("AA") or "", always=True)
        reply.add("AF", "Holds are placed in the online catalog or at the desk.")
        return reply

    # ------------------------------------------------------------------
    # Payments
    # ------------------------------------------------------------------

    def _fee_paid(self, ctx: _Context, message: Message) -> Reply:
        transaction = (message.get("BK") or "").strip()[:200] or None

        def answer(accepted: bool, said: str) -> Reply:
            reply = Reply("38", yes_no(accepted) + ctx.date())
            reply.add("AO", ctx.institution(), always=True)
            reply.add("AA", message.get("AA") or "", always=True)
            reply.add("BK", transaction)
            reply.add("AF", said)
            return reply

        if not ctx.account.may_take_payments:
            return answer(False, "This machine doesn't take payments. Please pay at the desk.")
        found = ctx.patron(message)
        if found.patron is None:
            return answer(False, _UNKNOWN_CARD)
        if not found.may_act:
            return answer(False, found.pin_problem())
        currency = (message.fixed.get("currency_type") or "").strip().upper()
        if currency and currency != ctx.currency():
            return answer(False, f"Payments here are in {ctx.currency()}.")
        try:
            # To the cent, as the ledger keeps it: too many digits for that
            # can't be read either.
            amount = library_fines.money(Decimal((message.get("BV") or "").strip()))
        except InvalidOperation:
            amount = None
        # Decimal reads "NaN" too, which is no amount.
        if amount is None or not amount.is_finite():
            return answer(False, "The amount couldn't be read. Please ask at the desk.")
        charge_ids = None
        fee = (message.get("CG") or "").strip()
        if fee:
            try:
                charge_ids = [UUID(fee)]
            except ValueError:
                return answer(False, "That charge isn't known here. Please ask at the desk.")
        method = _PAYMENT_METHODS.get(message.fixed.get("payment_type", ""), "other")
        try:
            library_fines.pay(
                ctx.db, ctx.org_id, found.patron.patron_id, amount=amount, method=method,
                reference=transaction, note=f"Paid at {ctx.account.name}", charge_ids=charge_ids,
                user_id=None, now=ctx.now,
            )
        except library_fines.FineRefused as exc:
            return answer(False, str(exc))
        ctx.db.flush()
        logger.info("SIP2: %s took a payment", ctx.account.name)
        owed = library_fines.balance(ctx.db, ctx.org_id, found.patron.patron_id)
        said = "Thank you." + (
            f" You now owe {library_fines.format_money(owed, ctx.currency())}." if owed > 0 else " You owe nothing now."
        )
        return answer(True, said)


# ======================================================================
# Helpers
# ======================================================================


def _supported(account: LibrarySelfCheckAccount | None) -> str:
    """The messages this account may send, as SIP2 lists them (BX)."""
    lend = account is not None and account.may_lend
    returns = account is not None and account.may_take_returns
    payments = account is not None and account.may_take_payments
    signed_in = account is not None
    return "".join(yes_no(v) for v in (
        signed_in,   # patron status request
        lend,        # checkout
        returns,     # checkin
        lend,        # block patron
        True,        # SC/ACS status
        True,        # request SC/ACS resend
        True,        # login
        signed_in,   # patron information
        signed_in,   # end patron session
        payments,    # fee paid
        signed_in,   # item information
        False,       # item status update
        False,       # patron enable
        False,       # hold
        lend,        # renew
        lend,        # renew all
    ))


def _language(message: Message) -> str:
    language = message.fixed.get("language") or ""
    return language if len(language) == 3 and language.isdigit() else "000"


def _range(message: Message, total: int) -> tuple[int, int]:
    """The items the machine asked for (BP start, BQ end, from 1), at most
    MAX_LISTED."""
    def number(tag: str, default: int) -> int:
        try:
            return int((message.get(tag) or "").strip())
        except ValueError:
            return default
    start = max(1, number("BP", 1))
    end = min(total, number("BQ", total), start + MAX_LISTED - 1)
    return start - 1, max(start - 1, end)


class _Context:
    """One message's database session, account, and the time."""

    def __init__(self, db: Session, account: LibrarySelfCheckAccount, now: datetime):
        self.db = db
        self.account = account
        self.org_id = account.organization_id
        self.now = now
        self._cache: dict = {}
        # Patrons another organization's account was told about or acted for.
        self.disclosed: set[UUID] = set()

    def _once(self, key: str, make):
        if key not in self._cache:
            self._cache[key] = make()
        return self._cache[key]

    def zone(self):
        return self._once("zone", lambda: library_time.zone(self.db, self.org_id))

    def today(self):
        return self._once("today", lambda: library_time.today(self.db, self.org_id))

    def calendar(self):
        from app.services import library_calendar
        return self._once("calendar", lambda: library_calendar.load(self.db, self.org_id))

    def date(self) -> str:
        return sip_datetime(self.now, self.zone())

    def institution(self) -> str:
        return self._once("institution", lambda: library_self_check.institution_id(self.db, self.account))

    def library_name(self) -> str:
        return self._once("name", lambda: self.db.query(Organization.name).filter(
            Organization.organization_id == self.org_id).scalar() or "")

    def currency(self) -> str:
        return self._once("currency", lambda: library_fines.terms(self.db, self.org_id).currency)

    def paths(self):
        return self._once("paths", lambda: location_paths(self.db, self.org_id))

    def patron(self, message: Message, *, check_pin: bool = True) -> _Patron:
        patron = library_patron_pins.patron_for_card(self.db, self.org_id, message.get("AA"))
        recipient = self.account.recipient
        if patron is not None and self.account.recipient_id is not None:
            # Another organization's account: a patron who hasn't consented to
            # it is as unknown to it, PIN and all.
            if recipient is None or not library_sharing.may_share(self.db, patron, recipient):
                patron = None
            else:
                self.disclosed.add(patron.patron_id)
        pin = message.get("AD")
        result = None
        if check_pin and patron is not None and pin:
            result = library_patron_pins.check(self.db, patron, pin, self.now)
        return _Patron(self, patron, pin_given=bool(pin), result=result)

    def item(self, barcode: str) -> BibItem | None:
        barcode = (barcode or "").strip()
        if not barcode:
            return None
        return self.db.query(BibItem).options(
            selectinload(BibItem.holding).selectinload(BibHolding.record),
        ).filter(BibItem.organization_id == self.org_id, BibItem.barcode == barcode).first()

    def open_loan(self, item: BibItem, *, lock: bool = False) -> LibraryLoan | None:
        query = self.db.query(LibraryLoan).filter(
            LibraryLoan.organization_id == self.org_id,
            LibraryLoan.item_id == item.item_id,
            LibraryLoan.returned_at.is_(None),
        )
        if lock:
            query = query.with_for_update(of=LibraryLoan)
        return query.first()

    def lost_loan(self, item: BibItem, *, lock: bool = False) -> LibraryLoan | None:
        """The copy's loan declared lost, if it hasn't come back."""
        query = self.db.query(LibraryLoan).filter(
            LibraryLoan.organization_id == self.org_id,
            LibraryLoan.item_id == item.item_id,
            LibraryLoan.lost_at.isnot(None),
            LibraryLoan.found_at.is_(None),
        )
        if lock:
            query = query.with_for_update(of=LibraryLoan)
        return query.first()

    def title(self, item: BibItem) -> str:
        record = item.holding.record if item.holding is not None else None
        title = record.title if record is not None else ""
        copy = ", ".join(p for p in (item.enumeration, item.chronology) if p)
        return f"{title} ({copy})" if title and copy else title

    def media_type(self, item: BibItem) -> str:
        record = item.holding.record if item.holding is not None else None
        return _MEDIA_TYPES.get(record.record_type if record is not None else "", "000")

    def call_number(self, item: BibItem) -> str | None:
        return library_holdings.effective_call_number(item, item.holding) if item.holding is not None else None

    def _location(self, location_id) -> str:
        path = self.paths().get(location_id) if location_id is not None else None
        return path.path if path is not None else ""

    def permanent_location(self, item: BibItem) -> str:
        if item.holding is None:
            return ""
        return self._location(library_holdings.permanent_location_id(item, item.holding))

    def current_location(self, item: BibItem) -> str:
        if item.holding is None:
            return ""
        return self._location(library_holdings.effective_location_id(item, item.holding))


class _Patron:
    """The patron a message is about, and what may be done or told."""

    def __init__(self, ctx: _Context, patron: LibraryPatron | None, *, pin_given: bool,
                 result: library_patron_pins.PinCheck | None):
        self.ctx = ctx
        self.patron = patron
        self.pin_given = pin_given
        self.result = result
        self.pin_ok = result is not None and result.ok
        requires = ctx.account.requires_pin
        # Lend, renew, take payments; and tell their details.
        self.may_act = patron is not None and (self.pin_ok or not requires)
        self.may_see = self.may_act

    def name(self) -> str:
        p = self.patron
        return " ".join(part for part in (p.given_names, p.family_name) if part) if p is not None else ""

    def owed(self) -> Decimal:
        return library_fines.balance(self.ctx.db, self.ctx.org_id, self.patron.patron_id)

    def pin_problem(self) -> str:
        if self.result is not None and self.result.locked_until is not None:
            minutes = library_patron_pins.minutes_left(self.result.locked_until, self.ctx.now)
            return (f"Too many wrong PINs. Try again in {minutes} minute{'' if minutes == 1 else 's'}, "
                    "or ask at the desk.")
        return _WRONG_PIN if self.pin_given else _PIN_NEEDED

    def _stopped(self) -> str | None:
        """Why they can't borrow today, said to them."""
        return library_patrons.problem_told_to_patron(self.patron, self.ctx.today(), "borrow") or \
            library_fines.owing_problem(self.ctx.db, self.ctx.org_id, self.patron, "borrow", online=True)

    def status_flags(self) -> str:
        """The 14 patron status flags (space: no)."""
        flags = [" "] * 14
        if self.patron is None or not self.may_see:
            return "".join(flags)
        if self._once_stopped() is not None:
            for i in (0, 1, 3):  # charge, renewal and hold privileges denied
                flags[i] = "Y"
        if library_fines.owing_problem(self.ctx.db, self.ctx.org_id, self.patron, "borrow") is not None:
            flags[10] = "Y"  # excessive outstanding fines
        return "".join(flags)

    def _once_stopped(self) -> str | None:
        if not hasattr(self, "_stopped_text"):
            self._stopped_text = self._stopped()
        return self._stopped_text

    def screen_message(self) -> str | None:
        if self.patron is None:
            return _UNKNOWN_CARD
        if not self.may_see:
            return self.pin_problem()
        return self._once_stopped()


class _PatronLists:
    """What a patron has and wants, for patron information: barcodes, or
    titles where there is no copy."""

    def __init__(self, ctx: _Context, patron: LibraryPatron):
        loans = ctx.db.query(LibraryLoan).options(selectinload(LibraryLoan.item)).filter(
            LibraryLoan.organization_id == ctx.org_id,
            LibraryLoan.patron_id == patron.patron_id,
            LibraryLoan.returned_at.is_(None),
        ).order_by(LibraryLoan.due_at, LibraryLoan.loan_id).all()

        def label(item: BibItem | None, fallback: str) -> str:
            return (item.barcode if item is not None and item.barcode else None) or fallback

        self.loans = [label(loan.item, str(loan.loan_id)) for loan in loans]
        self.overdue = [label(loan.item, str(loan.loan_id)) for loan in loans if loan.due_at < ctx.now]
        holds = ctx.db.query(LibraryHold).options(
            selectinload(LibraryHold.item), selectinload(LibraryHold.record),
        ).filter(
            LibraryHold.organization_id == ctx.org_id,
            LibraryHold.patron_id == patron.patron_id,
            LibraryHold.status.in_(("waiting", "ready")),
        ).order_by(LibraryHold.placed_at, LibraryHold.hold_id).all()

        def hold_label(hold: LibraryHold) -> str:
            title = hold.record.title if hold.record is not None else str(hold.hold_id)
            return label(hold.item, title) if hold.status == "ready" else title

        self.ready = [hold_label(h) for h in holds if h.status == "ready"]
        self.waiting = [hold_label(h) for h in holds if h.status == "waiting"]
        charges = ctx.db.query(LibraryCharge).filter(
            LibraryCharge.organization_id == ctx.org_id,
            LibraryCharge.patron_id == patron.patron_id,
            LibraryCharge.outstanding > 0,
        ).order_by(LibraryCharge.created_at, LibraryCharge.charge_id).all()
        currency = ctx.currency()
        self.charges = [
            f"{c.charge_id} {library_fines.format_money(c.outstanding, currency)} "
            f"{library_fines.KIND_LABELS.get(c.kind, c.kind)}"
            + (f": {c.description}" if c.description else "")
            for c in charges
        ]

    @classmethod
    def empty(cls) -> _PatronLists:
        lists = cls.__new__(cls)
        lists.loans = lists.overdue = lists.ready = lists.waiting = lists.charges = []
        return lists


class _CheckoutReply:
    """The answer to a checkout (12)."""

    code = "12"

    def __init__(self, ctx: _Context, message: Message, barcode: str):
        self.ctx = ctx
        self.message = message
        self.barcode = barcode
        self.item: BibItem | None = None

    def _reply(self, ok: bool, renewal_ok: bool, desensitize: str, said: str | None,
               due: str | None = None) -> Reply:
        fixed = ("1" if ok else "0") + yes_no(renewal_ok) + "U" + desensitize + self.ctx.date()
        return self._finish(Reply(self.code, fixed), said, due)

    def _finish(self, reply: Reply, said: str | None, due: str | None) -> Reply:
        reply.add("AO", self.ctx.institution(), always=True)
        reply.add("AA", self.message.get("AA") or "", always=True)
        reply.add("AB", self.barcode, always=True)
        reply.add("AJ", self.ctx.title(self.item) if self.item is not None else "", always=True)
        reply.add("AH", due or "", always=True)
        if self.item is not None:
            reply.add("CK", self.ctx.media_type(self.item))
        reply.add("AF", said)
        return reply

    def refused(self, said: str) -> Reply:
        return self._reply(False, False, "N", said)

    def cancelled(self) -> Reply:
        return self._reply(True, False, "N", "The loan is cancelled.")

    def lent(self, loan: LibraryLoan, *, renewed: bool, charge: LibraryCharge | None = None) -> Reply:
        zone = self.ctx.zone()
        local = loan.due_at.astimezone(zone)
        said = f"Due back {local.strftime('%d %b %Y').lstrip('0')}."
        if loan.loan_policy is not None and loan.loan_policy.loan_period_unit == "hours":
            said = f"Due back {local.strftime('%d %b %Y %H:%M').lstrip('0')}."
        if renewed:
            said = "Renewed. " + said
        if charge is not None:
            said += (f" A fine of {library_fines.format_money(charge.amount, self.ctx.currency())} was charged: "
                     f"{library_fines.describe_overdue(charge.overdue_units, charge.overdue_unit)}.")
        return self._reply(True, renewed, "Y", said, sip_datetime(loan.due_at, zone))


class _RenewReply(_CheckoutReply):
    """The answer to a renewal (30): as a checkout's, without desensitizing."""

    code = "30"

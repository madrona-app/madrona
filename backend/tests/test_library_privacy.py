"""Loans and holds that stop naming the patron (services/library_privacy.py,
the library settings, tasks/library.py).

Invariants under test:
  * a loan that has ended stops naming its patron as the library's settings
    say: by default at the next run; after the days chosen; never when the
    library keeps patrons' history; an open loan never;
  * not while a charge on it is still owed or owed back, nor while it is a
    lost copy not yet found; once settled, or found, the next run takes it;
  * closed holds the same, and the notices sent about either once they are
    past sending;
  * the loan keeps the patron's category when lent and a code for the
    patron, the same for each of their loans in the library and nothing
    like their id, so the statistics still count borrowers and categories;
  * nothing still naming the patron leads back to a loan once it doesn't:
    the code is set only then (and the database refuses a loan that names
    its patron and holds it); a fined loan gets the patron's other code,
    one made for another organization none; a notice leaves its batch;
    the statistics count a patron once whether or not their loans name
    them, and fined loans as one more;
  * the run covers every library, as the owner, whether or not the Library
    app is on; the setting is checked; the database refuses an
    anonymized loan or hold that still names a patron, or is still open.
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

from app.services import library_privacy
from tests.conftest import enable_app

ZONE = ZoneInfo("America/New_York")


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library in New York, its catalog open to patron accounts. Loans of
    three weeks are fined 0.25 a day; lost copies are charged 20.00 and
    5.00 processing. Field guide (G-1, G-2), Canal letters (C-1). Ada
    (Adult) and Ben (Staff)."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryFinePolicy, LibraryLoanPolicy, LibraryPatron,
        LibraryPatronCategory, Organization,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})
    fines = LibraryFinePolicy(organization_id=oid, name="Daily", overdue_fine=Decimal("0.25"),
                              lost_item_fee=Decimal("20.00"), lost_processing_fee=Decimal("5.00"))
    adult = LibraryPatronCategory(organization_id=oid, name="Adult")
    staff_cat = LibraryPatronCategory(organization_id=oid, name="Staff", associated=True)
    db_session.add_all([fines, adult, staff_cat])
    db_session.flush()
    policy = LibraryLoanPolicy(organization_id=oid, name="Standard", loan_period=3, loan_period_unit="weeks",
                               max_renewals=2, fine_policy_id=fines.fine_policy_id)
    db_session.add(policy)
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=policy.loan_policy_id))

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
        g1=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-1"),
        g2=BibItem(organization_id=oid, holding_id=guide_h.holding_id, barcode="G-2"),
        c1=BibItem(organization_id=oid, holding_id=canal_h.holding_id, barcode="C-1"),
    )
    db_session.add_all(vars(copies).values())
    people = NS(
        ada=LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                          email="ada@example.com", category_id=adult.patron_category_id),
        ben=LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2",
                          category_id=staff_cat.patron_category_id),
    )
    db_session.add_all(vars(people).values())
    db_session.commit()
    return NS(staff=staff, client=client, db=db_session, org=org, oid=oid, base=f"/api/organizations/{oid}/library",
              guide=guide, canal=canal, copies=copies, adult=adult, staff_cat=staff_cat, **vars(people))


def _desk(lib, method, path, body=None, status=200):
    if method == "get":
        r = lib.staff.get(f"{lib.base}{path}")
    else:
        r = getattr(lib.staff, method)(f"{lib.base}{path}", data=json.dumps(body or {}),
                                       content_type="application/json")
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _lend(lib, copy, patron, *, late_days: int | None = None) -> dict:
    from app.models import LibraryLoan
    from app.services import library_time

    loan = _desk(lib, "post", "/loans", {"card_number": patron.card_number, "barcode": copy.barcode}, 201)
    if late_days is not None:
        day = library_time.today(lib.db, lib.oid) - timedelta(days=late_days)
        due = datetime.combine(day, time(23, 59), tzinfo=ZONE).astimezone(timezone.utc)
        lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(loan["loan_id"])).update(
            {"due_at": due, "loaned_at": due - timedelta(weeks=3)},
        )
        lib.db.commit()
    return loan


def _back(lib, copy) -> dict:
    return _desk(lib, "post", "/loans/check-in", {"barcode": copy.barcode})


def _loan(lib, loan):
    from app.models import LibraryLoan

    lib.db.expire_all()
    return lib.db.get(LibraryLoan, uuid.UUID(loan["loan_id"]))


def _run(lib, *, after: timedelta = timedelta(seconds=1)):
    return library_privacy.anonymize(lib.db, lib.oid, now=datetime.now(timezone.utc) + after)


def _setting(lib, days, status=200):
    return _desk(lib, "put", "/settings", {"anonymize_after_days": days}, status)


class TestLoans:
    def test_a_returned_loan_stops_naming_its_patron(self, lib):
        returned = _lend(lib, lib.copies.g1, lib.ada)
        still_out = _lend(lib, lib.copies.g2, lib.ada)
        _back(lib, lib.copies.g1)
        assert _desk(lib, "get", "/settings")["anonymize_after_days"] == 0

        done = _run(lib)
        assert (done.loans, done.holds, done.more) == (1, 0, False)
        loan = _loan(lib, returned)
        assert (loan.patron_id, loan.anonymized_at is not None) == (None, True)
        # What the statistics count stays.
        assert loan.patron_category_id == lib.adult.patron_category_id
        assert loan.borrower_key == library_privacy.borrower_key(lib.oid, lib.ada.patron_id)
        assert loan.item_id == lib.copies.g1.item_id and loan.returned_at is not None
        # The loan still hers doesn't hold her key: it would lead to this one.
        assert (_loan(lib, still_out).patron_id, _loan(lib, still_out).borrower_key) == (lib.ada.patron_id, None)

        out = _desk(lib, "get", f"/loans/{returned['loan_id']}")
        assert (out["patron"], out["anonymized"]) == (None, True)
        # It is no longer in Ada's history.
        mine = _desk(lib, "get", f"/loans?patron_id={lib.ada.patron_id}&status=all")
        assert [x["loan_id"] for x in mine["items"]] == [still_out["loan_id"]]
        assert _run(lib).loans == 0

    def test_after_the_days_the_library_chooses_or_never(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _back(lib, lib.copies.g1)
        _setting(lib, 7)
        assert _run(lib, after=timedelta(days=6, hours=23)).loans == 0
        assert _loan(lib, loan).patron_id == lib.ada.patron_id
        _setting(lib, None)
        assert _run(lib, after=timedelta(days=4000)).loans == 0
        _setting(lib, 7)
        assert _run(lib, after=timedelta(days=7, minutes=1)).loans == 1
        assert _loan(lib, loan).patron_id is None

    def test_not_while_a_charge_on_it_is_owed(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada, late_days=4)
        fined = _back(lib, lib.copies.g1)["charged"]
        assert fined and Decimal(fined["amount"]) == Decimal("1.00")
        assert _run(lib).loans == 0 and _loan(lib, loan).patron_id == lib.ada.patron_id
        _desk(lib, "post", "/fines/pay", {"patron_id": str(lib.ada.patron_id), "amount": "1", "method": "cash"}, 201)
        assert _run(lib).loans == 1 and _loan(lib, loan).patron_id is None
        # The charge itself keeps naming her: it is the library's accounts.
        charges = _desk(lib, "get", f"/fines/charges?patron_id={lib.ada.patron_id}&status=all")
        assert charges["total"] == 1 and charges["items"][0]["loan_id"] == loan["loan_id"]
        # So the loan has her key for fined loans, which leads to no loan of
        # hers that wasn't fined.
        key = _loan(lib, loan).borrower_key
        assert key == library_privacy.borrower_key(lib.oid, lib.ada.patron_id, fined=True)
        assert key != library_privacy.borrower_key(lib.oid, lib.ada.patron_id)

    def test_not_a_lost_copy_until_it_is_found_and_settled(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _desk(lib, "post", f"/loans/{loan['loan_id']}/lost")
        _desk(lib, "post", "/fines/waive", {"patron_id": str(lib.ada.patron_id), "reason": "Hardship"}, 201)
        # Nothing owed, but the copy is still out there.
        assert _run(lib).loans == 0
        _back(lib, lib.copies.g1)
        assert _run(lib).loans == 1 and _loan(lib, loan).patron_id is None

    def test_not_while_money_is_owed_back(self, lib):
        from app.models import LibraryFinePolicy

        lib.db.query(LibraryFinePolicy).update({"lost_refund_days": None})
        lib.db.commit()
        loan = _lend(lib, lib.copies.g1, lib.ada)
        _desk(lib, "post", f"/loans/{loan['loan_id']}/lost")
        _desk(lib, "post", "/fines/pay", {"patron_id": str(lib.ada.patron_id), "amount": "25", "method": "cash"}, 201)
        _back(lib, lib.copies.g1)
        assert _desk(lib, "get", f"/fines/charges?patron_id={lib.ada.patron_id}&status=all")["refund_due"] == "20.00"
        assert _run(lib).loans == 0
        _desk(lib, "post", "/fines/refund", {"patron_id": str(lib.ada.patron_id), "method": "cash"}, 201)
        assert _run(lib).loans == 1


class TestHoldsAndNotices:
    def test_closed_holds_and_the_notices_about_them(self, lib):
        from app.models import LibraryHold, LibraryNotice

        hold = _desk(lib, "post", "/holds", {"card_number": "P-2", "bib_record_id": str(lib.canal.bib_record_id)}, 201)
        open_hold = _desk(lib, "post", "/holds", {"card_number": "P-1", "bib_record_id": str(lib.guide.bib_record_id)}, 201)
        _desk(lib, "post", f"/holds/{hold['hold_id']}/cancel", {"reason": "No longer needed"})
        loan = _lend(lib, lib.copies.c1, lib.ada)
        _back(lib, lib.copies.c1)
        for kind, status, about in (("due_soon", "sent", {"loan_id": uuid.UUID(loan["loan_id"])}),
                                    ("hold_ready", "sent", {"hold_id": uuid.UUID(hold["hold_id"])}),
                                    ("overdue", "queued", {"loan_id": uuid.UUID(loan["loan_id"])})):
            patron = lib.ben if "hold_id" in about else lib.ada
            lib.db.add(LibraryNotice(organization_id=lib.oid, patron_id=patron.patron_id, kind=kind,
                                     stage=1 if kind == "overdue" else 0,
                                     about_on=date.today(), title="Canal letters", batch_id=uuid.uuid4(),
                                     status=status, sent_at=datetime.now(timezone.utc) if status == "sent" else None,
                                     **about))
        lib.db.commit()

        done = _run(lib)
        assert (done.loans, done.holds, done.notices) == (1, 1, 2)
        lib.db.expire_all()
        closed = lib.db.get(LibraryHold, uuid.UUID(hold["hold_id"]))
        assert (closed.patron_id, closed.anonymized_at is not None, closed.status) == (None, True, "cancelled")
        assert lib.db.get(LibraryHold, uuid.UUID(open_hold["hold_id"])).patron_id == lib.ada.patron_id
        # One still waiting to go keeps its patron, for the sending to settle.
        named = {(n.kind, n.patron_id is None) for n in lib.db.query(LibraryNotice).all()}
        assert named == {("due_soon", True), ("hold_ready", True), ("overdue", False)}
        listed = _desk(lib, "get", "/notices?status=sent")["items"]
        assert {(n["kind"], n["patron"], n["anonymized"]) for n in listed} == {
            ("due_soon", None, True), ("hold_ready", None, True),
        }
        held = _desk(lib, "get", "/holds?status=closed")["items"]
        assert [(h["patron"], h["anonymized"]) for h in held] == [(None, True)]

    def test_a_notice_leaves_the_batch_it_was_sent_in(self, lib):
        """Two overdue notices went to Ben as one printed letter. One book
        comes back, and its notice stops naming him: it must not stay in a
        batch with the other, which still names him, or the letter would
        say whose it was."""
        from app.models import LibraryNotice
        from app.services import library_notice_letters

        first = _lend(lib, lib.copies.g1, lib.ben)
        second = _lend(lib, lib.copies.c1, lib.ben)
        batch, printed = uuid.uuid4(), datetime.now(timezone.utc)
        for loan, title in ((first, "Field guide"), (second, "Canal letters")):
            lib.db.add(LibraryNotice(
                organization_id=lib.oid, patron_id=lib.ben.patron_id, kind="overdue", stage=1,
                loan_id=uuid.UUID(loan["loan_id"]), about_on=date.today(), title=title, batch_id=batch,
                status="no_address", printed_at=printed,
            ))
        lib.db.commit()
        _back(lib, lib.copies.g1)
        assert _run(lib).notices == 1

        lib.db.expire_all()
        notices = {n.title: n for n in lib.db.query(LibraryNotice).all()}
        gone, kept = notices["Field guide"], notices["Canal letters"]
        assert (gone.patron_id, kept.patron_id) == (None, lib.ben.patron_id)
        assert kept.batch_id == batch and gone.batch_id != batch
        letters = {lt.batch_id: lt for lt, _ in library_notice_letters.printed(lib.db, lib.oid)}
        assert [n.title for n in letters[batch].notices] == ["Canal letters"]
        assert letters[batch].name == "Ben Lund"
        assert (letters[gone.batch_id].patron, [n.title for n in letters[gone.batch_id].notices]) == (
            None, ["Field guide"])
        reprinted = library_notice_letters.chosen(lib.db, lib.oid, [batch])
        assert [n.title for lt in reprinted for n in lt.notices] == ["Canal letters"]


class TestStatistics:
    def test_borrowers_and_categories_are_still_counted(self, lib):
        from app.models import LibraryPatron
        from app.services import library_time

        _lend(lib, lib.copies.g1, lib.ada)
        _back(lib, lib.copies.g1)
        _lend(lib, lib.copies.g2, lib.ada)
        _back(lib, lib.copies.g2)
        _lend(lib, lib.copies.c1, lib.ben)
        _run(lib)
        # Ada has moved to Staff since; her loans count where she was.
        lib.db.query(LibraryPatron).filter(LibraryPatron.patron_id == lib.ada.patron_id).update(
            {"category_id": lib.staff_cat.patron_category_id},
        )
        lib.db.commit()
        today = library_time.today(lib.db, lib.oid).isoformat()
        stats = _desk(lib, "get", f"/loans/statistics?start={today}&end={today}")
        assert (stats["totals"]["loans"], stats["totals"]["active_borrowers"]) == (3, 2)
        assert [(g["label"], g["loans"], g["active_borrowers"]) for g in stats["by_category"]] == [
            ("Adult", 2, 1), ("Staff", 1, 1),
        ]

    def test_a_patron_counts_once_whether_or_not_their_loans_name_them(self, lib):
        """One loan no longer names Ada and keeps her key; the other is still
        hers and keeps none. The statistics make its key, so she counts once."""
        from app.services import library_time

        _lend(lib, lib.copies.g1, lib.ada)
        _back(lib, lib.copies.g1)
        _run(lib)
        _lend(lib, lib.copies.g2, lib.ada)
        today = library_time.today(lib.db, lib.oid).isoformat()
        stats = _desk(lib, "get", f"/loans/statistics?start={today}&end={today}")
        assert (stats["totals"]["loans"], stats["totals"]["active_borrowers"]) == (2, 1)
        report = _desk(lib, "get", f"/reports/patrons?start={today}&end={today}")
        adult = next(r for r in report["rows"] if r["category"] == "Adult")
        assert adult["borrowers"] == 1

    def test_fined_loans_count_as_one_more_borrower(self, lib):
        """Fined loans have the patron's other key: Ada, with two fined loans
        and one not, counts as two borrowers, before her loans stop naming
        her and after."""
        from app.services import library_time

        _lend(lib, lib.copies.g1, lib.ada, late_days=2)
        _lend(lib, lib.copies.g2, lib.ada, late_days=3)
        _back(lib, lib.copies.g1)
        _back(lib, lib.copies.g2)
        _lend(lib, lib.copies.c1, lib.ada)
        start = (library_time.today(lib.db, lib.oid) - timedelta(weeks=4)).isoformat()
        end = library_time.today(lib.db, lib.oid).isoformat()

        def borrowers():
            return _desk(lib, "get", f"/loans/statistics?start={start}&end={end}")["totals"]["active_borrowers"]

        assert borrowers() == 2
        _desk(lib, "post", "/fines/pay", {"patron_id": str(lib.ada.patron_id), "amount": "1.25", "method": "cash"},
              201)
        _back(lib, lib.copies.c1)
        assert _run(lib).loans == 3
        assert borrowers() == 2

    def test_the_code_tells_patrons_apart_and_nothing_more(self, lib, monkeypatch):
        from app.config import get_settings

        ada, ben, other_org = lib.ada.patron_id, lib.ben.patron_id, uuid.uuid4()
        key = library_privacy.borrower_key(lib.oid, ada)
        assert key == library_privacy.borrower_key(lib.oid, ada) and len(key) == 64
        assert key != library_privacy.borrower_key(lib.oid, ben)
        assert key != library_privacy.borrower_key(other_org, ada)
        assert str(ada) not in key and str(ada).replace("-", "") not in key
        monkeypatch.setattr(get_settings(), "secret_key", "another-secret-key-" * 3)
        assert library_privacy.borrower_key(lib.oid, ada) != key


    def test_the_migration_makes_the_same_code(self, lib):
        """The migration that filled in codes for older loans keeps its own
        copy of how they are made: it must make the same one, or a patron
        would count twice."""
        import importlib.util
        from pathlib import Path

        path = next((Path(__file__).parent.parent / "migrations" / "versions").glob("*_library_loan_anonymization.py"))
        spec = importlib.util.spec_from_file_location("anonymization_migration", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert module._borrower_key(module._secret(), lib.oid, lib.ada.patron_id) == library_privacy.borrower_key(
            lib.oid, lib.ada.patron_id,
        )


class TestTheMigration:
    def test_rows_already_there_lead_nowhere_back(self, lib):
        """The migration that puts rows made before into the state the code
        now keeps them in (20261218_0900-0ca14b2167a9). Run on rows as the
        code before left them; the test's transaction undoes it all."""
        import importlib.util
        from pathlib import Path

        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        from sqlalchemy import text

        from app.models import LibraryDataRecipient, LibraryDisclosure, LibraryLoan, LibraryNotice

        path = next((Path(__file__).parent.parent / "migrations" / "versions").glob(
            "*_library_anonymization_links.py"))
        spec = importlib.util.spec_from_file_location("anonymization_links_migration", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        db = lib.db
        db.execute(text("ALTER TABLE library.loans DROP CONSTRAINT check_loans_borrower_key_unnamed"))
        ada_key = library_privacy.borrower_key(lib.oid, lib.ada.patron_id)
        named = _lend(lib, lib.copies.g1, lib.ada)
        fined = _lend(lib, lib.copies.c1, lib.ada, late_days=2)
        _back(lib, lib.copies.c1)
        _desk(lib, "post", "/fines/pay", {"patron_id": str(lib.ada.patron_id), "amount": "0.50", "method": "cash"},
              201)
        plain = _lend(lib, lib.copies.g2, lib.ada)
        _back(lib, lib.copies.g2)
        _run(lib)
        # As the code before left them: every loan with her key.
        db.query(LibraryLoan).update({"borrower_key": ada_key})
        batch = uuid.uuid4()
        for loan, patron_id in ((named, lib.ada.patron_id), (plain, None)):
            db.add(LibraryNotice(organization_id=lib.oid, patron_id=patron_id, kind="due_soon",
                                 loan_id=uuid.UUID(loan["loan_id"]), about_on=date.today(), batch_id=batch,
                                 status="sent", sent_at=datetime.now(timezone.utc)))
        moment = datetime(2026, 12, 4, 15, 31, 7, 123456, tzinfo=timezone.utc)
        recipient = LibraryDataRecipient(organization_id=lib.oid, name="State ILL", purpose="Interlibrary loan")
        db.add(recipient)
        db.flush()
        db.add(LibraryDisclosure(organization_id=lib.oid, at=moment, channel="sip2", patron_id=lib.ada.patron_id,
                                 recipient_id=recipient.recipient_id, patrons=1, what="Check out"))
        db.add(LibraryDisclosure(organization_id=lib.oid, at=moment, channel="export", patrons=1, what="Patrons file"))
        db.flush()

        with Operations.context(MigrationContext.configure(db.connection())):
            module.upgrade()
        db.expire_all()
        assert _loan(lib, named).borrower_key is None
        assert _loan(lib, fined).borrower_key is None
        assert _loan(lib, plain).borrower_key == ada_key
        batches = {n.patron_id: n.batch_id for n in db.query(LibraryNotice).filter(LibraryNotice.loan_id.isnot(None))}
        assert batches[lib.ada.patron_id] == batch and batches[None] != batch
        at = {d.channel: d.at for d in db.query(LibraryDisclosure).all()}
        # Midnight in New York, where the library is.
        assert at["sip2"] == datetime(2026, 12, 4, 5, 0, tzinfo=timezone.utc) and at["export"] == moment
        with pytest.raises(Exception, match="check_loans_borrower_key_unnamed"):
            with db.begin_nested():
                db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(named["loan_id"])).update(
                    {"borrower_key": ada_key})
                db.flush()


class TestRunning:
    def test_the_task_runs_every_library_as_the_owner_app_on_or_off(self, lib):
        from app.tasks.library import anonymize_library_loans_task

        loan = _lend(lib, lib.copies.g1, lib.ada)
        _back(lib, lib.copies.g1)
        enable_app(lib.db, lib.oid, "library", enabled=False)
        lib.db.commit()

        @contextmanager
        def _the_test_session():
            yield lib.db

        with patch("app.tasks.rls_helpers.admin_db_session", _the_test_session):
            totals = anonymize_library_loans_task.run()
        assert totals["loans"] >= 1 and totals["failed"] == 0
        assert _loan(lib, loan).patron_id is None

    def test_a_run_takes_so_many_and_the_next_goes_on(self, lib, monkeypatch):
        monkeypatch.setattr(library_privacy, "MAX_PER_RUN", 1)
        first = _lend(lib, lib.copies.g1, lib.ada)
        _back(lib, lib.copies.g1)
        second = _lend(lib, lib.copies.g2, lib.ada)
        _back(lib, lib.copies.g2)
        done = _run(lib)
        assert (done.loans, done.more) == (1, True)
        assert _loan(lib, first).patron_id is None and _loan(lib, second).patron_id == lib.ada.patron_id
        assert (_run(lib).loans, _loan(lib, second).patron_id) == (1, None)

    def test_a_loan_gets_its_key_only_when_it_stops_naming_its_patron(self, lib):
        loan = _lend(lib, lib.copies.g1, lib.ada)
        assert _loan(lib, loan).borrower_key is None
        _back(lib, lib.copies.g1)
        assert _loan(lib, loan).borrower_key is None
        _run(lib)
        assert _loan(lib, loan).borrower_key == library_privacy.borrower_key(lib.oid, lib.ada.patron_id)

    def test_a_loan_made_for_another_organization_gets_no_key(self, lib):
        """Lent at the self-check account another organization runs: the
        data-sharing log ties it to the patron, so it leads nowhere else."""
        from app.models import LibraryDataRecipient, LibraryLoan, LibrarySelfCheckAccount

        recipient = LibraryDataRecipient(organization_id=lib.oid, name="State ILL", purpose="Interlibrary loan")
        lib.db.add(recipient)
        lib.db.flush()
        account = LibrarySelfCheckAccount(organization_id=lib.oid, name="ILL gateway", login="scillgateway1",
                                          password_hash="x", recipient_id=recipient.recipient_id)
        lib.db.add(account)
        lib.db.flush()
        made_for = _lend(lib, lib.copies.g1, lib.ada)
        own = _lend(lib, lib.copies.g2, lib.ada)
        lib.db.query(LibraryLoan).filter(LibraryLoan.loan_id == uuid.UUID(made_for["loan_id"])).update(
            {"lent_at_self_check_id": account.self_check_account_id, "lent_via": "self_check"},
        )
        lib.db.commit()
        _back(lib, lib.copies.g1)
        _back(lib, lib.copies.g2)
        assert _run(lib).loans == 2
        assert _loan(lib, made_for).borrower_key is None
        assert _loan(lib, own).borrower_key == library_privacy.borrower_key(lib.oid, lib.ada.patron_id)


class TestSetting:
    def test_the_setting_is_checked_and_never_is_kept(self, lib):
        from app.models import LibrarySettings

        assert _desk(lib, "get", "/settings")["anonymize_after_days"] == 0
        # The first settings saved: "never" counts as a change from the default.
        assert _setting(lib, None)["anonymize_after_days"] is None
        assert lib.db.query(LibrarySettings.anonymize_after_days).filter(
            LibrarySettings.organization_id == lib.oid,
        ).scalar() is None
        assert _setting(lib, 30)["anonymize_after_days"] == 30
        for bad in (-1, 3651, "soon", 1.5):
            _setting(lib, bad, 422)
        assert _desk(lib, "get", "/settings")["anonymize_after_days"] == 30

    def test_the_database_keeps_it_straight(self, lib):
        from sqlalchemy.exc import IntegrityError

        from app.models import LibraryHold, LibraryLoan

        now = datetime.now(timezone.utc)
        bad = [
            LibraryLoan(organization_id=lib.oid, patron_id=lib.ada.patron_id, loaned_at=now, due_at=now + timedelta(1),
                        returned_at=now, anonymized_at=now),
            LibraryLoan(organization_id=lib.oid, loaned_at=now, due_at=now + timedelta(1), anonymized_at=now),
            # A loan that names its patron holding their borrower key.
            LibraryLoan(organization_id=lib.oid, patron_id=lib.ada.patron_id, loaned_at=now,
                        due_at=now + timedelta(1), borrower_key=library_privacy.borrower_key(lib.oid, lib.ada.patron_id)),
            LibraryHold(organization_id=lib.oid, bib_record_id=lib.guide.bib_record_id, patron_id=lib.ada.patron_id,
                        status="waiting", anonymized_at=now),
        ]
        for row in bad:
            with pytest.raises(IntegrityError):
                with lib.db.begin_nested():
                    lib.db.add(row)
                    lib.db.flush()

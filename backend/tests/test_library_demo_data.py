"""The Library demo library (services/sandbox_seeder/library.py): what a demo
organization, or an install with sample data, opens to in the Library app.

It is built through the importer and the desk, so these tests check what a
librarian would find: the records and copies, rules that lend each kind of
copy as it should be lent, patrons in each state, loans current and overdue,
a fine, a queue of holds and a copy on the hold shelf. And that nothing in it
can reach a real person, and that it never lands on a library in use.
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from tests.conftest import enable_app


@pytest.fixture
def org(db_session):
    from app.models import Organization, User

    org = Organization(name="Demo Library", slug=f"demo-lib-{uuid.uuid4().hex[:8]}", is_demo=True, status="active",
                       timezone="America/New_York")
    admin = User(email=f"admin-{uuid.uuid4().hex[:6]}@example.org", display_name="Demo Admin", status="active")
    db_session.add_all([org, admin])
    db_session.flush()
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    org.admin_id = admin.user_id
    return org


def _seed(db_session, org) -> dict:
    from app.services.sandbox_seeder import seed_library

    result = seed_library(db_session, org_id=org.organization_id, admin_user_id=org.admin_id)
    db_session.commit()
    return result


@pytest.fixture
def seeded(db_session, org):
    return _seed(db_session, org)


def _copy(db_session, org, title, n=0):
    from app.models import BibHolding, BibItem, BibRecord

    return (
        db_session.query(BibItem)
        .join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .join(BibRecord, BibRecord.bib_record_id == BibHolding.bib_record_id)
        .filter(BibItem.organization_id == org.organization_id, BibRecord.title == title)
        .order_by(BibItem.barcode)
        .all()[n]
    )


def _patron(db_session, org, given):
    from app.models import LibraryPatron

    return db_session.query(LibraryPatron).filter_by(organization_id=org.organization_id, given_names=given).one()


def _open_loan(db_session, org, title, n=0):
    from app.models import LibraryLoan

    item = _copy(db_session, org, title, n)
    return db_session.query(LibraryLoan).filter_by(item_id=item.item_id, returned_at=None).one()


class TestTheFile:
    """The MARC file the demo is imported from."""

    def test_every_record_reads_back_whole(self):
        from app.services import marc_crosswalk as mc
        from app.services.sandbox_seeder import library

        for t in library._TITLES:
            assert len(library._fixed_field(t)) == 40, t.title
        data, barcodes = library.demo_marc()
        records, errors = mc.read_records(data)
        assert errors == []
        assert len(records) == len(library._TITLES)
        assert len(set(barcodes)) == len(barcodes)
        for _, record in records:
            mapped = mc.to_library(record)
            assert mapped.warnings == []
            assert mapped.columns["call_number"]
            assert all(item.barcode for holding in mapped.holdings for item in holding.items)
            assert {h.location_code for h in mapped.holdings} <= set(library._SHELVING)

    def test_the_magazine_is_a_serial_and_the_rest_books(self):
        from app.services import marc_crosswalk as mc
        from app.services.sandbox_seeder import library

        records, _ = mc.read_records(library.demo_marc()[0])
        kinds = {mc.to_library(r).columns["title"]: mc.to_library(r).columns["record_type"] for _, r in records}
        assert kinds.pop("National geographic magazine") == "serial"
        assert set(kinds.values()) == {"book"}


class TestTheLibrary:
    def test_what_it_holds(self, db_session, org, seeded):
        from app.models import BibCopyNote, BibRecord, LibraryName, LibrarySubject

        assert seeded["skipped"] is False
        assert (seeded["records"], seeded["copies"], seeded["patrons"]) == (39, 45, 12)
        oid = org.organization_id
        assert db_session.query(BibRecord).filter_by(organization_id=oid).count() == 39
        # Names and subjects became authorities, each once.
        twain = db_session.query(LibraryName).filter_by(organization_id=oid, heading="Twain, Mark, 1835-1910")
        assert twain.count() == 1
        assert db_session.query(LibrarySubject).filter_by(organization_id=oid).count() == seeded["subjects"] > 20
        # The special-collections copy of Darwin carries its provenance.
        note = db_session.query(BibCopyNote).filter_by(organization_id=oid).one()
        assert note.note_type == "provenance"
        assert "Friends of the Library" in note.text

    def test_each_copy_is_typed_by_where_it_is_shelved(self, db_session, org, seeded):
        moby = _copy(db_session, org, "Moby-Dick, or, The whale")
        assert (moby.material_type.code, moby.loan_type.code, moby.replacement_cost) == ("BOOK", "STD", Decimal("25.00"))
        magazine = _copy(db_session, org, "National geographic magazine")
        assert (magazine.material_type.code, magazine.loan_type.code) == ("PER", "SHORT")
        assert magazine.enumeration == "no. 1"
        dictionary = _copy(db_session, org, "An American dictionary of the English language")
        assert dictionary.loan_type.code == "NFL"
        rare = _copy(db_session, org, "On the origin of species by means of natural selection", 1)
        assert (rare.loan_type.code, rare.replacement_cost) == ("RR", None)

    def test_the_rules_lend_each_kind_of_copy_as_it_should_be(self, db_session, org, seeded):
        from app.services import library_circulation_rules as rules

        adult, child = _patron(db_session, org, "Carmen"), _patron(db_session, org, "Hiro")
        novel = _copy(db_session, org, "Wuthering Heights")
        lent = rules.resolve(db_session, org.organization_id, novel, adult)
        assert (lent.loanable, lent.policy.name, lent.policy.fine_policy.name) == (True, "Standard loan", "Standard fines")
        to_child = rules.resolve(db_session, org.organization_id, novel, child)
        assert (to_child.policy.name, to_child.policy.fine_policy) == ("Children's loan", None)
        magazine = rules.resolve(db_session, org.organization_id,
                                 _copy(db_session, org, "National geographic magazine", 2), adult)
        assert (magazine.policy.name, magazine.policy.loan_period, magazine.policy.loan_period_unit) == (
            "Short loan", 7, "days")
        for title, n in (("An American dictionary of the English language", 0),
                         ("On the origin of species by means of natural selection", 1)):
            assert rules.resolve(db_session, org.organization_id, _copy(db_session, org, title, n), adult).loanable is False

    def test_patrons_in_every_state_and_none_reachable(self, db_session, org, seeded):
        from app.models import LibraryPatron, LibraryPatronBlock
        from app.services import library_patrons, library_time

        today = library_time.today(db_session, org.organization_id)
        patrons = db_session.query(LibraryPatron).filter_by(organization_id=org.organization_id).all()
        # No email, so notices are letters to print and nothing is sent; no
        # PIN, so the public catalog account needs staff to set one.
        assert all(p.email is None and p.pin_hash is None for p in patrons)
        assert {p.category.code for p in patrons} == {"ADULT", "CHILD", "RES", "STAFF"}
        assert library_patrons.is_expired(_patron(db_session, org, "Frances"), today)
        block = db_session.query(LibraryPatronBlock).one()
        assert block.patron.given_names == "Leela"
        assert library_patrons.block_in_force(block.patron, today) is not None
        assert _patron(db_session, org, "Iris").research_topic

    def test_a_month_at_the_desk(self, db_session, org, seeded):
        from app.services import library_fines, library_loans, library_time

        now = library_time.now()
        assert (seeded["loans_open"], seeded["loans_returned"], seeded["fines"]) == (12, 2, 1)
        assert library_loans.is_overdue(_open_loan(db_session, org, "Walden, or, Life in the woods"), now)
        assert library_loans.is_overdue(_open_loan(db_session, org, "The great Gatsby"), now)
        assert not library_loans.is_overdue(_open_loan(db_session, org, "Moby-Dick, or, The whale"), now)
        due_soon = _open_loan(db_session, org, "The time machine").due_at
        assert now < due_soon < now + timedelta(days=4)
        # A child's overdue loan is under the policy that never fines.
        treasure = _open_loan(db_session, org, "Treasure Island")
        assert library_loans.is_overdue(treasure, now) and treasure.loan_policy.fine_policy is None
        # Dracula came back late, and Ben owes for it, within what still lets him borrow.
        ben = _patron(db_session, org, "Ben")
        owed = library_fines.balance(db_session, org.organization_id, ben.patron_id)
        assert Decimal(0) < owed < Decimal("10.00")
        assert library_fines.owing_problem(db_session, org.organization_id, ben, "borrow") is None

    def test_holds_queue_and_one_waits_on_the_shelf(self, db_session, org, seeded):
        from app.models import LibraryHold

        oid = org.organization_id
        shelf = _copy(db_session, org, "Little women")
        assert shelf.status == "awaiting_pickup"
        ready = db_session.query(LibraryHold).filter_by(organization_id=oid, item_id=shelf.item_id).one()
        assert (ready.patron.given_names, ready.status) == ("Iris", "ready")
        assert ready.pickup_by is not None
        walden = _copy(db_session, org, "Walden, or, Life in the woods").holding.record
        queue = (db_session.query(LibraryHold).filter_by(organization_id=oid, bib_record_id=walden.bib_record_id)
                 .order_by(LibraryHold.placed_at).all())
        assert [h.patron.given_names for h in queue] == ["Duc", "Elias"]

    def test_staff_can_lend_from_it_at_once(self, db_session, org, seeded):
        from app.services import library_desk, library_time

        lent = library_desk.lend(db_session, org.organization_id, _patron(db_session, org, "Ada"),
                                 _copy(db_session, org, "The awakening"), user_id=org.admin_id, now=library_time.now())
        assert lent.loan.loan_policy.name == "Standard loan"

    def test_the_public_catalog_stays_off(self, db_session, org, seeded):
        from app.models import DiscoverConfig, LibrarySettings

        config = db_session.query(DiscoverConfig).filter_by(organization_id=org.organization_id).first()
        assert config is None or config.library_catalog_enabled is False
        settings = db_session.query(LibrarySettings).filter_by(organization_id=org.organization_id).one()
        assert settings.catalog_accounts_enabled is False
        assert settings.closed_weekdays == [7]


class TestOnlyOnAFreshLibrary:
    def test_seeding_twice_adds_nothing(self, db_session, org, seeded):
        from app.models import BibRecord, LibraryLoan

        again = _seed(db_session, org)
        assert again == {"skipped": True, "reason": "the library has records, patrons or loan rules already"}
        assert db_session.query(BibRecord).filter_by(organization_id=org.organization_id).count() == 39
        assert db_session.query(LibraryLoan).filter_by(organization_id=org.organization_id).count() == 14

    @pytest.mark.parametrize("kind", ["record", "patron", "policy"])
    def test_a_library_in_use_or_set_up_is_left_alone(self, db_session, org, kind):
        from app.models import BibRecord, LibraryLoanPolicy, LibraryPatron, ShelvingLocation

        oid = org.organization_id
        db_session.add({
            "record": lambda: BibRecord(organization_id=oid, title="Our own book"),
            "patron": lambda: LibraryPatron(organization_id=oid, family_name="Reader"),
            "policy": lambda: LibraryLoanPolicy(organization_id=oid, name="Ours", loan_period=2,
                                                loan_period_unit="weeks"),
        }[kind]())
        db_session.commit()
        assert _seed(db_session, org)["skipped"] is True
        assert db_session.query(ShelvingLocation).filter_by(organization_id=oid).count() == 0

    def test_not_without_the_library_app(self, db_session, org):
        from app.models import BibRecord

        enable_app(db_session, org.organization_id, "library", enabled=False)
        db_session.commit()
        assert _seed(db_session, org) == {"skipped": True, "reason": "the Library app is off"}
        assert db_session.query(BibRecord).filter_by(organization_id=org.organization_id).count() == 0

    def test_types_the_library_has_are_kept(self, db_session, org):
        from app.models import LibraryLoanType

        oid = org.organization_id
        db_session.add(LibraryLoanType(organization_id=oid, code="std", name="Regular"))
        db_session.commit()
        _seed(db_session, org)
        types = db_session.query(LibraryLoanType).filter_by(organization_id=oid).all()
        assert sorted(t.name for t in types) == ["Not for loan", "Reading room only", "Regular", "Short loan"]
        assert _copy(db_session, org, "Dracula").loan_type.name == "Regular"


def test_the_install_seeds_it_after_the_collection():
    from seeds.seed_demo_collection import STEPS

    assert [s[2] for s in STEPS].index("seed_library") > [s[2] for s in STEPS].index("seed_condition_reports")

"""Library catalog under enforced row-level security.

Runs as the NOBYPASSRLS application role (rls_db_session / rls_client), the
same way tests/test_rls_cross_org_isolation.py does, with two organizations
that each hold a record with a holding, an item, a subject, a name, a
shelving location, and a media file on the record and on the item.
Nothing here grants platform.admin, which reads across organizations by
design.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import ANY
from uuid import uuid4

import pytest
from sqlalchemy import text

from tests.conftest import (
    AuthenticatedClient,
    _RLS_TEST_ROLE,
    _create_permission,
    _create_role_permission,
    enable_app,
)

_PERMISSIONS = (
    "library.view", "library.create", "library.edit", "library.delete",
    "library.patrons.view", "library.patrons.edit", "library.patrons.delete",
    "library.circulation.view", "library.circulation.edit", "library.circulation.manage",
)

_TABLES = [
    ("library.bib_records", "bib_record_id", "record_id"),
    ("library.bib_holdings", "holding_id", "holding_id"),
    ("library.bib_items", "item_id", "item_id"),
    ("library.bib_record_subjects", "bib_record_id", "record_id"),
    ("library.bib_record_names", "bib_record_id", "record_id"),
    ("library.names", "name_id", "name_id"),
    ("library.subjects", "subject_id", "subject_id"),
    ("library.shelving_locations", "location_id", "location_id"),
    ("library.bib_record_media", "bib_record_id", "record_id"),
    ("library.bib_item_media", "item_id", "item_id"),
    ("library.bib_copy_notes", "copy_note_id", "copy_note_id"),
    ("library.library_settings", "organization_id", "org_id"),
    ("library.material_types", "material_type_id", "material_type_id"),
    ("library.loan_types", "loan_type_id", "loan_type_id"),
    ("library.patron_categories", "patron_category_id", "patron_category_id"),
    ("library.patrons", "patron_id", "patron_id"),
    ("library.patron_blocks", "block_id", "block_id"),
    ("library.requests", "request_id", "request_id"),
    ("library.request_uses", "use_id", "use_id"),
    ("library.visits", "visit_id", "visit_id"),
    ("library.loans", "loan_id", "loan_id"),
    ("library.closures", "closure_id", "closure_id"),
    ("library.holds", "hold_id", "hold_id"),
    ("library.notices", "notice_id", "notice_id"),
    ("library.fine_policies", "fine_policy_id", "fine_policy_id"),
    ("library.charges", "charge_id", "charge_id"),
    ("library.charge_actions", "action_id", "action_id"),
    ("library.self_check_accounts", "self_check_account_id", "self_check_account_id"),
    ("library.data_recipients", "recipient_id", "recipient_id"),
    ("library.patron_consents", "consent_id", "consent_id"),
    ("library.disclosures", "disclosure_id", "disclosure_id"),
]


# The library's sign-in service, off and unset (services/library_patron_oidc.py);
# its redirect address, checked in tests/test_library_patron_oidc.py.
_OIDC_OFF = {
    "catalog_oidc_enabled": False, "catalog_oidc_label": None, "catalog_oidc_issuer": None,
    "catalog_oidc_client_id": None, "catalog_oidc_client_secret_set": False, "catalog_oidc_redirect_uri": ANY,
}


def _seed(session, *, name, slug):
    from app.models import (
        BibCopyNote,
        BibHolding,
        BibItem,
        BibItemMedia,
        BibRecord,
        BibRecordMedia,
        BibRecordName,
        BibRecordSubject,
        LibraryCharge,
        LibraryChargeAction,
        LibraryClosure,
        LibraryDataRecipient,
        LibraryDisclosure,
        LibraryFinePolicy,
        LibraryHold,
        LibraryLoan,
        LibraryLoanType,
        LibraryMaterialType,
        LibraryName,
        LibraryNotice,
        LibraryPatron,
        LibraryPatronBlock,
        LibraryPatronCategory,
        LibraryPatronConsent,
        LibraryRequest,
        LibraryRequestUse,
        LibrarySelfCheckAccount,
        LibrarySettings,
        LibraryVisit,
        LibrarySubject,
        Media,
        Organization,
        OrganizationMembership,
        Role,
        ShelvingLocation,
        User,
    )
    from app.services.auth_utils import generate_access_token

    org = Organization(name=name, slug=slug, is_demo=False, status="active")
    session.add(org)
    session.flush()
    role = Role(role_key=f"lib-{slug}", display_name="Librarian", description="", is_system=False)
    session.add(role)
    session.flush()
    for key in _PERMISSIONS:
        _create_role_permission(session, role, _create_permission(session, key))
    user = User(
        email=f"librarian@{slug}.example.com", password_hash="x", status="active",
        email_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    session.add(OrganizationMembership(
        organization_id=org.organization_id, user_id=user.user_id,
        role="admin", role_id=role.role_id, status="active",
    ))
    enable_app(session, org.organization_id, "library")
    subject = LibrarySubject(organization_id=org.organization_id, heading=f"{name} subject")
    person = LibraryName(organization_id=org.organization_id, heading=f"{name} author")
    location = ShelvingLocation(organization_id=org.organization_id, name=f"{name} stacks", code="STACKS")
    media = Media(
        organization_id=org.organization_id, s3_key=f"orgs/{org.organization_id}/media/{uuid4().hex}.jpg",
        filename=f"{name}-cover.jpg", file_size=10, mime_type="image/jpeg", media_type="image",
        processing_status="completed",
    )
    material = LibraryMaterialType(organization_id=org.organization_id, name="Braille volume")
    loan = LibraryLoanType(organization_id=org.organization_id, name="Standard loan")
    category = LibraryPatronCategory(organization_id=org.organization_id, name="Visiting researcher")
    session.add_all([subject, person, location, media, material, loan, category])
    session.flush()
    patron = LibraryPatron(organization_id=org.organization_id, family_name=f"{name} reader",
                           card_number="SHARED-CARD", category_id=category.patron_category_id)
    session.add(patron)
    session.flush()
    # A lifted block: it stays as the patron's record but stops nothing.
    block = LibraryPatronBlock(organization_id=org.organization_id, patron_id=patron.patron_id,
                               reason=f"{name} reason", lifted_at=datetime.now(timezone.utc))
    session.add(block)
    session.flush()
    record = BibRecord(organization_id=org.organization_id, title=f"{name} book", record_type="braille")
    session.add(record)
    session.flush()
    holding = BibHolding(organization_id=org.organization_id, bib_record_id=record.bib_record_id,
                         call_number=f"{name}-CALL", location_id=location.location_id)
    session.add(holding)
    session.flush()
    item = BibItem(organization_id=org.organization_id, holding_id=holding.holding_id, barcode="SHARED-BARCODE",
                   material_type_id=material.material_type_id, loan_type_id=loan.loan_type_id)
    session.add(item)
    session.flush()
    session.add(BibRecordSubject(
        organization_id=org.organization_id, bib_record_id=record.bib_record_id, subject_id=subject.subject_id,
    ))
    session.add(BibRecordName(
        organization_id=org.organization_id, bib_record_id=record.bib_record_id, name_id=person.name_id, role="author",
    ))
    session.add(BibRecordMedia(bib_record_id=record.bib_record_id, media_id=media.media_id, is_primary=True,
                               usage_type="cover"))
    session.add(BibItemMedia(item_id=item.item_id, media_id=media.media_id, is_primary=True, usage_type="binding"))
    note = BibCopyNote(organization_id=org.organization_id, bib_record_id=record.bib_record_id, item_id=item.item_id,
                       note_type="provenance", text=f"{name} provenance")
    session.add(note)
    session.add(LibrarySettings(organization_id=org.organization_id, marc_org_code=f"Xx{name}"))
    # A finished request, so the copy is back on the shelf for the API tests.
    now = datetime.now(timezone.utc)
    request = LibraryRequest(organization_id=org.organization_id, patron_id=patron.patron_id, item_id=item.item_id,
                             status="completed", notes=f"{name} request", closed_at=now)
    session.add(request)
    session.flush()
    use = LibraryRequestUse(organization_id=org.organization_id, request_id=request.request_id,
                            issued_at=now, returned_at=now)
    session.add(use)
    # A loan, checked in, so the copy is on the shelf for the API tests.
    lent = LibraryLoan(organization_id=org.organization_id, patron_id=patron.patron_id, item_id=item.item_id,
                       loaned_at=now, due_at=now + timedelta(days=21), returned_at=now)
    session.add(lent)
    # A visit today, signed out, for the statistics and the register.
    visit = LibraryVisit(organization_id=org.organization_id, patron_id=patron.patron_id,
                         signed_in_at=now, signed_out_at=now)
    session.add(visit)
    closure = LibraryClosure(organization_id=org.organization_id, name=f"{name} holiday",
                             starts_on=date(2026, 12, 25), ends_on=date(2026, 12, 25), every_year=True)
    session.add(closure)
    # A hold, cancelled, so the copy stays on the shelf for the API tests.
    hold = LibraryHold(organization_id=org.organization_id, patron_id=patron.patron_id,
                       bib_record_id=record.bib_record_id, status="cancelled", placed_at=now, closed_at=now,
                       notes=f"{name} hold")
    session.add(hold)
    session.flush()
    notice = LibraryNotice(organization_id=org.organization_id, patron_id=patron.patron_id, kind="due_soon",
                           loan_id=lent.loan_id, about_on=date(2026, 12, 20), title=f"{name} book",
                           batch_id=uuid4(), status="no_address")
    session.add(notice)
    fine_policy = LibraryFinePolicy(organization_id=org.organization_id, name=f"{name} fines",
                                    overdue_fine=Decimal("0.25"))
    session.add(fine_policy)
    # A charge, part paid.
    charge = LibraryCharge(organization_id=org.organization_id, patron_id=patron.patron_id, kind="manual",
                           description=f"{name} card", amount=Decimal("3.00"), outstanding=Decimal("2.00"),
                           created_at=now)
    session.add(charge)
    session.flush()
    paid = LibraryChargeAction(organization_id=org.organization_id, charge_id=charge.charge_id, kind="payment",
                               amount=Decimal("1.00"), method="cash", batch_id=uuid4(), created_at=now)
    session.add(paid)
    recipient = LibraryDataRecipient(organization_id=org.organization_id, name=f"{name} ILL",
                                     purpose="Interlibrary loan")
    session.add(recipient)
    session.flush()
    machine = LibrarySelfCheckAccount(organization_id=org.organization_id, name=f"{name} machine",
                                      login=f"sc{slug.replace('-', '')[:10]}rls", password_hash="x",
                                      recipient_id=recipient.recipient_id)
    session.add(machine)
    session.flush()
    consent = LibraryPatronConsent(organization_id=org.organization_id, patron_id=patron.patron_id,
                                   recipient_id=recipient.recipient_id, given_how="desk")
    disclosure = LibraryDisclosure(organization_id=org.organization_id, channel="sip2",
                                   recipient_id=recipient.recipient_id, patron_id=patron.patron_id,
                                   self_check_account_id=machine.self_check_account_id, what="Patron status")
    session.add_all([consent, disclosure])
    session.flush()
    return SimpleNamespace(
        org_id=org.organization_id,
        record_id=record.bib_record_id,
        holding_id=holding.holding_id,
        item_id=item.item_id,
        subject_id=subject.subject_id,
        name_id=person.name_id,
        location_id=location.location_id,
        media_id=media.media_id,
        copy_note_id=note.copy_note_id,
        material_type_id=material.material_type_id,
        loan_type_id=loan.loan_type_id,
        patron_category_id=category.patron_category_id,
        patron_id=patron.patron_id,
        block_id=block.block_id,
        request_id=request.request_id,
        use_id=use.use_id,
        visit_id=visit.visit_id,
        loan_id=lent.loan_id,
        closure_id=closure.closure_id,
        hold_id=hold.hold_id,
        notice_id=notice.notice_id,
        fine_policy_id=fine_policy.fine_policy_id,
        charge_id=charge.charge_id,
        action_id=paid.action_id,
        self_check_account_id=machine.self_check_account_id,
        recipient_id=recipient.recipient_id,
        consent_id=consent.consent_id,
        disclosure_id=disclosure.disclosure_id,
        title=record.title,
        token=generate_access_token(
            user_id=str(user.user_id), email=user.email,
            active_organization_id=str(org.organization_id), expires_minutes=60,
        ),
    )


@pytest.fixture
def tenants(rls_db_session):
    connection = rls_db_session.connection()
    connection.execute(text("RESET ROLE"))
    try:
        alpha = _seed(rls_db_session, name="Alpha", slug=f"alpha-{uuid4().hex[:8]}")
        beta = _seed(rls_db_session, name="Beta", slug=f"beta-{uuid4().hex[:8]}")
        rls_db_session.commit()
    finally:
        connection.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
    return alpha, beta


def _base(org_id):
    return f"/api/organizations/{org_id}/library/records"


class TestPoliciesAtTheSqlLevel:
    @pytest.mark.parametrize("table", [t for t, _, _ in _TABLES])
    def test_rls_is_enabled_forced_and_has_a_policy(self, rls_db_session, table):
        schema, name = table.split(".")
        row = rls_db_session.execute(text("""
            SELECT c.relrowsecurity, c.relforcerowsecurity,
                   (SELECT count(*) FROM pg_policies p WHERE p.schemaname = :s AND p.tablename = :t)
            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = :s AND c.relname = :t
        """), {"s": schema, "t": name}).one()
        assert row[0] and row[1] and row[2] >= 1, f"{table}: rls={row[0]} forced={row[1]} policies={row[2]}"

    @pytest.mark.parametrize("table,column,attr", _TABLES)
    def test_lookup_by_id_alone_cannot_cross_orgs(self, rls_db_session, tenants, table, column, attr):
        alpha, beta = tenants
        rls_db_session.execute(text("RESET ROLE"))
        try:
            assert rls_db_session.execute(
                text(f"SELECT count(*) FROM {table} WHERE {column} = :id"), {"id": str(getattr(beta, attr))}
            ).scalar() == 1
        finally:
            rls_db_session.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
        rls_db_session.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": str(alpha.org_id)})
        assert rls_db_session.execute(
            text(f"SELECT count(*) FROM {table} WHERE {column} = :id"), {"id": str(getattr(beta, attr))}
        ).scalar() == 0
        assert rls_db_session.execute(
            text(f"SELECT count(*) FROM {table} WHERE {column} = :id"), {"id": str(getattr(alpha, attr))}
        ).scalar() == 1

    def test_cannot_insert_into_another_org(self, rls_db_session, tenants):
        alpha, beta = tenants
        rls_db_session.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": str(alpha.org_id)})
        nested = rls_db_session.begin_nested()
        with pytest.raises(Exception):
            rls_db_session.execute(text("""
                INSERT INTO library.bib_records (organization_id, title, record_type)
                VALUES (:o, 'planted', 'book')
            """), {"o": str(beta.org_id)})
        nested.rollback()


class TestApiUnderRls:
    def test_list_returns_only_own_org(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        r = as_alpha.get(_base(alpha.org_id))
        assert r.status_code == 200, r.text[:300]
        titles = [v["title"] for v in r.get_json()["items"]]
        assert titles == [alpha.title]
        # Searching by the other tenant's call number or the shared barcode
        # finds only this tenant's record.
        assert as_alpha.get(f"{_base(alpha.org_id)}?q=Beta-CALL").get_json()["total"] == 0
        assert [v["title"] for v in as_alpha.get(f"{_base(alpha.org_id)}?q=SHARED-BARCODE").get_json()["items"]] == [alpha.title]

    def test_patrons_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        patrons = f"/api/organizations/{alpha.org_id}/library/patrons"
        r = as_alpha.get(f"{patrons}?q=SHARED-CARD")
        assert r.status_code == 200, r.text[:300]
        assert [p["family_name"] for p in r.get_json()["items"]] == ["Alpha reader"]
        assert as_alpha.get(f"{patrons}/{beta.patron_id}").status_code == 404
        assert as_alpha.patch(f"{patrons}/{beta.patron_id}", json={"notes": "x"}).status_code == 404
        assert as_alpha.delete(f"{patrons}/{beta.patron_id}").status_code == 404
        # Another library's category cannot be given, and its card number is free here.
        r = as_alpha.post(patrons, json={"family_name": "New", "category_id": str(beta.patron_category_id)})
        assert r.status_code == 400
        r = as_alpha.patch(f"{patrons}/{alpha.patron_id}", json={"card_number": "shared-card"})
        assert r.status_code == 200 and r.get_json()["category_name"] == "Visiting researcher"
        categories = as_alpha.get(f"/api/organizations/{alpha.org_id}/library/patron-categories").get_json()
        assert [(c["name"], c["patron_count"]) for c in categories["items"]] == [("Visiting researcher", 1)]

    def test_blocks_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        patrons = f"/api/organizations/{alpha.org_id}/library/patrons"
        listed = as_alpha.get(f"{patrons}/{alpha.patron_id}/blocks")
        assert listed.status_code == 200, listed.text[:300]
        assert [(b["reason"], b["state"]) for b in listed.get_json()["items"]] == [("Alpha reason", "lifted")]
        # Another library's patron, or its block named under this library's patron.
        assert as_alpha.get(f"{patrons}/{beta.patron_id}/blocks").status_code == 404
        assert as_alpha.post(f"{patrons}/{beta.patron_id}/blocks", json={"reason": "x"}).status_code == 404
        for path in (f"{alpha.patron_id}/blocks/{beta.block_id}", f"{beta.patron_id}/blocks/{beta.block_id}"):
            assert as_alpha.patch(f"{patrons}/{path}", json={"reason": "x"}).status_code == 404
            assert as_alpha.delete(f"{patrons}/{path}").status_code == 404
        # A block placed here, under the app role, stops this library's patron only.
        r = as_alpha.post(f"{patrons}/{alpha.patron_id}/blocks", json={"reason": "Damage", "message": "Please see us"})
        assert r.status_code == 201, r.text[:300]
        blocked = as_alpha.get(f"{patrons}?status=blocked").get_json()["items"]
        assert [(p["family_name"], p["blocked"]) for p in blocked] == [("Alpha reader", True)]
        r = as_alpha.post(
            f"/api/organizations/{alpha.org_id}/library/requests",
            json={"card_number": "SHARED-CARD", "barcode": "SHARED-BARCODE"},
        )
        assert r.status_code == 409 and "Please see us" in r.text and "Damage" not in r.text

    def test_loans_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        lib = f"/api/organizations/{alpha.org_id}/library"
        listed = as_alpha.get(f"{lib}/loans?status=all")
        assert listed.status_code == 200, listed.text[:300]
        assert [x["loan_id"] for x in listed.get_json()["items"]] == [str(alpha.loan_id)]
        assert as_alpha.get(f"{lib}/loans/{beta.loan_id}").status_code == 404
        assert as_alpha.post(f"{lib}/loans/{beta.loan_id}/renew", json={}).status_code == 404
        # A rule that lends everything, made here under the app role.
        policy = as_alpha.post(f"{lib}/loan-policies", json={"name": "Standard", "loan_period": 2, "loan_period_unit": "weeks"})
        assert policy.status_code == 201, policy.text[:300]
        assert as_alpha.post(f"{lib}/circulation-rules", json={"loan_policy_id": policy.get_json()["loan_policy_id"]}).status_code == 201
        # The card and barcode both libraries use lend this library's copy to its patron.
        r = as_alpha.post(f"{lib}/loans", json={"card_number": "shared-card", "barcode": "SHARED-BARCODE"})
        assert r.status_code == 201, r.text[:300]
        assert (r.get_json()["patron"]["display_name"], r.get_json()["item"]["title"]) == ("Alpha reader", "Alpha book")
        for body in ({"patron_id": str(beta.patron_id), "barcode": "SHARED-BARCODE"},
                     {"card_number": "SHARED-CARD", "item_id": str(beta.item_id)}):
            assert as_alpha.post(f"{lib}/loans", json=body).status_code == 400, body
        back = as_alpha.post(f"{lib}/loans/check-in", json={"barcode": "SHARED-BARCODE"})
        assert back.status_code == 200 and back.get_json()["returned_at"]
        # Another library's copy cannot be checked in here.
        assert as_alpha.post(f"{lib}/loans/check-in", json={"item_id": str(beta.item_id)}).status_code == 400

    def test_closures_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        cal = f"/api/organizations/{alpha.org_id}/library/calendar"
        got = as_alpha.get(cal)
        assert got.status_code == 200, got.text[:300]
        assert [c["name"] for c in got.get_json()["closures"]] == ["Alpha holiday"]
        for method in ("patch", "delete"):
            r = getattr(as_alpha, method)(f"{cal}/closures/{beta.closure_id}", json={"name": "x"})
            assert r.status_code == 404, method
        days = as_alpha.get(f"{cal}/days?from=2026-12-25&to=2026-12-25").get_json()["items"]
        assert days[0]["closed_because"] == "Alpha holiday"
        # Saved here under the app role: weekdays, a closure, moving loans.
        assert as_alpha.put(f"{cal}/weekdays", json={"closed_weekdays": [7]}).status_code == 200
        assert as_alpha.post(f"{cal}/closures", json={"name": "Stocktaking", "starts_on": "2026-12-28"}).status_code == 201
        assert as_alpha.post(f"{cal}/move-due-dates", json={}).get_json() == {"moved": 0}

    def test_holds_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        lib = f"/api/organizations/{alpha.org_id}/library"
        listed = as_alpha.get(f"{lib}/holds?status=all")
        assert listed.status_code == 200, listed.text[:300]
        assert [x["notes"] for x in listed.get_json()["items"]] == ["Alpha hold"]
        assert as_alpha.get(f"{lib}/holds/{beta.hold_id}").status_code == 404
        assert as_alpha.patch(f"{lib}/holds/{beta.hold_id}", json={"notes": "x"}).status_code == 404
        assert as_alpha.post(f"{lib}/holds/{beta.hold_id}/cancel", json={}).status_code == 404
        policy = as_alpha.post(f"{lib}/loan-policies", json={"name": "Standard", "loan_period": 2, "loan_period_unit": "weeks"})
        assert as_alpha.post(f"{lib}/circulation-rules", json={"loan_policy_id": policy.get_json()["loan_policy_id"]}).status_code == 201
        # Placed here under the app role, by the card and barcode both libraries use.
        r = as_alpha.post(f"{lib}/holds", json={"card_number": "SHARED-CARD", "barcode": "SHARED-BARCODE"})
        assert r.status_code == 201, r.text[:300]
        assert (r.get_json()["patron"]["display_name"], r.get_json()["record"]["title"]) == ("Alpha reader", "Alpha book")
        assert as_alpha.post(f"{lib}/holds", json={"patron_id": str(beta.patron_id), "bib_record_id": str(alpha.record_id)}).status_code == 400
        assert as_alpha.post(f"{lib}/holds", json={"card_number": "SHARED-CARD", "bib_record_id": str(beta.record_id)}).status_code == 400
        pulls = as_alpha.get(f"{lib}/holds/to-pull").get_json()["items"]
        assert [p["item"]["item_id"] for p in pulls] == [str(alpha.item_id)]
        ready = as_alpha.post(f"{lib}/holds/put-aside", json={"barcode": "SHARED-BARCODE"})
        assert ready.status_code == 200 and ready.get_json()["status"] == "ready", ready.text[:300]
        assert as_alpha.post(f"{lib}/holds/put-aside", json={"item_id": str(beta.item_id)}).status_code == 400
        assert as_alpha.post(f"{lib}/holds/clear-shelf", json={}).get_json() == {"expired": 0, "copies": [], "lapsed": 0}
        lent = as_alpha.post(f"{lib}/loans", json={"card_number": "SHARED-CARD", "barcode": "SHARED-BARCODE"})
        assert lent.status_code == 201, lent.text[:300]
        held = as_alpha.get(f"{lib}/holds/{ready.get_json()['hold_id']}").get_json()
        assert (held["status"], held["loan_id"]) == ("fulfilled", lent.get_json()["loan_id"])

    def test_visits_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        visits = f"/api/organizations/{alpha.org_id}/library/visits"
        listed = as_alpha.get(visits)
        assert listed.status_code == 200, listed.text[:300]
        assert [v["visit_id"] for v in listed.get_json()["items"]] == [str(alpha.visit_id)]
        assert as_alpha.post(f"{visits}/{beta.visit_id}/sign-out", json={}).status_code == 404
        assert as_alpha.delete(f"{visits}/{beta.visit_id}").status_code == 404
        assert as_alpha.post(visits, json={"patron_id": str(beta.patron_id)}).status_code == 400
        # The card number both libraries use signs in this library's patron,
        # under the app role, and signing everyone out touches only this library.
        r = as_alpha.post(visits, json={"card_number": "SHARED-CARD"})
        assert r.status_code == 201, r.text[:300]
        assert r.get_json()["patron"]["display_name"] == "Alpha reader"
        assert as_alpha.get(visits).get_json()["signed_in_now"] == 1
        assert as_alpha.post(f"{visits}/sign-out-all").get_json() == {"signed_out": 1}

    def test_requests_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        requests = f"/api/organizations/{alpha.org_id}/library/requests"
        listed = as_alpha.get(requests)
        assert listed.status_code == 200, listed.text[:300]
        assert [r["notes"] for r in listed.get_json()["items"]] == ["Alpha request"]
        assert as_alpha.get(f"{requests}/{beta.request_id}").status_code == 404
        assert as_alpha.post(f"{requests}/{beta.request_id}/cancel", json={}).status_code == 404
        # The card number and barcode both libraries use find this library's.
        r = as_alpha.post(requests, json={"card_number": "shared-card", "barcode": "SHARED-BARCODE"})
        assert r.status_code == 201, r.text[:300]
        placed = r.get_json()
        assert (placed["patron"]["display_name"], placed["item"]["title"]) == ("Alpha reader", "Alpha book")
        assert placed["item"]["location_path"] == "Alpha stacks"
        # Another library's patron or copy cannot be named.
        for body in (
            {"patron_id": str(beta.patron_id), "barcode": "SHARED-BARCODE"},
            {"card_number": "SHARED-CARD", "item_id": str(beta.item_id)},
        ):
            assert as_alpha.post(requests, json=body).status_code == 400, body
        paging = as_alpha.get(f"{requests}/paging").get_json()
        assert [r["request_id"] for r in paging["items"]] == [placed["request_id"]]
        # Statistics count this library's hand-outs only: each seeds one.
        from datetime import date, timedelta
        week = f"start={date.today() - timedelta(days=3)}&end={date.today() + timedelta(days=3)}"
        stats = as_alpha.get(f"{requests}/statistics?{week}")
        assert stats.status_code == 200, stats.text[:300]
        totals = stats.get_json()["totals"]
        assert (totals["checkouts"], totals["unique_users"], totals["registered_users"]) == (1, 1, 1)
        assert (totals["sign_ins"], totals["user_days"]) == (1, 1)
        assert [m["title"] for m in stats.get_json()["most_used"]] == ["Alpha book"]

    def test_other_orgs_record_not_reachable(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        r = as_alpha.get(f"{_base(alpha.org_id)}/{beta.record_id}")
        assert r.status_code == 404
        assert beta.title not in r.text
        r = as_alpha.get(f"{_base(beta.org_id)}/{beta.record_id}")
        assert r.status_code in (403, 404)
        assert beta.title not in r.text

    def test_own_record_detail_shows_only_own_links(self, rls_client, tenants):
        alpha, _ = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        got = as_alpha.get(f"{_base(alpha.org_id)}/{alpha.record_id}").get_json()
        assert [s["heading"] for s in got["subjects"]] == ["Alpha subject"]
        assert [n["heading"] for n in got["names"]] == ["Alpha author"]
        assert got["holdings"][0]["location_name"] == "Alpha stacks"
        assert [i["barcode"] for i in got["holdings"][0]["items"]] == ["SHARED-BARCODE"]
        assert got["holdings"][0]["items"][0]["media_count"] == 1
        media = as_alpha.get(f"{_base(alpha.org_id)}/{alpha.record_id}/media").get_json()["media"]
        assert [m["filename"] for m in media] == ["Alpha-cover.jpg"]

    def test_other_orgs_rows_cannot_be_changed_or_deleted(self, rls_client, rls_db_session, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        b = _base(alpha.org_id)
        assert as_alpha.patch(f"{b}/{beta.record_id}", json={"edition": "hijacked"}).status_code == 404
        assert as_alpha.delete(f"{b}/{beta.record_id}").status_code == 404
        assert as_alpha.post(f"{b}/{beta.record_id}/holdings", json={}).status_code == 404
        assert as_alpha.patch(f"{b}/{beta.record_id}/holdings/{beta.holding_id}", json={"staff_note": "x"}).status_code == 404
        assert as_alpha.delete(f"{b}/{beta.record_id}/holdings/{beta.holding_id}").status_code == 404
        assert as_alpha.patch(
            f"{b}/{beta.record_id}/holdings/{beta.holding_id}/items/{beta.item_id}", json={"status": "missing"}
        ).status_code == 404
        # Mixing own record with the other tenant's holding is refused too.
        assert as_alpha.post(f"{b}/{alpha.record_id}/holdings/{beta.holding_id}/items", json={}).status_code == 404

        rls_db_session.execute(text("RESET ROLE"))
        try:
            row = rls_db_session.execute(text(
                "SELECT r.edition, h.staff_note, i.status FROM library.bib_records r "
                "JOIN library.bib_holdings h ON h.bib_record_id = r.bib_record_id "
                "JOIN library.bib_items i ON i.holding_id = h.holding_id WHERE r.bib_record_id = :id"
            ), {"id": str(beta.record_id)}).one()
        finally:
            rls_db_session.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
        assert row == (None, None, "available")

    def test_cannot_link_another_orgs_authorities_location_or_media(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        b = f"{_base(alpha.org_id)}/{alpha.record_id}"
        assert as_alpha.post(f"{b}/subjects", json={"subject_id": str(beta.subject_id)}).status_code == 404
        assert as_alpha.post(f"{b}/names", json={"name_id": str(beta.name_id)}).status_code == 404
        assert as_alpha.post(f"{b}/holdings", json={"location_id": str(beta.location_id)}).status_code == 400
        assert as_alpha.post(f"{b}/media", json={"media_id": str(beta.media_id)}).status_code == 404
        item_media = f"{b}/holdings/{alpha.holding_id}/items/{alpha.item_id}/media"
        assert as_alpha.post(item_media, json={"media_id": str(beta.media_id)}).status_code == 404

    def test_other_orgs_authorities_and_media_are_not_reachable(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        lib = f"/api/organizations/{alpha.org_id}/library"
        assert [n["heading"] for n in as_alpha.get(f"{lib}/names").get_json()["items"]] == ["Alpha author"]
        assert [s["heading"] for s in as_alpha.get(f"{lib}/subjects").get_json()["items"]] == ["Alpha subject"]
        assert [loc["name"] for loc in as_alpha.get(f"{lib}/locations").get_json()["items"]] == ["Alpha stacks"]
        assert as_alpha.get(f"{lib}/names/{beta.name_id}").status_code == 404
        assert as_alpha.patch(f"{lib}/subjects/{beta.subject_id}", json={"heading": "x"}).status_code == 404
        assert as_alpha.delete(f"{lib}/locations/{beta.location_id}").status_code == 404
        beta_record_media = f"{_base(alpha.org_id)}/{beta.record_id}/media"
        assert as_alpha.get(beta_record_media).status_code == 404
        assert as_alpha.delete(f"{beta_record_media}/{beta.media_id}").status_code == 404

    def test_copy_notes_stay_in_their_organization(self, rls_client, rls_db_session, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        own = f"{_base(alpha.org_id)}/{alpha.record_id}"
        got = as_alpha.get(own).get_json()["copy_notes"]
        assert [(n["text"], n["item_id"]) for n in got] == [("Alpha provenance", str(alpha.item_id))]
        # Another tenant's record, note, holding or item: not found, or not this record's.
        assert as_alpha.post(f"{_base(alpha.org_id)}/{beta.record_id}/copy-notes",
                             json={"note_type": "binding", "text": "x"}).status_code == 404
        assert as_alpha.patch(f"{own}/copy-notes/{beta.copy_note_id}", json={"text": "hijacked"}).status_code == 404
        assert as_alpha.delete(f"{own}/copy-notes/{beta.copy_note_id}").status_code == 404
        assert as_alpha.post(f"{own}/copy-notes", json={"note_type": "binding", "text": "x",
                                                         "item_id": str(beta.item_id)}).status_code == 400
        assert as_alpha.post(f"{own}/copy-notes", json={"note_type": "binding", "text": "x",
                                                         "holding_id": str(beta.holding_id)}).status_code == 400
        made = as_alpha.post(f"{own}/copy-notes", json={"note_type": "binding", "text": "Alpha binding",
                                                         "holding_id": str(alpha.holding_id)})
        assert made.status_code == 201, made.text[:300]
        assert made.get_json()["applies_to"] == "Alpha stacks, Alpha-CALL"

        rls_db_session.execute(text("RESET ROLE"))
        try:
            texts = rls_db_session.execute(text(
                "SELECT text FROM library.bib_copy_notes WHERE bib_record_id = :id"
            ), {"id": str(beta.record_id)}).scalars().all()
        finally:
            rls_db_session.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
        assert texts == ["Beta provenance"]

    def test_notices_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        listed = as_alpha.get(f"/api/organizations/{alpha.org_id}/library/notices")
        assert listed.status_code == 200, listed.text[:300]
        assert [n["title"] for n in listed.get_json()["items"]] == ["Alpha book"]
        assert as_alpha.get(f"/api/organizations/{alpha.org_id}/library/notices?patron_id={beta.patron_id}").get_json()["items"] == []
        assert as_alpha.get(f"/api/organizations/{beta.org_id}/library/notices").status_code == 403

    def test_charges_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        own = f"/api/organizations/{alpha.org_id}/library"
        listed = as_alpha.get(f"{own}/fines/charges?status=all")
        assert listed.status_code == 200, listed.text[:300]
        body = listed.get_json()
        assert [c["description"] for c in body["items"]] == ["Alpha card"] and body["outstanding_total"] == "2.00"
        assert as_alpha.get(f"{own}/fines/charges/{beta.charge_id}").status_code == 404
        report = as_alpha.get(f"{own}/fines/transactions").get_json()
        assert report["total"] == 1 and report["totals"]["payments"] == "1.00"
        # Paying another library's charge, naming one's own patron: refused.
        paid = as_alpha.post(f"{own}/fines/pay", json={
            "patron_id": str(alpha.patron_id), "charge_ids": [str(beta.charge_id)], "amount": "1", "method": "cash",
        })
        assert paid.status_code == 422
        assert [p["name"] for p in as_alpha.get(f"{own}/fine-policies").get_json()["items"]] == ["Alpha fines"]
        assert as_alpha.get(f"/api/organizations/{beta.org_id}/library/fines/charges").status_code == 403

    def test_self_check_accounts_are_only_own_orgs(self, rls_client, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        own = f"/api/organizations/{alpha.org_id}/library/self-check"
        listed = as_alpha.get(own)
        assert listed.status_code == 200, listed.text[:300]
        assert [a["name"] for a in listed.get_json()["items"]] == ["Alpha machine"]
        assert as_alpha.patch(f"{own}/{beta.self_check_account_id}", json={"name": "Mine"}).status_code == 404
        assert as_alpha.post(f"{own}/{beta.self_check_account_id}/password").status_code == 404
        assert as_alpha.delete(f"{own}/{beta.self_check_account_id}").status_code == 404

    def test_sharing_is_each_organizations_own(self, rls_client, tenants):
        """Recipients, consents and the log under the app role: each library
        sees and records only its own, and a download is logged."""
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        own = f"/api/organizations/{alpha.org_id}/library"
        listed = as_alpha.get(f"{own}/recipients")
        assert listed.status_code == 200, listed.text[:300]
        assert [(r["name"], r["consenting"], r["accounts"]) for r in listed.get_json()["items"]] == [
            ("Alpha ILL", 1, ["Alpha machine"])]
        sharing = as_alpha.get(f"{own}/patrons/{alpha.patron_id}/sharing").get_json()
        assert [h["recipient"] for h in sharing["history"]] == ["Alpha ILL"] and sharing["disclosures_total"] == 1
        # Another library's organization, patron or consent: not found.
        assert as_alpha.post(f"{own}/patrons/{alpha.patron_id}/consents",
                             json={"recipient_id": str(beta.recipient_id), "how": "desk"}).status_code == 404
        assert as_alpha.get(f"{own}/patrons/{beta.patron_id}/sharing").status_code == 404
        assert as_alpha.post(f"{own}/patrons/{alpha.patron_id}/consents/{beta.consent_id}/withdraw",
                             json={"how": "desk"}).status_code == 404
        assert as_alpha.patch(f"{own}/recipients/{beta.recipient_id}", json={"name": "Mine"}).status_code == 404
        assert as_alpha.patch(f"{own}/self-check/{alpha.self_check_account_id}",
                              json={"recipient_id": str(beta.recipient_id)}).status_code == 422
        # Withdrawn, then a download for the library's own use, logged.
        out = as_alpha.post(f"{own}/patrons/{alpha.patron_id}/consents/{alpha.consent_id}/withdraw", json={"how": "desk"})
        assert out.status_code == 200, out.text[:300]
        assert as_alpha.get(f"{own}/patrons/export").status_code == 200
        log = as_alpha.get(f"{own}/disclosures").get_json()
        assert [(d["channel"], d["recipient"]) for d in log["items"]] == [("export", None), ("sip2", "Alpha ILL")]
        assert as_alpha.get(f"/api/organizations/{beta.org_id}/library/disclosures").status_code == 403

    def test_settings_are_each_organizations_own(self, rls_client, rls_db_session, tenants):
        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        assert as_alpha.get(f"/api/organizations/{alpha.org_id}/library/settings").get_json() == {
            "marc_org_code": "XxAlpha", "catalog_accounts_enabled": False, "catalog_pins_enabled": False, "catalog_renewals_enabled": False, "catalog_holds_enabled": False, "catalog_requests_enabled": False, "catalog_requests_note": None, "hold_pickup_days": 7,
            "notices_hold_ready": False, "notices_due_soon_days": None, "notices_overdue_days": [], "notices_lost": False, "notices_footer": None,
            "currency": "USD", "fines_limit": None, "anonymize_after_days": 0, "patron_reads_kept_days": 365, **_OIDC_OFF,
        }
        assert as_alpha.get(f"/api/organizations/{beta.org_id}/library/settings").status_code == 403

    def test_a_new_code_moves_only_this_organizations_datestamps_under_the_app_role(self, rls_db_session, tenants):
        """The trigger runs as whoever changes the code: the app role, under
        row-level security."""
        alpha, beta = tenants
        old = datetime(2001, 1, 1, tzinfo=timezone.utc)
        rls_db_session.execute(text("RESET ROLE"))
        try:
            rls_db_session.execute(text("UPDATE library.bib_records SET updated_at = :t"), {"t": old})
        finally:
            rls_db_session.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
        rls_db_session.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": str(alpha.org_id)})
        rls_db_session.execute(text(
            "UPDATE library.library_settings SET marc_org_code = 'XxNew' WHERE organization_id = :o"
        ), {"o": str(alpha.org_id)})
        rls_db_session.execute(text("RESET ROLE"))
        try:
            stamps = dict(rls_db_session.execute(text(
                "SELECT organization_id, updated_at FROM library.bib_records WHERE organization_id IN (:a, :b)"
            ), {"a": str(alpha.org_id), "b": str(beta.org_id)}).all())
        finally:
            rls_db_session.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
        assert stamps[beta.org_id] == old
        assert stamps[alpha.org_id] != old

    def test_barcode_is_unique_per_org_not_globally(self, rls_client, tenants):
        """Both tenants hold SHARED-BARCODE; within one org it is still unique."""
        alpha, _ = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        url = f"{_base(alpha.org_id)}/{alpha.record_id}/holdings/{alpha.holding_id}/items"
        assert as_alpha.post(url, json={"barcode": "SHARED-BARCODE"}).status_code == 409
        r = as_alpha.post(url, json={"barcode": "ALPHA-2"})
        assert r.status_code == 201, r.text[:300]

    def test_own_org_writes_work_as_the_app_role(self, rls_client, tenants):
        alpha, _ = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        r = as_alpha.post(_base(alpha.org_id), json={"title": "New record", "record_type": "audio"})
        assert r.status_code == 201, r.text[:300]
        rid = r.get_json()["bib_record_id"]
        r = as_alpha.post(f"{_base(alpha.org_id)}/{rid}/holdings", json={"holdings_statement": "1 cassette"})
        assert r.status_code == 201, r.text[:300]
        hid = r.get_json()["holding_id"]
        r = as_alpha.post(f"{_base(alpha.org_id)}/{rid}/holdings/{hid}/items", json={"barcode": "NEW-1"})
        assert r.status_code == 201, r.text[:300]
        assert as_alpha.post(f"{_base(alpha.org_id)}/{rid}/subjects", json={"subject_id": str(alpha.subject_id)}).status_code == 201
        assert as_alpha.post(f"{_base(alpha.org_id)}/{rid}/names", json={"name_id": str(alpha.name_id), "role": "narrator"}).status_code == 201
        assert as_alpha.post(f"{_base(alpha.org_id)}/{rid}/media", json={"media_id": str(alpha.media_id)}).status_code == 201
        lib = f"/api/organizations/{alpha.org_id}/library"
        assert as_alpha.post(f"{lib}/names", json={"heading": "Fresh name"}).status_code == 201
        assert as_alpha.post(f"{lib}/subjects", json={"heading": "Fresh subject"}).status_code == 201
        assert as_alpha.post(f"{lib}/locations", json={"name": "Annex", "parent_id": str(alpha.location_id)}).status_code == 201
        assert as_alpha.get(f"{_base(alpha.org_id)}/{rid}").get_json()["item_count"] == 1
        assert as_alpha.delete(f"{_base(alpha.org_id)}/{rid}").status_code == 200


class TestMarcUnderRls:
    def test_import_and_export_as_the_app_role(self, rls_client, tenants):
        """The import matches names, subjects and locations through the
        request session, so under RLS it can only ever see its own
        organization's: Beta's heading with the same text is not reused."""
        import io

        from pymarc import Field, Leader, Record, Subfield

        from app.services.marc_crosswalk import read_records

        alpha, _ = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        record = Record()
        record.leader = Leader("00000cam a2200000 i 4500")
        record.add_field(Field(tag="100", indicators=["1", " "], subfields=[Subfield("a", "Beta author")]))
        record.add_field(Field(tag="245", indicators=["1", "0"], subfields=[Subfield("a", "Imported under RLS")]))
        record.add_field(Field(tag="852", indicators=[" ", " "], subfields=[Subfield("b", "STACKS")]))
        lib = f"/api/organizations/{alpha.org_id}/library"
        r = as_alpha.post(f"{lib}/import", data={"file": (io.BytesIO(record.as_marc()), "r.mrc"), "dry_run": "false"},
                          content_type="multipart/form-data")
        assert r.status_code == 200, r.text[:300]
        body = r.get_json()
        assert (body["created"], body["names_added"]) == (1, 1)

        rid = as_alpha.get(f"{_base(alpha.org_id)}?q=Imported").get_json()["items"][0]["bib_record_id"]
        got = as_alpha.get(f"{_base(alpha.org_id)}/{rid}").get_json()
        assert got["holdings"][0]["location_name"] == "Alpha stacks"  # Alpha's STACKS, not Beta's
        exported = as_alpha.get(f"{lib}/export")
        assert exported.status_code == 200, exported.text[:300]
        titles = sorted(rec["245"]["a"] for _, rec in read_records(exported.content)[0])
        assert titles == ["Alpha book", "Imported under RLS"]


class TestCopyCatalogUnderRls:
    def test_add_as_the_app_role(self, rls_client, tenants):
        """Adding a copied record matches names and checks for duplicates
        through the request session: Beta's record with the same ISBN does not
        count as a duplicate for Alpha, and Beta's name is not reused."""
        from tests.test_copy_catalog import made_up_record

        alpha, beta = tenants
        as_alpha = AuthenticatedClient(rls_client, alpha.token)
        as_beta = AuthenticatedClient(rls_client, beta.token)
        assert as_beta.post(_base(beta.org_id), json={"title": "Beta copy", "isbn": "9780000000002"}).status_code == 201

        marc = made_up_record().as_dict()
        r = as_alpha.post(f"/api/organizations/{alpha.org_id}/library/copy-catalog/records", json={"marc": marc})
        assert r.status_code == 201, r.text[:300]
        assert r.get_json()["names_added"] == 1
        # Now Alpha has one, so a second copy is a duplicate, of Alpha's own record.
        r = as_alpha.post(f"/api/organizations/{alpha.org_id}/library/copy-catalog/records", json={"marc": marc})
        assert r.status_code == 409
        assert [e["title"] for e in r.get_json()["error"]["details"]["existing"]] == ["A made-up book"]

"""
An exhibition's downloads and its readiness, at the addresses the app uses and
under the database role production uses.

The earlier tests of these passed while none of them worked in the app: they
called addresses without /api, which the web server never passes on, and
replaced the PDF writers with mocks.

Invariants under test:
  * all eight downloads and the readiness summary answer under /api, to someone
    who may view exhibitions, and to nobody else;
  * another museum's exhibition is not found;
  * the lists hold the objects staff added to the exhibition, which the app
    keeps as ExhibitionObject, and not only those placed on a wall;
  * a title in any script, or with a < in it, downloads and names the file;
  * a role that may not see who lends doesn't see it in a download.
"""

import base64
import re
import uuid
import zlib
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import unquote

import pytest
from sqlalchemy import text

from tests.conftest import AuthenticatedClient, _create_permission, _create_role_permission, enable_app

TITLE = "Boats & <Ships> 海"
WALL_DOCUMENTS = ("elevation-pdf", "installation-spec", "object-checklist")
PACK = ("checklist-pdf", "shipment-pdf", "object-list-csv", "object-list-pdf", "budget-csv")
DOWNLOADS = WALL_DOCUMENTS + tuple(f"execution-pack/{name}" for name in PACK)


@contextmanager
def _as_owner(rls_db_session):
    from tests.conftest import _RLS_TEST_ROLE

    connection = rls_db_session.connection()
    connection.execute(text("RESET ROLE"))
    try:
        yield rls_db_session
    finally:
        connection.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))


def _member(db, client, org_id, *permissions):
    from app.models import OrganizationMembership, Role, User
    from app.services.auth_utils import generate_access_token

    tag = uuid.uuid4().hex[:8]
    role = Role(role_key=f"exports-{tag}", display_name="Exports", is_system=False)
    user = User(email=f"exports-{tag}@example.com", display_name="Ada Registrar", status="active")
    db.add_all([role, user])
    db.flush()
    for key in permissions:
        _create_role_permission(db, role, _create_permission(db, key))
    db.add(OrganizationMembership(organization_id=org_id, user_id=user.user_id, role="member",
                                  role_id=role.role_id, status="active"))
    db.flush()
    token = generate_access_token(user_id=str(user.user_id), email=user.email,
                                  active_organization_id=str(org_id), expires_minutes=60)
    return SimpleNamespace(client=AuthenticatedClient(client, token), user_id=user.user_id, role=role)


def _organization(db, name):
    from app.models import Organization

    org = Organization(name=name, slug=f"exports-{uuid.uuid4().hex[:8]}", status="active", is_demo=False)
    db.add(org)
    db.flush()
    enable_app(db, org.organization_id, "collections")
    return org.organization_id


@pytest.fixture
def show(rls_db_session, rls_client):
    """An exhibition as the app makes one: a list of objects, none on a wall."""
    from app.models import (
        ChecklistItem, CollectionObject, Constituent, EntityCurrent, Exhibition, ExhibitionBudgetLine,
        ExhibitionChecklist, ExhibitionLoan, ExhibitionLoanObject, ExhibitionObject, ObjectTitle,
        Shipment, ShipmentItem, ShipmentLeg, ShipmentReference,
    )

    today = date.today()
    with _as_owner(rls_db_session) as db:
        oid = _organization(db, "Exports Museum")
        staff = _member(db, rls_client, oid, "exhibit.view", "collections.view")
        exhibition = Exhibition(organization_id=oid, title=TITLE, status="in_preparation", exhibition_type="temporary")
        db.add(exhibition)
        db.flush()
        eid = exhibition.exhibition_id

        sloop = CollectionObject(organization_id=oid, object_number="1985/12", object_type="model",
                                 object_name="Ship model", creators=[{"name": "Ana Díaz"}, {"name": "B. Roe"}])
        bell = CollectionObject(organization_id=oid, object_number="1990.4", object_type="bell", object_name="Ship's bell")
        db.add_all([sloop, bell])
        db.flush()
        db.add(ObjectTitle(organization_id=oid, object_id=sloop.object_id, title="Sloop <Sylph>", is_preferred=True))
        db.add(EntityCurrent(organization_id=oid, entity_key="tms:77", source_system="tms", source_id="77", entity_type="object",
                             payload_hash="x", extracted_at=datetime.now(timezone.utc), last_seen_at=datetime.now(timezone.utc),
                             payload={"object_number": "X.77", "title": "Imported chart", "artist": "C. Hale"}))
        db.add_all([
            ExhibitionObject(organization_id=oid, exhibition_id=eid, object_id=bell.object_id, display_order=2),
            ExhibitionObject(organization_id=oid, exhibition_id=eid, object_id=sloop.object_id, display_order=1,
                             section="Harbor", object_status="confirmed", installation_notes="Needs a plinth"),
            ExhibitionObject(organization_id=oid, exhibition_id=eid, entity_key="tms:77", display_order=3),
        ])

        lender = ExhibitionLoan(organization_id=oid, exhibition_id=eid, party_name="Port Museum", status="on_loan")
        borrower = ExhibitionLoan(organization_id=oid, exhibition_id=eid, party_name="Borrowing Museum",
                                  loan_id=uuid.uuid4(), loan_type="loan_out", status="on_loan")
        db.add_all([lender, borrower])
        db.flush()
        db.add_all([
            ExhibitionLoanObject(link_id=lender.link_id, object_id=sloop.object_id),
            ExhibitionLoanObject(link_id=borrower.link_id, object_id=bell.object_id),
        ])

        carrier = Constituent(organization_id=oid, constituent_type="organization", name="Coastal Art Freight")
        db.add(carrier)
        db.flush()
        for number, direction in (("SHIP-1", "inbound"), ("SHIP-2", None)):
            shipment = Shipment(organization_id=oid, shipment_number=number, shipment_type="courier_delivery",
                                direction=direction, purpose="exhibition", status="in_transit",
                                estimated_arrival_date=today + timedelta(days=2))
            db.add(shipment)
            db.flush()
            db.add_all([
                ShipmentReference(organization_id=oid, shipment_id=shipment.shipment_id,
                                  procedure_type="exhibition_venue", procedure_id=eid),
                ShipmentLeg(organization_id=oid, shipment_id=shipment.shipment_id, leg_number=1,
                            carrier_id=carrier.constituent_id, tracking_number=f"TRACK-{number}"),
                ShipmentLeg(organization_id=oid, shipment_id=shipment.shipment_id, leg_number=2,
                            carrier_name="Harbor Vans"),
            ])
            if direction:
                db.add(ShipmentItem(organization_id=oid, shipment_id=shipment.shipment_id, object_id=sloop.object_id,
                                    packing_notes="Keep upright", status="pending"))

        checklist = ExhibitionChecklist(exhibition_id=eid, name="Main")
        db.add(checklist)
        db.flush()
        db.add_all([
            ChecklistItem(checklist_id=checklist.checklist_id, phase="install", title="Hang the sails", status="blocked",
                          responsible_role="preparator", assigned_user_id=staff.user_id),
            ChecklistItem(checklist_id=checklist.checklist_id, phase="planning", title="Sign the loan", status="done",
                          responsible_role="registrar"),
        ])
        db.add(ExhibitionBudgetLine(exhibition_id=eid, category="shipping", description="=Crates", vendor="+Vans",
                                    estimated_amount=Decimal("1000"), actual_amount=Decimal("1250"), currency_code="USD"))
        db.commit()
        return SimpleNamespace(
            org_id=oid, id=eid, staff=staff, object_id=sloop.object_id,
            url=f"/api/organizations/{oid}/exhibit/exhibitions/{eid}",
        )


def _pdf_text(pdf: bytes) -> str:
    """The text ReportLab wrote, without a PDF reader: the streams are
    Flate inside ASCII85, the strings (…) Tj. It writes an escaped character
    as a piece of its own, so the spaces around one don't count."""
    out = []
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.DOTALL):
        try:
            page = zlib.decompress(base64.a85decode(stream.strip(), adobe=False) if not stream.strip().endswith(b"~>")
                                   else base64.a85decode(b"<~" + stream.strip(), adobe=True))
        except (ValueError, zlib.error):
            continue
        for raw in re.findall(rb"\(((?:\\.|[^\\()])*)\) Tj", page):
            raw = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m.group(1), 8)]), raw)
            out.append(re.sub(rb"\\(.)", rb"\1", raw).decode("latin-1"))
    return re.sub(r" ?([<>]) ?", r"\1", " ".join(out)).replace(">", "> ").replace("<", " <").replace("  ", " ")


def _post(who, show, name, body=None):
    return who.client.post(f"{show.url}/exports/{name}", json=body or {})


@pytest.mark.parametrize("name", DOWNLOADS)
def test_every_download_opens_and_is_named_after_the_exhibition(show, name):
    answer = _post(show.staff, show, name)
    assert answer.status_code == 200, answer.text[:300]
    kind = "csv" if name.endswith("-csv") else "pdf"
    assert answer.content.startswith(b"%PDF") if kind == "pdf" else answer.headers["content-type"].startswith("text/csv")
    header = answer.headers["content-disposition"]
    full = unquote(re.search(r"filename\*=UTF-8''(\S+)", header).group(1))
    assert "Boats & Ships 海" in full and full.endswith(f"{date.today().isoformat()}.{kind}"), header
    assert re.search(r'filename="[\x20-\x7e]+\.' + kind + '"', header)


@pytest.mark.parametrize("name", DOWNLOADS)
def test_downloads_need_the_exhibition_permission(show, rls_client, rls_db_session, name):
    with _as_owner(rls_db_session) as db:
        other_job = _member(db, rls_client, show.org_id, "collections.view")
        db.commit()
    assert _post(other_job, show, name).status_code == 403
    assert rls_client.post(f"{show.url}/exports/{name}", json={}).status_code == 401


@pytest.mark.parametrize("name", DOWNLOADS)
def test_another_museums_exhibition_is_not_found(show, rls_client, rls_db_session, name):
    with _as_owner(rls_db_session) as db:
        elsewhere = _organization(db, "Elsewhere")
        stranger = _member(db, rls_client, elsewhere, "exhibit.view")
        db.commit()
    assert _post(stranger, show, name).status_code in (403, 404)
    own = SimpleNamespace(url=f"/api/organizations/{elsewhere}/exhibit/exhibitions/{show.id}")
    answer = _post(stranger, own, name)
    assert answer.status_code == 404
    assert answer.get_json()["error"]["message"] == "Exhibition not found"


def test_the_object_list_is_the_exhibitions_own(show):
    import csv
    import io

    body = _post(show.staff, show, "execution-pack/object-list-csv").text
    assert f"# Exhibition: {TITLE}" in body and "# Object Count: 3" in body
    table = body.split("\n\n", 1)[1]
    rows = list(csv.DictReader(io.StringIO(table)))
    assert [r["Object Identifier"] for r in rows] == ["1985/12", "1990.4", "X.77"]
    assert rows[0] == {
        "Object Identifier": "1985/12", "Title": "Sloop <Sylph>", "Artist": "Ana Díaz; B. Roe",
        "Lender": "Port Museum", "Packing Notes": "Keep upright", "Section": "Harbor", "Status": "Confirmed",
    }
    # Who borrows an object is not its lender.
    assert (rows[1]["Title"], rows[1]["Lender"]) == ("Ship's bell", "")
    assert (rows[2]["Title"], rows[2]["Artist"]) == ("Imported chart", "C. Hale")

    printed = _pdf_text(_post(show.staff, show, "execution-pack/object-list-pdf").content)
    for expected in ("1985/12", "Sloop <Sylph>", "Port Museum", "Keep upright", "X.77", "Boats & <Ships>"):
        assert expected in printed, printed


def test_a_role_that_may_not_see_lenders_does_not(show, monkeypatch):
    asked = []

    def restricted(_db, org_id, user_id, entity_type, *_rest):
        asked.append((org_id, user_id, entity_type))
        return {"party_name"}

    monkeypatch.setattr("app.fastapi_app.routers.exhibit_exports.get_restricted_fields", restricted)
    body = _post(show.staff, show, "execution-pack/object-list-csv").text
    assert "1985/12" in body and "Port Museum" not in body
    assert asked == [(show.org_id, show.staff.user_id, "exhibition_loan")]
    assert "Port Museum" not in _pdf_text(_post(show.staff, show, "execution-pack/object-list-pdf").content)


def test_the_installation_checklist_lists_what_is_not_on_a_wall(show, rls_db_session):
    printed = _pdf_text(_post(show.staff, show, "object-checklist").content)
    for expected in ("1985/12", "Sloop <Sylph>", "Harbor", "Needs a plinth", "Imported chart"):
        assert expected in printed, printed
    assert "Not placed on a wall" not in printed
    # "o" is an open box in the symbol font, "n" the filled square ReportLab
    # puts in place of a character it has none for (here, once: 海).
    assert printed.count(" o ") == 3 and printed.count(" n ") == 1, printed
    for name in ("elevation-pdf", "installation-spec"):
        assert "No objects have been placed on a wall" in _pdf_text(_post(show.staff, show, name).content)

    from app.models import FloorPlan, Placement, Venue

    with _as_owner(rls_db_session) as db:
        venue = Venue(organization_id=show.org_id, name="Hall")
        db.add(venue)
        db.flush()
        plan = FloorPlan(venue_id=venue.venue_id, name="Room 1", geometry={"type": "rectangular"})
        db.add(plan)
        db.flush()
        place = dict(exhibition_id=show.id, floor_plan_id=plan.floor_plan_id, width_cm=40, height_cm=30,
                     position_x=100, position_y=150)
        db.add_all([
            Placement(**place, source_type="collections", source_id=show.object_id, display_title="Sloop on the wall",
                      wall_id="north", placement_status="approved"),
            Placement(**place, source_type="external", display_title="Wall text", wall_id="south",
                      placement_status="draft"),
        ])
        db.commit()

    printed = _pdf_text(_post(show.staff, show, "object-checklist").content)
    assert "Sloop on the wall" in printed and "Wall text" in printed
    assert "Not placed on a wall" in printed and "Ship's bell" in printed
    assert "Sloop <Sylph>" not in printed, "listed twice"
    body = _post(show.staff, show, "execution-pack/object-list-csv").text
    assert "# Object Count: 4" in body and "Placement Status" in body
    assert re.search(r"1985/12,Sloop <Sylph>,.*,Confirmed,Approved", body)
    assert re.search(r"Wall text,.*,Draft", body)
    for name in ("elevation-pdf", "installation-spec"):
        assert "No objects have been placed" not in _pdf_text(_post(show.staff, show, name).content)


def test_the_shipment_summary_names_the_carrier(show):
    printed = _pdf_text(_post(show.staff, show, "execution-pack/shipment-pdf").content)
    for expected in ("Inbound", "SHIP-1", "Coastal Art", "Harbor Vans", "TRACK-SHIP-1", "Direction not set", "SHIP-2"):
        assert expected in printed, printed
    assert "courier_delivery" not in printed


def test_the_task_checklist_and_its_phases(show):
    printed = _pdf_text(_post(show.staff, show, "execution-pack/checklist-pdf").content)
    assert "Hang the sails" in printed and "Ada Registrar" in printed and "Sign the loan" in printed
    printed = _pdf_text(_post(show.staff, show, "execution-pack/checklist-pdf", {"phase": "install"}).content)
    assert "Hang the sails" in printed and "Sign the loan" not in printed


def test_the_budget_totals_and_never_a_formula(show):
    body = _post(show.staff, show, "execution-pack/budget-csv").text
    assert "'=Crates,1000.00,1250.00,'+Vans,USD" in body and "GRAND TOTAL,,1000.00,1250.00" in body
    body = _post(show.staff, show, "execution-pack/budget-csv", {"include_line_items": False}).text
    assert "Crates" not in body and "GRAND TOTAL" in body


def test_an_empty_exhibition_downloads_and_says_so(show, rls_db_session):
    from app.models import Exhibition

    with _as_owner(rls_db_session) as db:
        empty = Exhibition(organization_id=show.org_id, title="Empty", status="proposed", exhibition_type="temporary")
        db.add(empty)
        db.commit()
        at = SimpleNamespace(url=f"/api/organizations/{show.org_id}/exhibit/exhibitions/{empty.exhibition_id}")
    for name in DOWNLOADS:
        assert _post(show.staff, at, name).status_code == 200, name
    for name in ("object-checklist", "execution-pack/object-list-pdf"):
        assert "No objects have been added" in _pdf_text(_post(show.staff, at, name).content)


def test_readiness(show, rls_client, rls_db_session):
    answer = show.staff.client.get(f"{show.url}/execution-dashboard")
    assert answer.status_code == 200, answer.text[:300]
    data = answer.get_json()
    assert data["checklist"]["total"] == 2 and data["checklist"]["blocked"] == 1
    assert data["shipments"]["in_transit"] == 2
    assert data["shipments"]["upcoming"][0]["carrier"] == "Coastal Art Freight\nHarbor Vans"
    assert data["loans"] == {"total": 2, "active": 2, "missing_agreements": 2, "missing_insurance": 2}
    assert data["budget"]["delta"] == 250.0

    with _as_owner(rls_db_session) as db:
        other_job = _member(db, rls_client, show.org_id, "collections.view")
        db.commit()
    assert other_job.client.get(f"{show.url}/execution-dashboard").status_code == 403
    missing = f"/api/organizations/{show.org_id}/exhibit/exhibitions/{uuid.uuid4()}/execution-dashboard"
    assert show.staff.client.get(missing).status_code == 404

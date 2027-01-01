"""
Fields the screens show that the server left out of its replies, or lost when a
form was saved, under the database role production uses.

Each of these looked right on both sides: the screen read the field, and the
server had it stored. `test_record_forms_keep_every_field` fills in whole
forms; these cover the rest, field by field.
"""

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from tests.test_screen_buttons_app_role import _as_owner, _post, museum  # noqa: F401


def _add(museum, *rows):  # noqa: F811
    with _as_owner(museum.db) as db:
        db.add_all(rows)
        db.commit()
        for row in rows:
            db.refresh(row)
        return rows if len(rows) > 1 else rows[0]


def _send(person, verb, url, body):
    return getattr(person.client, verb)(url, data=json.dumps(body), content_type="application/json")


def _kind(museum):  # noqa: F811
    from app.services.lookup_fields import active_values

    with _as_owner(museum.db) as db:
        return (active_values(db, museum.org_id, "reproduction_type") or ["photograph"])[0]


def _base(museum):  # noqa: F811
    return f"/api/organizations/{museum.org_id}"


# --- names beside ids ------------------------------------------------------


def test_a_checklist_names_who_each_task_is_for(museum):  # noqa: F811
    from app.models import ChecklistItem, Exhibition, ExhibitionChecklist

    staff = museum.staff("exhibit.view", "exhibit.edit")
    show = _add(museum, Exhibition(organization_id=museum.org_id, title="Boats", exhibition_type="temporary"))
    checklist = _add(museum, ExhibitionChecklist(exhibition_id=show.exhibition_id, name="Install"))
    item = _add(museum, ChecklistItem(
        checklist_id=checklist.checklist_id, phase="install", title="Hang", responsible_role="curator",
        assigned_user_id=staff.user_id))

    url = f"{_base(museum)}/exhibit/exhibitions/{show.exhibition_id}/checklists"
    (listed,) = staff.client.get(url).json["checklist"]["items"]
    assert (listed["item_id"], listed["assigned_user_name"]) == (str(item.item_id), "Ada Registrar")


def test_a_touring_stop_names_its_venue(museum):  # noqa: F811
    from app.models import Exhibition, ExhibitionVenue, Venue

    staff = museum.staff("exhibit.view", "touring.view")
    show, hall = _add(
        museum, Exhibition(organization_id=museum.org_id, title="Boats", exhibition_type="traveling"),
        Venue(organization_id=museum.org_id, name="Harbor Hall"))
    _add(museum, ExhibitionVenue(
        exhibition_id=show.exhibition_id, venue_id=hall.venue_id))

    (stop,) = staff.client.get(f"{_base(museum)}/exhibit/exhibitions/{show.exhibition_id}/venues").json["exhibition_venues"]
    assert stop["venue_name"] == "Harbor Hall"


def test_a_reproduction_request_names_its_object_and_keeps_its_credit_line(museum):  # noqa: F811
    from app.models import CollectionObject, ObjectTitle

    staff = museum.staff(*(f"reproduction_requests.{a}" for a in ("view", "create", "edit")))
    boat = _add(museum, CollectionObject(organization_id=museum.org_id, object_number="1985.12"))
    _add(museum, ObjectTitle(organization_id=museum.org_id, object_id=boat.object_id, title="Dory", is_preferred=True))

    url = f"{_base(museum)}/collections/reproduction-requests"
    made = _post(staff, url, {
        "request_number": "R-1", "requester_name": "Kit", "reproduction_type": _kind(museum),
        "object_id": str(boat.object_id), "credit_line_required": "Courtesy of the museum",
    })
    assert made.status_code == 201, made.text
    for reply in (made.json, staff.client.get(f"{url}/{made.json['reproduction_id']}").json):
        assert (reply["object_number"], reply["object_title"]) == ("1985.12", "Dory")
        assert reply["credit_line_required"] == "Courtesy of the museum"


def test_the_form_cannot_clear_rights(museum):  # noqa: F811
    """Clearing them is an action of its own, which records who did it."""
    staff = museum.staff(*(f"reproduction_requests.{a}" for a in ("view", "create", "edit")))
    url = f"{_base(museum)}/collections/reproduction-requests"
    made = _post(staff, url, {"request_number": "R-2", "requester_name": "Kit", "reproduction_type": _kind(museum),
                              "rights_cleared": True, "rights_check_date": "2026-05-01"}).json
    assert not made["rights_cleared"] and made["rights_check_date"] is None
    changed = _send(staff, "put", f"{url}/{made['reproduction_id']}", {"rights_cleared": True, "status": "approved"}).json
    assert not changed["rights_cleared"] and changed["status"] == made["status"]


def test_a_request_number_taken_by_another_is_refused(museum):  # noqa: F811
    staff = museum.staff(*(f"reproduction_requests.{a}" for a in ("view", "create", "edit")))
    url = f"{_base(museum)}/collections/reproduction-requests"
    body = {"requester_name": "Kit", "reproduction_type": _kind(museum)}
    _post(staff, url, body | {"request_number": "R-3"})
    other = _post(staff, url, body | {"request_number": "R-4"}).json
    refused = _send(staff, "put", f"{url}/{other['reproduction_id']}", {"request_number": "R-3"})
    assert refused.status_code == 409, refused.text


def test_most_used_media_is_counted_by_kind_of_use(museum):  # noqa: F811
    from app.models import Media, MediaUsageEvent

    staff = museum.staff("media.view")
    picture = _add(museum, Media(
        organization_id=museum.org_id, filename="a.jpg", s3_key=f"{uuid.uuid4()}.jpg", mime_type="image/jpeg",
        media_type="image", file_size=10))
    _add(museum, *(MediaUsageEvent(organization_id=museum.org_id, media_id=picture.media_id, event_type=kind)
                   for kind in ("view", "view", "download")))

    (top,) = staff.client.get(f"{_base(museum)}/media/usage/report").json["top_media"]
    assert (top["views"], top["downloads"], top["embeds"], top["shares"]) == (2, 1, 0, 0)


def _titled_object(museum, number="1985.12"):  # noqa: F811
    from app.models import CollectionObject, ObjectTitle

    boat = _add(museum, CollectionObject(organization_id=museum.org_id, object_number=number))
    _add(museum, ObjectTitle(organization_id=museum.org_id, object_id=boat.object_id, title="Small boat", is_preferred=False),
         ObjectTitle(organization_id=museum.org_id, object_id=boat.object_id, title="Dory", is_preferred=True))
    return boat


def test_an_object_carries_its_title_and_what_is_linked_to_it(museum):  # noqa: F811
    """Pickers show the title; the record's headings show how much is linked."""
    from app.models.authorities import ObjectStylePeriod, StylePeriodAuthority

    staff = museum.staff("collections.view")
    boat = _titled_object(museum)
    style = _add(museum, StylePeriodAuthority(organization_id=museum.org_id, preferred_term="Federal"))
    _add(museum, ObjectStylePeriod(organization_id=museum.org_id, object_id=boat.object_id, authority_id=style.authority_id))

    url = f"{_base(museum)}/collections/objects"
    (listed,) = staff.client.get(url).json["items"]
    record = staff.client.get(f"{url}/{boat.object_id}").json
    assert listed["title"] == record["title"] == "Dory"
    assert (record["style_period_count"], record["place_count"], record["citation_count"]) == (1, 0, 0)


def test_the_rights_list_names_the_object_and_the_holder(museum):  # noqa: F811
    from app.models import Constituent, ObjectRight

    staff = museum.staff("rights.view")
    boat = _titled_object(museum)
    holder = _add(museum, Constituent(organization_id=museum.org_id, constituent_type="person", name="Kit Marsh"))
    _add(museum, ObjectRight(organization_id=museum.org_id, object_id=boat.object_id, right_type="copyright",
                             rights_holder_contact_id=holder.constituent_id))

    (right,) = staff.client.get(f"{_base(museum)}/collections/rights").json["items"]
    assert (right["object_number"], right["object_title"], right["rights_holder_contact_name"]) == ("1985.12", "Dory", "Kit Marsh")


def test_a_record_waiting_for_approval_says_who_asked(museum):  # noqa: F811
    """Only they, or an approver, may change it while it waits."""
    staff = museum.staff(*(f"acquisitions.{a}" for a in ("view", "create", "edit")))
    url = f"{_base(museum)}/collections/acquisitions"
    made = _post(staff, url, {"acquisition_number": "A-1", "acquisition_method": "gift"})
    assert made.status_code == 201, made.text
    assert staff.client.get(f"{url}/{made.json['acquisition_id']}").json["created_by"] == str(staff.user_id)


def test_a_checklist_template_says_how_many_items_each_version_has(museum):  # noqa: F811
    staff = museum.staff("exhibit.view", "exhibit.edit", "exhibit.create", "exhibit.manage")
    url = f"{_base(museum)}/exhibit/checklist-templates"
    template = _post(staff, url, {"name": "Install"}).json["template"]
    (version,) = template["versions"]
    for title in ("Hang", "Light"):
        added = _post(staff, f"{url}/{template['template_id']}/versions/{version['version_id']}/items", {
            "phase": "install", "title": title, "responsible_role": "curator"})
        assert added.status_code == 201, added.text
    shown = staff.client.get(f"{url}/{template['template_id']}").json["template"]
    assert [v["item_count"] for v in shown["versions"]] == [2]


def test_a_barcode_label_names_its_crate(museum):  # noqa: F811
    from app.fastapi_app.routers.barcodes import _get_entity_summary
    from app.models import Crate

    crate = _add(museum, Crate(organization_id=museum.org_id, crate_number="C-7"))
    with _as_owner(museum.db) as db:
        assert _get_entity_summary(db, "crate", crate.crate_id)["name"] == "C-7"


def test_renaming_the_organization_answers_with_the_whole_record(museum):  # noqa: F811
    staff = museum.staff("org.manage_settings")
    changed = _send(staff, "patch", _base(museum), {"name": "Harbor Museum"})
    assert changed.status_code == 200, changed.text
    record = changed.json.get("organization", changed.json)
    assert record["name"] == "Harbor Museum" and "created_at" in record


def test_previewing_an_action_counts_only_the_chosen_media(museum):  # noqa: F811
    from app.models import Media, MediaWorkspaceItem, Workspace

    staff = museum.staff("media.view", "media.edit", "media_workspaces.view", "media_workspaces.execute")
    pictures = _add(museum, *(Media(
        organization_id=museum.org_id, filename=f"{i}.jpg", s3_key=f"{uuid.uuid4()}.jpg", mime_type="image/jpeg",
        media_type="image", file_size=10) for i in range(3)))
    work = _add(museum, Workspace(organization_id=museum.org_id, name="Prints", owner_user_id=staff.user_id, workspace_type="media"))
    _add(museum, *(MediaWorkspaceItem(workspace_id=work.workspace_id, media_id=p.media_id, sort_order=i) for i, p in enumerate(pictures)))

    url = f"{_base(museum)}/media/workspaces/{work.workspace_id}/actions/set_rights_policy/preview"
    shown = _post(staff, url, {"media_ids": [str(pictures[0].media_id)], "params": {"copyright_status": "public_domain"}})
    assert shown.status_code == 200, shown.text
    assert [a["media_id"] for a in shown.json["assets"]] == [str(pictures[0].media_id)]


# --- what a person may not change ------------------------------------------


def test_a_locked_field_is_named_in_the_reply(museum, monkeypatch):  # noqa: F811
    """The screen shows a field as locked only when the reply says it is."""
    from app.fastapi_app.routers import collections_locations
    from app.models import Location

    staff = museum.staff("locations.view")
    shelf = _add(museum, Location(organization_id=museum.org_id, name="Shelf", code="S1", path="S1", location_type="shelf"))
    monkeypatch.setattr(collections_locations, "apply_field_access",
                        lambda record, *args, **kwargs: {**record, "_restricted_fields": ["security_level"]})
    reply = staff.client.get(f"{_base(museum)}/collections/locations/{shelf.location_id}")
    assert reply.json["_restricted_fields"] == ["security_level"], reply.text


# --- a map lookup ----------------------------------------------------------


def test_an_address_lookup_returns_the_place_it_found(museum, monkeypatch):  # noqa: F811
    from app.services import gis_service

    staff = museum.staff("locations.view", "locations.edit", "collections.view", "collections.edit")
    monkeypatch.setattr(gis_service, "geocode_address", lambda address, country_code=None: gis_service.GeocodeResult(
        success=True, point=gis_service.GeoPoint(latitude=44.5, longitude=-73.2), display_name="1 Harbor Road"))
    reply = _post(staff, f"{_base(museum)}/geo/geocode", {"address": "1 Harbor Road"})
    assert reply.status_code == 200, reply.text
    assert reply.json["success"] is True
    assert reply.json["display_name"] == "1 Harbor Road"
    assert reply.json["point"] == {"latitude": 44.5, "longitude": -73.2}


# --- condition reports ------------------------------------------------------


@pytest.mark.parametrize("hazards", ["Lead paint", [{"type": "Lead", "precautions": "Gloves"}]])
def test_hazards_are_kept_as_typed_or_as_entries(museum, hazards):  # noqa: F811
    from app.models import CollectionObject

    staff = museum.staff("collections.view", "collections.create", "condition_reports.view")
    boat = _add(museum, CollectionObject(organization_id=museum.org_id, object_number="1985.12"))
    url = f"{_base(museum)}/collections/condition-reports"
    made = _post(staff, url, {"object_id": str(boat.object_id), "report_type": "periodic", "hazards": hazards})
    assert made.status_code == 201, made.text
    kept = staff.client.get(f"{url}/{made.json['report_id']}").json["hazards"]
    assert kept == ([{"description": hazards}] if isinstance(hazards, str) else hazards)


def test_a_printed_report_reads_as_sentences():
    from app.services.document_generation_service import _note_lines

    assert _note_lines([{"type": "Lead", "precautions": "Gloves"}, {"description": "Loose <nail>"}]) == [
        "Lead: Gloves", "Loose <nail>"]
    assert _note_lines("Flaking") == ["Flaking"]
    assert _note_lines(None) == []


# --- movements --------------------------------------------------------------


def _places(museum):  # noqa: F811
    from app.models import CollectionObject, Location

    return _add(museum, CollectionObject(organization_id=museum.org_id, object_number="1985.12"),
                *(Location(organization_id=museum.org_id, name=n, code=n, path=n, location_type="shelf") for n in "AB"))


def test_a_movement_is_recorded_on_the_day_it_happened(museum):  # noqa: F811
    staff = museum.staff("movements.view", "movements.create")
    boat, here, there = _places(museum)
    url = f"{_base(museum)}/collections/movements"
    body = {"object_id": str(boat.object_id), "to_location_id": str(there.location_id), "reason": "storage"}

    last_week = (datetime.now(timezone.utc) - timedelta(days=7)).date().isoformat()
    made = _post(staff, url, body | {"movement_date": last_week, "from_location_id": str(here.location_id)})
    assert made.status_code == 201, made.text
    assert made.json["movement_date"][:10] == last_week
    # The object had no location on record, so where it was is what the person says.
    assert made.json["from_location_id"] == str(here.location_id)

    before = datetime.now(timezone.utc)
    now = _post(staff, url, body | {"movement_date": before.date().isoformat()}).json
    assert datetime.fromisoformat(now["movement_date"]) >= before.replace(microsecond=0)
    # Now it has one, and the record wins.
    assert now["from_location_id"] == str(there.location_id)


def test_saving_a_movement_keeps_its_recorded_time(museum):  # noqa: F811
    from app.models import Movement

    staff = museum.staff("movements.view", "movements.create")
    boat, here, there = _places(museum)
    moment = datetime(2026, 5, 1, 15, 20, tzinfo=timezone.utc)
    move = _add(museum, Movement(
        organization_id=museum.org_id, movement_reference_number="MV-1", object_id=boat.object_id, reason="storage",
        to_location_id=there.location_id, movement_date=moment, status="pending"))
    url = f"{_base(museum)}/collections/movements/{move.movement_id}"

    same = _send(staff, "put", url, {"movement_date": "2026-05-01", "movement_note": "By hand"}).json
    assert datetime.fromisoformat(same["movement_date"]) == moment
    moved = _send(staff, "put", url, {"movement_date": "2026-05-03"}).json
    assert moved["movement_date"][:10] == "2026-05-03"


def test_a_movement_cannot_start_in_another_museum(museum):  # noqa: F811
    from app.models import Location

    staff = museum.staff("movements.view", "movements.create")
    boat, _, there = _places(museum)
    theirs = _add(museum, Location(organization_id=museum.other_id, name="Z", code="Z", path="Z", location_type="shelf"))
    refused = _post(staff, f"{_base(museum)}/collections/movements", {
        "object_id": str(boat.object_id), "to_location_id": str(there.location_id), "reason": "storage",
        "from_location_id": str(theirs.location_id)})
    assert refused.status_code == 404, refused.text


# --- names and people --------------------------------------------------------


@pytest.mark.parametrize("path,key,name,key_sent", [
    ("place-authorities", "place_authority_id", "preferred_name", "variant_names"),
    ("subject-authorities", "authority_id", "preferred_term", "variant_terms"),
    ("style-period-authorities", "authority_id", "preferred_term", "variant_terms"),
])
def test_other_names_are_kept_in_order(museum, path, key, name, key_sent):  # noqa: F811
    from app.permissions.enums import Permission

    staff = museum.staff(*(p.value for p in Permission))
    url = f"{_base(museum)}/collections/{path}"
    made = _post(staff, url, {name: "Main", key_sent: ["Zeta", "Alpha"]})
    assert made.status_code == 201, made.text
    record = f"{url}/{made.json[key]}"
    terms = [v["term"] if isinstance(v, dict) else v for v in staff.client.get(record).json[key_sent]]
    assert terms == ["Zeta", "Alpha"]


def test_verifying_a_person_records_who_and_when(museum):  # noqa: F811
    from app.models import Constituent
    from app.permissions.enums import Permission

    staff = museum.staff(*(p.value for p in Permission))
    url = f"{_base(museum)}/collections/constituents"
    made = _post(staff, url, {"name": "Ada Lovelace", "constituent_type": "person", "is_verified": True})
    assert made.status_code == 201, made.text
    cid = made.json["constituent_id"]
    with _as_owner(museum.db) as db:
        person = db.get(Constituent, uuid.UUID(cid), populate_existing=True)
        assert person.is_verified and person.verified_by == staff.user_id and person.verified_at
    _send(staff, "patch", f"{url}/{cid}", {"is_verified": False})
    with _as_owner(museum.db) as db:
        person = db.get(Constituent, uuid.UUID(cid), populate_existing=True)
        assert not person.is_verified and person.verified_by is None and person.verified_at is None


def test_approval_still_cannot_be_set_from_a_form(museum):  # noqa: F811
    """Saving every field of the form must not include who approved it."""
    staff = museum.staff(*(f"use_requests.{a}" for a in ("view", "create", "edit")))
    made = _post(staff, f"{_base(museum)}/collections/use-requests", {
        "use_type": "research", "use_purpose": "Thesis", "requester_name": "Kit",
        "approved_by_id": str(staff.user_id), "approval_date": date.today().isoformat(),
        "reviewed_by_id": str(staff.user_id), "status": "approved", "credit_line": "Museum",
    })
    assert made.status_code == 201, made.text
    from app.models import UseRequest
    with _as_owner(museum.db) as db:
        row = db.get(UseRequest, uuid.UUID(made.json["request_id"]), populate_existing=True)
        assert (row.approved_by_id, row.approval_date, row.reviewed_by_id) == (None, None, None)
        assert row.credit_line == "Museum"

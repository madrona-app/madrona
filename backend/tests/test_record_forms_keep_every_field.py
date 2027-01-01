"""
Every field a record's form offers is still there after a save.

The record routes take a plain dictionary, and they ignore a name they do not
know. A form could therefore offer a field, show "Saved", and lose what was
typed. Each test here reads the field names from the form itself
(`frontend/src/pages/**/types.ts`), fills in all of them, creates the record,
reads it back, changes all of them, and reads it back again, under the database
role production uses. A field added to a form is covered as soon as it exists.
"""

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import Boolean, Date, DateTime, Integer, Numeric

from tests.test_screen_buttons_app_role import _as_owner, museum  # noqa: F401  (fixture)

PAGES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "pages"


@dataclass(frozen=True)
class Form:
    model: str
    path: str
    key: str
    update: str = "put"
    create_path: str | None = None
    # Form fields a save does not keep, each with the reason.
    not_saved: dict = field(default_factory=dict)
    # Form fields chosen when the record is created and fixed afterwards.
    set_once: tuple = ()
    # Form field -> its name in the request and the reply ("address.city" is nested).
    sent_as: dict = field(default_factory=dict)
    read_as: dict = field(default_factory=dict)
    # Form field -> its column, where the names differ.
    column: dict = field(default_factory=dict)
    # The two values to save, where the column alone does not say what fits.
    values: dict = field(default_factory=dict)
    # Fields the record cannot do without.
    required: tuple = ()
    # Turns what the reply holds back into what the form shows.
    shown: dict = field(default_factory=dict)


def _titles(rows):
    return [row["title"] for row in rows or []]


def _lines(rows):
    return "\n".join(_titles(rows))


_LOOKED_UP = "shown beside the identifier and looked up from it, not stored"
_ADDRESS = ("street", "city", "state", "postal_code", "country")

# Columns that hold another record's id without a foreign key.
_LINKS_WITHOUT_A_KEY = {
    "exhibition_id": "collections.exhibitions",
    "condition_report_id": "collections.condition_reports",
}

FORMS = {
    "AcquisitionWorkspacePage": Form("Acquisition", "acquisitions", "acquisition_id", not_saved={
        "authorization_date": "set by approving the acquisition"}),
    "AuditCampaignWorkspacePage": Form("AuditCampaign", "audits", "audit_id", sent_as={
        "scope_description": "scope", "planned_start_date": "start_date", "planned_end_date": "end_date",
        "objects_total": "items_total"}, shown={"remedial_actions": _lines}),
    "CitationWorkspacePage": Form("Citation", "citations", "citation_id"),
    "CollectionsReviewWorkspacePage": Form("CollectionsReview", "reviews", "review_id"),
    "ConditionReportWorkspacePage": Form("ConditionReport", "condition-reports", "report_id", required=("object_id",), shown={
        "hazards": lambda rows: "\n".join(row["description"] for row in rows or [])}),
    "ConservationWorkspacePage": Form("ConservationTreatment", "conservation", "treatment_id", shown={
        "materials_used": lambda rows: "\n".join(row["material_name"] for row in rows or [])}),
    "ConstituentWorkspacePage": Form("Constituent", "constituents", "constituent_id", "patch", not_saved={
        "ulan_label": _LOOKED_UP, "viaf_label": _LOOKED_UP, "wikidata_label": _LOOKED_UP, "loc_label": _LOOKED_UP,
    }, sent_as={part: f"address.{part}" for part in _ADDRESS}),
    "CrateWorkspacePage": Form("Crate", "crates", "crate_id", "patch"),
    "DeaccessionWorkspacePage": Form("Deaccession", "deaccessions", "deaccession_id"),
    "DocumentationPlanWorkspacePage": Form("DocumentationPlan", "documentation-plans", "plan_id", values={
        "milestones": ([{"date": "2026-05-01", "description": "First"}], [{"date": "2026-06-01", "description": "Next"}]),
    }, shown={"actions": _titles, "milestones": lambda rows: [
        {"date": row["date"], "description": row["description"]} for row in rows or []]}),
    "EmergencyPlanWorkspacePage": Form("EmergencyPlan", "emergency-plans", "plan_id", read_as={
        "review_date": "next_review_date", "notes": "plan_note"}, column={
        "review_date": "next_review_date", "notes": "plan_note"}),
    "EventWorkspacePage": Form("Event", "events", "event_id"),
    "ExhibitionWorkspacePage": Form("Exhibition", "exhibitions", "exhibition_id", "patch"),
    "IncidentReportWorkspacePage": Form("IncidentReport", "incidents", "report_id"),
    "LoanInWorkspacePage": Form("LoanIn", "loans-in", "loan_in_id", not_saved={
        "approval_date": "set by approving the loan"}),
    "LoanOutWorkspacePage": Form("LoanOut", "loans-out", "loan_out_id", not_saved={
        "approval_date": "set by approving the loan"}, sent_as={f"venue_{part}": f"venue_address.{part}" for part in _ADDRESS}),
    "MovementWorkspacePage": Form("Movement", "movements", "movement_id", values={
        "status": ("pending", "in_transit"),  # a completed movement cannot be edited
        "movement_date": ("2026-03-04", "2026-04-04"),
    }, shown={"movement_date": lambda moment: moment[:10]}, set_once=("object_id",)),
    "ObjectEntryWorkspacePage": Form("ObjectEntry", "entries", "entry_id", not_saved={
        "authorizer_name": "the name of the person chosen as authorizer"}, column={"reason": "entry_reason"}),
    "ObjectExitWorkspacePage": Form("ObjectExit", "exits", "exit_id"),
    "PlaceAuthorityWorkspacePage": Form("PlaceAuthority", "place-authorities", "place_authority_id"),
    "ReproductionRequestWorkspacePage": Form("ReproductionRequest", "reproduction-requests", "reproduction_id", not_saved={
        "rights_cleared": "set by the Clear rights action", "rights_check_date": "set by the Clear rights action"}),
    "RightWorkspacePage": Form("ObjectRight", "rights", "right_id", create_path="objects/{object_id}/rights", set_once=("object_id",)),
    "StylePeriodAuthorityWorkspacePage": Form("StylePeriodAuthority", "style-period-authorities", "authority_id"),
    "SubjectAuthorityWorkspacePage": Form("SubjectAuthority", "subject-authorities", "authority_id"),
    "UseRequestWorkspacePage": Form("UseRequest", "use-requests", "request_id", shown={"fee_paid": lambda paid: paid or None}),
    "CollectionObjectWorkspacePage": Form("CollectionObject", "objects", "object_id", values={
        "titles": ([{"title": "Boat", "title_type": None, "language": "en", "is_preferred": True}],
                   [{"title": "Ship", "title_type": None, "language": "fr", "is_preferred": True}]),
        "classifications": ([{"term": "Painting"}], [{"term": "Model"}]),
        "other_numbers": ([{"type": "old", "value": "12"}], [{"type": "old", "value": "13"}]),
        "measurements": ([{"dimension": "height", "value": 12.5, "unit": "cm", "part": "base"}],
                         [{"dimension": "width", "value": 3.0, "unit": "cm", "part": None}]),
        "external_links": ([{"url": "https://example.org/a", "label": "A", "link_type": "other"}], [{"url": "https://example.org/b", "label": "B", "link_type": "other"}]),
        "environmental_requirements": ({"light": "50 lux"}, {"light": "80 lux"}),
    } | {name: ([{"note": "a"}], [{"note": "b"}]) for name in (
        "watermarks", "technical_attributes", "hazards", "provenance_structured", "exhibition_history", "publication_history")},
        shown={"classifications": lambda rows: [{"term": row["term"]} for row in rows]}),
}


def _form_fields(page):
    text = (next(PAGES.rglob(page)) / "types.ts").read_text()
    body = re.search(r"interface \w*FormData\b[^{]*\{(.*?)\n\}", text, re.S).group(1)
    return dict(re.findall(r"^  (\w+)\??: ([^;]+);", body, re.M))


def _seed(db, org_id):
    """Two of each record a form can point at, so a change is a real change."""
    import app.models as m

    t = uuid.uuid4().hex[:6]
    rows = {
        "collections.constituents": [m.Constituent(organization_id=org_id, name=f"Person {i}", constituent_type="person") for i in (1, 2)],
        "collections.locations": [m.Location(organization_id=org_id, name=f"Shelf {i}", code=f"{t}{i}", path=f"{t}{i}", location_type="shelf") for i in (1, 2)],
        "collections.venues": [m.Venue(organization_id=org_id, name=f"Hall {i}") for i in (1, 2)],
        "collections.collection_objects": [m.CollectionObject(organization_id=org_id, object_number=f"{t}.{i}") for i in (1, 2)],
        "collections.departments": [m.Department(organization_id=org_id, name=f"Dept {i}", code=f"{t}{i}") for i in (1, 2)],
        "collections.place_authorities": [m.PlaceAuthority(organization_id=org_id, preferred_name=f"Place {i}") for i in (1, 2)],
        "collections.style_period_authorities": [m.StylePeriodAuthority(organization_id=org_id, preferred_term=f"Style {i}") for i in (1, 2)],
        "collections.subject_authorities": [m.SubjectAuthority(organization_id=org_id, preferred_term=f"Subject {i}") for i in (1, 2)],
        "collections.object_entries": [m.ObjectEntry(organization_id=org_id, entry_number=f"OE-{t}{i}", entry_date=date(2026, 1, i), entry_reason="loan_consideration") for i in (1, 2)],
        "collections.exhibitions": [m.Exhibition(organization_id=org_id, title=f"Show {i}", exhibition_type="temporary") for i in (1, 2)],
        "collections.condition_reports": [m.ConditionReport(organization_id=org_id, report_number=f"CR-{t}{i}", report_type="periodic", report_date=date(2026, 1, i)) for i in (1, 2)],
    }
    for pair in rows.values():
        db.add_all(pair)
    if not db.query(m.LookupCategory).filter_by(category_key="classification").first():
        db.add(m.LookupCategory(category_key="classification", display_name="Classification"))
    db.flush()
    return {table: [str(getattr(r, r.__mapper__.primary_key[0].key)) for r in pair] for table, pair in rows.items()}


def _value(model, name, ts_type, turn, seeds, people, db, org_id):
    """A value of the right kind for this field; `turn` 0 and 1 give different ones."""
    from app.services.collections.field_enums import _enum_columns
    from app.services.lookup_fields import _open_fields, active_values

    column = model.__table__.columns.get(name)
    if column is None:
        return [f"{name} {turn} a", f"{name} {turn} b"] if "[]" in ts_type else f"{name} {turn}"
    for key in column.foreign_keys:
        table = key.target_fullname.rsplit(".", 1)[0]
        return people[turn] if table == "users" else seeds[table][turn]
    if name in _LINKS_WITHOUT_A_KEY:
        return seeds[_LINKS_WITHOUT_A_KEY[name]][turn]
    allowed = sorted(_enum_columns(model).get(name, ()))
    category = _open_fields(model.__table__.fullname).get(name)
    if category:
        allowed = active_values(db, org_id, category) or allowed
    if allowed:
        return allowed[turn % len(allowed)]
    kind = column.type
    if isinstance(kind, Boolean):
        return turn == 0
    if isinstance(kind, DateTime):
        return f"2026-0{turn + 3}-04T09:30:00+00:00"
    if isinstance(kind, Date):
        return f"2026-0{turn + 3}-04"
    if isinstance(kind, Integer):
        return 3 + turn
    if isinstance(kind, Numeric):
        return 12.5 + turn
    if "[]" in ts_type:
        return [f"{name} {turn} a", f"{name} {turn} b"]
    text = f"{name} {turn}"
    length = getattr(kind, "length", None)
    return text[-length:] if length else text


def _same(sent, kept):
    if sent is None:
        return kept in (None, "")
    if isinstance(sent, bool):
        return kept is sent
    if isinstance(sent, (int, float)):
        return kept is not None and float(kept) == float(sent)
    if isinstance(sent, str) and isinstance(kept, str) and re.match(r"\d{4}-\d\d-\d\dT", sent):
        return datetime.fromisoformat(kept.replace("Z", "+00:00")).timestamp() == datetime.fromisoformat(sent).timestamp()
    return kept == sent


def _send(client, verb, url, body):
    return getattr(client, verb)(url, data=json.dumps(body), content_type="application/json")


@pytest.mark.parametrize("page", sorted(FORMS))
def test_every_field_survives_a_save(museum, page):  # noqa: F811
    import app.models as m
    from app.permissions.enums import Permission

    form = FORMS[page]
    model = getattr(m, form.model)
    staff, other = museum.staff(*(p.value for p in Permission)), museum.staff("collections.view")
    with _as_owner(museum.db) as db:
        seeds = _seed(db, museum.org_id)
        db.commit()
    people = [str(staff.user_id), str(other.user_id)]
    base = f"/api/organizations/{museum.org_id}/collections/"
    fields = {n: t for n, t in _form_fields(page).items() if n not in form.not_saved and (n != "status" or n in form.values)}

    def payload(asked):
        out = {}
        for name, ts_type in fields.items():
            turn = 0 if name in form.set_once else asked
            value = form.values[name][turn] if name in form.values else _value(
                model, form.column.get(name, name), ts_type, turn, seeds, people, museum.db, museum.org_id)
            *parents, last = form.sent_as.get(name, name).split(".")
            holder = out
            for parent in parents:
                holder = holder.setdefault(parent, {})
            holder[last] = value
        return out

    def at(body, path):
        for part in path.split("."):
            if not isinstance(body, dict) or part not in body:
                return "<not in the reply>"
            body = body[part]
        return body

    def lost(body, sent):
        out = {}
        for name in fields:
            path = form.sent_as.get(name, name)
            kept = at(body, form.read_as.get(name, path))
            if name in form.shown and kept != "<not in the reply>":
                kept = form.shown[name](kept)
            if not _same(at(sent, path), kept):
                out[name] = (at(sent, path), kept)
        return out

    first = payload(0)
    created = _send(staff.client, "post", base + (form.create_path or form.path).format(object_id=seeds["collections.collection_objects"][0]), first)
    assert created.status_code in (200, 201), created.text
    assert form.key in created.json, sorted(created.json)
    record = f"{base}{form.path}/{created.json[form.key]}"
    after_create = lost(staff.client.get(record).json, first)

    second = payload(1)
    changed = _send(staff.client, form.update, record, second)
    assert changed.status_code == 200, (after_create, changed.text)
    after_update = lost(staff.client.get(record).json, second)
    assert not after_create and not after_update, f"lost on create: {after_create}\nlost on change: {after_update}"

    # An emptied field is sent as null, and must come back empty.
    may_be_empty = {
        name for name in fields
        if name not in form.set_once + form.required and name not in form.values and name not in form.sent_as and "[]" not in fields[name]
        and (column := model.__table__.columns.get(form.column.get(name, name))) is not None
        and column.nullable and not isinstance(column.type, Boolean)
    }
    third = second | dict.fromkeys(may_be_empty)
    emptied = _send(staff.client, form.update, record, third)
    assert emptied.status_code == 200, emptied.text
    after_emptying = lost(staff.client.get(record).json, third)
    assert not after_emptying, f"came back after being emptied: {after_emptying}"

"""
Buttons and pictures the screens offer, at the addresses they use and under the
database role production uses.

The screens called every address here while the server answered none of them,
so each button failed for everyone. `frontend/src/test/server` now compares
the two sides; these tests cover what the addresses do.

Invariants under test:
  * a plan, review or use request moves one step at a time, only from the step
    before, only for someone with the permission, and never in another museum;
  * a review keeps every field its form sends, and gives them all back;
  * undoing a Bridge run removes what the run created, once, and leaves records
    a later run has changed unless told otherwise;
  * a pipeline keeps its data profile and its deletion settings;
  * a signed consent form can be kept and opened again, and a key that points
    at another museum's files never is;
  * a thumbnail is a rendition, never the original, and an old version's
    original needs the permission to download originals.
"""

import io
import json
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from tests.conftest import AuthenticatedClient, _create_permission, _create_role_permission, enable_app

PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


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
    role = Role(role_key=f"buttons-{tag}", display_name="Buttons", is_system=False)
    user = User(email=f"buttons-{tag}@example.com", display_name="Ada Registrar", status="active")
    db.add_all([role, user])
    db.flush()
    for key in permissions:
        _create_role_permission(db, role, _create_permission(db, key))
    db.add(OrganizationMembership(organization_id=org_id, user_id=user.user_id, role="member",
                                  role_id=role.role_id, status="active"))
    db.flush()
    token = generate_access_token(user_id=str(user.user_id), email=user.email,
                                  active_organization_id=str(org_id), expires_minutes=60)
    return SimpleNamespace(client=AuthenticatedClient(client, token), user_id=user.user_id)


def _organization(db, *apps):
    from app.models import Organization

    org = Organization(name="Buttons Museum", slug=f"buttons-{uuid.uuid4().hex[:8]}", status="active", is_demo=False)
    db.add(org)
    db.flush()
    for app in apps:
        enable_app(db, org.organization_id, app)
    return org.organization_id


@pytest.fixture
def museum(rls_db_session, rls_client):
    """A museum, and a way to make staff with exactly the permissions named."""
    with _as_owner(rls_db_session) as db:
        oid = _organization(db, "collections", "media", "bridge")
        other = _organization(db, "collections", "media", "bridge")
        db.commit()

    def staff(*permissions, org=None):
        with _as_owner(rls_db_session) as db:
            person = _member(db, rls_client, org or oid, *permissions)
            db.commit()
        return person

    return SimpleNamespace(org_id=oid, other_id=other, db=rls_db_session, staff=staff)


def _add(museum, row):
    with _as_owner(museum.db) as db:
        db.add(row)
        db.commit()
        db.refresh(row)
        return row


def _post(person, url, body=None):
    if body is None:
        return person.client.post(url)
    return person.client.post(url, data=json.dumps(body), content_type="application/json")


# --- plans, reviews and use requests --------------------------------------


def _documentation_plan(museum, status):
    from app.models import DocumentationPlan

    row = _add(museum, DocumentationPlan(
        organization_id=museum.org_id, plan_number=f"DP-{uuid.uuid4().hex[:6]}", title="Backlog",
        plan_type="cataloging_plan", objectives="Catalogue the store", status=status,
    ))
    return f"collections/documentation-plans/{row.plan_id}"


def _emergency_plan(museum, status):
    from app.models import EmergencyPlan

    row = _add(museum, EmergencyPlan(
        organization_id=museum.org_id, plan_number=f"EP-{uuid.uuid4().hex[:6]}", title="Flood", status=status,
    ))
    return f"collections/emergency-plans/{row.plan_id}"


def _review(museum, status):
    from app.models import CollectionsReview

    row = _add(museum, CollectionsReview(
        organization_id=museum.org_id, review_number=f"REV-{uuid.uuid4().hex[:6]}", title="Ship models",
        review_type="significance", status=status,
    ))
    return f"collections/reviews/{row.review_id}"


def _use_request(museum, status):
    from app.models import UseRequest

    row = _add(museum, UseRequest(
        organization_id=museum.org_id, request_number=f"UR-{uuid.uuid4().hex[:6]}", request_date=date.today(),
        use_type="research", use_purpose="A thesis", requester_name="R. Reader", status=status,
    ))
    return f"collections/use-requests/{row.request_id}"


STEPS = [
    (_documentation_plan, "approved", "start", "in_progress", "documentation_plans.edit"),
    (_documentation_plan, "in_progress", "complete", "completed", "documentation_plans.edit"),
    (_emergency_plan, "approved", "activate", "active", "emergency_plans.edit"),
    (_review, "draft", "approve", "approved", "reviews.approve"),
    (_review, "approved", "start", "in_progress", "reviews.edit"),
    (_review, "in_progress", "complete", "completed", "reviews.edit"),
    (_use_request, "submitted", "approve", "approved", "use_requests.approve"),
    (_use_request, "under_review", "approve", "approved", "use_requests.approve"),
    (_use_request, "submitted", "deny", "denied", "use_requests.approve"),
    (_use_request, "under_review", "deny", "denied", "use_requests.approve"),
]
STEP_NAMES = [f"{make.__name__.strip('_')}-{frm}-{verb}" for make, frm, verb, _, _ in STEPS]


@pytest.mark.parametrize("make,frm,verb,to,permission", STEPS, ids=STEP_NAMES)
def test_a_step_moves_the_record_on_once(museum, make, frm, verb, to, permission):
    person = museum.staff(permission)
    url = f"/api/organizations/{museum.org_id}/{make(museum, frm)}/{verb}"

    done = _post(person, url)
    assert done.status_code == 200, done.text
    assert done.json["status"] == to

    again = _post(person, url)
    assert again.status_code == 400
    assert to in again.text


@pytest.mark.parametrize("make,frm,verb,to,permission", STEPS, ids=STEP_NAMES)
def test_a_step_needs_its_permission_and_its_museum(museum, make, frm, verb, to, permission):
    path = make(museum, frm)
    viewer = museum.staff(permission.split(".")[0] + ".view")
    assert _post(viewer, f"/api/organizations/{museum.org_id}/{path}/{verb}").status_code == 403

    neighbor = museum.staff(permission, org=museum.other_id)
    assert _post(neighbor, f"/api/organizations/{museum.other_id}/{path}/{verb}").status_code == 404


def test_a_denial_keeps_its_reason_and_who_decided(museum):
    person = museum.staff("use_requests.approve")
    path = _use_request(museum, "under_review")
    denied = _post(person, f"/api/organizations/{museum.org_id}/{path}/deny", {"denial_reason": "Too fragile"})
    assert denied.json["denial_reason"] == "Too fragile"
    assert denied.json["reviewed_by_id"] == str(person.user_id)
    assert denied.json["review_date"] == date.today().isoformat()


def test_a_review_records_who_approved_it_and_when_it_ran(museum):
    person = museum.staff("reviews.approve", "reviews.edit", "reviews.view")
    url = f"/api/organizations/{museum.org_id}/{_review(museum, 'draft')}"
    for verb in ("approve", "start", "complete"):
        assert _post(person, f"{url}/{verb}").status_code == 200
    review = person.client.get(url).json
    today = date.today().isoformat()
    assert review["approved_by"] == str(person.user_id)
    assert (review["approval_date"], review["actual_start_date"], review["actual_end_date"]) == (today, today, today)


REVIEW_FORM = {
    "title": "Ship models", "review_type": "significance", "review_reason": "New gallery",
    "scope_description": "All models before 1900", "methodology": "Two reviewers each",
    "scoring_guidance": "One to five", "planned_start_date": "2027-03-04", "planned_end_date": "2027-06-30",
    "objects_total": 40, "findings_summary": "Strong", "recommendations": "Keep them together",
}


def test_a_review_gives_back_every_field_its_form_sends(museum):
    from app.models import LookupCategory, LookupValue

    with _as_owner(museum.db) as db:
        category = db.query(LookupCategory).filter_by(category_key="review_type").first()
        if category is None:
            category = LookupCategory(category_key="review_type", display_name="Review type")
            db.add(category)
            db.flush()
        if not db.query(LookupValue).filter_by(category_id=category.category_id, value_key="significance").first():
            db.add(LookupValue(category_id=category.category_id, value_key="significance", label="Significance"))
        db.commit()
    person = museum.staff("reviews.create", "reviews.edit", "reviews.view")
    base = f"/api/organizations/{museum.org_id}/collections/reviews"

    made = _post(person, base, REVIEW_FORM)
    assert made.status_code == 201, made.text
    url = f"{base}/{made.json['review_id']}"
    assert {k: person.client.get(url).json[k] for k in REVIEW_FORM} == REVIEW_FORM

    # What the screen does next: send back what it was given, with one change.
    changed = {**{k: person.client.get(url).json[k] for k in REVIEW_FORM}, "methodology": "Three reviewers"}
    assert person.client.put(url, data=json.dumps(changed), content_type="application/json").status_code == 200
    assert {k: person.client.get(url).json[k] for k in REVIEW_FORM} == changed


# --- Bridge ---------------------------------------------------------------


def _run(museum, *created, status="success", finished=None):
    """A finished run that created these records."""
    from app.models import ChangeEvent, EntityCurrent, Pipeline, Run

    now = finished or datetime.now(timezone.utc)
    with _as_owner(museum.db) as db:
        pipeline = Pipeline(organization_id=museum.org_id, status="active")
        db.add(pipeline)
        db.flush()
        run = Run(organization_id=museum.org_id, pipeline_id=pipeline.pipeline_id, status=status, parameters={},
                  started_at=now, finished_at=now)
        db.add(run)
        db.flush()
        for key in created:
            if db.get(EntityCurrent, (museum.org_id, key)) is None:
                db.add(EntityCurrent(organization_id=museum.org_id, entity_key=key, source_system="tms", source_id=key,
                                     entity_type="object", payload={"title": key}, payload_hash="x",
                                     extracted_at=now, last_seen_at=now))
            db.add(ChangeEvent(organization_id=museum.org_id, run_id=run.run_id, pipeline_id=pipeline.pipeline_id,
                               entity_key=key, entity_type="object", change_type="created", occurred_at=now))
        db.commit()
        return f"/api/organizations/{museum.org_id}/runs/{run.run_id}"


def _live(museum):
    from app.models import EntityCurrent

    with _as_owner(museum.db) as db:
        db.expire_all()
        return sorted(
            key for key, in db.query(EntityCurrent.entity_key).filter(
                EntityCurrent.organization_id == museum.org_id, EntityCurrent.is_deleted.is_(False))
        )


def test_undoing_a_run_removes_what_it_created_once(museum):
    person = museum.staff("runs.rollback", "runs.view")
    run = _run(museum, "tms:1", "tms:2")

    check = person.client.get(f"{run}/rollback/check")
    assert check.status_code == 200, check.text
    assert check.json["can_rollback"] is True
    assert check.json["total_changes"] == 2

    undone = _post(person, f"{run}/rollback", {"force_partial": False})
    assert undone.status_code == 200, undone.text
    assert undone.json["status"] == "success"
    assert undone.json["reverted_creates"] == 2
    assert _live(museum) == []

    shown = person.client.get(run).json
    assert shown["status"] == "rolled_back"
    assert shown["rolled_back_by_run_id"] == undone.json["rollback_run_id"]
    undo = person.client.get(f"/api/organizations/{museum.org_id}/runs/{undone.json['rollback_run_id']}").json
    assert undo["rollback_of_run_id"] == run.rsplit("/", 1)[1]

    assert person.client.get(f"{run}/rollback/check").json["can_rollback"] is False
    assert _post(person, f"{run}/rollback").status_code == 409


def test_a_record_changed_since_is_left_alone(museum):
    person = museum.staff("runs.rollback")
    first = _run(museum, "tms:1", "tms:2", finished=datetime.now(timezone.utc) - timedelta(hours=1))
    _run(museum, "tms:2")

    check = person.client.get(f"{first}/rollback/check").json
    assert check["conflict_entities"] == ["tms:2"]
    refused = _post(person, f"{first}/rollback")
    assert refused.status_code == 409
    assert _live(museum) == ["tms:1", "tms:2"]

    partly = _post(person, f"{first}/rollback", {"force_partial": True})
    assert partly.json["status"] == "partial"
    assert partly.json["skipped_conflicts"] == 1
    assert _live(museum) == ["tms:2"]


def test_undoing_a_run_needs_the_permission_and_the_museum(museum):
    run = _run(museum, "tms:1")
    operator = museum.staff("runs.view", "runs.execute", "runs.force_full")
    assert operator.client.get(f"{run}/rollback/check").status_code == 403
    assert _post(operator, f"{run}/rollback").status_code == 403

    neighbor = museum.staff("runs.rollback", org=museum.other_id)
    theirs = run.replace(str(museum.org_id), str(museum.other_id))
    assert neighbor.client.get(f"{theirs}/rollback/check").status_code == 404
    assert _post(neighbor, f"{theirs}/rollback").status_code == 404
    assert _live(museum) == ["tms:1"]


def test_a_pipeline_keeps_its_profile_and_deletion_settings(museum):
    from app.models import ConnectorDefinition, ConnectorInstance, Pipeline, PipelineDestination

    with _as_owner(museum.db) as db:
        definition = ConnectorDefinition(
            key=f"buttons_{uuid.uuid4().hex[:6]}", display_name="Target", direction="target",
            implementation_key="app.connectors.stub:StubTargetConnector", capabilities={}, config_schema={}, is_enabled=True)
        db.add(definition)
        db.flush()
        target = ConnectorInstance(organization_id=museum.org_id, connector_definition_id=definition.connector_definition_id,
                                   name="Target", status="active", config={})
        pipeline = Pipeline(organization_id=museum.org_id, status="active")
        db.add_all([target, pipeline])
        db.flush()
        db.add(PipelineDestination(pipeline_id=pipeline.pipeline_id, connector_instance_id=target.connector_instance_id,
                                   enabled=True, parameters={}, ordering=0))
        db.commit()
        pipeline_id, target_id = pipeline.pipeline_id, target.connector_instance_id

    person = museum.staff("pipelines.view", "pipelines.edit")
    url = f"/api/pipelines/{pipeline_id}"

    def patch(body):
        return person.client.patch(url, data=json.dumps(body), content_type="application/json")

    def shown():
        return person.client.get(f"/api/organizations/{museum.org_id}/pipelines/{pipeline_id}").json

    profiles = person.client.get("/api/profiles").json["profiles"]
    collections = next(p for p in profiles if p["name"] == "collections")
    assert collections["required_fields"] and all(f["required"] for f in collections["required_fields"])

    assert patch({"target_profile": "collections", "profile_validation_mode": "strict"}).status_code == 200
    assert patch({"delete_detection_enabled": True, "delete_detection_method": "full_sync"}).status_code == 200
    assert patch({"destinations": [{"connector_instance_id": str(target_id), "publish_deletes": True,
                                    "delete_strategy": "archive"}]}).status_code == 200
    now = shown()
    assert (now["target_profile"], now["profile_validation_mode"]) == ("collections", "strict")
    assert (now["delete_detection_enabled"], now["delete_detection_method"]) == (True, "full_sync")
    assert (now["destinations"][0]["publish_deletes"], now["destinations"][0]["delete_strategy"]) == (True, "archive")

    # Null clears a setting; leaving it out leaves it as it was.
    assert patch({"target_profile": None}).status_code == 200
    assert shown()["target_profile"] is None
    assert shown()["delete_detection_enabled"] is True
    assert patch({"target_profile": "no-such-profile"}).status_code == 400


# --- files ----------------------------------------------------------------


def _media(museum, *, rendition=True, published=True, org=None, media_type="image"):
    from app.models import Media, MediaDerivative

    org_id = org or museum.org_id
    with _as_owner(museum.db) as db:
        media = Media(organization_id=org_id, filename="sloop.tif", media_type=media_type, mime_type="image/tiff",
                      s3_key=f"orgs/{org_id}/media/images/master-{uuid.uuid4().hex}.tif", file_size=9, is_published=published)
        db.add(media)
        db.flush()
        if rendition:
            db.add(MediaDerivative(media_id=media.media_id, organization_id=org_id, derivative_type="thumbnail",
                                   s3_key=f"orgs/{org_id}/media/images/{media.media_id}/thumb.jpeg", format="jpeg", width=200, height=150,
                                   file_size=3))
        db.commit()
        return media.media_id


@pytest.fixture
def stored(monkeypatch):
    """Files as they arrive at storage, without storing them."""
    from app.fastapi_app.routers import media_rights_publishing

    kept = []

    def keep(*, organization_id, file_data, content_type, filename, subfolder, db_session):
        kept.append((content_type, file_data.read()))
        return f"orgs/{organization_id}/media/documents/{subfolder}/{len(kept)}.pdf", 9

    monkeypatch.setattr(media_rights_publishing, "upload_org_media", keep)
    return kept


def _consent(museum, media_id, key=None):
    from app.models import MediaConsent

    row = _add(museum, MediaConsent(organization_id=museum.org_id, media_id=media_id, subject_name="S. Itter",
                                    consent_type="model_release", consent_scope="public", consent_document_key=key))
    return f"/api/organizations/{museum.org_id}/media/{media_id}/consent/{row.consent_id}/document"


def _upload(person, url, name="signed.pdf", data=PDF, kind="application/pdf"):
    return person.client.post(url, data={"file": (io.BytesIO(data), name, kind)}, content_type="multipart/form-data")


def test_a_signed_consent_form_is_kept_and_opens_again(museum, stored):
    person = museum.staff("media.view", "media.edit")
    url = _consent(museum, _media(museum))
    assert person.client.get(url).status_code == 404

    sent = _upload(person, url)
    assert sent.status_code == 201, sent.text
    assert stored == [("application/pdf", PDF)]
    opened = person.client.get(url)
    assert opened.status_code == 200
    assert sent.json["document_key"] in opened.json["document_url"]


def test_a_consent_form_is_a_document_or_a_picture_of_one(museum, stored):
    person = museum.staff("media.view", "media.edit")
    url = _consent(museum, _media(museum))
    refused = _upload(person, url, "page.html", b"<script>", "text/html")
    assert refused.status_code == 400
    assert stored == []


def test_a_consent_form_stays_in_its_museum(museum, stored):
    viewer = museum.staff("media.view")
    media_id = _media(museum)
    url = _consent(museum, media_id)
    assert _upload(viewer, url).status_code == 403

    neighbor = museum.staff("media.view", "media.edit", org=museum.other_id)
    theirs = url.replace(str(museum.org_id), str(museum.other_id))
    assert _upload(neighbor, theirs).status_code == 404
    assert neighbor.client.get(theirs).status_code == 404

    # A key typed into the record through the API can name any file.
    for key in (f"orgs/{museum.other_id}/media/documents/secret.pdf",
                f"orgs/{museum.org_id}/../{museum.other_id}/media/documents/secret.pdf"):
        assert viewer.client.get(_consent(museum, media_id, key)).status_code == 404


def test_a_thumbnail_is_a_rendition_and_never_the_original(museum):
    person = museum.staff("media.view")
    base = f"/api/organizations/{museum.org_id}/media"

    shown = person.client.get(f"{base}/{_media(museum)}/thumbnail", follow_redirects=False)
    assert shown.status_code == 302
    assert "thumb.jpeg" in shown.headers["location"]
    assert "private" in shown.headers["cache-control"]

    assert person.client.get(f"{base}/{_media(museum, rendition=False)}/thumbnail").status_code == 404


def test_a_thumbnail_follows_the_rules_for_seeing_the_file(museum):
    draft = _media(museum, published=False)
    base = f"/api/organizations/{museum.org_id}/media/{draft}/thumbnail"
    assert museum.staff("media.view").client.get(base).status_code == 404
    assert museum.staff("media.view", "media.view_unpublished").client.get(base, follow_redirects=False).status_code == 302
    assert museum.staff("collections.view").client.get(base).status_code == 403

    neighbor = museum.staff("media.view", "media.view_unpublished", org=museum.other_id)
    assert neighbor.client.get(base.replace(str(museum.org_id), str(museum.other_id))).status_code == 404


def test_an_old_version_opens_for_those_who_may_have_originals(museum):
    from app.models import MediaVersion

    media_id = _media(museum)
    _add(museum, MediaVersion(media_id=media_id, organization_id=museum.org_id, version_number=1,
                              s3_key=f"orgs/{museum.org_id}/media/images/first.tif", filename="first.tif",
                              file_size=5, mime_type="image/tiff"))
    url = f"/api/organizations/{museum.org_id}/media/{media_id}/versions"
    viewer = museum.staff("media.view", "media.download_derivatives").client.get(url).json
    assert viewer["versions"][0]["url"] is None
    holder = museum.staff("media.view", "media.download_original").client.get(url).json
    assert "first.tif" in holder["versions"][0]["url"]

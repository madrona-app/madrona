"""The visit summary: a visitor asks for it, gets it, and can erase everything.

A visitor who scans a label, asks the guide a question and gives an email
address gets a summary when their visit ends: the public objects they looked
at, linked in full, and lines from what the guide said. The address is kept
for that visit only, unless they also asked to be kept posted, and is
forgotten once used. Erasing, from the guide or from the link in the email,
leaves nothing behind.
"""
from __future__ import annotations

import json
import logging
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.models import CollectionObject, ObjectTitle
from app.models.agent import Conversation, Message
from app.models.visitor import Visit, VisitInteraction, Visitor
from app.services.agent_monitoring import GuideMetric
from tests.conftest import enable_app

BASE = "https://museum.example"
ADDRESS = "visitor@example.com"


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(get_settings(), "agent_enabled", True)
    monkeypatch.setattr(get_settings(), "app_base_url", BASE)


@pytest.fixture
def owner_db(monkeypatch, db_session):
    """The tasks open the owner session; stand in the test's own."""

    @contextmanager
    def _same():
        yield db_session

    monkeypatch.setattr("app.tasks.rls_helpers.admin_db_session", _same)


@pytest.fixture
def outbox(monkeypatch):
    sent: list[dict] = []

    class _Email:
        def send_email(self, **kwargs):
            sent.append(kwargs)
            return True

    monkeypatch.setattr("app.services.email_service.get_email_service", lambda: _Email())
    return sent


@pytest.fixture
def queued(monkeypatch):
    calls: list[dict] = []
    from app.tasks.visitor import send_visit_recap_task

    monkeypatch.setattr(send_visit_recap_task, "apply_async", lambda **kw: calls.append(kw))
    return calls


@pytest.fixture
def museum(db_session, demo_tenant):
    oid = demo_tenant.organization_id
    enable_app(db_session, oid, "discover")
    enable_app(db_session, oid, "guide", config={"widget_enabled": True})
    public = CollectionObject(organization_id=oid, object_number="P-1", object_type="painting", is_discoverable=True)
    private = CollectionObject(organization_id=oid, object_number="X-1", object_type="painting", is_discoverable=False)
    db_session.add_all([public, private])
    db_session.flush()
    db_session.add(ObjectTitle(organization_id=oid, object_id=public.object_id, title="Harbour at Dusk", is_preferred=True))
    db_session.add(ObjectTitle(organization_id=oid, object_id=private.object_id, title="Unpublished Study", is_preferred=True))
    db_session.commit()
    return SimpleNamespace(org=demo_tenant, oid=oid, slug="demo", public=public, private=private)


def _post(client, path, body):
    return client.post(path, data=json.dumps(body), content_type="application/json")


def _json(resp):
    return resp.get_json()


def _scan(client, session, obj):
    resp = _post(client, "/api/guide/demo/visitor/interaction", {
        "session_id": session, "interaction_type": "qr_scan", "entity_type": "collection_object",
        "entity_id": str(obj.object_id), "source": "qr_scan",
    })
    assert resp.status_code == 201
    return uuid.UUID(_json(resp)["visit_id"])


def _ask(client, session, email=ADDRESS, keep_posted=False):
    return _post(client, "/api/guide/demo/visitor/visit-summary", {
        "session_id": session, "email": email, "keep_posted": keep_posted,
    })


def _converse(db, museum, visit_id, session):
    visit = db.get(Visit, visit_id)
    conv = Conversation(organization_id=museum.oid, persona="visitor", session_id=session,
                        visitor_id=visit.visitor_id, visit_id=visit_id)
    db.add(conv)
    db.flush()
    db.add(Message(conversation_id=conv.conversation_id, organization_id=museum.oid, role="user",
                   content="Who painted the harbour?"))
    db.add(Message(conversation_id=conv.conversation_id, organization_id=museum.oid, role="assistant",
                   content="**Harbour at Dusk** was painted in 1891, from the old [quay](https://x.example)."))
    db.add(GuideMetric(organization_id=museum.oid, conversation_id=conv.conversation_id, persona="visitor",
                       request_started_at=datetime.now(timezone.utc), response_latency_ms=900,
                       model_provider="claude", user_question="Who painted the harbour?"))
    db.commit()
    return conv


def _go_idle(db, visit_id, hours=3):
    then = datetime.now(timezone.utc) - timedelta(hours=hours)
    visit = db.get(Visit, visit_id)
    visit.started_at = then
    for ix in db.query(VisitInteraction).filter(VisitInteraction.visit_id == visit_id):
        ix.created_at = then
    db.commit()


# ── Asking ───────────────────────────────────────────────────────────────────


def test_a_summary_is_for_this_visit_only(client, db_session, museum):
    visit_id = _scan(client, "s-1", museum.public)

    resp = _ask(client, "s-1")

    assert resp.status_code == 200
    assert _json(resp) == {"visit_id": str(visit_id), "keep_posted": False}
    visit = db_session.get(Visit, visit_id)
    db_session.refresh(visit)
    assert visit.recap_email == ADDRESS
    visitor = db_session.get(Visitor, visit.visitor_id)
    db_session.refresh(visitor)
    assert visitor.email is None
    assert visitor.email_consent is False


def test_keep_me_posted_is_a_separate_consent(client, db_session, museum):
    _scan(client, "s-1", museum.public)

    assert _ask(client, "s-1", keep_posted=True).status_code == 200

    visitor = db_session.query(Visitor).filter_by(session_token="s-1").one()
    db_session.refresh(visitor)
    assert visitor.email == ADDRESS
    assert visitor.email_consent is True
    assert visitor.email_consent_at is not None


@pytest.mark.parametrize("email", ["not-an-address", "", "a@b", "x" * 250 + "@example.com"])
def test_a_bad_address_is_refused(client, museum, email):
    assert _ask(client, "s-1", email=email).status_code == 400


def test_no_summary_while_the_guide_is_off(client, db_session, museum):
    enable_app(db_session, museum.oid, "guide", config={"widget_enabled": False})
    db_session.commit()
    assert _ask(client, "s-1").status_code == 404


def test_asking_after_the_visit_ended_sends_that_visit(client, db_session, museum, queued):
    visit_id = _scan(client, "s-1", museum.public)
    visit = db_session.get(Visit, visit_id)
    visit.ended_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.commit()

    resp = _ask(client, "s-1")

    assert _json(resp)["visit_id"] == str(visit_id)
    assert queued == [{"args": [str(visit_id)], "countdown": 60}]


# ── Sending ──────────────────────────────────────────────────────────────────


def test_scan_ask_and_get_the_summary(client, db_session, museum, owner_db, outbox, queued, caplog):
    """The design's test: scan a label, ask a question, give an address."""
    from app.tasks.visitor import check_ended_visits_task, send_visit_recap_task

    visit_id = _scan(client, "s-1", museum.public)
    _scan(client, "s-1", museum.private)  # not public, so never named
    _converse(db_session, museum, visit_id, "s-1")
    assert _ask(client, "s-1").status_code == 200
    _go_idle(db_session, visit_id)

    result = check_ended_visits_task.run()
    assert result["recap_queued"] == 1
    assert queued == [{"args": [str(visit_id)], "countdown": 300}]

    with caplog.at_level(logging.DEBUG):
        assert send_visit_recap_task.run(str(visit_id))["sent"] is True

    assert len(outbox) == 1
    email = outbox[0]
    assert email["to"] == [ADDRESS]
    assert email["subject"] == "Your visit to Demo Organization"
    object_url = f"{BASE}/c/demo/objects/{museum.public.object_id}"
    for body in (email["html"], email["text"]):
        assert "Harbour at Dusk" in body
        assert object_url in body
        assert "Unpublished Study" not in body
        assert "From your conversation with the guide" in body
        assert "was painted in 1891, from the old quay." in body  # Markdown gone
        assert f"{BASE}/c/demo/guide/your-data#v=" in body
        assert "used for this email only" in body
    assert 'href="/' not in email["html"]
    assert ADDRESS not in caplog.text

    visit = db_session.get(Visit, visit_id)
    db_session.refresh(visit)
    assert visit.recap_sent_at is not None
    assert visit.recap_email is None  # used once, then forgotten


def test_a_summary_is_sent_once(client, db_session, museum, owner_db, outbox):
    from app.tasks.visitor import send_visit_recap_task

    visit_id = _scan(client, "s-1", museum.public)
    _ask(client, "s-1")
    send_visit_recap_task.run(str(visit_id))
    send_visit_recap_task.run(str(visit_id))
    assert len(outbox) == 1


def test_keeping_posted_never_sends_unasked_summaries(client, db_session, museum, owner_db, queued):
    from app.tasks.visitor import check_ended_visits_task

    first = _scan(client, "s-1", museum.public)
    _ask(client, "s-1", keep_posted=True)
    db_session.get(Visit, first).ended_at = datetime.now(timezone.utc) - timedelta(days=2)
    db_session.get(Visit, first).recap_sent_at = datetime.now(timezone.utc) - timedelta(days=2)
    db_session.commit()

    second = _scan(client, "s-1", museum.public)  # a later visit, no summary asked
    assert second != first
    _go_idle(db_session, second)

    check_ended_visits_task.run()
    assert queued == []
    assert db_session.get(Visit, second).recap_email is None


def test_the_footer_says_so_when_kept_posted(client, db_session, museum, owner_db, outbox):
    from app.tasks.visitor import send_visit_recap_task

    visit_id = _scan(client, "s-1", museum.public)
    _ask(client, "s-1", keep_posted=True)
    send_visit_recap_task.run(str(visit_id))
    assert "You also asked to be kept posted" in outbox[0]["text"]
    assert "Stop emails, or delete what Demo Organization keeps" in outbox[0]["text"]


def test_nothing_public_means_no_email_and_no_address_kept(client, db_session, museum, owner_db, outbox):
    from app.tasks.visitor import send_visit_recap_task

    visit_id = _scan(client, "s-1", museum.private)
    _ask(client, "s-1")
    assert send_visit_recap_task.run(str(visit_id))["sent"] is False
    assert outbox == []
    db_session.refresh(db_session.get(Visit, visit_id))
    assert db_session.get(Visit, visit_id).recap_email is None


def test_a_refused_send_is_retried_not_marked_sent(client, db_session, museum, owner_db, monkeypatch):
    from app.services.visit_recap_service import SendFailed, get_visit_recap_service

    class _Refuses:
        def send_email(self, **kwargs):
            return False

    monkeypatch.setattr("app.services.email_service.get_email_service", lambda: _Refuses())
    visit_id = _scan(client, "s-1", museum.public)
    _ask(client, "s-1")
    with pytest.raises(SendFailed):
        get_visit_recap_service().send_recap(db_session, visit_id)
    db_session.rollback()
    visit = db_session.get(Visit, visit_id)
    db_session.refresh(visit)
    assert visit.recap_sent_at is None
    assert visit.recap_email == ADDRESS


# ── Erasing ──────────────────────────────────────────────────────────────────


def _kept(db, oid):
    return {
        "visitors": db.query(Visitor).filter_by(organization_id=oid).count(),
        "visits": db.query(Visit).filter_by(organization_id=oid).count(),
        "interactions": db.query(VisitInteraction).filter_by(organization_id=oid).count(),
        "conversations": db.query(Conversation).filter_by(organization_id=oid).count(),
        "messages": db.query(Message).filter_by(organization_id=oid).count(),
        "metrics": db.query(GuideMetric).filter_by(organization_id=oid).count(),
    }


def _someone_with_everything(client, db_session, museum, session):
    visit_id = _scan(client, session, museum.public)
    _converse(db_session, museum, visit_id, session)
    _ask(client, session, keep_posted=True)
    return db_session.query(Visitor).filter_by(session_token=session).one()


def test_erasing_from_the_guide_leaves_nothing(client, db_session, museum):
    _someone_with_everything(client, db_session, museum, "s-1")
    other = _someone_with_everything(client, db_session, museum, "s-2")
    before = _kept(db_session, museum.oid)

    resp = client.delete("/api/guide/demo/visitor-data", data=json.dumps({"session_id": "s-1"}),
                         content_type="application/json")

    assert resp.status_code == 200
    assert _json(resp) == {"deleted_conversations": 1, "deleted_visitors": 1}
    db_session.expire_all()
    after = _kept(db_session, museum.oid)
    assert after == {k: v // 2 for k, v in before.items()}  # only the other visitor's half
    assert db_session.get(Visitor, other.visitor_id) is not None


def test_erasing_from_the_guide_works_with_the_guide_off(client, db_session, museum, monkeypatch):
    _someone_with_everything(client, db_session, museum, "s-1")
    enable_app(db_session, museum.oid, "guide", config={"widget_enabled": False})
    monkeypatch.setattr(get_settings(), "agent_enabled", False)
    db_session.commit()

    resp = client.delete("/api/guide/demo/visitor-data", data=json.dumps({"session_id": "s-1"}),
                         content_type="application/json")

    assert resp.status_code == 200
    db_session.expire_all()
    assert _kept(db_session, museum.oid)["visitors"] == 0


def _link(visitor):
    from app.services.visitor_data import key_of

    return {"visitor_id": str(visitor.visitor_id), "key": key_of(visitor.visitor_id)}


def test_the_link_erases_everything(client, db_session, museum):
    visitor = _someone_with_everything(client, db_session, museum, "s-1")
    link = _link(visitor)

    assert _post(client, "/api/guide/demo/visitor/erase", link).status_code == 200
    db_session.expire_all()
    assert set(_kept(db_session, museum.oid).values()) == {0}
    # Clicking again is fine: there is nothing left.
    assert _json(_post(client, "/api/guide/demo/visitor/erase", link)) == {"done": True}


def test_the_link_stops_emails(client, db_session, museum):
    visitor = _someone_with_everything(client, db_session, museum, "s-1")

    assert _post(client, "/api/guide/demo/visitor/stop-emails", _link(visitor)).status_code == 200

    db_session.expire_all()
    visitor = db_session.get(Visitor, visitor.visitor_id)
    assert visitor.email is None
    assert visitor.email_consent is False
    assert db_session.query(Visit).filter(Visit.recap_email.isnot(None)).count() == 0


@pytest.mark.parametrize("path", ["erase", "stop-emails"])
def test_a_wrong_key_does_nothing(client, db_session, museum, path):
    visitor = _someone_with_everything(client, db_session, museum, "s-1")
    forged = {"visitor_id": str(visitor.visitor_id), "key": "A" * 32}

    assert _post(client, f"/api/guide/demo/visitor/{path}", forged).status_code == 403
    assert _post(client, f"/api/guide/demo/visitor/{path}", {"visitor_id": "nope", "key": "x"}).status_code == 403
    db_session.expire_all()
    assert db_session.get(Visitor, visitor.visitor_id).email == ADDRESS


def test_a_key_works_only_at_its_own_museum(client, db_session, museum):
    from app.models import Organization

    other = Organization(name="Other", slug="other", status="active", is_demo=False)
    db_session.add(other)
    db_session.commit()
    visitor = _someone_with_everything(client, db_session, museum, "s-1")

    assert _post(client, "/api/guide/other/visitor/erase", _link(visitor)).status_code == 200
    db_session.expire_all()
    assert db_session.get(Visitor, visitor.visitor_id) is not None


def test_the_link_keeps_its_key_out_of_server_logs(museum):
    from app.services.visitor_data import key_of, your_data_link

    vid = uuid.uuid4()
    link = your_data_link("demo", vid)
    page, fragment = link.split("#", 1)
    assert page == f"{BASE}/c/demo/guide/your-data"
    assert key_of(vid) in fragment and key_of(vid) not in page


# ── Pages ────────────────────────────────────────────────────────────────────


@pytest.fixture
def index_html(monkeypatch, tmp_path):
    from app.fastapi_app.routers import discover_ssr

    html = "<html><head></head><body></body></html>"
    index = tmp_path / "index.html"
    index.write_text(html)
    monkeypatch.setenv("FRONTEND_DIST_PATH", str(index))
    monkeypatch.setattr(discover_ssr, "_index_html_cache", html)


def test_the_pages_are_served_and_kept_out_of_search(client, db_session, museum, index_html):
    for path in ("/c/demo/guide", "/c/demo/guide/your-data"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert 'name="robots" content="noindex"' in resp.text


def test_the_data_page_stays_up_when_the_guide_is_off(client, db_session, museum, index_html):
    enable_app(db_session, museum.oid, "guide", config={"widget_enabled": False})
    db_session.commit()
    assert client.get("/c/demo/guide").status_code == 404
    assert client.get("/c/demo/guide/your-data").status_code == 200

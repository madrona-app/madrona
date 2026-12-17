"""Madrona's own error log (services/error_log.py, routers/error_log.py).

An error is kept in the database with its message and stack; what leaves
the server is an alert email that names the kind of error and where, never
a value. Each test that checks an email plants a patron's details in the
error and checks none of it is in the email. The values are made at run
time: a stack quotes the lines of code around each frame.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.config import get_settings
from app.services import error_log

pytestmark = pytest.mark.postgres


class _Borrowed:
    """The test's own session, which error_log would otherwise close."""

    def __init__(self, session):
        self._session = session

    def __getattr__(self, name):
        return getattr(self._session, name)

    def close(self):
        pass


class _Now:
    """Runs what error_log would hand to its thread, at once."""

    def submit(self, fn, *args, **kwargs):
        fn(*args, **kwargs)


@pytest.fixture
def planted():
    tag = secrets.token_hex(4)
    return SimpleNamespace(
        name="Agatha Plant" + tag,
        email=f"agatha.{tag}@" + "example.org",
        card="2" + tag + "77",
    )


def leaks(text_: str, planted) -> list[str]:
    return [v for v in vars(planted).values() if v in text_]


@pytest.fixture
def log(monkeypatch, db_session):
    """error_log writing through the test's session (rolled back after),
    with nobody to email unless a test says so, and emails kept."""
    monkeypatch.setattr(error_log, "_store_session", lambda: _Borrowed(db_session))
    monkeypatch.setattr(error_log, "_executor", _Now())
    monkeypatch.setattr(get_settings(), "error_alert_emails", "")
    error_log._reset_limits()
    sent: list[dict] = []

    class Mail:
        def send_email(self, **kwargs):
            sent.append(kwargs)
            return True

    monkeypatch.setattr("app.services.email_service.get_email_service", lambda: Mail())
    yield sent
    error_log._reset_limits()


def rows(db_session, **where):
    clause = " AND ".join(f"{k} = :{k}" for k in where) or "true"
    return db_session.execute(
        text(f"SELECT * FROM app_errors WHERE {clause} ORDER BY occurred_at"), where
    ).mappings().all()


def _fail(planted):
    def lend_to_patron():
        raise ValueError(f"No card {planted.card} for {planted.name} <{planted.email}>")

    try:
        lend_to_patron()
    except ValueError as exc:
        return exc


# --- The API ------------------------------------------------------------------


def test_an_unhandled_api_error_is_kept_whole_and_emailed_without_values(
    auth_setup, db_session, log, planted, monkeypatch
):
    client, org, user = auth_setup
    monkeypatch.setattr(get_settings(), "error_alert_emails", "ops@example.org")

    def broken_settings():
        raise ValueError(f"No card {planted.card} for {planted.name} <{planted.email}>")

    monkeypatch.setattr("app.fastapi_app.routers.error_log.get_settings", broken_settings)
    with pytest.raises(ValueError):
        client.get(f"/api/platform/errors?days=7&q={planted.name}")

    [row] = rows(db_session, source="api")
    # Kept whole, here: it is the library's own database.
    assert planted.name in row["message"] and planted.card in row["message"]
    assert row["kind"] == "ValueError"
    assert row["route"] == "/api/platform/errors"
    assert row["method"] == "GET"
    # The deepest frame in Madrona's own code, not the test's.
    assert row["location"].startswith("app/fastapi_app/routers/error_log.py:")
    assert row["location"].endswith(" in list_error_groups")
    assert row["organization_id"] == org.organization_id
    assert row["user_id"] == user.user_id
    assert row["alerted"] is True

    [mail] = log
    assert mail["to"] == ["ops@example.org"]
    everything = f"{mail['subject']}\n{mail['text']}\n{mail['html']}"
    assert leaks(everything, planted) == []
    assert "ValueError" in mail["subject"]
    assert "/api/platform/errors" in mail["text"]
    assert "/admin/errors?fingerprint=" + row["fingerprint"] in mail["text"]


def test_one_email_per_kind_of_error_an_hour(log, db_session, planted, monkeypatch):
    monkeypatch.setattr(get_settings(), "error_alert_emails", "ops@example.org")
    for _ in range(3):
        exc = _fail(planted)
        location, key = error_log.where(exc)
        error_log.record(source="worker", kind="ValueError", location=location, where_key=key,
                         route="app.tasks.library.send_notices", message=str(exc))
    error_log.record(source="worker", kind="KeyError", location="app/x.py:1 in y", route="app.tasks.z")

    assert len(rows(db_session, source="worker")) == 4
    assert [m["subject"].split(" in ")[0] for m in log] == ["Madrona error: ValueError", "Madrona error: KeyError"]
    assert sum(r["alerted"] for r in rows(db_session, source="worker")) == 2


def test_no_one_is_emailed_unless_someone_is_named(log, db_session, planted):
    exc = _fail(planted)
    error_log.record(source="worker", kind="ValueError", route="app.tasks.x", message=str(exc))
    assert len(rows(db_session, source="worker")) == 1
    assert log == []


def test_a_storm_of_one_error_is_capped(log, db_session):
    for _ in range(25):
        error_log.record(source="worker", kind="ValueError", location="app/x.py:1 in y", route="app.tasks.z")
    assert len(rows(db_session, source="worker")) == 10


def test_a_flood_of_api_errors_is_turned_away_before_it_is_queued(monkeypatch, planted):
    error_log._reset_limits()
    queued = []

    class Counting:
        def submit(self, fn, *args):
            queued.append(args)

    monkeypatch.setattr(error_log, "_executor", Counting())
    request = SimpleNamespace(
        scope={"route": SimpleNamespace(path="/api/library/loans")},
        state=SimpleNamespace(),
        method="POST",
        headers={},
    )
    for _ in range(25):
        error_log.record_request_error(request, _fail(planted))
    assert len(queued) == 10
    error_log._reset_limits()


def test_recording_never_raises(monkeypatch):
    error_log._reset_limits()

    def no_database():
        raise RuntimeError("the database is down")

    monkeypatch.setattr(error_log, "_store_session", no_database)
    assert error_log.record(source="api", kind="ValueError", route="/api/x") is None


def test_an_error_whose_organization_is_gone_is_kept_without_it(db_session):
    """The real path: its own session, committed."""
    error_log._reset_limits()
    marker = "gone-" + secrets.token_hex(4)
    row_id = error_log.record(source="worker", kind="ValueError", route=marker,
                              organization_id=uuid4(), user_id=uuid4())
    try:
        assert row_id is not None
        found = db_session.execute(
            text("SELECT organization_id, user_id FROM app_errors WHERE id = :id"), {"id": row_id}
        ).one()
        assert found == (None, None)
    finally:
        with error_log._store_session() as session:
            session.execute(text("DELETE FROM app_errors WHERE route = :r"), {"r": marker})
            session.commit()
        error_log._reset_limits()


# --- Workers ----------------------------------------------------------------


def test_a_failed_task_keeps_only_its_organization_of_its_arguments(auth_setup, log, db_session, planted):
    _, org, _ = auth_setup
    error_log.record_task_error(
        "app.tasks.library.send_notices",
        _fail(planted),
        {"organization_id": str(org.organization_id), "patron_note": "x" + planted.email + "y"},
    )
    [row] = rows(db_session, source="worker")
    assert row["route"] == "app.tasks.library.send_notices"
    assert row["organization_id"] == org.organization_id
    assert "x" + planted.email + "y" not in " ".join(str(v) for v in row.values())


def test_a_task_that_fails_is_recorded(monkeypatch):
    from app.tasks.base import SystemTask

    seen = []
    monkeypatch.setattr(
        "app.services.error_log.record_task_error", lambda name, exc, kwargs: seen.append((name, kwargs))
    )
    task = SystemTask()
    task.name = "app.tasks.example.job"
    task.on_failure(ValueError("boom"), "task-1", (), {"organization_id": "o"}, None)
    assert seen == [("app.tasks.example.job", {"organization_id": "o"})]


# --- Browsers ---------------------------------------------------------------


def test_a_browser_report_is_kept_and_what_anyone_can_send_is_checked(client, log, db_session, planted, monkeypatch):
    monkeypatch.setattr(get_settings(), "error_alert_emails", "ops@example.org")
    response = client.post(
        "/api/errors/report",
        json={
            "kind": f"{planted.name} <b>",
            "message": f"Cannot renew for {planted.email}",
            "stack": f"TypeError: x\n    at renew (https://library.example.org/assets/index-a1.js?q={planted.card}:12:34)",
            "path": f"/library/patrons/{planted.card}?q={planted.name}",
        },
    )
    assert response.status_code == 204

    [row] = rows(db_session, source="browser")
    assert row["kind"] == "Error"  # not a name an error could have
    assert row["route"] == "/library/patrons/:id"
    assert planted.email in row["message"]  # kept, here
    assert planted.card not in (row["location"] or "")
    assert row["organization_id"] is None and row["user_id"] is None

    [mail] = log
    everything = f"{mail['subject']}\n{mail['text']}\n{mail['html']}"
    assert leaks(everything, planted) == []
    # Anyone can send a report: its email carries nothing it sent but the
    # name of a standard error.
    assert "index-a1.js" not in everything
    assert "patrons" not in everything
    assert mail["subject"] == "Madrona error: Error in a browser"
    assert "/admin/errors?fingerprint=" + row["fingerprint"] in mail["text"]


@pytest.mark.parametrize("kind, emailed", [
    ("TypeError", "TypeError"),
    ("ChunkLoadError", "ChunkLoadError"),
    ("CallTheHelpDeskNowError", "Error"),
])
def test_a_browser_alert_names_only_a_standard_error(kind, emailed):
    subject, plain, page = error_log.alert_email(
        {"source": "browser", "kind": kind, "route": "/call/now", "fingerprint": "f" * 16}
    )
    assert subject == f"Madrona error: {emailed} in a browser"
    assert "/call/now" not in plain + page
    if emailed != kind:
        assert kind not in plain + page


def test_browser_reports_are_limited_per_address(client, log, db_session, monkeypatch):
    from app.fastapi_app.routers import error_log as router

    class TwoPerAddress:
        """The suite turns every RateLimiter off; this one says no on the third."""

        def __init__(self):
            self.seen: list[tuple[str, str]] = []

        def allow(self, key, endpoint):
            self.seen.append((key, endpoint))
            return len(self.seen) <= 2

    limiter = TwoPerAddress()
    monkeypatch.setattr(router, "_report_limiter", limiter)
    codes = [client.post("/api/errors/report", json={"kind": "TypeError", "message": str(i)}).status_code
             for i in range(3)]
    assert codes == [204, 204, 429]
    assert {endpoint for _, endpoint in limiter.seen} == {"error_report"}
    assert len(rows(db_session, source="browser")) == 2


@pytest.mark.parametrize("path, route", [
    ("/library/patrons/3f2a9c1e-0000-4000-8000-000000000000/loans?q=smith#top", "/library/patrons/:id/loans"),
    ("https://library.example.org/library/items/31234000123456", "/library/items/:id"),
    ("/share/collection/AbCdEf_123-xyz", "/share/collection/:id"),
    ("/library/search/agatha.plant@example.org", "/library/search/:id"),
    (None, None),
])
def test_a_browser_page_is_reduced_to_its_words(path, route):
    assert error_log.browser_path(path) == route


# --- Reading and deleting -----------------------------------------------------


def test_platform_admins_read_errors_by_kind(auth_setup, log, db_session, planted):
    client, _, _ = auth_setup
    for _ in range(2):
        error_log.record(source="worker", kind="ValueError", location="app/x.py:3 in y", route="app.tasks.z",
                         message=f"for {planted.name}")
    error_log.record(source="api", kind="KeyError", location="app/a.py:1 in b", route="/api/c", method="GET")

    groups = client.get("/api/platform/errors?days=7").json
    assert groups["total"] == 2
    [worker] = [g for g in groups["items"] if g["source"] == "worker"]
    assert worker["count"] == 2 and worker["kind"] == "ValueError"
    assert groups["retention_days"] == get_settings().error_log_retention_days

    only_api = client.get("/api/platform/errors?days=7&source=api").json
    assert [g["kind"] for g in only_api["items"]] == ["KeyError"]

    detail = client.get(f"/api/platform/errors/{worker['fingerprint']}").json
    assert detail["total"] == 2
    assert all(planted.name in item["message"] for item in detail["items"])


def test_only_platform_admins_read_errors(viewer_auth_setup):
    client = viewer_auth_setup[0] if isinstance(viewer_auth_setup, tuple) else viewer_auth_setup
    assert client.get("/api/platform/errors").status_code == 403
    assert client.get("/api/platform/errors/abc").status_code == 403


def test_errors_are_deleted_after_the_retention(log, db_session):
    for days_ago, route in [(40, "old"), (31, "older-than-30"), (29, "recent"), (0, "today")]:
        db_session.execute(
            text(
                "INSERT INTO app_errors (source, kind, route, fingerprint, occurred_at) "
                "VALUES ('worker', 'ValueError', :route, :fp, :at)"
            ),
            {"route": route, "fp": route, "at": datetime.now(timezone.utc) - timedelta(days=days_ago)},
        )
    assert error_log.purge(30) == 2
    assert [r["route"] for r in rows(db_session)] == ["recent", "today"]


def test_the_daily_task_uses_the_setting(log, db_session, monkeypatch):
    from app.tasks.error_log import purge_old_errors

    monkeypatch.setattr(get_settings(), "error_log_retention_days", 5)
    db_session.execute(text(
        "INSERT INTO app_errors (source, kind, fingerprint, occurred_at) "
        "VALUES ('worker', 'ValueError', 'f', now() - interval '6 days')"
    ))
    assert purge_old_errors.run() == {"deleted": 1, "retention_days": 5}

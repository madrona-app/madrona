"""No patron data goes to an error-reporting service (app/sentry.py).

Each test plants a patron's details where the app would hold them (request
body, URL, query string, headers, cookies, variables, the error's message, a
log line, a database parameter), captures everything the SDK would send, and
checks that none of it arrives. The planted values are made at run time:
a report carries the lines of code around each frame, and a value written in
this file's source would be found there.
"""

import json
import logging
import secrets
from types import SimpleNamespace

import pytest
import sentry_sdk
import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration
from sentry_sdk.transport import Transport

from app import sentry as reports

DSN = "https://key@errors.example.invalid/1"


class Capture(Transport):
    """Keeps what would have been sent."""

    def __init__(self):
        super().__init__()
        self.items = []

    def capture_envelope(self, envelope):
        for item in envelope.items:
            payload = item.payload.json
            if payload is None:
                payload = item.payload.bytes.decode("utf-8", "replace")
            self.items.append((item.type, payload))

    def flush(self, *args, **kwargs):
        pass

    def of(self, kind):
        return [p for t, p in self.items if t == kind]

    def text(self):
        return json.dumps(self.items, default=str)


@pytest.fixture
def planted():
    tag = secrets.token_hex(4)
    return SimpleNamespace(
        name="Agatha " + "Plant" + tag,
        email=f"agatha.{tag}@" + "example.org",
        card="2" + tag + "77",
        query="q" + tag + "search",
        cookie="c" + tag + "cookie",
        token="t" + tag + "token",
    )


def leaks(text, planted):
    return [v for v in vars(planted).values() if v in text]


@pytest.fixture
def capture():
    """Starts nothing itself; afterwards puts back what the other tests run
    with: no client at all, so the integrations a test turned on stay idle."""
    transport = Capture()
    yield transport
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)
    sentry_sdk.get_isolation_scope().set_client(None)
    sentry_sdk.get_current_scope().set_client(None)


def start(transport, rate=1.0):
    sentry_sdk.init(
        **reports._options(
            DSN, "test", rate,
            [FastApiIntegration(), StarletteIntegration(), SqlalchemyIntegration(),
             CeleryIntegration(monitor_beat_tasks=False)],
        ),
        traces_sampler=reports._traces_sampler,
        transport=transport,
    )


def patron_app():
    app = FastAPI()
    engine = sa.create_engine("sqlite://")
    log = logging.getLogger("app.test_error_reports")

    @app.post("/api/patrons/{card}")
    async def register(card: str, request: Request):
        body = await request.json()
        name, email = body["name"], body["email"]
        log.warning("registering %s <%s>", name, email)
        log.error(f"card {card} for {name}")
        with engine.connect() as conn:
            conn.execute(sa.text("select :name as name"), {"name": name}).fetchall()
        raise ValueError(f"No patron {name} <{email}> with card {card}")

    @app.get("/health")
    def health():
        return {"ok": True}

    return app


def send_request(app, planted):
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post(
        f"/api/patrons/{planted.card}?q={planted.query}",
        json={"name": planted.name, "email": planted.email},
        headers={
            "X-Patron": planted.name,
            "Cookie": f"session={planted.cookie}",
            "Authorization": f"Bearer {planted.token}",
        },
    )
    assert response.status_code == 500
    client.get("/health")
    sentry_sdk.flush()


def test_a_failing_request_reports_the_error_and_none_of_the_patron(capture, planted):
    start(capture)
    send_request(patron_app(), planted)

    assert leaks(capture.text(), planted) == []

    errors = [e for e in capture.of("event") if e.get("exception")]
    assert len(errors) == 1
    error = errors[0]
    exception = error["exception"]["values"][-1]
    assert exception["type"] == "ValueError"
    assert exception["value"] == reports.FILTERED
    assert "register" in [f["function"] for f in exception["stacktrace"]["frames"]]
    assert all("vars" not in f for f in exception["stacktrace"]["frames"])
    assert error["transaction"] == "/api/patrons/{card}"
    assert error["request"]["method"] == "POST"
    assert set(error["request"]) <= {"method", "headers"}


def test_log_lines_stay_on_the_server(capture, planted):
    start(capture)
    send_request(patron_app(), planted)

    # Neither as a report of their own nor as Sentry logs; as breadcrumbs, only
    # the logger's name and level (scrub_event handles a log line's text, for
    # an install that turns log reports on).
    assert not [e for e in capture.of("event") if e.get("logentry")]
    assert not capture.of("log")
    for event in capture.of("event"):
        for crumb in (event.get("breadcrumbs") or {}).get("values", []):
            assert set(crumb) <= {"timestamp", "type", "category", "level", "data"}
            assert "message" not in crumb


def test_traces_keep_routes_and_statements_but_no_values(capture, planted):
    start(capture)
    send_request(patron_app(), planted)

    spans = [s for batch in capture.of("span") for s in batch["items"]]
    names = {s["name"] for s in spans}
    assert "/api/patrons/{card}" in names
    assert "select ? as name" in names
    assert "/health" not in names  # health checks are never traced
    for span in spans:
        assert not {"url.full", "url.path", "http.query", "user.ip_address", "client.address",
                    "user_agent.original"} & set(span["attributes"])
        assert not any(k.startswith("http.request.header.") or k.startswith("http.request.body")
                       for k in span["attributes"])


def test_every_field_of_a_report_is_rebuilt_from_what_may_go(planted):
    """A report as an integration could fill it, worst case."""
    p = planted
    frame = {"function": "lend", "filename": "app/x.py", "lineno": 3, "vars": {"email": p.email}}
    event = {
        "event_id": "e1", "level": "error", "transaction": "/api/patrons/{card}",
        "message": f"Patron {p.name}",
        "logentry": {"message": f"Patron {p.name}", "formatted": p.name},
        "request": {"method": "GET", "url": f"https://x/api/patrons/{p.card}", "query_string": p.query,
                    "cookies": {"session": p.cookie}, "data": {"name": p.name}, "env": {"REMOTE_ADDR": "1.2.3.4"},
                    "headers": {"Content-Type": "application/json", "X-Patron": p.name, "User-Agent": p.token}},
        "exception": {"values": [{"type": "IntegrityError", "value": f"Key (email)=({p.email}) exists",
                                  "mechanism": {"type": "x", "handled": False, "data": {"card": p.card}},
                                  "stacktrace": {"frames": [frame]}}]},
        "threads": {"values": [{"id": 1, "stacktrace": {"frames": [frame]}}]},
        "breadcrumbs": {"values": [
            {"category": "httplib", "type": "http", "message": p.name,
             "data": {"method": "GET", "status_code": 200, "url": f"https://lender.example/r/{p.card}?q={p.query}"}},
            {"category": "query", "message": f"select '{p.name}'", "data": {"db.params": [p.name]}},
        ]},
        "extra": {"celery-job": {"args": [p.email], "kwargs": {"card": p.card}}},
        "contexts": {"runtime": {"name": "CPython"}, "response": {"body": p.name},
                     "trace": {"trace_id": "t", "span_id": "s", "data": {"url": p.query}}},
        "tags": {"organization_id": "org-1", "patron": p.name},
        "user": {"id": "u1", "email": p.email, "ip_address": "1.2.3.4", "username": p.name},
    }

    out = reports.scrub_event(event)

    assert leaks(json.dumps(out), p) == []
    assert "1.2.3.4" not in json.dumps(out)
    assert out["exception"]["values"][0]["type"] == "IntegrityError"
    assert out["exception"]["values"][0]["stacktrace"]["frames"][0]["function"] == "lend"
    assert out["breadcrumbs"]["values"][0]["data"] == {"method": "GET", "status_code": 200,
                                                       "url": "https://lender.example"}
    assert out["request"] == {"method": "GET", "headers": {"Content-Type": "application/json"}}
    assert out["user"] == {"id": "u1"}
    assert out["tags"] == {"organization_id": "org-1"}
    assert out["contexts"] == {"runtime": {"name": "CPython"}, "trace": {"trace_id": "t", "span_id": "s"}}
    assert "extra" not in out


def test_messages_about_the_code_are_kept():
    event = {
        "exception": {"values": [{"type": "AttributeError", "value": "'NoneType' object has no attribute 'title'"}]},
        "logentry": {"message": "loan %s overdue", "params": ["L1"]},
    }
    out = reports.scrub_event(event)
    assert out["exception"]["values"][0]["value"] == "'NoneType' object has no attribute 'title'"
    assert out["logentry"] == {"message": "loan %s overdue"}


def test_a_span_named_after_its_url_loses_the_name():
    span = {"name": "/share/collection/secret-token",
            "attributes": {"sentry.op": {"value": "http.server", "type": "string"},
                           "sentry.segment.name": {"value": "/share/collection/secret-token", "type": "string"},
                           "sentry.segment.name.source": {"value": "url", "type": "string"}}}
    out = reports.scrub_span(span)
    assert "secret-token" not in json.dumps(out)
    assert out["name"] == "http.server"


@pytest.mark.parametrize("bad", [None, 7, "x", {"request": 5}, {"exception": {"values": "no"}}])
def test_the_filters_never_fail_open(bad):
    """The SDK sends a span unchanged when its hook raises, and drops an event."""
    assert reports.scrub_event(bad) in (None, {}) or isinstance(reports.scrub_event(bad), dict)
    span = reports.scrub_span(bad)
    assert span is not None and set(span) == {"name", "attributes"}
    assert reports.scrub_breadcrumb(bad) is None or isinstance(reports.scrub_breadcrumb(bad), dict)


def test_the_api_and_the_workers_start_with_an_error_reporting_address(capture, monkeypatch):
    """With sentry-sdk 3, options it no longer knows stopped both from starting."""
    settings = SimpleNamespace(sentry_dsn=DSN, sentry_environment="test", app_env="test",
                               sentry_traces_sample_rate=0.0)
    assert reports.init_sentry(settings) is True
    monkeypatch.setenv("SENTRY_DSN", DSN)
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0")
    reports.init_sentry_celery()
    assert sentry_sdk.get_client().options["before_send"] is reports.scrub_event


def test_traces_follow_the_rate_and_skip_health_checks(capture):
    start(capture, rate=0.25)
    sampler = reports._traces_sampler
    assert sampler({"transaction_context": {"name": "/api/x", "data": {"url.path": "/api/x"}}}) == 0.25
    assert sampler({"transaction_context": {"name": "/health", "data": {"url.path": "/health"}}}) == 0.0
    assert sampler({"transaction_context": {"name": "/api/x"}, "parent_sampled": True}) == 1.0

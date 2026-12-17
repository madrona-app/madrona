"""
Error reports, to Sentry or to any service that takes Sentry's reports
(GlitchTip, for one). Only active when SENTRY_DSN is set.

Usage:
    # In asgi.py:
    from app.sentry import init_sentry
    init_sentry(settings)

    # In celery_app.py:
    from app.sentry import init_sentry_celery
    init_sentry_celery()

What a report carries
---------------------
No patron data goes to an error-reporting service, whoever runs it. A report
says what went wrong and where in the code: the kind of error, the stack trace
(file, function, line, and the lines of code around it), the route, the
request's method and response status, and in a trace how long each step took
and the database statements as written, with their placeholders. It carries no
values: not the request's body, address, query string or cookies, not the
variables in the code, not the error's message (it can quote what someone
typed), not log messages, not anyone's IP address or browser. The full error
is still in the server's own log, which stays on the server.

Two layers do this. ``DATA_COLLECTION`` stops the SDK collecting most of it.
``scrub_event`` and ``scrub_span`` then rebuild each report from lists of what
may go, so anything a later SDK version adds is left out, not sent. Neither may
raise: the SDK sends a span unchanged when its hook fails, so each falls back
to sending (almost) nothing.
"""

import logging
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

FILTERED = "[Filtered]"

# What the SDK may collect at all (sentry-sdk 3's ``data_collection``).
DATA_COLLECTION = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "allowlist", "terms": ["content-type", "content-length", "accept"]}},
    "http_bodies": [],
    "url_query_params": {"mode": "off"},
    "database_query_data": False,
    "queues": False,
    "stack_frame_variables": False,
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
}

# Errors whose message is about the code, never about data. Every other
# message is replaced: a ValueError or a database error can quote a name, an
# email address or a card number.
_SAFE_MESSAGE_TYPES = frozenset({
    "AttributeError", "ImportError", "ModuleNotFoundError", "NameError",
    "NotImplementedError", "RecursionError", "TypeError", "UnboundLocalError",
})

_EVENT_KEYS = (
    "event_id", "timestamp", "start_timestamp", "level", "platform", "logger",
    "release", "dist", "environment", "server_name", "sdk", "modules",
    "transaction", "transaction_info", "fingerprint", "type",
)
_HEADERS = frozenset({"content-type", "content-length", "accept"})
_CONTEXTS = frozenset({"runtime", "os", "app", "device", "culture", "cloud_resource"})
_TRACE_CONTEXT = ("trace_id", "span_id", "parent_span_id", "op", "origin", "status")
_TAGS = frozenset({"organization_id"})
_FRAME_KEYS = (
    "filename", "abs_path", "function", "module", "lineno", "colno", "in_app",
    "context_line", "pre_context", "post_context", "platform",
)
_MECHANISM_KEYS = ("type", "handled", "synthetic", "exception_id", "parent_id", "is_exception_group", "source")
_CRUMB_KEYS = ("timestamp", "type", "category", "level")
_CRUMB_DATA = ("method", "status_code", "reason")

_SPAN_ATTRIBUTES = frozenset({
    "sentry.environment", "sentry.release", "sentry.op", "sentry.origin", "sentry.platform",
    "sentry.sdk.name", "sentry.sdk.version", "sentry.segment.id", "sentry.trace_lifecycle",
    "http.request.method", "http.response.status_code", "http.route",
    "db.system.name", "db.driver.name", "db.operation.name", "db.query.text",
    "messaging.system", "messaging.destination.name",
    "process.runtime.name", "process.runtime.version", "thread.id", "thread.name",
    "server.address", "network.protocol.name",
})
# Spans whose name is written in the code: a statement with placeholders, a
# task's name. Any other span is named by what it does (its op).
_NAMED_OPS = ("db", "queue", "celery", "function", "middleware", "event")


def _origin(url):
    """``scheme://host`` of a URL: never its path, query or fragment."""
    try:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.hostname}" if parts.scheme and parts.hostname else None
    except Exception:
        return None


def _frames(stacktrace):
    if not isinstance(stacktrace, dict):
        return None
    return {"frames": [
        {k: f[k] for k in _FRAME_KEYS if k in f}
        for f in stacktrace.get("frames") or [] if isinstance(f, dict)
    ]}


def _exception(value):
    out = {k: value[k] for k in ("type", "module") if k in value}
    if "value" in value:
        out["value"] = value["value"] if value.get("type") in _SAFE_MESSAGE_TYPES else FILTERED
    mechanism = value.get("mechanism")
    if isinstance(mechanism, dict):
        out["mechanism"] = {k: mechanism[k] for k in _MECHANISM_KEYS if k in mechanism}
    stacktrace = _frames(value.get("stacktrace"))
    if stacktrace is not None:
        out["stacktrace"] = stacktrace
    return out


def scrub_breadcrumb(crumb, hint=None):
    """A breadcrumb says what kind of step it was, and for an HTTP call its
    method, host and status. Never its message, URL path or query."""
    try:
        out = {k: crumb[k] for k in _CRUMB_KEYS if k in crumb}
        data = crumb.get("data") or {}
        kept = {k: data[k] for k in _CRUMB_DATA if k in data}
        if isinstance(data.get("url"), str) and _origin(data["url"]):
            kept["url"] = _origin(data["url"])
        if kept:
            out["data"] = kept
        return out
    except Exception:
        return None


def scrub_event(event, hint=None):
    """The report rebuilt from what may go (see the module's docstring)."""
    try:
        out = {k: event[k] for k in _EVENT_KEYS if k in event}

        request = event.get("request") or {}
        kept = {}
        if request.get("method"):
            kept["method"] = request["method"]
        headers = {k: v for k, v in (request.get("headers") or {}).items() if str(k).lower() in _HEADERS}
        if headers:
            kept["headers"] = headers
        if kept:
            out["request"] = kept

        if isinstance(event.get("exception"), dict):
            out["exception"] = {"values": [
                _exception(v) for v in event["exception"].get("values") or [] if isinstance(v, dict)
            ]}
        if isinstance(event.get("threads"), dict):
            out["threads"] = {"values": [
                {**{k: t[k] for k in ("id", "name", "crashed", "current", "main") if k in t},
                 **({"stacktrace": _frames(t["stacktrace"])} if isinstance(t.get("stacktrace"), dict) else {})}
                for t in event["threads"].get("values") or [] if isinstance(t, dict)
            ]}

        crumbs = event.get("breadcrumbs")
        crumbs = crumbs.get("values") if isinstance(crumbs, dict) else crumbs
        if crumbs:
            out["breadcrumbs"] = {"values": [
                c for c in (scrub_breadcrumb(b) for b in crumbs if isinstance(b, dict)) if c
            ]}

        # A log message's template is written in the code; its arguments are
        # data. Without arguments the message may have been built from data.
        logentry = event.get("logentry")
        if isinstance(logentry, dict):
            template = logentry.get("message")
            out["logentry"] = {"message": template if logentry.get("params") and isinstance(template, str) else FILTERED}
        if "message" in event:
            out["message"] = FILTERED

        contexts = event.get("contexts") or {}
        kept_contexts = {k: v for k, v in contexts.items() if k in _CONTEXTS}
        if isinstance(contexts.get("trace"), dict):
            kept_contexts["trace"] = {k: contexts["trace"][k] for k in _TRACE_CONTEXT if k in contexts["trace"]}
        if kept_contexts:
            out["contexts"] = kept_contexts

        tags = event.get("tags") or {}
        if isinstance(tags, dict):
            tags = {k: v for k, v in tags.items() if k in _TAGS}
            if tags:
                out["tags"] = tags

        user = event.get("user") or {}
        if user.get("id"):
            out["user"] = {"id": user["id"]}
        return out
    except Exception:
        logger.exception("error report dropped: it could not be checked for patron data")
        return None


def scrub_span(span, hint=None):
    """A trace span keeps its timing (which the SDK keeps regardless), the
    attributes listed in _SPAN_ATTRIBUTES, and a name written in the code."""
    try:
        attributes = span.get("attributes") or {}

        def value(key):
            a = attributes.get(key)
            return a.get("value") if isinstance(a, dict) else a

        kept = {k: v for k, v in attributes.items() if k in _SPAN_ATTRIBUTES}
        # A segment named after its URL (no route matched) could hold a token.
        if value("sentry.segment.name.source") not in (None, "url"):
            kept["sentry.segment.name"] = attributes["sentry.segment.name"]
        op = value("sentry.op") or "span"
        if value("http.route"):
            name = value("http.route")
        elif str(op).split(".")[0] in _NAMED_OPS:
            name = span.get("name") or op
        else:
            name = op
        return {"name": name, "attributes": kept}
    except Exception:
        return {"name": "span", "attributes": {}}


def _drop(item, hint=None):
    """Logs and metrics are not sent: the server's log stays on the server."""
    return None


def _options(dsn, environment, traces_sample_rate, integrations):
    """What both the API and the workers start the SDK with."""
    return {
        "dsn": dsn,
        "environment": environment,
        "traces_sample_rate": traces_sample_rate,
        "integrations": integrations,
        "data_collection": DATA_COLLECTION,
        "max_request_body_size": "never",
        "before_send": scrub_event,
        "before_breadcrumb": scrub_breadcrumb,
        "before_send_span": scrub_span,
        "before_send_log": _drop,
        "before_send_metric": _drop,
    }


def init_sentry(settings) -> bool:
    """
    Initialize Sentry SDK for the FastAPI application.

    Returns:
        True if Sentry was initialized, False if skipped (no DSN configured)
    """
    if not settings.sentry_dsn:
        return False

    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration
    from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.redis import RedisIntegration

    environment = settings.sentry_environment or settings.app_env
    sentry_sdk.init(
        **_options(
            settings.sentry_dsn,
            environment,
            settings.sentry_traces_sample_rate,
            [
                FastApiIntegration(),
                StarletteIntegration(),
                SqlalchemyIntegration(),
                # monitor_beat_tasks=False: we do NOT auto-register every Beat task
                # as a billable Sentry cron monitor. Only the data-integrity and
                # usage-accounting jobs are monitored, via @cron_monitor in app/sentry_crons.py.
                CeleryIntegration(monitor_beat_tasks=False),
                RedisIntegration(),
            ],
        ),
        traces_sampler=_traces_sampler,
    )

    logger.info(
        "Sentry initialized (env=%s, traces=%.0f%%)",
        environment,
        settings.sentry_traces_sample_rate * 100,
    )
    return True


def init_sentry_celery() -> None:
    """
    Initialize Sentry for Celery workers.

    Called from celery_app.py. Reads config directly from env vars
    to avoid circular imports with the Settings singleton.
    """
    import os

    dsn = os.getenv("SENTRY_DSN", "")
    if not dsn:
        return

    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
    from sentry_sdk.integrations.redis import RedisIntegration

    environment = os.getenv("SENTRY_ENVIRONMENT", "") or os.getenv("APP_ENV", "") or os.getenv("FLASK_ENV", "production")
    traces_sample_rate = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1"))

    sentry_sdk.init(**_options(
        dsn,
        environment,
        traces_sample_rate,
        [
            # See note in init_sentry(): selective cron monitoring only.
            CeleryIntegration(monitor_beat_tasks=False),
            SqlalchemyIntegration(),
            RedisIntegration(),
        ],
    ))

    logger.info("Sentry initialized for Celery worker (env=%s)", environment)


def set_sentry_user(user_id: str, org_id: str | None = None) -> None:
    """
    Attach the signed-in staff member's id, and their organization, to error
    reports. Patrons are never attached: they don't sign in through this path.

    Args:
        user_id: Authenticated user ID
        org_id: Current organization ID (optional)
    """
    try:
        import sentry_sdk
        sentry_sdk.set_user({"id": user_id})
        if org_id:
            sentry_sdk.set_tag("organization_id", org_id)
    except Exception:
        pass  # Sentry not initialized or import failed - no-op


_UNTRACED_PATHS = frozenset({"/health", "/health/search", "/metrics", "/"})


def _traces_sampler(sampling_context):
    """
    The rate for a trace: none for health checks and metrics, which fire
    constantly and say nothing; the parent's decision for a trace that began
    elsewhere; otherwise SENTRY_TRACES_SAMPLE_RATE.

    Never None: sentry-sdk 3 drops a trace whose sampler returns None.
    """
    import sentry_sdk

    try:
        transaction = sampling_context.get("transaction_context") or {}
        data = transaction.get("data") or {}
        path = data.get("url.path") or data.get("http.route") or transaction.get("name") or ""
        if path in _UNTRACED_PATHS:
            return 0.0
        parent = sampling_context.get("parent_sampled")
        if parent is not None:
            return 1.0 if parent else 0.0
    except Exception:
        pass
    rate = sentry_sdk.get_client().options.get("traces_sample_rate")
    return float(rate or 0.0)

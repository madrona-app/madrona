"""Madrona's own error log: errors are kept in this database, not sent away.

Every unhandled error in the API (fastapi_app/exception_handlers.py), every
task that fails in a worker (tasks/base.py) and every crash a browser reports
(routers/error_log.py) becomes a row in ``app_errors``. A row keeps the error
as raised, its message and stack included, because it stays here: under the
same access as the rest of the library's data, and deleted after
ERROR_LOG_RETENTION_DAYS (tasks/error_log.py).

What leaves the server is an alert email to ERROR_ALERT_EMAILS, at most one
per kind of error an hour. It names the kind of error, where in the code it
happened and the route, and links to the platform admin's Errors page. It
never carries the message, the stack or any value: a message can quote what
someone typed. The same rule as error reports (app/sentry.py).

``record`` never raises: a failure here must not turn an error into a worse
one. It keeps at most ten rows a minute for one kind of error and 120 for
all of them, per process, so a storm of errors can't fill the database.
"""

from __future__ import annotations

import hashlib
import html
import logging
import re
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

logger = logging.getLogger(__name__)

_APP_DIR = Path(__file__).resolve().parents[1]

MAX_MESSAGE = 4000
MAX_STACK = 20000
_PER_KIND_PER_MINUTE = 10
_PER_MINUTE = 120
# Alert emails an hour: errors in the server and workers; errors reported by
# browsers, which anyone can send, so they can't use up the server's share.
_ALERTS_PER_HOUR = {"server": 10, "browser": 5}

_lock = threading.Lock()
_recent: dict[str, list[float]] = {}
_all: list[float] = []

# The API records in the background: its error handler must not wait on the
# database, least of all when the database is what failed.
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="error-log")


def _release() -> str:
    from app import __version__

    return __version__


def _admit(fingerprint: str, now: float) -> bool:
    """Whether this process may keep another row of this kind this minute."""
    with _lock:
        cutoff = now - 60
        _all[:] = [t for t in _all if t > cutoff]
        times = [t for t in _recent.get(fingerprint, []) if t > cutoff]
        if len(_all) >= _PER_MINUTE or len(times) >= _PER_KIND_PER_MINUTE:
            _recent[fingerprint] = times
            return False
        times.append(now)
        _recent[fingerprint] = times
        _all.append(now)
        if len(_recent) > 1000:
            for key in [k for k, v in _recent.items() if not v or v[-1] <= cutoff]:
                del _recent[key]
        return True


def _reset_limits() -> None:
    """For tests."""
    with _lock:
        _recent.clear()
        _all.clear()


def where(exc: BaseException) -> tuple[str | None, str]:
    """Where an error was raised: the deepest frame in Madrona's own code
    (``app/services/x.py:12 in lend``), and the same without the line, which
    moves with every edit, for grouping."""
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return None, ""
    for frame in reversed(frames):
        try:
            relative = "app/" + Path(frame.filename).resolve().relative_to(_APP_DIR).as_posix()
        except (ValueError, OSError):
            continue
        return f"{relative}:{frame.lineno} in {frame.name}", f"{relative} in {frame.name}"
    frame = frames[-1]
    name = Path(frame.filename).name
    return f"{name}:{frame.lineno} in {frame.name}", f"{name} in {frame.name}"


def fingerprint(source: str, kind: str, where_key: str, route: str) -> str:
    """The same bug, wherever and whenever it happens."""
    basis = f"{source}|{kind}|{where_key}|{route}"
    return hashlib.sha256(basis.encode()).hexdigest()[:16]


def _uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _clip(value: Any, most: int) -> str | None:
    if value is None:
        return None
    value = str(value)
    return value if len(value) <= most else value[: most - 1] + "…"


def record(
    *,
    source: str,
    kind: str,
    location: str | None = None,
    where_key: str | None = None,
    route: str | None = None,
    method: str | None = None,
    message: str | None = None,
    stack: str | None = None,
    request_id: str | None = None,
    user_agent: str | None = None,
    organization_id: Any = None,
    user_id: Any = None,
) -> uuid.UUID | None:
    """Keep one error; email about it if it is the first of its kind this
    hour. Returns the row's id, or None if it was not kept. Never raises."""
    try:
        fp = fingerprint(source, kind, where_key if where_key is not None else (location or ""), route or "")
        if not _admit(fp, time.monotonic()):
            return None
        return _keep(_values(
            fp, source=source, kind=kind, location=location, route=route, method=method,
            message=message, stack=stack, request_id=request_id, user_agent=user_agent,
            organization_id=organization_id, user_id=user_id,
        ))
    except Exception:
        logger.warning("error_log_failed", exc_info=True)
        return None


def _values(
    fp: str, *, source: str, kind: str, location: str | None, route: str | None, method: str | None,
    message: str | None, stack: str | None, request_id: str | None, user_agent: str | None,
    organization_id: Any, user_id: Any,
) -> dict[str, Any]:
    return {
        "source": source,
        "kind": _clip(kind, 120) or "Error",
        "location": _clip(location, 300),
        "route": _clip(route, 300),
        "method": _clip(method, 10),
        "message": _clip(message, MAX_MESSAGE),
        # The end of a long stack is where it went wrong.
        "stack": stack if stack is None or len(stack) <= MAX_STACK else "…" + stack[-(MAX_STACK - 1):],
        "release": _clip(_release(), 80),
        "request_id": _clip(request_id, 64),
        "user_agent": _clip(user_agent, 300),
        "organization_id": _uuid(organization_id),
        "user_id": _uuid(user_id),
        "fingerprint": fp,
    }


def _keep(values: dict[str, Any]) -> uuid.UUID | None:
    try:
        row_id, alert = _store(values)
        if alert:
            _send_alert(values)
        return row_id
    except Exception:
        logger.warning("error_log_failed", exc_info=True)
        return None


def _store_session():
    """A session of its own: the one that saw the error may be broken."""
    from app.database import get_session_factory

    return get_session_factory()()


def _store(values: dict[str, Any]) -> tuple[uuid.UUID, bool]:
    from app.models.app_errors import AppError

    session = _store_session()
    try:
        row = AppError(**values)
        session.add(row)
        try:
            session.flush()
        except IntegrityError:
            # The organization or person is gone (or not yet committed):
            # keep the error without them.
            session.rollback()
            row = AppError(**{**values, "organization_id": None, "user_id": None})
            session.add(row)
            session.flush()
        alert = _claim_alert(session, row.source, row.fingerprint)
        if alert:
            row.alerted = True
            session.flush()
        session.commit()
        return row.id, alert
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def recipients() -> list[str]:
    from app.config import get_settings

    return [e.strip() for e in get_settings().error_alert_emails.split(",") if e.strip()]


def _claim_alert(session, source: str, fp: str) -> bool:
    """Whether this occurrence is the one to email about: none of its kind
    was emailed in the last hour, and the hour's share is not used up. The
    locks make that true across every process at once."""
    if not recipients():
        return False
    held = session.execute(
        text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"), {"key": f"app_errors:{fp}"}
    ).scalar()
    if not held:
        return False  # another process is emailing about this one now
    emailed = session.execute(
        text(
            "SELECT 1 FROM app_errors WHERE fingerprint = :fp AND alerted "
            "AND occurred_at > now() - interval '1 hour' LIMIT 1"
        ),
        {"fp": fp},
    ).first()
    if emailed:
        return False
    share = "browser" if source == "browser" else "server"
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"app_errors:share:{share}"})
    sent = session.execute(
        text(
            "SELECT count(*) FROM app_errors WHERE alerted AND occurred_at > now() - interval '1 hour' "
            "AND (source = 'browser') = :browser"
        ),
        {"browser": share == "browser"},
    ).scalar()
    return sent < _ALERTS_PER_HOUR[share]


_SOURCE_NAMES = {"api": "the API", "worker": "a worker", "browser": "a browser"}


# The errors a browser raises itself, which may be named in an alert email.
_STANDARD_BROWSER_ERRORS = frozenset({
    "Error", "AggregateError", "EvalError", "RangeError", "ReferenceError", "SyntaxError",
    "TypeError", "URIError", "DOMException", "AbortError", "InvalidStateError",
    "NotAllowedError", "NotFoundError", "NotSupportedError", "QuotaExceededError",
    "SecurityError", "ChunkLoadError",
})


def alert_email(values: dict[str, Any]) -> tuple[str, str, str]:
    """The alert's subject, text and HTML: what kind of error, where, and a
    link. Built from a list of what may go, so nothing else can slip in."""
    from app.config import get_settings

    kind = values.get("kind") or "Error"
    browser = values.get("source") == "browser"
    # Anyone can send a browser's report, so its email carries nothing it
    # sent but the name of a standard error: not its stack, page or a name
    # of its own choosing. All of it is on the Errors page.
    if browser and kind not in _STANDARD_BROWSER_ERRORS:
        kind = "Error"
    location = None if browser else (values.get("location") or "an unknown place")
    route = None if browser else values.get("route")
    method = values.get("method")
    on = f"{method} {route}" if method and route else (route or "")
    link = f"{get_settings().app_base_url.rstrip('/')}/admin/errors?fingerprint={values['fingerprint']}"
    lines = [
        ("What", kind),
        ("Where", location or ""),
        ("In", _SOURCE_NAMES.get(values.get("source", ""), values.get("source", ""))),
        ("On", on),
        ("Release", values.get("release") or ""),
    ]
    if browser:
        subject = f"Madrona error: {kind} in a browser"
    else:
        subject = f"Madrona error: {kind} in {location.split(' in ')[0]}"
    note = (
        "The message and stack are on the Errors page, not in this email. "
        "More of the same error within the hour are kept there without another email."
    )
    plain = "\n".join(f"{k}: {v}" for k, v in lines if v) + f"\n\n{note}\n\n{link}\n"
    rows = "".join(
        f"<tr><th align='left'>{html.escape(k)}</th><td><code>{html.escape(str(v))}</code></td></tr>"
        for k, v in lines
        if v
    )
    page = (
        f"<p>A new error in Madrona.</p><table>{rows}</table>"
        f"<p>{html.escape(note)}</p><p><a href='{html.escape(link)}'>Open the Errors page</a></p>"
    )
    return _clip(subject, 200) or "Madrona error", plain, page


def _send_alert(values: dict[str, Any]) -> None:
    try:
        from app.services.email_service import get_email_service

        subject, plain, page = alert_email(values)
        get_email_service().send_email(
            channel="notifications",
            to=recipients(),
            subject=subject,
            html=page,
            text=plain,
            tags={"type": "error-alert"},
        )
    except Exception:
        logger.warning("error_alert_failed", exc_info=True)


# --- Where errors come from -------------------------------------------------


def record_request_error(request, exc: BaseException) -> None:
    """From the API's last-resort error handler. Returns at once; the row is
    written on another thread."""
    try:
        location, where_key = where(exc)
        kind = type(exc).__name__
        route = getattr(request.scope.get("route"), "path", None) or "(no route)"
        fp = fingerprint("api", kind, where_key, route)
        # Counted here, so a flood of errors is turned away before its
        # stacks are written out and queued.
        if not _admit(fp, time.monotonic()):
            return
        state = request.state
        values = _values(
            fp, source="api", kind=kind, location=location, route=route, method=request.method,
            message=str(exc), stack="".join(traceback.format_exception(exc)),
            request_id=getattr(state, "request_id", None),
            user_agent=request.headers.get("user-agent"),
            organization_id=getattr(state, "error_log_org_id", None),
            user_id=getattr(state, "error_log_user_id", None),
        )
        _executor.submit(_keep, values)
    except Exception:
        logger.warning("error_log_failed", exc_info=True)


def record_task_error(task_name: str, exc: BaseException, kwargs: dict | None) -> None:
    """From a worker's failed task. Of the task's arguments only the
    organization is kept, never the rest."""
    try:
        location, where_key = where(exc)
        record(
            source="worker",
            kind=type(exc).__name__,
            location=location,
            where_key=where_key,
            route=task_name,
            message=str(exc),
            stack="".join(traceback.format_exception(exc)),
            organization_id=(kwargs or {}).get("organization_id"),
        )
    except Exception:
        logger.warning("error_log_failed", exc_info=True)


_NAME = re.compile(r"^[A-Za-z_$][\w$.]{0,80}$")
_ROUTE_WORD = re.compile(r"^[a-z]+(?:[-_][a-z]+)*$")
_FRAME_JUNK = re.compile(r"[^\w$.\-/:@<>() ]")


def browser_path(path: str | None) -> str | None:
    """A page's path with every segment that is not a plain word replaced by
    ":id", and no query or fragment: as the browser's error reports do."""
    if not path:
        return None
    path = re.split(r"[?#]", str(path), maxsplit=1)[0]
    if "://" in path:
        path = "/" + path.split("://", 1)[1].partition("/")[2]
    return "/".join(
        s if s == "" or (len(s) <= 32 and _ROUTE_WORD.match(s)) else ":id" for s in path.split("/")
    )[:300]


def browser_frame(stack: str | None) -> tuple[str | None, str]:
    """The first frame of a browser's stack, without query strings, and the
    same without its line and column, for grouping."""
    for line in (stack or "").splitlines():
        line = line.strip()
        if not line or not re.search(r"\.(m?js|tsx?)\b", line):
            continue
        line = re.sub(r"\?[^\s:)]*", "", line)
        line = _FRAME_JUNK.sub("", line)[:300]
        return line, re.sub(r":\d+(:\d+)?", "", line)
    return None, ""


def record_browser_error(
    *, kind: str | None, message: str | None, stack: str | None, path: str | None,
    user_agent: str | None, organization_id: Any, user_id: Any,
) -> uuid.UUID | None:
    """From a browser's report. What anyone can send is checked here: the
    kind must look like an error's name and the path is reduced to words,
    since both can reach an alert email."""
    kind = kind if kind and _NAME.match(kind) else "Error"
    location, where_key = browser_frame(stack)
    return record(
        source="browser",
        kind=kind,
        location=location,
        where_key=where_key,
        route=browser_path(path),
        message=message,
        stack=stack,
        user_agent=user_agent,
        organization_id=organization_id,
        user_id=user_id,
    )


def purge(days: int) -> int:
    """Delete errors older than ``days``. Returns how many."""
    session = _store_session()
    try:
        deleted = session.execute(
            text("DELETE FROM app_errors WHERE occurred_at < now() - make_interval(days => :days)"),
            {"days": int(days)},
        ).rowcount
        session.commit()
        return deleted or 0
    finally:
        session.close()

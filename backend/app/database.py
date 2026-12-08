"""
Standalone SQLAlchemy engine, session, and base class.

Provides:
- Base: DeclarativeBase for all models
- get_db(): FastAPI dependency yielding a session
- get_turn(): FastAPI dependency limiting how many requests use the database at once
- get_session(): Context manager for Celery tasks and service code
- current_session(): Access the active session from any context
"""

import asyncio
import os
from collections.abc import AsyncGenerator, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from weakref import WeakKeyDictionary

from fastapi import Depends, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models."""

    pass


_engine = None
_admin_engine = None
_admin_engine_lock = Lock()
_SessionLocal = None
_current_session: ContextVar[Session | None] = ContextVar("_current_session", default=None)


def _psycopg3_uri(uri: str) -> str:
    # Driver is psycopg (v3) per requirements.txt; SQLAlchemy defaults to
    # psycopg2 for bare `postgresql://` URLs. Force the v3 dialect.
    if uri.startswith("postgresql://"):
        return "postgresql+psycopg://" + uri[len("postgresql://") :]
    return uri


def get_engine():
    """Create or return the SQLAlchemy engine (singleton)."""
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_engine(
            _psycopg3_uri(settings.sqlalchemy_database_uri),
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_recycle=settings.db_pool_recycle,
            pool_pre_ping=True,
            pool_timeout=settings.db_pool_timeout,
            echo=settings.sqlalchemy_echo,
        )
    return _engine


def get_session_factory():
    """Create or return the sessionmaker (singleton)."""
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
        )
        # Re-apply RLS context on every transaction begin so SET LOCAL org
        # isolation survives mid-request commits (the 58549a39 bug class).
        from app.services.rls import register_rls_session_hooks
        register_rls_session_hooks()
    return _SessionLocal


# Connections that requests leave free, for whatever else in the process needs
# one: websockets, agents' tools, notifications written on a session of their own.
_KEPT_FREE = 10

_turns: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()


def requests_at_once() -> int:
    """How many requests may use the database at once in this process."""
    settings = get_settings()
    return max(1, settings.db_pool_size + settings.db_max_overflow - _KEPT_FREE)


class Turn:
    """One request's turn at the database: while it has one, there is a
    connection in the pool for it.

    Most requests keep theirs to the end. One that spends a long time on
    something else, such as a stream waiting on other systems, can commit (so
    its session gives its connection back), ``give_back`` its turn, and
    ``take`` one again before it next reads.
    """

    def __init__(self) -> None:
        loop = asyncio.get_running_loop()
        if loop not in _turns:
            _turns[loop] = asyncio.Semaphore(requests_at_once())
        self._of = _turns[loop]
        self._has = False

    async def take(self) -> None:
        """Wait for a turn. If there is none in ``DB_POOL_TIMEOUT`` seconds, a 503."""
        if self._has:
            return
        try:
            async with asyncio.timeout(get_settings().db_pool_timeout):
                await self._of.acquire()
        except TimeoutError:
            raise HTTPException(
                status_code=503,
                detail="The server is busy. Try again in a moment.",
                headers={"Retry-After": "5"},
            ) from None
        self._has = True

    def give_back(self) -> None:
        if self._has:
            self._has = False
            self._of.release()


async def get_turn() -> AsyncGenerator[Turn, None]:
    """FastAPI dependency: wait for a turn at the database.

    ``get_db`` and ``get_admin_db`` depend on it, and FastAPI gives a request
    one turn however many of its dependencies ask.

    Without it, a request too many stops the whole process. The permission
    dependencies read the database on the event loop, so when the pool is empty
    they block the loop, and the requests holding the connections need the loop
    to finish and give them back: nothing moves until the pool's timeout, 30
    seconds later. Here the wait is the loop's own, and the rest carry on.
    """
    turn = Turn()
    await turn.take()
    try:
        yield turn
    finally:
        turn.give_back()


async def get_db(_turn: Turn = Depends(get_turn)) -> AsyncGenerator[Session, None]:
    """FastAPI dependency that yields a session and binds it as the current one.

    Async on purpose, and this is the whole reason.

    FastAPI runs a *sync* generator dependency in a worker thread. A ContextVar
    set there is set in that thread's own copy of the context, and the copy is
    discarded when the dependency returns — so the endpoint, which runs in a
    different thread with a context copied from the request's async context,
    never sees it. current_session() then raised

        RuntimeError: No database session available.

    from any service that relied on it, on every request. Measured directly:
    with a sync dependency the endpoint reads None whether it is sync or async;
    with an async dependency it reads the value in both cases, because the set
    happens in the request's own async context and anyio copies that context
    into the threadpool when it calls the endpoint.

    That accounted for a family of 500s — sla/status, media/duplicates and the
    media download-request endpoints among them — each of which had previously
    been patched one at a time by threading a session through by hand.

    .set(None) rather than .reset(token): Starlette's BaseHTTPMiddleware can run
    the code after the yield in a different context from the one that created
    the token, and reset() then raises ValueError.
    """
    SessionLocal = get_session_factory()
    session = SessionLocal()
    _current_session.set(session)
    try:
        yield session
    finally:
        _current_session.set(None)
        session.close()


def get_admin_engine():
    """The owner role's engine for requests (singleton): its connections are
    kept and reused. Each public page reads as the owner, and connecting afresh
    for each took longer than most of them take to answer."""
    global _admin_engine
    if _admin_engine is None:
        with _admin_engine_lock:
            if _admin_engine is None:
                settings = get_settings()
                url = os.environ.get("ALEMBIC_DATABASE_URL") or settings.sqlalchemy_database_uri
                _admin_engine = create_engine(
                    _psycopg3_uri(url),
                    # A few kept open, and as many as there are turns when busy.
                    pool_size=min(5, requests_at_once()),
                    max_overflow=requests_at_once(),
                    pool_recycle=settings.db_pool_recycle,
                    pool_pre_ping=True,
                    pool_timeout=settings.db_pool_timeout,
                    echo=settings.sqlalchemy_echo,
                )
    return _admin_engine


def get_admin_db(_turn: Turn = Depends(get_turn)) -> Generator[Session, None, None]:
    """FastAPI dependency yielding a BYPASSRLS owner-connection session.

    Use sparingly: this skips every RLS policy. Appropriate for pre-auth
    flows (e.g. invitation token lookup before the user has a
    `current_org_id`) and platform-admin endpoints. Anything reachable
    by an authenticated org user should go through `get_db` so tenant
    isolation holds.
    """
    with Session(get_admin_engine()) as session:
        yield session
        session.commit()


@contextmanager
def brief_admin_session(app) -> Generator[Session, None, None]:
    """An owner (BYPASSRLS) session for one short pre-auth lookup in a
    request that otherwise works on the app role's session (``get_db``),
    given back as soon as the lookup is done rather than held for the whole
    request. It comes from the ``get_admin_db`` dependency as the app
    resolves it (overrides included), so the lookup sees what the rest of
    the request does."""
    provider = getattr(app, "dependency_overrides", {}).get(get_admin_db, get_admin_db)
    sessions = provider()
    try:
        yield next(sessions)
    finally:
        sessions.close()


@contextmanager
def get_session() -> Generator[Session, None, None]:
    """Standalone session for service/task code (not FastAPI dependency injection)."""
    SessionLocal = get_session_factory()
    session = SessionLocal()
    token = _current_session.set(session)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        _current_session.reset(token)
        session.close()


def current_session() -> Session:
    """Get the active session from context (set by get_db or get_session)."""
    session = _current_session.get()
    if session is None:
        raise RuntimeError(
            "No database session available. Ensure code runs within "
            "a FastAPI request (get_db) or a get_session() context manager."
        )
    return session

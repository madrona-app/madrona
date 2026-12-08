"""Many people at once: requests beyond what the database's connections allow
wait their turn, without stopping the process for everyone else."""

import asyncio
import time

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import database
from app.config import get_settings
from app.database import Turn, get_admin_db, get_db, get_turn
from app.fastapi_app.dependencies.admin_db import admin_db_dep
from app.fastapi_app.exception_handlers import register_exception_handlers


@pytest.fixture()
def few_connections(monkeypatch):
    """A pool of three connections, two of them for requests, and 3 seconds to wait."""
    settings = get_settings()
    for name, value in (("db_pool_size", 2), ("db_max_overflow", 1), ("db_pool_timeout", 3)):
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(database, "_KEPT_FREE", 1)
    for name in ("_engine", "_admin_engine", "_SessionLocal"):
        monkeypatch.setattr(database, name, None)
    yield
    for engine in (database._engine, database._admin_engine):
        if engine is not None:
            engine.dispose()


@pytest.fixture()
def site(few_connections):
    app = FastAPI()
    register_exception_handlers(app)

    # As the permission dependencies do: read the database on the event loop.
    async def signed_in(db: Session = Depends(get_db)):
        db.execute(text("SELECT 1"))

    @app.get("/page", dependencies=[Depends(signed_in)])
    def page(db: Session = Depends(get_db)):
        time.sleep(0.05)
        return db.execute(text("SELECT 1")).scalar()

    @app.get("/slow", dependencies=[Depends(signed_in)])
    async def slow():
        await asyncio.sleep(4)

    @app.get("/both", dependencies=[Depends(signed_in)])
    def both(db: Session = Depends(get_db), public: Session = Depends(get_admin_db)):
        return [db.execute(text("SELECT 1")).scalar(), public.execute(text("SELECT 1")).scalar()]

    @app.get("/stream", dependencies=[Depends(signed_in)])
    async def stream(give_back: bool, turn: Turn = Depends(get_turn), db: Session = Depends(get_db)):
        async def lines():
            if give_back:
                db.commit()
                turn.give_back()
            yield "waiting\n"
            await asyncio.sleep(1)
            await turn.take()
            yield f"{db.execute(text('SELECT 1')).scalar()}\n"

        return StreamingResponse(lines())

    @app.get("/public")
    def public(db: Session = Depends(get_admin_db)):
        return db.execute(text("SELECT pg_backend_pid()")).scalar()

    @app.get("/admin")
    def admin(db: Session = Depends(admin_db_dep)):
        return db.execute(text("SELECT pg_backend_pid()")).scalar()

    @app.get("/alive")
    async def alive():
        return "yes"

    return app


def _visit(site, *paths):
    """Ask for them all at once: their answers, and how long each took."""

    async def go():
        transport = httpx.ASGITransport(app=site)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=30) as people:
            async def one(path):
                began = time.monotonic()
                answer = await people.get(path)
                return answer, time.monotonic() - began

            return await asyncio.gather(*(one(path) for path in paths))

    return asyncio.run(go())


def test_more_people_than_connections_all_get_an_answer(site):
    answers = _visit(site, *["/page"] * 30)
    assert [a.status_code for a, _ in answers] == [200] * 30
    # 30 of them, two at a time, 0.05 s each. An empty pool stops everything for 3 s.
    assert max(took for _, took in answers) < 2.5


def test_those_who_need_no_database_do_not_wait(site):
    *_, (alive, took) = _visit(site, "/slow", "/slow", "/page", "/alive")
    assert alive.json() == "yes" and took < 1


def test_someone_who_has_waited_too_long_is_told_to_try_again(site):
    *_, (late, _) = _visit(site, "/slow", "/slow", "/page")
    assert late.status_code == 503
    assert late.json()["error"]["message"] == "The server is busy. Try again in a moment."
    assert late.headers["Retry-After"] == "5"


def test_turns_are_given_back_whatever_happened(site):
    assert _visit(site, "/slow", "/slow", "/page")[2][0].status_code == 503

    async def go():
        transport = httpx.ASGITransport(app=site)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as people:
            # Two people who don't wait for the page, and one who gives up in the queue.
            left = [asyncio.create_task(people.get("/slow")) for _ in range(3)]
            await asyncio.sleep(0.2)
            for task in left:
                task.cancel()
            await asyncio.gather(*left, return_exceptions=True)
            return await asyncio.gather(*(people.get("/page") for _ in range(4)))

    assert [a.status_code for a in asyncio.run(go())] == [200] * 4


def test_a_request_takes_one_turn_whatever_it_reads_as(site):
    # With a turn for each session, two of these could each hold one and wait for the other.
    answers = _visit(site, *["/both"] * 12)
    assert [a.json() for a, _ in answers] == [[1, 1]] * 12
    assert max(took for _, took in answers) < 2.5


@pytest.mark.parametrize("give_back", [True, False])
def test_a_stream_can_give_its_turn_back_while_it_waits(site, give_back):
    path = f"/stream?give_back={give_back}"
    *streams, (page, took) = _visit(site, path, path, "/page")
    assert [a.text for a, _ in streams] == ["waiting\n1\n"] * 2
    assert page.status_code == 200
    assert took < 0.8 if give_back else took > 0.8


def test_public_pages_reuse_their_connections(site):
    pids = {_visit(site, path)[0][0].json() for path in ("/public", "/admin", "/public", "/admin")}
    assert len(pids) == 1


def test_the_owner_session_saves_what_a_request_did_unless_it_failed(few_connections):
    with database.get_admin_engine().begin() as owner:
        owner.execute(text("CREATE TABLE IF NOT EXISTS public.many_at_once (n int)"))
        owner.execute(text("TRUNCATE public.many_at_once"))
    app = FastAPI()

    @app.get("/{n}")
    def add(n: int, db: Session = Depends(get_admin_db)):
        db.execute(text("INSERT INTO public.many_at_once VALUES (:n)"), {"n": n})
        if n == 2:
            raise RuntimeError("went wrong")

    try:
        for path in ("/1", "/2", "/3"):
            try:
                _visit(app, path)
            except RuntimeError:
                pass
        with database.get_admin_engine().begin() as owner:
            assert sorted(owner.execute(text("SELECT n FROM public.many_at_once")).scalars()) == [1, 3]
    finally:
        with database.get_admin_engine().begin() as owner:
            owner.execute(text("DROP TABLE public.many_at_once"))


def test_the_database_allows_the_connections_the_workers_may_use():
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[2]
    allowed = int(re.search(r"max_connections=\$\{POSTGRES_MAX_CONNECTIONS:-(\d+)\}",
                            (root / "docker-compose.yml").read_text()).group(1))
    fields = type(get_settings()).model_fields
    app_role = fields["db_pool_size"].default + fields["db_max_overflow"].default
    turns = app_role - database._KEPT_FREE
    workers = int(re.search(r"UVICORN_WORKERS:-(\d+)", (root / "backend/entrypoint.sh").read_text()).group(1))
    assert workers * (app_role + turns + 5) < allowed

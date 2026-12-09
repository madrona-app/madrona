"""Interlibrary loan (Library, FastAPI): searching every library at once.

  GET /api/organizations/{org_id}/ill/search          everything found   ill.view
  GET /api/organizations/{org_id}/ill/search/stream   as it is found     ill.view
  GET /api/organizations/{org_id}/ill/search/title    who has one in     ill.view

The first two take what to look for (``q`` anywhere, ``title``, ``author``,
``subject``, ``isbn``: everything given must be found), whose catalogs to look
in (``library``, any number; without it, all) and how many records to ask each
for (``count``). The stream is a line of JSON each time a library answers:
what is new or different since the last (services/ill_search.py changes). The
third asks, of a title found in the shared catalog (``key``), whether the
libraries' copies are in.
"""

from __future__ import annotations

import json
from typing import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from app.connectors.core.library_system import CatalogSearch
from app.database import Turn, get_db, get_turn
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.ill import IllHoldings, IllSearchResults
from app.permissions import Permission
from app.services import ill_search, ill_shared

router = APIRouter(tags=["interlibrary loan"])

_BASE = "/api/organizations/{org_id}/ill"
_VIEW = require_app_permission("library", Permission.ILL_VIEW)


class _Asked:
    """What was asked for, from the address."""

    def __init__(
        self,
        q: str = Query("", max_length=300, description="Anywhere in a record"),
        title: str = Query("", max_length=300),
        author: str = Query("", max_length=300),
        subject: str = Query("", max_length=300),
        isbn: str = Query("", max_length=40),
        library: list[UUID] = Query([], description="Only these libraries' catalogs"),
        count: int = Query(ill_search.PER_CATALOG, ge=1, le=ill_search.MAX_PER_CATALOG,
                           description="How many records to ask each catalog for"),
    ):
        self.search = CatalogSearch(q.strip(), title.strip(), author.strip(), subject.strip(), isbn.strip())
        self.libraries = set(library) or None
        self.count = count


async def _run(org_id: UUID, asked: _Asked, db: Session, turn: Turn) -> AsyncIterator[dict]:
    """The search: what has been found, as it is."""
    if not asked.search:
        raise HTTPException(status_code=422, detail="Give something to look for")

    def read():
        catalogs = ill_search.catalogs(db, org_id, asked.libraries)
        return catalogs, ill_search.editions_apart(db, org_id), *ill_shared.find(db, org_id, catalogs, asked.search)

    catalogs, apart, shared, more = await _read(db, turn, read)
    return ill_search.run(catalogs, asked.search, asked.count, shared=shared, more=more, apart=apart)


async def _read(db: Session, turn: Turn, read):
    """What ``read`` reads of the database, with no connection to it (nor a
    turn at one) held before or after: many may be searching, and libraries
    may take seconds to answer."""

    def reading():
        out = read()
        db.commit()
        return out

    # What checked who is asking took one.
    db.commit()
    turn.give_back()
    async with ill_search.turn():
        await turn.take()
        out = await run_in_threadpool(reading)
    turn.give_back()
    return out


def lines(found: AsyncIterator[dict]) -> StreamingResponse:
    async def each():
        async for said in ill_search.changes(found):
            yield json.dumps(said) + "\n"

    return StreamingResponse(each(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


async def _look(org_id: UUID, key: str, db: Session, turn: Turn) -> dict:
    # One edition of it, if the search showed them apart.
    apart = len(key) > ill_search.KEY_LENGTH

    def read():
        catalogs = ill_search.catalogs(db, org_id)
        hits = ill_shared.titled(db, org_id, catalogs, key[:ill_search.KEY_LENGTH])
        return catalogs, [h for h in ill_search.editions(hits) if h.key == key] if apart else hits

    return {"holdings": await ill_search.look(*await _read(db, turn, read), apart=apart)}


Key = Query(pattern="^[0-9a-f]{24}([0-9]{4})?$", description="Which title, as a search named it (its key)")


@router.get(_BASE + "/search", response_model=IllSearchResults, summary="Search every library's catalog")
async def search(
    org_id: UUID, asked: _Asked = Depends(), auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
    turn: Turn = Depends(get_turn),
):
    last: dict = {}
    async for last in await _run(org_id, asked, db, turn):
        pass
    return last


@router.get(_BASE + "/search/stream", summary="Search every library's catalog, hearing from each as it answers",
            response_class=StreamingResponse,
            responses={200: {"content": {"application/x-ndjson": {}}, "description": "A line of JSON per answer"}})
async def search_stream(
    org_id: UUID, asked: _Asked = Depends(), auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
    turn: Turn = Depends(get_turn),
):
    return lines(await _run(org_id, asked, db, turn))


@router.get(_BASE + "/search/title", response_model=IllHoldings, summary="Whether a title in the shared catalog is in")
async def search_title(
    org_id: UUID, key: str = Key, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
    turn: Turn = Depends(get_turn),
):
    return await _look(org_id, key, db, turn)

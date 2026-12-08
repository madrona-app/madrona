"""Interlibrary loan (Bridge, FastAPI): searching every library at once.

  GET /api/organizations/{org_id}/ill/search          everything found   ill.view
  GET /api/organizations/{org_id}/ill/search/stream   as it is found     ill.view

Both take what to look for (``q`` anywhere, ``title``, ``author``,
``subject``, ``isbn``: everything given must be found), whose catalogs to look
in (``library``, any number; without it, all) and how many records to ask each
for (``count``). The stream is a line of JSON each time a library answers, each
the whole list so far (services/ill_search.py run).
"""

from __future__ import annotations

import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from app.connectors.core.library_system import CatalogSearch
from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.ill import IllSearchResults
from app.permissions import Permission
from app.services import ill_search

router = APIRouter(tags=["interlibrary loan"])

_BASE = "/api/organizations/{org_id}/ill"
_VIEW = require_app_permission("bridge", Permission.ILL_VIEW)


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


async def _catalogs(org_id: UUID, asked: _Asked, db: Session) -> list[ill_search.Catalog]:
    if not asked.search:
        raise HTTPException(status_code=422, detail="Give something to look for")
    def read():
        found = ill_search.catalogs(db, org_id, asked.libraries)
        # Libraries may take seconds to answer. The database connection is
        # given back first, for everyone else.
        db.commit()
        return found

    return await run_in_threadpool(read)


@router.get(_BASE + "/search", response_model=IllSearchResults, summary="Search every library's catalog")
async def search(
    org_id: UUID, asked: _Asked = Depends(), auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    catalogs = await _catalogs(org_id, asked, db)
    last: dict = {}
    async for last in ill_search.run(catalogs, asked.search, asked.count):
        pass
    return last


@router.get(_BASE + "/search/stream", summary="Search every library's catalog, hearing from each as it answers",
            response_class=StreamingResponse,
            responses={200: {"content": {"application/x-ndjson": {}}, "description": "A line of JSON per answer"}})
async def search_stream(
    org_id: UUID, asked: _Asked = Depends(), auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    catalogs = await _catalogs(org_id, asked, db)

    async def lines():
        async for said in ill_search.run(catalogs, asked.search, asked.count):
            yield json.dumps(said) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

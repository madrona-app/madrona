"""Run the Z39.50 server: ``python -m app.z3950``.

Listens on Z3950_HOST:Z3950_PORT (app/config.py). Connects to the database
as the owner (ALEMBIC_DATABASE_URL, else DATABASE_URL), as the public
catalog does, and scopes every query to the library a search names through
the public catalog's gate (app/z3950/handlers.py).
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.z3950.handlers import Connection
from app.z3950.server import Z3950Server

logger = logging.getLogger("app.z3950")


def _sessions():
    url = os.environ.get("ALEMBIC_DATABASE_URL") or os.environ.get("DATABASE_URL", "")
    if not url:
        raise RuntimeError("No database URL: set ALEMBIC_DATABASE_URL or DATABASE_URL")
    engine = create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    @contextmanager
    def session() -> Session:
        db = factory()
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    return session


async def main() -> None:
    settings = get_settings()
    sessions = _sessions()
    server = Z3950Server(lambda: Connection(sessions), idle_seconds=settings.z3950_idle_seconds)
    listening = await server.start(settings.z3950_host, settings.z3950_port)
    logger.info("Z39.50 server listening on %s:%s", settings.z3950_host, settings.z3950_port)
    async with listening:
        await listening.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main())

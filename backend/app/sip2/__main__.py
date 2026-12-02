"""Run the SIP2 server: ``python -m app.sip2``.

Listens on SIP2_HOST:SIP2_PORT (app/config.py), with TLS when
SIP2_TLS_CERT_FILE and SIP2_TLS_KEY_FILE are set. Connects to the database
as the owner (ALEMBIC_DATABASE_URL, else DATABASE_URL), as the public
catalog does, and scopes every query to the library a machine signed in to
(app/sip2/handlers.py).
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.sip2.handlers import Handler
from app.sip2.server import Sip2Server, tls_context

logger = logging.getLogger("app.sip2")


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
    context = None
    if settings.sip2_tls_cert_file and settings.sip2_tls_key_file:
        context = tls_context(settings.sip2_tls_cert_file, settings.sip2_tls_key_file)
    server = Sip2Server(Handler(_sessions()), idle_seconds=settings.sip2_idle_seconds)
    listening = await server.start(settings.sip2_host, settings.sip2_port, context)
    logger.info(
        "SIP2 server listening on %s:%s%s", settings.sip2_host, settings.sip2_port, " (TLS)" if context else "",
    )
    async with listening:
        await listening.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main())

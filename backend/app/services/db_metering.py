"""How much of the database each organization uses.

A table's size on disk, indexes included, is shared out by how many of its
rows are each organization's. Which tables to look at is read from the
database: a list kept here went stale as tables came and went.
"""

import logging

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_TABLES = text("""
    SELECT format('%I.%I', n.nspname, c.relname), pg_total_relation_size(c.oid)
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_attribute a ON a.attrelid = c.oid
    WHERE c.relkind = 'r'
      AND a.attname = 'organization_id'
      AND NOT a.attisdropped
      AND n.nspname <> 'information_schema'
      AND n.nspname NOT LIKE 'pg\\_%'
    ORDER BY 1
""")


def measure_all_orgs_postgres_bytes(org_ids: list[str], session: Session) -> dict[str, int]:
    """Bytes of the database each of ``org_ids`` uses, by organization id."""
    results = dict.fromkeys(org_ids, 0)

    for table, size in session.execute(_TABLES).all():
        try:
            # Its own savepoint: after an error PostgreSQL refuses everything
            # else in the transaction, the other tables included.
            with session.begin_nested():
                counts = session.execute(
                    text(f"SELECT organization_id::text, count(*) FROM {table} GROUP BY 1")
                ).all()
        except Exception:
            logger.warning("db_metering_table_error", extra={"table": table}, exc_info=True)
            continue

        total = sum(count for _, count in counts)
        for org_id, count in counts:
            if org_id in results:
                results[org_id] += size * count // total

    return results

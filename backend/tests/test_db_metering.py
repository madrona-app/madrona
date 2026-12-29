"""The nightly storage job: what each organization uses of the database and of
the search index, written to its row and added to its media by the limit."""

from contextlib import contextmanager
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.models import Organization
from app.services import db_metering, search_metering
from app.services.db_metering import measure_all_orgs_postgres_bytes


@pytest.fixture
def orgs(db_session):
    made = [Organization(name="Museum", slug=f"museum-{uuid4().hex[:8]}", status="active") for _ in range(2)]
    db_session.add_all(made)
    db_session.commit()  # and with them the audit rows they give rise to
    return made


def _measure(db_session, orgs) -> list[int]:
    ids = [str(org.organization_id) for org in orgs]
    used = measure_all_orgs_postgres_bytes(ids, db_session)
    return [used[i] for i in ids]


def _new_table(db_session, orgs) -> int:
    """A table no list could know about: 3 rows of the first organization's,
    1 of the second's, 4 of nobody's. Returns its size."""
    db_session.execute(text('CREATE TABLE public."Metering probe" (organization_id uuid, note text)'))
    for org_id, rows in ((orgs[0].organization_id, 3), (orgs[1].organization_id, 1), (None, 4)):
        db_session.execute(
            text('INSERT INTO public."Metering probe" SELECT :org, \'x\' FROM generate_series(1, :rows)'),
            {"org": org_id, "rows": rows})
    return db_session.execute(text("""SELECT pg_total_relation_size('public."Metering probe"')""")).scalar_one()


def test_a_table_is_shared_out_by_rows(db_session, orgs):
    before = _measure(db_session, orgs)
    size = _new_table(db_session, orgs)
    assert size > 0
    first, second = _measure(db_session, orgs)
    assert (first - before[0], second - before[1]) == (size * 3 // 8, size // 8)


def test_a_table_that_cannot_be_read_costs_only_itself(db_session, orgs, monkeypatch):
    size = _new_table(db_session, orgs)
    monkeypatch.setattr(db_metering, "_TABLES", text(f"""
        SELECT * FROM (VALUES ('public.no_such_table', 1), ('public."Metering probe"', {size})) t"""))
    assert _measure(db_session, orgs) == [size * 3 // 8, size // 8]
    assert db_session.execute(text("SELECT 1")).scalar_one() == 1


def test_the_job_writes_it_down(db_session, orgs, monkeypatch):
    from app.tasks.storage_metering import collect_storage_metrics

    @contextmanager
    def same_session():
        yield db_session

    monkeypatch.setattr("app.tasks.rls_helpers.admin_db_session", same_session)
    monkeypatch.setattr(search_metering, "is_opensearch_available", lambda: False)
    size = _new_table(db_session, orgs)

    assert collect_storage_metrics()["orgs_metered"] >= 2
    for org, share in zip(orgs, (size * 3 // 8, size // 8)):
        db_session.refresh(org)
        assert org.db_used_bytes >= share
        assert org.storage_metered_at is not None


def test_every_search_index_is_counted(monkeypatch):
    client = MagicMock()
    client.indices.stats.return_value = {
        "_all": {"primaries": {"docs": {"count": 10}, "store": {"size_in_bytes": 1000}}}}
    client.count.return_value = {"count": 2}
    monkeypatch.setattr(search_metering, "is_opensearch_available", lambda: True)
    monkeypatch.setattr(search_metering, "get_opensearch_client", lambda: client)

    assert search_metering.measure_all_orgs_opensearch_bytes(["a"]) == {"a": 800}
    assert {call.kwargs["index"] for call in client.indices.stats.call_args_list} == {
        "madrona-collections-read", "madrona-entities-read", "madrona-library-read", "madrona-media-read"}

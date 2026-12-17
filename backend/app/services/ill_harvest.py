"""Interlibrary loan: copying the libraries' catalogs into the shared one.

Each library system whose connection says how (connectors/core/library_system.py
``harvest``) is copied every night, in the small hours where the libraries are:

  oai     what has changed since last time, if its server says when records
          are deleted; all of it, if not, and once a month anyway
  url     the file of records at an address
  upload  a file of records that staff uploaded, as soon as may be

``run`` is called every few minutes (tasks/ill.py) and works for a few: what
isn't finished is carried on with the next time, from where it had got to. A
whole catalog is put beside what there was, and what isn't in it is taken out
at the end: until then, and if it can't be read to the end, nothing is lost.
One that has lost half of what it had is taken to be broken, and nothing is
taken out.

``run`` also tries every library system's connection once a day, so that one
that has stopped working is seen before someone needs it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from datetime import datetime, timedelta

from pymarc import Record
from sqlalchemy import delete, func, or_, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.connectors.core import library_system
from app.models import ConnectorDefinition, ConnectorInstance, IllHarvest, IllHarvestFile, IllRecord, Organization
from app.services import catalog_source, ill_shared, library_time, marc_crosswalk
from app.services.catalog_source import SourceError

logger = logging.getLogger(__name__)

OAI, URL, UPLOAD = "oai", "url", "upload"
# How long one run works for, and how long one that stops without saying so
# is waited for.
SECONDS = 200
LEASE = timedelta(minutes=12)
# Records are saved so many at a time.
BATCH = 250
# How long after it couldn't be copied it is tried again, so many times before
# it is left until night; and how often all of it is copied.
AGAIN, MOST_AGAIN = timedelta(hours=2), 3
WHOLE_EVERY = timedelta(days=30)
# When connections are tried: so often, so many at a time.
TRY_EVERY = timedelta(hours=22)
TRIED_AT_ONCE = 10
# A catalog smaller than this may lose as much as it likes.
FEW = 50


def _delete(table):
    """Delete rows, of which none is in hand."""
    return delete(table).execution_options(synchronize_session=False)


def how(config: dict | None) -> str | None:
    """How a catalog is copied; None if it isn't."""
    kind = (config or {}).get("harvest") or "none"
    return None if kind == "none" else kind


def source_of(config: dict) -> str:
    """What a catalog is copied from and how its records are read: if that
    changes, all of it is copied again."""
    said = [config.get(k) for k in ("harvest", "harvest_url", "harvest_set", "copies", "copy_fields")]
    if not library_system.is_asked(config):
        # Whether its copies are in is copied too.
        said.append("as_was")
    return hashlib.sha256(json.dumps(said, sort_keys=True).encode()).hexdigest()


def tonight(db: Session, org_id: uuid.UUID, connection_id: uuid.UUID) -> datetime:
    """When a catalog is next copied: between one and five in the morning, its
    own time, so that they aren't all copied at once."""
    here = library_time.now().astimezone(library_time.zone(db, org_id))
    at = here.replace(hour=1, minute=0, second=0, microsecond=0) + timedelta(minutes=connection_id.int % 240)
    return at if at > here else at + timedelta(days=1)


def library_systems(db: Session):
    """The query for connections to library systems that are on, whoever's."""
    return db.query(ConnectorInstance).join(
        ConnectorDefinition, ConnectorDefinition.connector_definition_id == ConnectorInstance.connector_definition_id,
    ).join(Organization, Organization.organization_id == ConnectorInstance.organization_id).filter(
        ConnectorDefinition.key == library_system.LIBRARY_SYSTEM_KEY, ConnectorInstance.status == "active",
        Organization.status == "active")


def of(db: Session, connection: ConnectorInstance) -> IllHarvest:
    """How a connection is getting on, from when it is first asked."""
    db.execute(insert(IllHarvest).values(
        connector_instance_id=connection.connector_instance_id, organization_id=connection.organization_id,
        status="off").on_conflict_do_nothing())
    return db.query(IllHarvest).filter(
        IllHarvest.connector_instance_id == connection.connector_instance_id).populate_existing().one()


def ask(db: Session, connection: ConnectorInstance) -> IllHarvest:
    """Copy a catalog as soon as may be. One that is being is left to finish."""
    harvest = of(db, connection)
    if harvest.status != "running":
        harvest.status, harvest.next_at, harvest.message = "waiting", library_time.now(), None
    return harvest


def add_file(db: Session, connection: ConnectorInstance, name: str, data: bytes, *, whole: bool,
             user_id: uuid.UUID | None = None) -> IllHarvest:
    """Have a file of records read into the shared catalog. SourceError if it
    isn't one."""
    if next(iter(catalog_source.records_in(data)), None) is None:
        raise SourceError("The file's first record can't be read")
    harvest = of(db, connection)
    if whole and harvest.status != "running":
        # What it was to be is now this.
        db.execute(_delete(IllHarvestFile).where(
            IllHarvestFile.connector_instance_id == connection.connector_instance_id))
    db.add(IllHarvestFile(
        organization_id=connection.organization_id, connector_instance_id=connection.connector_instance_id,
        name=name[:255], whole=whole, data=data, created_by_id=user_id,
        # They are read in the order they came.
        created_at=func.clock_timestamp()))
    return ask(db, connection)


# ---------------------------------------------------------------------------
# Every few minutes
# ---------------------------------------------------------------------------

def run(db: Session, seconds: float = SECONDS) -> dict:
    """Copy what is to be copied, for so long. Names the connection in every
    query: it is run by the database's owner, for every organization."""
    until = time.monotonic() + seconds
    totals = {"copied": 0, "failed": 0, "read": 0, "tried": 0}
    _settle(db)
    while time.monotonic() < until:
        harvest = _next(db)
        if harvest is None:
            break
        before = harvest.read if harvest.status == "running" else 0
        _work(db, harvest, until)
        totals["read"] += max(harvest.read - before, 0)
        totals["copied"] += harvest.status == "done"
        totals["failed"] += harvest.status == "failed"
    while time.monotonic() < until:
        tried = _try_some(db)
        totals["tried"] += tried
        if tried < TRIED_AT_ONCE:
            break
    return totals


def _settle(db: Session) -> None:
    """Start on those newly to be copied; empty out those no longer to be."""
    known = {h.connector_instance_id: h for h in db.query(IllHarvest)}
    wanted = set()
    for connection in library_systems(db):
        kind = how(connection.config)
        if kind is None:
            continue
        wanted.add(connection.connector_instance_id)
        harvest = known.get(connection.connector_instance_id)
        if harvest is None or harvest.status == "off":
            harvest = of(db, connection)
            if kind == UPLOAD:
                # There is nothing to copy until a file comes.
                harvest.status, harvest.next_at = "done", None
            else:
                harvest.status, harvest.next_at = "waiting", library_time.now()
        elif kind != UPLOAD and harvest.status in ("done", "failed") and harvest.source != source_of(connection.config):
            # It is to be copied from somewhere else, or read another way.
            harvest.status, harvest.next_at = "waiting", library_time.now()
    for connection_id, harvest in known.items():
        if connection_id in wanted or (harvest.status == "off" and not harvest.records):
            continue
        # One that is switched off keeps what it has, for when it is back on.
        connection = db.get(ConnectorInstance, connection_id)
        if connection is None or how(connection.config) is not None:
            continue
        for table in (IllRecord, IllHarvestFile):
            db.execute(_delete(table).where(table.connector_instance_id == connection_id))
        for name in ("message", "next_at", "busy_until", "started_at", "finished_at", "succeeded_at", "full_at", "token",
                     "since", "began", "source"):
            setattr(harvest, name, None)
        harvest.status, harvest.read, harvest.left_out, harvest.records, harvest.without_copies = "off", 0, 0, 0, 0
    db.commit()


def _next(db: Session) -> IllHarvest | None:
    """The next to copy, that nobody else is, taken to be copied."""
    now = library_time.now()
    found = (
        db.query(IllHarvest)
        .filter(
            IllHarvest.connector_instance_id.in_(
                library_systems(db).with_entities(ConnectorInstance.connector_instance_id)),
            or_(IllHarvest.busy_until.is_(None), IllHarvest.busy_until < now),
            or_(IllHarvest.status == "running", IllHarvest.status.in_(("waiting", "done", "failed")) & (
                IllHarvest.next_at <= now)),
        )
        # Those begun are finished first.
        .order_by((IllHarvest.status != "running"), IllHarvest.next_at)
        .with_for_update(skip_locked=True, of=IllHarvest).populate_existing().first()
    )
    if found is not None:
        found.busy_until = now + LEASE
    db.commit()
    return found


def _work(db: Session, harvest: IllHarvest, until: float) -> None:
    connection_id = harvest.connector_instance_id
    connection = db.get(ConnectorInstance, connection_id, populate_existing=True)
    config = dict(connection.config or {})
    if harvest.source != source_of(config):
        # What there was is kept until all of it has been copied again.
        harvest.source, harvest.since, harvest.full_at, harvest.token = source_of(config), None, None, None
        harvest.failures = 0
        if harvest.status == "running" and how(config) != UPLOAD:
            harvest.status = "waiting"
        db.commit()
    try:
        kind = how(config)
        if kind == OAI:
            done = _oai(db, harvest, config, until)
        elif kind in (URL, UPLOAD):
            done = _file(db, harvest, config, until)
        else:
            return
        if done:
            _finish(db, harvest, config, kind)
        problem = None
    except SourceError as error:
        problem = str(error)
    except Exception:  # noqa: BLE001 - one catalog's failure must not stop the others
        logger.exception("Interlibrary loan: copying the catalog of %s failed", connection_id)
        problem = "Something went wrong reading it"
    if problem is not None:
        db.rollback()
        harvest = db.get(IllHarvest, connection_id, populate_existing=True)
        if harvest is None:
            return
        _fail(db, harvest, config, problem)
    harvest.busy_until = None
    db.commit()


def _fail(db: Session, harvest: IllHarvest, config: dict, problem: str) -> None:
    if how(config) != OAI:
        # It would only fail the same way again.
        db.execute(_delete(IllHarvestFile).where(
            IllHarvestFile.connector_instance_id == harvest.connector_instance_id))
    harvest.status, harvest.message, harvest.token = "failed", problem[:500], None
    harvest.finished_at = library_time.now()
    harvest.failures += 1
    if how(config) == UPLOAD:
        harvest.next_at = None
    elif harvest.failures < MOST_AGAIN:
        harvest.next_at = library_time.now() + AGAIN
    else:
        harvest.next_at = tonight(db, harvest.organization_id, harvest.connector_instance_id)


def _begin(harvest: IllHarvest, *, full: bool) -> None:
    harvest.status, harvest.message, harvest.token = "running", None, None
    harvest.started_at, harvest.full = library_time.now(), full
    harvest.read = harvest.left_out = 0
    if full:
        harvest.generation += 1


def _finish(db: Session, harvest: IllHarvest, config: dict, kind: str) -> None:
    mine = IllRecord.connector_instance_id == harvest.connector_instance_id
    now = library_time.now()
    if harvest.full:
        new = db.query(func.count()).select_from(IllRecord).filter(mine, IllRecord.generation == harvest.generation).scalar()
        # A file someone chose is what they say it is, and somewhere else to
        # copy it from may have less.
        if kind != UPLOAD and harvest.full_at is not None and harvest.records > FEW and new < harvest.records / 2:
            raise SourceError(
                f"It sent {new:,} titles, and had {harvest.records:,} before, so those were kept. "
                "If that is right, stop copying it, save, and start again")
        db.execute(_delete(IllRecord).where(mine, IllRecord.generation != harvest.generation))
        harvest.full_at = now
    harvest.records, harvest.without_copies = db.query(
        func.count(), func.count().filter(IllRecord.copies == text("'[]'::jsonb"))).select_from(IllRecord).filter(mine).one()
    harvest.status, harvest.message, harvest.token, harvest.failures = "done", None, None, 0
    harvest.since = harvest.began
    harvest.finished_at = harvest.succeeded_at = now
    harvest.next_at = None if kind == UPLOAD else tonight(db, harvest.organization_id, harvest.connector_instance_id)
    if kind == UPLOAD and _files(harvest, db).first() is not None:
        harvest.status, harvest.next_at = "waiting", now


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def load(db: Session, connection: ConnectorInstance, records: list[Record]) -> IllHarvest:
    """Copy a small catalog that is already to hand, all of it and at once. It
    is for the caller to save."""
    config = dict(connection.config or {})
    harvest = of(db, connection)
    harvest.source = source_of(config)
    _begin(harvest, full=True)
    _keep(db, harvest, config, [(_called(record, config), record) for record in records])
    _finish(db, harvest, config, UPLOAD)
    harvest.busy_until = None
    return harvest


def _save(db: Session, harvest: IllHarvest, config: dict, found: list[tuple[str, Record | None]], unread: int = 0) -> None:
    _keep(db, harvest, config, found, unread)
    db.commit()


def _keep(db: Session, harvest: IllHarvest, config: dict, found: list[tuple[str, Record | None]], unread: int = 0) -> None:
    """Keep some records, by what their catalog calls each; None for one that
    has gone from it."""
    rows, gone = {}, set()
    for source_id, record in found:
        source_id = source_id[:300]
        row = ill_shared.row_of(record, config) if record is not None and record.leader[5] != "d" else None
        if row is None:
            gone.add(source_id)
            rows.pop(source_id, None)
            harvest.left_out += record is not None and record.leader[5] != "d"
        else:
            rows[source_id] = {**row, "source_id": source_id}
            gone.discard(source_id)
    if gone:
        db.execute(_delete(IllRecord).where(
            IllRecord.connector_instance_id == harvest.connector_instance_id, IllRecord.source_id.in_(gone)))
    ill_shared.keep(db, harvest.organization_id, harvest.connector_instance_id, harvest.generation, list(rows.values()))
    harvest.read += len(found) + unread
    harvest.left_out += unread
    harvest.busy_until = library_time.now() + LEASE


def repository(config: dict) -> catalog_source.Repository:
    return catalog_source.Repository(
        config["harvest_url"], user=config.get("harvest_user") or None, password=config.get("harvest_password") or None)


def _oai(db: Session, harvest: IllHarvest, config: dict, until: float) -> bool:
    """Read pages of a server's list until there are no more, or no time."""
    source = repository(config)
    if harvest.status == "running" and harvest.token:
        page = source.next(harvest.token)
    else:
        who = source.identify()
        now = library_time.now()
        full = (not who.deletes or harvest.since is None or harvest.full_at is None
                or harvest.full_at < now - WHOLE_EVERY)
        _begin(harvest, full=full)
        # By its own clock, and before anything is read: what changes
        # meanwhile is read again next time.
        harvest.began = who.now
        db.commit()
        page = source.first(source.marc(), since=None if full else harvest.since, by_second=who.by_second,
                            part=config.get("harvest_set") or None)
    while True:
        if page.token and page.token == harvest.token:
            raise SourceError("It kept sending the same part of its list")
        harvest.token = page.token
        _save(db, harvest, config, [(r.identifier, r.record) for r in page.records], page.unread)
        if page.token is None:
            return True
        if time.monotonic() >= until:
            return False
        page = source.next(page.token)


def _files(harvest: IllHarvest, db: Session):
    return db.query(IllHarvestFile).filter(
        IllHarvestFile.connector_instance_id == harvest.connector_instance_id,
    ).order_by(IllHarvestFile.created_at, IllHarvestFile.file_id)


def _file(db: Session, harvest: IllHarvest, config: dict, until: float) -> bool:
    """Read a file until there is no more of it, or no time."""
    file = _files(harvest, db).first()
    if file is None:
        if how(config) == UPLOAD:
            harvest.status, harvest.next_at = "done", None
            return False
        _begin(harvest, full=True)
        db.commit()
        user = config.get("harvest_user")
        data = catalog_source.fetch(config["harvest_url"].strip(), (user, config.get("harvest_password") or "") if user else None)
        file = IllHarvestFile(
            organization_id=harvest.organization_id, connector_instance_id=harvest.connector_instance_id,
            name=config["harvest_url"][:255], whole=True, data=data)
        db.add(file)
        db.flush()
    elif harvest.status != "running" or not file.position:
        _begin(harvest, full=file.whole)
    db.commit()

    some: list[tuple[str, Record | None]] = []
    unread = 0

    def save() -> None:
        nonlocal unread
        file.position += len(some) + unread
        _save(db, harvest, config, some, unread)
        some.clear()
        unread = 0

    for record in catalog_source.records_in(file.data, file.position):
        if record is None:
            unread += 1
        else:
            some.append((_called(record, config), record))
        if len(some) + unread >= BATCH:
            save()
            if time.monotonic() >= until:
                return False
    save()
    db.delete(file)
    db.flush()
    return True


def _called(record: Record, config: dict) -> str:
    """What a record in a file is called: by its catalog, or by what it says."""
    if config.get("copies") == "koha":
        # Koha's own number, where 001 may be whoever's it got the record from.
        for f in record.get_fields("999"):
            for value in f.get_subfields("c"):
                return f"biblio:{value.strip()}"
    number, whose = marc_crosswalk.control_number(record)
    if number:
        return f"{whose}:{number}" if whose else number
    return "~" + hashlib.sha256(record.as_json().encode()).hexdigest()


# ---------------------------------------------------------------------------
# Whether connections work
# ---------------------------------------------------------------------------

def _try_some(db: Session) -> int:
    """Try some of the connections that haven't been for a day."""
    old = library_time.now() - TRY_EVERY
    due = (
        library_systems(db)
        .outerjoin(IllHarvest, IllHarvest.connector_instance_id == ConnectorInstance.connector_instance_id)
        .filter(or_(IllHarvest.checked_at.is_(None), IllHarvest.checked_at < old))
        .order_by(IllHarvest.checked_at.asc().nulls_first()).limit(TRIED_AT_ONCE).all()
    )
    if not due:
        return 0
    configs = [dict(c.config or {}) for c in due]
    for connection in due:
        of(db, connection).checked_at = library_time.now()
    # They may take seconds to answer.
    db.commit()

    async def all_of_them():
        return await asyncio.gather(*(library_system.try_connection(c, harvest=False) for c in configs),
                                    return_exceptions=True)

    for connection, tried in zip(due, asyncio.run(all_of_them())):
        harvest = of(db, connection)
        if isinstance(tried, BaseException):
            logger.warning("Interlibrary loan: trying %s failed", connection.connector_instance_id, exc_info=tried)
            tried = {"ok": False, "message": "Something went wrong trying it"}
        cards = tried.get("cards") or {"ok": True}
        harvest.works = bool(tried["ok"] and cards["ok"])
        harvest.check_message = (tried["message"] if not tried["ok"] else cards.get("message") if not cards["ok"] else None)
    db.commit()
    return len(due)


def try_source(config: dict) -> dict | None:
    """Whether a catalog can be copied, and in words for staff what was found
    or went wrong; None if it isn't to be, or a file is to be uploaded."""
    kind = how(config)
    if kind not in (OAI, URL):
        return None
    try:
        if kind == OAI:
            source = repository(config)
            who = source.identify()
            page = source.first(source.marc(), part=config.get("harvest_set") or None)
            records = [r.record for r in page.records if r.record is not None]
            # It may start with those that have gone.
            if not records and not (page.token and page.records):
                return {"ok": False, "message": "It answered, but sent no records. Check the set."}
            said = "Its catalog can be copied." if page.total is None else f"Its catalog can be copied: {page.total:,} records."
            if not who.deletes:
                said += " It doesn't say when records are deleted, so all of it will be copied every night."
        else:
            user = config.get("harvest_user")
            data = catalog_source.get(
                config["harvest_url"].strip(), None, (user, config.get("harvest_password") or "") if user else None,
                most=catalog_source.MOST_FILE_BYTES, enough=catalog_source.MOST_PAGE_BYTES)
            records = [r for r in _first_few(data) if r is not None]
            if not records:
                return {"ok": False, "message": "There is a file there, but its records can't be read."}
            said = "Its catalog can be copied."
    except SourceError as error:
        return {"ok": False, "message": str(error)}
    if (config.get("copies") or "marc") != "none" and records and not any(
            library_system.copies_of(r, None, config) for r in records):
        said += (" But its records don't say what copies there are. That does for a catalog that is one library's alone; "
                 "titles in a shared one wouldn't be found.")
    return {"ok": True, "message": said}


def _first_few(data: bytes) -> list[Record | None]:
    out = []
    for record in catalog_source.records_in(data):
        out.append(record)
        if len(out) >= 50:
            break
    return out

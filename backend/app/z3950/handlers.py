"""Z39.50 sessions: what one connection has asked and found.

A connection begins with Init. A search names one database: the public
catalog of one library, by its portal slug, behind the same gate as the
public catalog and SRU (discovery_service.get_library_catalog_org), so
it finds only what is public. Its type-1 (RPN) query with Bib-1
attributes runs as SRU runs CQL (services/library_sru.py). What it finds
is kept as a named result set, up to ``MAX_KEPT`` records of it, and up
to ``MAX_RESULT_SETS`` sets a connection; a search finding no more than
its small-set bound sends those records with its answer. Present sends
records from a result set: MARC 21 (the default), MARCXML or SUTRS, made
as SRU and OAI-PMH make them, up to ``MAX_PRESENT`` at a time.

Anything that can't be done is a Bib-1 diagnostic in the answer; anything
before Init, or that isn't Z39.50, closes the connection.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import BibRecord
from app.z3950 import protocol
from app.z3950.protocol import Diagnostic

logger = logging.getLogger(__name__)

MAX_KEPT = 10_000
MAX_RESULT_SETS = 10
MAX_PRESENT = 100
MESSAGE_SIZE = 1024 * 1024


@dataclass
class ResultSet:
    org_id: UUID
    database: str
    ids: list[UUID]
    count: int


class Connection:
    """One client's session."""

    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]]):
        self.sessions = sessions
        self.inited = False
        self.result_sets: OrderedDict[str, ResultSet] = OrderedDict()

    def handle(self, request) -> tuple[bytes, bool]:
        """The answer to ``request``, and whether to close after it."""
        if isinstance(request, protocol.Init):
            self.inited = True
            return protocol.init_response(request, accepted=True, message_size=MESSAGE_SIZE,
                                          record_size=MESSAGE_SIZE), False
        if isinstance(request, protocol.Close):
            return protocol.close(request.reference_id, protocol.FINISHED), True
        if not self.inited:
            return protocol.close(None, protocol.PROTOCOL_ERROR, "Init first"), True
        if isinstance(request, protocol.Search):
            return self.search(request), False
        if isinstance(request, protocol.Present):
            return self.present(request), False
        return protocol.close(None, protocol.PROTOCOL_ERROR, "Not supported"), True

    # -- Search ---------------------------------------------------------------

    def _library(self, db: Session, databases: list[str]):
        from app.services.discovery_service import get_library_catalog_org

        if len(databases) != 1:
            raise Diagnostic(111, "Search one database at a time")
        org = get_library_catalog_org(db, databases[0])
        if org is None:
            raise Diagnostic(235, databases[0])
        return org

    def search(self, request: protocol.Search) -> bytes:
        from app.services import library_sru

        try:
            if request.query_type not in (1, 101) or request.query is None:
                raise Diagnostic(107, str(request.query_type))
            if request.syntax is not None and request.syntax not in protocol.SYNTAXES:
                raise Diagnostic(239, request.syntax)
            if not request.replace and request.result_set in self.result_sets:
                raise Diagnostic(21, request.result_set)
            tree = protocol.bib1_to_cql(request.query)
            with self.sessions() as db:
                org = self._library(db, request.databases)
                found = db.query(BibRecord.bib_record_id).filter(
                    BibRecord.organization_id == org.organization_id,
                    BibRecord.suppressed == False,  # noqa: E712
                    library_sru.condition(tree),
                )
                count = found.count()
                ids = [row[0] for row in found.order_by(func.lower(BibRecord.title), BibRecord.bib_record_id)
                       .limit(MAX_KEPT)]
                result = ResultSet(org.organization_id, request.databases[0], ids, count)
                self.result_sets[request.result_set] = result
                self.result_sets.move_to_end(request.result_set)
                while len(self.result_sets) > MAX_RESULT_SETS:
                    self.result_sets.popitem(last=False)
                records = []
                if 0 < count <= request.small_set_upper_bound:
                    records = self._records(db, result, 1, min(count, MAX_PRESENT), request.syntax)
            return protocol.search_response(request, count=count, records=records, database=result.database)
        except library_sru.SRUError as error:
            # The query became one SRU can't run: say so as Bib-1 would.
            number = {16: 114, 19: 117, 36: 108, 27: 108}.get(error.number, 108)
            return protocol.search_response(request, count=0, diagnostic=Diagnostic(number, error.details))
        except Diagnostic as diagnostic:
            return protocol.search_response(request, count=0, diagnostic=diagnostic)

    # -- Present --------------------------------------------------------------

    def present(self, request: protocol.Present) -> bytes:
        result = self.result_sets.get(request.result_set)
        try:
            if result is None:
                raise Diagnostic(30, request.result_set)
            if request.syntax is not None and request.syntax not in protocol.SYNTAXES:
                raise Diagnostic(239, request.syntax)
            if request.start < 1 or request.start > min(result.count, len(result.ids)) or request.count < 0:
                raise Diagnostic(13, str(request.start))
            count = min(request.count, MAX_PRESENT, len(result.ids) - request.start + 1)
            with self.sessions() as db:
                records = self._records(db, result, request.start, count, request.syntax)
        except Diagnostic as diagnostic:
            return protocol.present_response(request, diagnostic=diagnostic)
        following = request.start + count
        # The next record that can be presented: one of those kept, of at
        # most MAX_KEPT, however many were found.
        kept = min(result.count, len(result.ids))
        return protocol.present_response(
            request, records=records, database=result.database,
            next_position=following if following <= kept else 0,
        )

    # -- Records --------------------------------------------------------------

    def _records(self, db: Session, result: ResultSet, start: int, count: int, syntax: str | None) -> list:
        from pymarc.marcxml import record_to_xml

        from app.services import library_oai
        from app.services.library_locations import location_paths
        from app.services.library_settings import marc_org_code

        syntax = syntax or protocol.USMARC
        ids = result.ids[start - 1:start - 1 + count]
        loaded = library_oai.load_public(db, result.org_id, ids)
        paths = location_paths(db, result.org_id)
        org_code = marc_org_code(db, result.org_id)
        out = []
        for record_id in ids:
            record = loaded.get(record_id)
            if record is None:
                # Hidden or deleted since the search: say so for that record.
                continue
            marc = library_oai.public_marc(db, record, paths, org_code)
            if syntax == protocol.MARCXML:
                data = record_to_xml(marc, namespace=True)
            elif syntax == protocol.SUTRS:
                data = str(marc).encode("utf-8")
            else:
                # UTF-8, as leader position 9 says.
                marc.leader = marc.leader[:9] + "a" + marc.leader[10:]
                data = marc.as_marc()
            out.append((syntax, protocol.SYNTAXES[syntax], data))
        return out

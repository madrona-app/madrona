"""A library's catalog on OAI-PMH, for tests: a small web server with a few
MARC records, that lists them as a library system would, and can be made to
misbehave as some do."""
from __future__ import annotations

import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape

from pymarc.marcxml import record_to_xml

MARC = "http://www.loc.gov/MARC21/slim"


class Catalog:
    """``records`` are MARC records by identifier; None for one deleted.

    deletes   what it says of deleted records
    size      how many it lists at once
    formats   what it sends: (prefix, namespace)
    seconds   whether it knows when things change to the second
    changed   identifier -> when it last changed, for those that have
    answers   (status, headers, body) to answer with instead, one each time
    password  it wants this (user, password)
    lost      it loses its place
    """

    def __init__(self, records=None, *, deletes="persistent", size=2, formats=(("oai_dc", "x"), ("marcxml", MARC)),
                 seconds=True, password=None):
        self.records = dict(records or {})
        self.deletes, self.size, self.formats, self.seconds, self.password = deletes, size, formats, seconds, password
        self.changed: dict[str, str] = {}
        self.answers: list = []
        self.asked: list[dict] = []
        self.auths: list = []
        self.lost = False
        self.now = "2026-12-01T06:00:00Z"

    def _record(self, key):
        record = self.records[key]
        if record is None:
            return f'<record><header status="deleted"><identifier>{escape(key)}</identifier></header></record>'
        body = record if isinstance(record, str) else record_to_xml(record, namespace=True).decode()
        return f"<record><header><identifier>{escape(key)}</identifier></header><metadata>{body}</metadata></record>"

    def answer(self, asked: dict) -> str:
        verb = asked.get("verb")
        if verb == "Identify":
            granularity = "YYYY-MM-DDThh:mm:ssZ" if self.seconds else "YYYY-MM-DD"
            inside = (f"<Identify><repositoryName>Test library</repositoryName><deletedRecord>{self.deletes}</deletedRecord>"
                      f"<granularity>{granularity}</granularity></Identify>")
        elif verb == "ListMetadataFormats":
            inside = "<ListMetadataFormats>" + "".join(
                f"<metadataFormat><metadataPrefix>{p}</metadataPrefix><metadataNamespace>{n}</metadataNamespace></metadataFormat>"
                for p, n in self.formats) + "</ListMetadataFormats>"
        else:
            start, since = 0, asked.get("from", "")
            if "resumptionToken" in asked:
                if self.lost:
                    return self._page('<error code="badResumptionToken">What?</error>')
                at, since = asked["resumptionToken"].split("|")
                start = int(at)
            keys = [k for k in self.records if not since or self.changed.get(k, "") >= since]
            some = keys[start:start + self.size]
            if not some:
                return self._page('<error code="noRecordsMatch">None</error>')
            end = start + self.size
            token = f"{end}|{since}" if end < len(keys) else ""
            inside = ("<ListRecords>" + "".join(self._record(k) for k in some)
                      + f'<resumptionToken completeListSize="{len(keys)}">{token}</resumptionToken></ListRecords>')
        return self._page(inside)

    def _page(self, inside):
        return ('<?xml version="1.0"?><OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">'
                f"<responseDate>{self.now}</responseDate>{inside}</OAI-PMH>")


@contextmanager
def listing(*catalogs):
    """Each catalog on a port of its own: ``catalog.url``."""
    servers = []
    for catalog in catalogs:
        class Handler(BaseHTTPRequestHandler):
            mine = catalog

            def do_GET(self):  # noqa: N802
                self.mine.asked.append({k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()})
                self.mine.auths.append(self.headers.get("Authorization"))
                if self.mine.answers:
                    status, headers, body = self.mine.answers.pop(0)
                elif self.mine.password and not self.headers.get("Authorization"):
                    status, headers, body = 401, {}, "No"
                else:
                    status, headers, body = 200, {"Content-Type": "text/xml"}, self.mine.answer(self.mine.asked[-1])
                body = body.encode() if isinstance(body, str) else body
                self.send_response(status)
                for k, v in {**headers, "Content-Length": str(len(body))}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        catalog.url = f"http://127.0.0.1:{server.server_port}/oai"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
    try:
        yield
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()

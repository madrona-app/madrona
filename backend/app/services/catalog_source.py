"""Reading a whole library catalog: over OAI-PMH, or from a file of MARC records.

``Repository`` is another library system's OAI-PMH 2.0 server (the other side
of services/library_oai.py): who it is, and its records a page at a time, as
MARC 21. ``records_in`` reads a file, of any size: MARC 21 or MARCXML, by
itself, gzipped or in a zip. ``fetch`` gets one from the web.

What goes wrong is a ``SourceError``, whose message can be shown to staff.

Where it may read from: public addresses only, as for the rest of what a
library system's connection reaches (z3950/client.py), and no password is sent
to anywhere but the address it was given for.
"""

from __future__ import annotations

import gzip
import io
import re
import time
import unicodedata
import warnings
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterator
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import Element

import requests
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from pymarc import Field, Indicators, Leader, Record, Subfield

from app.services import marc_crosswalk
from app.services.url_guard import UnsafeURLError, validate_public_url
from app.z3950.client import private_addresses_allowed

MARC = "http://www.loc.gov/MARC21/slim"
USER_AGENT = "Madrona interlibrary loan"

# How long a server has to answer: to let us in, and then to say something.
SECONDS = (10, 90)
MOST_PAGE_BYTES = 64 * 1024 * 1024
MOST_FILE_BYTES = 300 * 1024 * 1024
MOST_REDIRECTS = 5
# A server that says to wait is waited for, this long and this many times.
MOST_WAIT, MOST_WAITS = 60, 3


class SourceError(Exception):
    """What went wrong, in words for staff."""


# ---------------------------------------------------------------------------
# The web
# ---------------------------------------------------------------------------

def _open(url: str, params: dict | None, auth: tuple[str, str] | None) -> requests.Response:
    start = urlsplit(url)
    for _ in range(MOST_REDIRECTS + 1):
        if not private_addresses_allowed():
            validate_public_url(url)
        here = urlsplit(url)
        same = (here.scheme, here.hostname, here.port) == (start.scheme, start.hostname, start.port)
        answer = requests.get(url, params=params, auth=auth if same else None, timeout=SECONDS, allow_redirects=False,
                              stream=True, headers={"User-Agent": USER_AGENT})
        to = answer.headers.get("Location")
        if not answer.is_redirect or not to:
            return answer
        answer.close()
        # The address it redirects to has what was asked in it already.
        url, params = urljoin(answer.url, to), None
    raise SourceError("It kept sending us somewhere else")


def get(url: str, params: dict | None = None, auth: tuple[str, str] | None = None, *, most: int,
        enough: int | None = None) -> bytes:
    """What is at an address; or its first bytes, once there are ``enough``."""
    for tried in range(MOST_WAITS + 1):
        try:
            with _open(url, params, auth) as answer:
                if answer.status_code == 503 and tried < MOST_WAITS:
                    wait = _seconds(answer.headers.get("Retry-After"))
                    if wait <= MOST_WAIT:
                        time.sleep(wait)
                        continue
                if answer.status_code in (401, 403):
                    raise SourceError(f"It wouldn't let us in (it said {answer.status_code})")
                if answer.status_code == 404:
                    raise SourceError("There is nothing at that address (it said 404)")
                if not 200 <= answer.status_code < 300:
                    raise SourceError(f"It had a problem (it said {answer.status_code})")
                parts, size = [], 0
                for chunk in answer.iter_content(1 << 16):
                    parts.append(chunk)
                    size += len(chunk)
                    if enough is not None and size >= enough:
                        break
                    if size > most:
                        raise SourceError(f"It sent more than {most // (1024 * 1024)} MB")
                return b"".join(parts)
        except UnsafeURLError as error:
            if "resolve host" in str(error):
                raise SourceError("Its address wasn't found") from error
            raise SourceError("Its address isn't one on the internet") from error
        except requests.Timeout as error:
            raise SourceError("It took too long to answer") from error
        except requests.exceptions.SSLError as error:
            raise SourceError("It didn't make a secure connection") from error
        except (requests.RequestException, ValueError) as error:
            raise SourceError("It couldn't be reached") from error
    raise SourceError("It asked us to wait too many times")


def _seconds(value: str | None) -> int:
    return max(int(value), 1) if value and value.strip().isdigit() else 10


def fetch(url: str, auth: tuple[str, str] | None = None) -> bytes:
    """The file at an address."""
    return get(url, None, auth, most=MOST_FILE_BYTES)


# ---------------------------------------------------------------------------
# MARC
# ---------------------------------------------------------------------------

# What XML can't have in it, and catalogs' does.
_NOT_XML = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _name(element: Element) -> str:
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""


def _text(element: Element) -> str:
    return unicodedata.normalize("NFC", element.text or "")


def record_of(element: Element) -> Record | None:
    """A MARCXML record; None if it isn't one."""
    record = Record(force_utf8=True)
    try:
        for part in element:
            kind, tag = _name(part), (part.get("tag") or "").strip()
            if kind == "leader":
                # 24 characters, whatever was sent.
                record.leader = Leader(f"{(part.text or '')[:24]:<24}")
            elif kind == "controlfield" and tag:
                record.add_field(Field(tag=tag, data=_text(part)))
            elif kind == "datafield" and tag:
                record.add_field(Field(
                    tag=tag, indicators=Indicators(part.get("ind1") or " ", part.get("ind2") or " "),
                    subfields=[Subfield((s.get("code") or "").strip() or " ", _text(s)) for s in part
                               if _name(s) == "subfield"]))
    except Exception:  # noqa: BLE001 - whatever is wrong with it, it can't be used
        return None
    return record if record.fields else None


def unpacked(data: bytes) -> bytes:
    """A file's records, if it was gzipped or in a zip."""
    try:
        if data[:2] == b"\x1f\x8b":
            with gzip.open(io.BytesIO(data)) as packed:
                out = packed.read(MOST_FILE_BYTES + 1)
        elif data[:4] == b"PK\x03\x04":
            with zipfile.ZipFile(io.BytesIO(data)) as packed:
                inside = [i for i in packed.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
                if len(inside) != 1:
                    raise SourceError("A zip has to have one file in it, of MARC records")
                with packed.open(inside[0]) as f:
                    out = f.read(MOST_FILE_BYTES + 1)
        else:
            return data
    except (OSError, EOFError, zlib.error, zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        raise SourceError("The file couldn't be unpacked") from error
    if len(out) > MOST_FILE_BYTES:
        raise SourceError(f"The file has more than {MOST_FILE_BYTES // (1024 * 1024)} MB in it")
    return out


def records_in(data: bytes, skip: int = 0) -> Iterator[Record | None]:
    """Each record in a file, after the first ``skip``; None for one that can't
    be read."""
    data = unpacked(data)
    if data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"<":
        yield from _in_xml(data, skip)
    else:
        yield from _in_marc(data, skip)


def _in_xml(data: bytes, skip: int) -> Iterator[Record | None]:
    seen = 0
    try:
        for _, element in ElementTree.iterparse(io.BytesIO(_NOT_XML.sub(b"", data)), events=("end",)):
            if _name(element) != "record":
                continue
            seen += 1
            if seen > skip:
                yield record_of(element)
            element.clear()
    except (ElementTree.ParseError, DefusedXmlException, ValueError) as error:
        raise SourceError(f"The file isn't MARCXML, or is damaged after {seen:,} records") from error
    if not seen:
        raise SourceError("There are no MARC records in the file")


def _in_marc(data: bytes, skip: int) -> Iterator[Record | None]:
    """Between one record's end and the next: what a record says its length is
    isn't always so."""
    start, seen = 0, 0
    while start < len(data):
        end = data.find(b"\x1d", start)
        end = len(data) if end < 0 else end + 1
        chunk = data[start:end].lstrip(b"\r\n\t \x1a\x00")
        start = end
        if not chunk:
            continue
        if not seen and not chunk[:5].isdigit():
            raise SourceError("The file isn't MARC records")
        seen += 1
        if seen > skip:
            yield _record(chunk)
    if not seen:
        raise SourceError("The file is empty")


def _record(chunk: bytes) -> Record | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            record = Record(chunk, to_unicode=True, force_utf8=False, utf8_handling="replace")
        return marc_crosswalk._normalized(record) if record.fields else None
    except Exception:  # noqa: BLE001 - whatever is wrong with it, it can't be used
        return None


# ---------------------------------------------------------------------------
# OAI-PMH
# ---------------------------------------------------------------------------

class LostPlace(SourceError):
    """It doesn't know where in its list we had got to."""


@dataclass
class Identity:
    name: str
    # Whether it says when a record is deleted.
    deletes: bool
    # Whether it knows when things change to the second, or only the day.
    by_second: bool
    # What time it is there.
    now: datetime


@dataclass
class Harvested:
    identifier: str
    # None: it was deleted.
    record: Record | None


@dataclass
class Page:
    records: list[Harvested]
    # How to ask for the next page. None: this is the last.
    token: str | None
    # How many records there are in all, if it says.
    total: int | None
    # How many couldn't be read.
    unread: int = 0


class Repository:
    def __init__(self, url: str, *, user: str | None = None, password: str | None = None):
        self.url = url.strip()
        self.auth = (user, password or "") if user else None

    def _ask(self, **params) -> tuple[Element, datetime]:
        data = get(self.url, params, self.auth, most=MOST_PAGE_BYTES)
        try:
            root = ElementTree.fromstring(_NOT_XML.sub(b"", data))
        except (ElementTree.ParseError, DefusedXmlException, ValueError) as error:
            raise SourceError("What answered isn't an OAI-PMH server. Check the address") from error
        if _name(root) != "OAI-PMH":
            raise SourceError("What answered isn't an OAI-PMH server. Check the address")
        for part in root:
            if _name(part) == "error":
                code, said = part.get("code") or "", " ".join((part.text or "").split())[:200]
                if code == "noRecordsMatch":
                    continue
                if code == "badResumptionToken":
                    raise LostPlace("It lost our place in its list")
                if code == "cannotDisseminateFormat":
                    raise SourceError("It doesn't send MARC records")
                raise SourceError(f"It said: {said or code}")
        return root, _moment(_child_text(root, "responseDate")) or datetime.now(timezone.utc)

    def identify(self) -> Identity:
        root, now = self._ask(verb="Identify")
        who = _child(root, "Identify")
        if who is None:
            raise SourceError("It didn't say what it is")
        return Identity(
            name=_child_text(who, "repositoryName")[:200],
            # "transient" may forget them again, so isn't enough.
            deletes=_child_text(who, "deletedRecord") == "persistent",
            by_second="hh" in _child_text(who, "granularity"), now=now)

    def marc(self) -> str:
        """What it calls MARC 21."""
        root, _ = self._ask(verb="ListMetadataFormats")
        formats = [(_child_text(f, "metadataPrefix"), _child_text(f, "metadataNamespace"))
                   for f in root.iter() if _name(f) == "metadataFormat"]
        found = [prefix for prefix, namespace in formats if prefix and namespace.rstrip("/") == MARC]
        for name in ("marcxml", "marc21"):
            if name in found or (not found and name in (p for p, _ in formats)):
                return name
        if not found:
            raise SourceError("It doesn't send MARC records")
        return found[0]

    def first(self, prefix: str, *, since: datetime | None = None, by_second: bool = True, part: str | None = None) -> Page:
        """Its records, or those changed ``since``, in one of its sets or all."""
        asked = {"verb": "ListRecords", "metadataPrefix": prefix}
        if since is not None:
            asked["from"] = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ" if by_second else "%Y-%m-%d")
        if part:
            asked["set"] = part
        return self._page(asked)

    def next(self, token: str) -> Page:
        return self._page({"verb": "ListRecords", "resumptionToken": token})

    def _page(self, asked: dict) -> Page:
        root, _ = self._ask(**asked)
        listed = _child(root, "ListRecords")
        page = Page([], None, None)
        for part in listed if listed is not None else ():
            kind = _name(part)
            if kind == "record":
                header = _child(part, "header")
                identifier = _child_text(header, "identifier") if header is not None else ""
                if not identifier:
                    continue
                if header.get("status") == "deleted":
                    page.records.append(Harvested(identifier, None))
                    continue
                found = next((e for e in part.iter() if e is not part and _name(e) == "record"), None)
                record = record_of(found) if found is not None else None
                if record is None:
                    page.unread += 1
                else:
                    page.records.append(Harvested(identifier, record))
            elif kind == "resumptionToken":
                page.token = (part.text or "").strip() or None
                size = part.get("completeListSize") or ""
                page.total = int(size) if size.isdigit() else None
        return page


def _child(element: Element, name: str) -> Element | None:
    return next((e for e in element if _name(e) == name), None)


def _child_text(element: Element, name: str) -> str:
    found = _child(element, name)
    return (found.text or "").strip() if found is not None else ""


def _moment(text: str) -> datetime | None:
    try:
        made = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return made if made.tzinfo else made.replace(tzinfo=timezone.utc)

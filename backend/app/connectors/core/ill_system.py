"""Bridge's Interlibrary loan system type: another system that loans are
passed to, or come from, for libraries outside the group.

A library outside the group (models/ill.py IllLibrary.outside) is reached
through one of these; ``kind`` is how:

  iso18626  the system speaks ISO 18626, the standard for this: requests go
            both ways, and each side hears what the other does
            (services/iso18626.py)
  illiad    ILLiad: what is to be borrowed becomes a transaction there, and
            how that is getting on is shown here
  openurl   anything that takes an OpenURL, such as WorldShare or Tipasa's
            request form: a link opens it, filled in
"""

from __future__ import annotations

import re
from typing import Any, Iterable
from urllib.parse import urlencode, urlsplit

import jsonschema

from app.connectors.base import BaseSourceConnector
from app.connectors.core.library_system import CATEGORY, LibrarySystemError
from app.services.iso18626 import symbol_parts

ILL_SYSTEM_KEY = "ill-system"
ISO18626, ILLIAD, OPENURL = "iso18626", "illiad", "openurl"
KINDS = {ISO18626: "ISO 18626", ILLIAD: "ILLiad", OPENURL: "A link (OpenURL)"}

_TEXT = {"type": ["string", "null"], "maxLength": 255}

# The connector definition. The data migration that registers it carries a
# frozen copy; tests/test_ill_outside.py checks the two agree.
CONFIG_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "url": {"type": "string", "minLength": 1, "maxLength": 1000},
        "symbol": {"type": ["string", "null"], "maxLength": 100},
        "user": _TEXT,
        "password": _TEXT,
        "api_key": _TEXT,
    },
    "required": ["kind", "url"],
    "additionalProperties": False,
}

DEFINITION: dict[str, Any] = {
    "key": ILL_SYSTEM_KEY,
    "display_name": "Interlibrary loan system",
    "direction": "source",
    "implementation_key": "app.connectors.core.ill_system:IllSystemConnector",
    "source_type": "ill_system",
    "version": "1.0.0",
    "category": CATEGORY,
    "capabilities": {"requests": True, "incremental": False, "full_refresh": False},
    "config_schema": CONFIG_SCHEMA,
    "default_config": {"kind": ISO18626},
}

# A saved password is for the server it was given for: what each is kept in,
# and what says which server that is.
PASSWORDS = {"password": ("url",), "api_key": ("url",)}


class IllSystemError(LibrarySystemError):
    """A connection's settings aren't right; the message is for staff."""


_SYMBOL = re.compile(r"[^\s:]{1,20}:\S(?:.*\S)?")


def is_symbol(text: str) -> bool:
    """Whether it names a library: ISIL:US-MB."""
    return _SYMBOL.fullmatch(text.strip()) is not None and all(symbol_parts(text))


def check_config(config: dict[str, Any]) -> None:
    """IllSystemError if a connection can't be made from ``config``."""
    for error in jsonschema.Draft7Validator(CONFIG_SCHEMA).iter_errors(config):
        where = str(error.path[0]) if error.path else ""
        if error.validator == "required" or where in ("kind", "url"):
            raise IllSystemError("Say what kind of system it is, and give its address")
        raise IllSystemError(f"The connection's settings aren't right: {error.message}")
    try:
        parts = urlsplit(config["url"].strip())
        right = parts.scheme in ("http", "https") and parts.hostname and not parts.username and not parts.fragment
        # Raises ValueError if it isn't a number.
        parts.port  # noqa: B018
    except ValueError:
        right = False
    if not right or re.search(r"\s", config["url"].strip()):
        raise IllSystemError("Give the system's whole address, starting https://")
    if config["kind"] == ISO18626:
        if not (config.get("symbol") or "").strip():
            raise IllSystemError("Give the symbol the system knows your group by, such as ISIL:US-MB")
        if not is_symbol(config["symbol"]):
            raise IllSystemError("Give a symbol's type and value with a colon between, such as ISIL:US-MB")
    if config["kind"] == ILLIAD:
        for key, what in (("api_key", "the API key"), ("user", "the ILLiad user to make requests as")):
            if not (config.get(key) or "").strip():
                raise IllSystemError(f"Give {what}")


def illiad_address(config: dict[str, Any], path: str) -> str:
    """An address in ILLiad's web platform, wherever in it staff copied from."""
    base = config["url"].strip().split("?")[0].rstrip("/")
    found = re.match(r"(.*?/ILLiadWebPlatform)(?:/|$)", base, re.IGNORECASE)
    return f"{found.group(1) if found else base + '/ILLiadWebPlatform'}/{path}"


def open_url(config: dict[str, Any], wanted: dict[str, Any]) -> str:
    """Where a request form is, filled in with what is wanted. Nothing in it
    says who it is for."""
    isbns = wanted.get("isbns") or []
    given = [
        ("url_ver", "Z39.88-2004"), ("ctx_ver", "Z39.88-2004"), ("rft_val_fmt", "info:ofi/fmt:kev:mtx:book"),
        ("rft.genre", "book"), ("rft.btitle", wanted.get("title")), ("rft.title", wanted.get("title")),
        ("rft.au", wanted.get("author")), ("rft.isbn", isbns[0] if isbns else None), ("rft.pub", wanted.get("publisher")),
        ("rft.date", wanted.get("year")), ("rft.edition", wanted.get("edition")),
        ("rft_id", f"info:oclcnum/{wanted['oclc']}" if wanted.get("oclc") else None),
        ("rft_id", f"info:lccn/{wanted['lccn']}" if wanted.get("lccn") else None),
    ]
    base = config["url"].strip()
    return base + ("&" if "?" in base else "?") + urlencode([(k, v) for k, v in given if v])


class IllSystemConnector(BaseSourceConnector):
    """The type, for Bridge. Loans are passed to it one at a time, as they are
    made; pipelines have nothing to do with it."""

    direction = "source"

    def validate_config(self) -> None:
        check_config(self.config)

    def extract(self, cursor: dict[str, Any] | None = None, limit: int | None = None) -> Iterable[dict[str, Any]]:
        raise NotImplementedError("An interlibrary loan system is for passing loans to, not run in a pipeline")

    def normalize(self, record: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError("An interlibrary loan system is for passing loans to, not run in a pipeline")

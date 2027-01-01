#!/usr/bin/env python3
"""List every address the server answers and what it replies, for the frontend's tests to check.

    cd backend
    python scripts/dump_api_routes.py

writes two files in frontend/src/test/server:

- api-routes.txt: one method and address per line, and "token" where the
  request needs the CSRF token.
- api-replies.txt: the fields of each reply. "Name: field type, ..." for a
  kind of record, then "METHOD address = Name" for what each address sends.
  "?" marks a field that can be empty, "[]" a list, and "..." a record that
  may hold more fields than are named.

The app's own calls are checked against them (serverCalls.test.ts there), and
tests/test_api_routes_list.py fails when either is out of date.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_FOLDER = Path(__file__).resolve().parents[2] / "frontend" / "src" / "test" / "server"
LIST = _FOLDER / "api-routes.txt"
REPLIES = _FOLDER / "api-replies.txt"


def lines() -> list[str]:
    from app.asgi import _fastapi_app
    from app.fastapi_app.middleware.csrf import needs_token

    out = []
    for path, operations in _fastapi_app.openapi()["paths"].items():
        for method in operations:
            method = method.upper()
            # A parameter as a request would carry it: the rules go by the address.
            token = needs_token(method, re.sub(r"\{[^}]+\}", "x", path))
            out.append(f"{method} {path}{' token' if token else ''}")
    return sorted(out, key=lambda line: line.split(" ")[1::-1])


def reply_lines() -> list[str]:
    from app.asgi import _fastapi_app

    api = _fastapi_app.openapi()
    models = api["components"]["schemas"]
    used: dict[str, str] = {}

    def kind(schema: dict | None) -> str:
        """One word for a type: string, number, boolean, object, any, a record's name; [] and ? after it."""
        if not schema:
            return "any"
        if "$ref" in schema:
            name = schema["$ref"].split("/")[-1]
            return describe(name)
        if len(schema.get("allOf", ())) == 1:
            return kind(schema["allOf"][0])
        if "anyOf" in schema:
            rest = [s for s in schema["anyOf"] if s.get("type") != "null"]
            one = kind(rest[0]) if len(rest) == 1 else "any"
            return one + ("?" if len(rest) < len(schema["anyOf"]) and not one.endswith("?") else "")
        t = schema.get("type")
        if t == "array":
            return f"{kind(schema.get('items'))}[]"
        if t == "integer":
            return "number"
        return t if t in ("string", "number", "boolean", "object") else "any"

    def describe(name: str) -> str:
        model = models[name]
        if "properties" not in model:
            return "object" if model.get("type") == "object" else kind(model)
        if name not in used:
            used[name] = ""  # a record may hold records of its own kind
            fields = [f"{field} {kind(s)}" for field, s in model["properties"].items()]
            more = ["..."] if model.get("additionalProperties") else []
            used[name] = ", ".join(fields + more)
        return name

    replies = []
    for path, operations in api["paths"].items():
        for method, operation in operations.items():
            answers = operation["responses"]
            ok = next((answers[code] for code in ("200", "201", "202") if code in answers), {})
            schema = ok.get("content", {}).get("application/json", {}).get("schema")
            if (reply := kind(schema)) != "any":
                replies.append(f"{method.upper()} {path} = {reply}")
    return [f"{name}: {fields}" for name, fields in sorted(used.items())] + sorted(
        replies, key=lambda line: line.split(" ")[1::-1])


def main() -> int:
    for file, content in ((LIST, lines()), (REPLIES, reply_lines())):
        file.write_text("\n".join(content) + "\n")
        print(f"wrote {file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

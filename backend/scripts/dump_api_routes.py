#!/usr/bin/env python3
"""List every address the server answers, for the frontend's tests to check.

    cd backend
    python scripts/dump_api_routes.py

writes frontend/src/test/server/api-routes.txt: one method and address per
line, and "token" where the request needs the CSRF token. The app's own calls
are checked against it (frontend/src/test/server/serverCalls.test.ts), and
tests/test_api_routes_list.py fails when it is out of date.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

LIST = Path(__file__).resolve().parents[2] / "frontend" / "src" / "test" / "server" / "api-routes.txt"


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


def main() -> int:
    LIST.write_text("\n".join(lines()) + "\n")
    print(f"wrote {LIST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

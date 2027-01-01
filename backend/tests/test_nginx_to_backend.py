"""
nginx tells the backend what address the browser used, the same way everywhere.

It told it that a page opened over https:// was http:// on one location only,
/socket.io/. So behind a proxy serving HTTPS the backend refused every
live-update connection as coming from another site, and the only sign of it was
in the browser's console.

Invariants under test:
  * every variable in nginx.conf is passed to it by docker-compose.yml;
  * every location that goes to the backend names the browser's scheme, host
    and address the same way;
  * every address the backend answers reaches it. /mcp and /public/ did not:
    they fell through to the app, and a program got a web page;
  * the live-update origin check accepts the page's own address, http or
    https, and no other.
"""

from __future__ import annotations

import pathlib
import re

import pytest
import yaml

_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
_NGINX = _ROOT / "frontend" / "nginx.conf"


@pytest.fixture(scope="module")
def conf() -> str:
    if not _NGINX.exists():
        pytest.skip(f"{_NGINX} not found")
    return re.sub(r"^\s*#.*$", "", _NGINX.read_text(), flags=re.MULTILINE)


def test_every_variable_is_passed_by_compose(conf):
    used = set(re.findall(r"\$\{(MADRONA_[A-Z0-9_]+)\}", conf))
    assert "MADRONA_TRUSTED_PROXIES" in used
    given = yaml.safe_load((_ROOT / "docker-compose.yml").read_text())["services"]["frontend"]["environment"]
    assert used <= set(given), f"{used - set(given)} can't be set from .env"


def test_every_backend_location_names_the_browsers_address(conf):
    # A name can hold braces, as a regex's {8} does: it runs to the line's end.
    blocks = re.findall(r"^    location ([^\n]+) \{\n(.*?)^    \}", conf, re.MULTILINE | re.DOTALL)
    backend = {name: body for name, body in blocks if "$backend_upstream" in body}
    assert {"^~ /api", "^~ /c/", "/auth", "/socket.io/"} <= set(backend)
    # IIIF shares one location with the permanent addresses of records.
    assert [name for name in backend if "iiif/" in name and "object" in name], set(backend)
    assert len(backend) == conf.count("proxy_pass http://$backend_upstream")
    for name, body in backend.items():
        for header in ("X-Forwarded-Proto $client_scheme", "Host $http_host", "X-Forwarded-For $remote_addr"):
            assert f"proxy_set_header {header};" in body, (name, header)


def _location(conf: str, path: str) -> str:
    """The body of the location nginx picks: an exact one, then the longest
    prefix if it is marked ^~, then the first regex, then that prefix."""
    prefix, body, final = "", "", False
    regexes = []
    for name, block in re.findall(r"^    location ([^\n]+) \{\n(.*?)^    \}", conf, re.MULTILINE | re.DOTALL):
        kind, _, rest = name.rpartition(" ")
        rest = rest.strip('"')
        if kind == "=" and rest == path:
            return block
        if kind in ("", "^~") and not rest.startswith("@") and path.startswith(rest) and len(rest) > len(prefix):
            prefix, body, final = rest, block, kind == "^~"
        if kind in ("~", "~*") and "${" not in rest:
            regexes.append((re.compile(rest, re.IGNORECASE if kind == "~*" else 0), block))
    if final:
        return body
    return next((block for regex, block in regexes if regex.search(path)), body)


# Addresses nginx answers itself, by their start.
_NOT_PASSED_ON = (
    # For the installation's own network: health, metrics, upload callbacks.
    "/health", "/metrics", "/hooks/",
    # The app has pages of its own here.
    "/organizations/",
    # Set in the backend, but not offered.
    "/.well-known/security.txt",
)


def test_every_backend_address_reaches_it(conf):
    from app.asgi import _fastapi_app

    # Not app.routes: it leaves out what an included router holds.
    paths = {p for p in _fastapi_app.openapi()["paths"] if p != "/"} | {"/mcp", "/mcp/"}
    assert len(paths) > 1000 and "/public/v1/{org_id}/objects" in paths
    record = "11111111-2222-3333-4444-555555555555"
    lost = {
        p for p in paths
        if not p.startswith(_NOT_PASSED_ON)
        and "$backend_upstream" not in _location(conf, re.sub(r"\{[^}]+\}", record, p))
    }
    assert not lost, f"nginx.conf answers these itself: {sorted(lost)}"


@pytest.mark.parametrize("path", ["/", "/mcp-guide", "/publications", "/share/collection/abc"])
def test_the_apps_own_pages_stay_with_it(conf, path):
    assert "$backend_upstream" not in _location(conf, path)


def _allowed(origin: str, host: str, scheme: str) -> bool:
    from app.fastapi_app.websocket import _origin_allowed

    return _origin_allowed(origin, {"HTTP_HOST": host, "HTTP_X_FORWARDED_PROTO": scheme})


@pytest.mark.parametrize("scheme,host", [
    ("http", "localhost"),
    ("http", "192.168.1.20:8080"),
    ("https", "collections.example.org"),
])
def test_live_updates_accept_the_pages_own_address(scheme, host):
    assert _allowed(f"{scheme}://{host}", host, scheme)


def test_live_updates_refuse_another_site():
    assert not _allowed("https://other.example.net", "collections.example.org", "https")
    assert not _allowed("http://collections.example.org", "collections.example.org", "https")


def test_a_public_page_opens_whatever_the_backend_does(conf):
    """The backend only adds a public page's tags. Down, slow, failing, over
    its limit or with no page to add them to (503), the visitor gets the app."""
    block = _location(conf, "/c/city-museum/objects/12.jpg")
    assert "$backend_upstream" in block
    assert "proxy_intercept_errors on;" in block
    assert re.search(r"error_page 429 500 502 503 504 =200 /index\.html;", block)
    assert "404" not in block
    assert all(int(s) <= 5 for s in re.findall(r"proxy_\w+_timeout (\d+)s;", block))


def test_an_address_that_ends_like_a_file_still_reaches_the_backend(conf):
    """An object may be numbered "12.jpg". The app's own files are not there."""
    for path in ("/api/discover/city-museum/objects/12.jpg", "/c/city-museum/objects/12.jpg", "/public/v1/a.png"):
        assert "$backend_upstream" in _location(conf, path), path
    assert "$backend_upstream" not in _location(conf, "/assets/main.js")


def test_compose_tells_the_backend_where_the_apps_page_is(conf):
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text())["services"]
    assert services["backend"]["environment"]["APP_SHELL_URL"] == "${APP_SHELL_URL:-http://frontend/index.html}"
    assert set(services["frontend"]["networks"]) & set(services["backend"]["networks"])
    # Nginx answers that address from disk: passed on, it would go in circles.
    assert re.search(r"location = /index\.html \{(?:(?!proxy_pass).)*?^    \}", conf, re.DOTALL | re.MULTILINE)

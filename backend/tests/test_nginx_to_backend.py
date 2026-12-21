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
    assert {"/api", "/auth", "/socket.io/"} <= set(backend)
    # IIIF shares one location with the permanent addresses of records.
    assert [name for name in backend if "iiif/" in name and "object" in name], set(backend)
    assert len(backend) == conf.count("proxy_pass http://$backend_upstream")
    for name, body in backend.items():
        for header in ("X-Forwarded-Proto $client_scheme", "Host $http_host", "X-Forwarded-For $remote_addr"):
            assert f"proxy_set_header {header};" in body, (name, header)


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

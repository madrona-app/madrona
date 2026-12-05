# ruff: noqa: F811
"""Patrons signing in to the public catalog with an outside sign-in service
(services/library_patron_oidc.py, routers/discover_library_patron.py
/oidc/*, the library's settings, and staff unlinking on the patron).

Invariants under test, against a stand-in service that signs real ID tokens:
  * the start sends the patron to the service's authorization endpoint with
    the client id, the redirect address, a state, a nonce and a PKCE
    challenge, and sets a short-lived flow cookie;
  * the service's account says nothing of which patron it is: until a
    signed-in patron links it, signing in with it signs no one in;
  * linked, it signs that patron in; the session says it was the service,
    and signing out gives the service's sign-out address;
  * the ID token must be signed by the service's keys with an allowed
    algorithm, be for this client, from this issuer, unexpired, with the
    nonce sent; the state must match the flow cookie; anything else signs
    no one in and links nothing;
  * an account is linked to one patron, and a patron to one account;
    patrons and staff can unlink it, and staff unlinking ends the patron's
    sessions;
  * the library's settings: the secret is kept encrypted and never shown,
    the address must be https, the service can't be on without its address
    and client id, and is off unless turned on.
"""
from __future__ import annotations

import time
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services import library_patron_oidc as oidc
from app.services import library_patron_sessions as sessions
from app.services import oidc_client

# The PIN tests' library: catalog accounts on with PINs; Ada (P-1, PIN 2468)
# and Ben (P-2, no PIN) (the lib fixture, which every test here takes, hence
# F811 throughout).
from tests.test_library_patron_pins import _pin_sign_in, _session, lib  # noqa: F401

ISSUER = "https://login.example.gov/oauth2/default"
CLIENT = "madrona-library"
DOC = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/v1/authorize",
    "token_endpoint": f"{ISSUER}/v1/token",
    "jwks_uri": f"{ISSUER}/v1/keys",
    "end_session_endpoint": f"{ISSUER}/v1/logout",
}
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeService:
    """The sign-in service: its discovery document, its token endpoint (an
    ID token for ``subject``, with whatever ``claims`` change), its keys."""

    def __init__(self):
        self.subject = "person-123"
        self.claims: dict = {}
        self.nonce = None
        self.key = KEY
        self.alg = "RS256"
        self.posted: list[tuple[str, dict, tuple | None]] = []
        self.doc = dict(DOC)

    def get_json(self, url):
        assert url == f"{ISSUER}/.well-known/openid-configuration"
        return self.doc

    def post_form(self, url, data, auth):
        self.posted.append((url, data, auth))
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": CLIENT, "sub": self.subject, "nonce": self.nonce, "iat": now,
                  "exp": now + 300, **self.claims}
        key = self.key if self.alg != "HS256" else "a-shared-secret-of-enough-length-for-hs256"
        return {"id_token": jwt.encode(claims, key, algorithm=self.alg), "access_token": "x"}

    def signing_key(self, jwks_uri, token):
        assert jwks_uri == DOC["jwks_uri"]
        return KEY.public_key()


@pytest.fixture
def svc(lib, monkeypatch):
    from app.models import LibrarySettings

    fake = FakeService()
    oidc_client.forget_discovered()
    monkeypatch.setattr(oidc_client, "_http_get_json", fake.get_json)
    monkeypatch.setattr(oidc_client, "_http_post_form", fake.post_form)
    monkeypatch.setattr(oidc_client, "_signing_key", fake.signing_key)
    lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update({
        "catalog_oidc_enabled": True, "catalog_oidc_issuer": ISSUER, "catalog_oidc_client_id": CLIENT,
        "catalog_oidc_label": "Statewide sign-in", "catalog_oidc_client_secret_encrypted": oidc.encrypt_secret("s3cret"),
    })
    lib.db.commit()
    yield fake
    oidc_client.forget_discovered()


def _start(lib, svc, link=False):
    r = lib.client.get(f"{lib.base}/oidc/start" + ("?link=1" if link else ""), follow_redirects=False)
    assert r.status_code == 302, (r.status_code, r.content[:300])
    location = r.headers["location"]
    if location.startswith(DOC["authorization_endpoint"]):
        svc.nonce = parse_qs(urlparse(location).query)["nonce"][0]
    return location


def _back(lib, state, code="the-code", **extra):
    params = {"state": state, "code": code, **extra}
    query = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
    r = lib.client.get(f"{lib.base}/oidc/callback?{query}", follow_redirects=False)
    assert r.status_code == 302, (r.status_code, r.content[:300])
    return r.headers["location"]


def _round_trip(lib, svc, link=False, **extra):
    location = _start(lib, svc, link=link)
    state = parse_qs(urlparse(location).query)["state"][0]
    return _back(lib, state, **extra)


def _forget(lib):
    """Forget the patron's session and any flow, as a new browser would;
    keep the CSRF cookie the test client sends back."""
    jar = lib.client.cookies.jar
    for cookie in list(jar):
        if cookie.name in (sessions.PATRON_SESSION_COOKIE, oidc.FLOW_COOKIE):
            jar.clear(cookie.domain, cookie.path, cookie.name)


def _identities(lib):
    from app.models import LibraryPatronIdentity

    lib.db.expire_all()
    return [(i.patron_id, i.issuer, i.subject) for i in lib.db.query(LibraryPatronIdentity)]


def _link_ada(lib, svc):
    assert _pin_sign_in(lib, "P-1", "2468").status_code == 200
    assert _round_trip(lib, svc, link=True) == f"/c/{lib.slug}/library/patron/account?linked=1"


class TestTheStart:
    def test_to_the_service_with_state_nonce_and_pkce(self, lib, svc):
        location = _start(lib, svc)
        url = urlparse(location)
        assert f"{url.scheme}://{url.netloc}{url.path}" == DOC["authorization_endpoint"]
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        assert (q["response_type"], q["client_id"], q["scope"], q["code_challenge_method"]) == (
            "code", CLIENT, "openid", "S256")
        assert q["redirect_uri"].endswith(f"/api/discover/{lib.slug}/library/patron/oidc/callback")
        assert len(q["state"]) >= 40 and len(q["nonce"]) >= 40 and len(q["code_challenge"]) == 43
        assert lib.client.cookies.get(oidc.FLOW_COOKIE)

    def test_off_unless_turned_on(self, lib, svc):
        from app.models import LibrarySettings

        lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).update(
            {"catalog_oidc_enabled": False})
        lib.db.commit()
        assert lib.client.get(f"{lib.base}/oidc/start", follow_redirects=False).status_code == 404
        assert _session(lib)["sign_in_service"] is None

    def test_a_service_that_names_another_issuer(self, lib, svc):
        svc.doc["issuer"] = "https://evil.example.com"
        assert _start(lib, svc) == f"/c/{lib.slug}/library/patron/sign-in?service_error=unavailable"


class TestLinkingAndSigningIn:
    def test_no_one_until_linked_then_that_patron(self, lib, svc):
        assert _round_trip(lib, svc) == f"/c/{lib.slug}/library/patron/sign-in?service_error=not_linked"
        assert _session(lib)["patron"] is None
        assert _session(lib)["sign_in_service"] == {"label": "Statewide sign-in", "linked": False}

        _link_ada(lib, svc)
        assert _identities(lib) == [(lib.ada.patron_id, ISSUER, "person-123")]
        session = _session(lib)
        assert session["signed_in_with"] == "pin" and session["sign_in_service"]["linked"] is True

        lib.client.post(f"{lib.base}/sign-out")
        _forget(lib)
        assert _round_trip(lib, svc) == f"/c/{lib.slug}/library/patron/account"
        session = _session(lib)
        assert session["patron"]["card_number"] == "P-1" and session["signed_in_with"] == "oidc"
        # The code was swapped with the verifier, the secret by basic auth.
        url, data, auth = svc.posted[-1]
        assert url == DOC["token_endpoint"] and data["grant_type"] == "authorization_code"
        assert data["code"] == "the-code" and len(data["code_verifier"]) >= 40 and auth == (CLIENT, "s3cret")

        out = lib.client.post(f"{lib.base}/sign-out").json
        assert out["logout_url"].startswith(f"{DOC['end_session_endpoint']}?client_id={CLIENT}")
        assert "post_logout_redirect_uri=" in out["logout_url"]

    def test_linking_needs_a_signed_in_patron(self, lib, svc):
        location = lib.client.get(f"{lib.base}/oidc/start?link=1", follow_redirects=False).headers["location"]
        assert location == f"/c/{lib.slug}/library/patron/sign-in?service_error=sign_in_first"

    def test_an_account_is_one_patrons_and_a_patron_has_one(self, lib, svc):
        _link_ada(lib, svc)
        # Ben, signed in another way, can't take Ada's account.
        from app.models import LibraryPatronIdentity  # noqa: F401
        from tests.test_library_patron_pins import _link_sign_in

        _forget(lib)
        _link_sign_in(lib, lib.ben)
        assert _round_trip(lib, svc, link=True) == f"/c/{lib.slug}/library/patron/account?service_error=linked_elsewhere"
        # Ada can't link a second account.
        _forget(lib)
        assert _pin_sign_in(lib, "P-1", "2468").status_code == 200
        svc.subject = "person-456"
        assert _round_trip(lib, svc, link=True) == f"/c/{lib.slug}/library/patron/account?service_error=already_linked"
        assert _identities(lib) == [(lib.ada.patron_id, ISSUER, "person-123")]

    def test_the_patron_unlinks_it(self, lib, svc):
        _link_ada(lib, svc)
        r = lib.client.delete(f"{lib.base}/oidc/identity")
        assert r.status_code == 200 and r.json == {"linked": False}
        assert _identities(lib) == []
        _forget(lib)
        assert _round_trip(lib, svc) == f"/c/{lib.slug}/library/patron/sign-in?service_error=not_linked"


class TestRefused:
    @pytest.mark.parametrize("change", [
        {"nonce": "another-nonce"},
        {"aud": "another-client"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 3600},
        {"aud": [CLIENT, "another-client"]},  # more than one audience and no azp
    ])
    def test_a_token_that_doesnt_check_out(self, lib, svc, change):
        _link_ada(lib, svc)
        _forget(lib)
        svc.claims = change
        assert _round_trip(lib, svc) == f"/c/{lib.slug}/library/patron/sign-in?service_error=refused"
        assert _session(lib)["patron"] is None

    def test_signed_by_another_key_or_a_shared_secret(self, lib, svc):
        _link_ada(lib, svc)
        _forget(lib)
        svc.key = OTHER_KEY
        assert _round_trip(lib, svc).endswith("service_error=refused")
        svc.key, svc.alg = KEY, "HS256"
        assert _round_trip(lib, svc).endswith("service_error=refused")
        assert _session(lib)["patron"] is None

    def test_a_state_that_doesnt_match_or_no_flow(self, lib, svc):
        _link_ada(lib, svc)
        _forget(lib)
        _start(lib, svc)
        assert _back(lib, "not-the-state") == f"/c/{lib.slug}/library/patron/sign-in?service_error=expired"
        _forget(lib)
        assert _back(lib, "any") == f"/c/{lib.slug}/library/patron/sign-in?service_error=expired"
        assert _session(lib)["patron"] is None

    def test_the_patron_said_no_at_the_service(self, lib, svc):
        location = _start(lib, svc)
        state = parse_qs(urlparse(location).query)["state"][0]
        assert _back(lib, state, code=None, error="access_denied") == (
            f"/c/{lib.slug}/library/patron/sign-in?service_error=cancelled")


class TestStaff:
    def test_staff_see_the_link_and_unlink_it_ending_sessions(self, lib, svc):
        _link_ada(lib, svc)
        token = lib.client.cookies.get(sessions.PATRON_SESSION_COOKIE)
        patron = lib.staff.get(f"{lib.desk}/{lib.ada.patron_id}").json
        assert patron["sign_in_service"]["issuer"] == ISSUER and "subject" not in patron["sign_in_service"]
        r = lib.staff.delete(f"{lib.desk}/{lib.ada.patron_id}/sign-in-service")
        assert r.status_code == 200 and r.json["sign_in_service"] is None
        assert _identities(lib) == []
        lib.db.expire_all()
        assert sessions.resolve_session(lib.db, lib.org, token) is None


class TestSettings:
    def test_kept_encrypted_https_and_complete(self, lib):
        url = f"/api/organizations/{lib.oid}/library/settings"
        got = lib.staff.put(url, json={
            "catalog_oidc_issuer": f"{ISSUER}/", "catalog_oidc_client_id": CLIENT,
            "catalog_oidc_client_secret": "s3cret", "catalog_oidc_label": "Statewide sign-in",
            "catalog_oidc_enabled": True,
        }).json
        assert got["catalog_oidc_issuer"] == ISSUER and got["catalog_oidc_enabled"] is True
        assert got["catalog_oidc_client_secret_set"] is True and "s3cret" not in str(got)
        assert got["catalog_oidc_redirect_uri"].endswith(f"/api/discover/{lib.slug}/library/patron/oidc/callback")
        from app.models import LibrarySettings

        lib.db.expire_all()
        row = lib.db.query(LibrarySettings).filter(LibrarySettings.organization_id == lib.oid).one()
        assert b"s3cret" not in bytes(row.catalog_oidc_client_secret_encrypted)
        assert oidc.decrypt_secret(row.catalog_oidc_client_secret_encrypted) == "s3cret"
        assert lib.staff.put(url, json={"catalog_oidc_client_secret": ""}).json["catalog_oidc_client_secret_set"] is False

        r = lib.staff.put(url, json={"catalog_oidc_issuer": "http://login.example.gov"})
        assert r.status_code == 422
        r = lib.staff.put(url, json={"catalog_oidc_client_id": ""})
        assert r.status_code == 422 and "client ID" in str(r.json)

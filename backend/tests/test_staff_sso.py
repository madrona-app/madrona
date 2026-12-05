"""Staff signing in to Madrona with their organization's single sign-on
(services/staff_sso.py, routers/auth_sso.py, routers/organization_sso.py, and
the password routes in routers/auth.py).

Invariants under test, against a stand-in OpenID Connect service that signs
real ID tokens:
  * an email counts as the organization's only on a domain it has shown is
    its own (a DNS TXT record, or a platform administrator's say), and a
    domain is shown to be one organization's only;
  * someone is found by their linked account at the service; otherwise by
    the service's verified email on one of those domains (and linked);
    otherwise, if the organization lets the service bring in new people, a
    user is made; otherwise they are refused;
  * a member is signed in, with a session marked as the service's, its
    check standing for a second factor, lasting SESSION_TTL; someone who
    isn't a member gets no session and no membership, only an access
    request, until an administrator approves it with a role;
  * platform administrators never sign in through an organization's service
    and always keep their passwords;
  * with single sign-on required, a password is refused for emails on the
    organization's domains (except the break-glass member's), and turning it
    on ends their password sessions;
  * signing in again renews the check for sensitive actions, only as the
    same person; signing out gives the service's sign-out address;
  * administrators' settings: complete before on, https only, the secret
    kept encrypted and never shown, a break-glass member before requiring.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services import oidc_client, staff_sso
from app.services.auth_utils import (
    generate_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
)
from tests.conftest import _create_permission, _create_role_permission

ISSUER = "https://idp.a.example.org/oauth2/default"
CLIENT = "madrona-staff"
DOMAIN = "a.example.org"
DOC = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/v1/authorize",
    "token_endpoint": f"{ISSUER}/v1/token",
    "jwks_uri": f"{ISSUER}/v1/keys",
    "end_session_endpoint": f"{ISSUER}/v1/logout",
}
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeService:
    """The organization's service: discovery, token endpoint (an ID token
    for ``subject`` with ``claims``), keys."""

    def __init__(self):
        self.subject = "ada-at-idp"
        self.claims: dict = {"email": f"ada@{DOMAIN}", "email_verified": True}
        self.nonce = None
        self.posted: list = []

    def get_json(self, url):
        assert url == f"{ISSUER}/.well-known/openid-configuration", url
        return dict(DOC)

    def post_form(self, url, data, auth):
        self.posted.append((url, data, auth))
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": CLIENT, "sub": self.subject, "nonce": self.nonce, "iat": now,
                  "exp": now + 300, **self.claims}
        return {"id_token": jwt.encode(claims, KEY, algorithm="RS256"), "access_token": "x"}

    def signing_key(self, jwks_uri, token):
        return KEY.public_key()


def _role(db, org_id, key, perms):
    from app.models import Role

    role = Role(role_key=key, display_name=key.title(), is_system=False, organization_id=org_id)
    db.add(role)
    db.flush()
    for p in perms:
        _create_role_permission(db, role, _create_permission(db, p))
    return role


def _user(db, email, *, status="active", password=None):
    from app.models import User

    user = User(email=email, status=status, email_verified_at=datetime.now(timezone.utc),
                password_hash=hash_password(password) if password else None)
    db.add(user)
    db.flush()
    return user


def _member(db, org_id, user, role, status="active"):
    from app.models import OrganizationMembership

    db.add(OrganizationMembership(organization_id=org_id, user_id=user.user_id, role_id=role.role_id,
                                  role="admin" if role.role_key == "admin" else "member", status=status))
    db.flush()


@pytest.fixture
def sso(client, db_session, monkeypatch):
    """Organization A with single sign-on on and a.example.org shown to be its
    own; Ada (a member), Bo (no membership) and Admin (manages settings and
    adds people; not a platform administrator)."""
    from app.models import Organization, OrganizationDomain, SSOConfiguration

    fake = FakeService()
    oidc_client.forget_discovered()
    monkeypatch.setattr(oidc_client, "_http_get_json", fake.get_json)
    monkeypatch.setattr(oidc_client, "_http_post_form", fake.post_form)
    monkeypatch.setattr(oidc_client, "_signing_key", fake.signing_key)
    db = db_session
    org = Organization(name="A Library", slug="a-lib", is_demo=False, status="active")
    other = Organization(name="B Museum", slug="b-mus", is_demo=False, status="active")
    db.add_all([org, other])
    db.flush()
    staff = _role(db, org.organization_id, "staff", ["collections.view"])
    admin_role = _role(db, org.organization_id, "manager", [
        "org.manage_settings", "org.users.create", "org.manage_members", "collections.view"])
    ada = _user(db, f"ada@{DOMAIN}", password="ada-password-1")
    bo = _user(db, f"bo@{DOMAIN}")
    admin = _user(db, f"admin@{DOMAIN}", password="admin-password-1")
    _member(db, org.organization_id, ada, staff)
    _member(db, org.organization_id, admin, admin_role)
    db.add(SSOConfiguration(organization_id=org.organization_id, provider="oidc", enabled=True, label="A sign-in",
                            discovery_url=ISSUER, client_id=CLIENT, client_secret_encrypted=staff_sso.encrypt_secret("s3cret"),
                            auto_provision_users=False))
    db.add(OrganizationDomain(organization_id=org.organization_id, domain=DOMAIN, token="tok",
                              verified_at=datetime.now(timezone.utc), verified_how="platform_admin"))
    db.commit()
    ns = SimpleNamespace(client=client, db=db, svc=fake, org=org, other=other, oid=org.organization_id,
                         ada=ada, bo=bo, admin=admin, staff=staff, admin_role=admin_role)
    yield ns
    oidc_client.forget_discovered()


def _forget(s):
    """A new browser: no session or flow cookie (the CSRF cookie stays)."""
    jar = s.client.cookies.jar
    for cookie in list(jar):
        if cookie.name in ("refresh_token", staff_sso.FLOW_COOKIE):
            jar.clear(cookie.domain, cookie.path, cookie.name)


def _start(s, query=""):
    r = s.client.get(f"/api/auth/sso/a-lib/start{query}", follow_redirects=False)
    assert r.status_code == 302, (r.status_code, r.content[:300])
    location = r.headers["location"]
    if location.startswith(DOC["authorization_endpoint"]):
        s.svc.nonce = parse_qs(urlparse(location).query)["nonce"][0]
    return location


def _back(s, state, code="the-code", **extra):
    params = {"state": state, "code": code, **extra}
    query = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
    r = s.client.get(f"/api/auth/sso/callback?{query}", follow_redirects=False)
    assert r.status_code == 302, (r.status_code, r.content[:300])
    return r.headers["location"]


def _round_trip(s, query="", **extra):
    location = _start(s, query)
    if not location.startswith(DOC["authorization_endpoint"]):
        return location
    return _back(s, parse_qs(urlparse(location).query)["state"][0], **extra)


def _session_token(s):
    from app.models import RefreshToken

    value = s.client.cookies.get("refresh_token")
    if not value:
        return None
    s.db.expire_all()
    return s.db.query(RefreshToken).filter_by(token_hash=hash_refresh_token(value)).one()


def _password_session(s, user, *, sso_org=None):
    """A session (not signed in with the service unless ``sso_org``); its
    cookie value."""
    from app.models import RefreshToken

    value = generate_refresh_token()
    s.db.add(RefreshToken(user_id=user.user_id, token_hash=hash_refresh_token(value), active_organization_id=s.oid,
                          expires_at=datetime.now(timezone.utc) + timedelta(days=30), sso_organization_id=sso_org))
    s.db.commit()
    return value


@pytest.fixture
def passwords(monkeypatch):
    """The password check, standing in for the identity provider: every
    password tried is wrong (401), so a 401 says the password was tried."""
    from app.fastapi_app.routers import auth
    from app.services.cognito import InvalidCredentialsError

    tried = []

    def initiate(email, password):
        tried.append(email)
        raise InvalidCredentialsError("wrong")

    monkeypatch.setattr(auth, "cognito_initiate_auth", initiate)
    return tried


def _admin_headers(s, user=None):
    user = user or s.admin
    token = generate_access_token(str(user.user_id), user.email, active_organization_id=str(s.oid),
                                  mfa_verified=True, mfa_at=datetime.now(timezone.utc).isoformat())
    return {"Authorization": f"Bearer {token}"}


def _identities(s):
    from app.models import UserIdentity

    s.db.expire_all()
    return [(i.user_id, i.subject) for i in s.db.query(UserIdentity)]


def _requests(s):
    from app.models import SSOAccessRequest

    s.db.expire_all()
    return s.db.query(SSOAccessRequest).order_by(SSOAccessRequest.requested_at).all()


# ── Discovery and the start ────────────────────────────────────────────────


def test_discover_names_the_service_only_for_shown_domains(sso):
    from app.models import OrganizationDomain

    r = sso.client.post("/api/auth/sso/discover", json={"email": f"Someone@{DOMAIN.upper()}"})
    assert r.get_json() == {"sso": {"org_slug": "a-lib", "label": "A sign-in", "required": False}}
    assert sso.client.post("/api/auth/sso/discover", json={"email": "x@elsewhere.org"}).get_json() == {"sso": None}
    # A domain said to be the organization's but not shown counts for nothing.
    sso.db.add(OrganizationDomain(organization_id=sso.oid, domain="claimed.org", token="t"))
    sso.db.commit()
    assert sso.client.post("/api/auth/sso/discover", json={"email": "x@claimed.org"}).get_json() == {"sso": None}


def test_start_sends_to_the_service_with_pkce_and_a_short_flow_cookie(sso):
    location = _start(sso, "?return=/collections")
    q = parse_qs(urlparse(location).query)
    assert location.startswith(DOC["authorization_endpoint"] + "?")
    assert q["client_id"] == [CLIENT] and q["scope"] == ["openid email"] and q["response_type"] == ["code"]
    assert q["redirect_uri"] == [staff_sso.redirect_uri()] and q["redirect_uri"][0].endswith("/api/auth/sso/callback")
    assert q["code_challenge_method"] == ["S256"] and q["state"] and q["nonce"]
    assert "prompt" not in q
    cookie = next(c for c in sso.client.cookies.jar if c.name == staff_sso.FLOW_COOKIE)
    assert cookie.path == staff_sso.FLOW_PATH


def test_start_for_an_organization_without_it_goes_back_to_sign_in(sso):
    r = sso.client.get("/api/auth/sso/b-mus/start", follow_redirects=False)
    assert r.headers["location"] == "/sign-in?sso_error=unavailable"


# ── Who someone is ─────────────────────────────────────────────────────────


def test_member_signs_in_by_verified_email_and_is_linked(sso):
    location = _round_trip(sso, "?return=/collections")
    assert location == "/collections"
    token = _session_token(sso)
    assert token.user_id == sso.ada.user_id and token.active_organization_id == sso.oid
    assert token.sso_organization_id == sso.oid and token.mfa_verified and token.mfa_method == "sso"
    expires = token.expires_at if token.expires_at.tzinfo else token.expires_at.replace(tzinfo=timezone.utc)
    assert expires - datetime.now(timezone.utc) <= staff_sso.SESSION_TTL
    assert _identities(sso) == [(sso.ada.user_id, "ada-at-idp")]
    # The secret goes to the token endpoint by basic auth, with the verifier.
    url, data, auth = sso.svc.posted[-1]
    assert url == DOC["token_endpoint"] and auth == (CLIENT, "s3cret") and data["code_verifier"]
    me = sso.client.get("/api/me").get_json()
    assert me["email"] == f"ada@{DOMAIN}" and me["sso"] == {"org_slug": "a-lib", "label": "A sign-in"}


def test_once_linked_the_account_signs_in_whatever_email_it_gives(sso):
    _round_trip(sso)
    _forget(sso)
    sso.svc.claims = {"email": "ada.lovelace@personal.example", "email_verified": False}
    assert _round_trip(sso) == "/"
    assert _session_token(sso).user_id == sso.ada.user_id


@pytest.mark.parametrize("claims", [
    {"email": f"ada@{DOMAIN}", "email_verified": False},
    {"email": f"ada@{DOMAIN}"},
    {"email": "ada@elsewhere.org", "email_verified": True},
    {},
])
def test_without_a_verified_email_on_a_shown_domain_no_one_is_found(sso, claims):
    sso.svc.claims = claims
    assert _round_trip(sso) == "/sign-in?sso_error=not_invited"
    assert _session_token(sso) is None and _identities(sso) == []


def test_an_unshown_domain_finds_no_one(sso):
    from app.models import OrganizationDomain

    sso.db.query(OrganizationDomain).update({"verified_at": None, "verified_how": None})
    sso.db.commit()
    assert _round_trip(sso) == "/sign-in?sso_error=not_invited"
    assert _identities(sso) == []


def test_a_user_linked_to_another_account_there_is_not_taken_over(sso):
    from app.models import UserIdentity

    sso.db.add(UserIdentity(user_id=sso.ada.user_id, organization_id=sso.oid, issuer=ISSUER, subject="ada-original"))
    sso.db.commit()
    sso.svc.subject = "someone-else"
    assert _round_trip(sso) == "/sign-in?sso_error=linked_elsewhere"
    assert _session_token(sso) is None
    assert _identities(sso) == [(sso.ada.user_id, "ada-original")]


def test_platform_administrators_never_sign_in_through_the_service(sso):
    role = _role(sso.db, None, "platform_ops", ["platform.admin"])
    _member(sso.db, sso.other.organization_id, sso.ada, role)
    sso.db.commit()
    assert _round_trip(sso) == "/sign-in?sso_error=password_only"
    assert _session_token(sso) is None and _identities(sso) == []


@pytest.mark.parametrize("status", ["suspended", "deleted"])
def test_an_inactive_user_is_refused(sso, status):
    sso.ada.status = status
    sso.db.commit()
    assert _round_trip(sso) == "/sign-in?sso_error=inactive"
    assert _session_token(sso) is None


def test_an_invited_member_comes_in_through_the_service(sso):
    from app.models import User

    carol = _user(sso.db, f"carol@{DOMAIN}", status="invited")
    carol.email_verified_at = None
    _member(sso.db, sso.oid, carol, sso.staff)
    sso.db.commit()
    sso.svc.subject, sso.svc.claims = "carol-at-idp", {"email": f"carol@{DOMAIN}", "email_verified": True}
    assert _round_trip(sso) == "/"
    sso.db.expire_all()
    carol = sso.db.get(User, carol.user_id)
    assert carol.status == "active" and carol.email_verified_at is not None
    assert _session_token(sso).user_id == carol.user_id


# ── Not a member: an access request, no session ────────────────────────────


def test_someone_not_a_member_waits_for_an_administrator(sso):
    from app.models import OrganizationMembership

    sso.svc.subject, sso.svc.claims = "bo-at-idp", {"email": f"bo@{DOMAIN}", "email_verified": True}
    location = _round_trip(sso)
    assert urlparse(location).path == "/sign-in"
    assert parse_qs(urlparse(location).query) == {"sso": ["pending"], "org": ["A Library"]}
    assert _session_token(sso) is None
    assert sso.db.query(OrganizationMembership).filter_by(user_id=sso.bo.user_id).count() == 0
    [request] = _requests(sso)
    assert request.user_id == sso.bo.user_id and request.decided_at is None
    # Trying again waits on the same request.
    _forget(sso)
    _round_trip(sso)
    assert len(_requests(sso)) == 1

    listed = sso.client.get(f"/api/organizations/{sso.oid}/sso/requests", headers=_admin_headers(sso)).get_json()
    assert [(r["email"], r["request_id"]) for r in listed["requests"]] == [(f"bo@{DOMAIN}", str(request.request_id))]
    r = sso.client.post(f"/api/organizations/{sso.oid}/sso/requests/{request.request_id}/approve",
                        json={"role_id": str(sso.staff.role_id)}, headers=_admin_headers(sso))
    assert r.status_code == 200, r.text
    sso.db.expire_all()
    membership = sso.db.query(OrganizationMembership).filter_by(user_id=sso.bo.user_id).one()
    assert membership.role_id == sso.staff.role_id and membership.status == "active"
    assert _requests(sso)[0].decision == "approved"
    # Approved: signing in now signs them in.
    _forget(sso)
    assert _round_trip(sso) == "/"
    assert _session_token(sso).user_id == sso.bo.user_id
    # A decided request can't be decided again.
    r = sso.client.post(f"/api/organizations/{sso.oid}/sso/requests/{request.request_id}/decline",
                        headers=_admin_headers(sso))
    assert r.status_code == 409


def test_approving_refuses_roles_from_elsewhere_and_platform_roles(sso):
    from app.models import SSOAccessRequest

    req = SSOAccessRequest(organization_id=sso.oid, user_id=sso.bo.user_id)
    sso.db.add(req)
    foreign = _role(sso.db, sso.other.organization_id, "curator", ["collections.view"])
    platform = _role(sso.db, None, "platform_admin", ["platform.admin"])
    library_only = _role(sso.db, None, "library_cataloger", ["library.view"])
    sso.db.commit()
    listed = sso.client.get(f"/api/organizations/{sso.oid}/sso/requests", headers=_admin_headers(sso)).get_json()["roles"]
    assert {r["display_name"] for r in listed} >= {"Staff", "Manager"}
    assert not {"Platform_Admin", "Library_Cataloger", "Curator"} & {r["display_name"] for r in listed}
    for role in (foreign, platform, library_only):
        r = sso.client.post(f"/api/organizations/{sso.oid}/sso/requests/{req.request_id}/approve",
                            json={"role_id": str(role.role_id)}, headers=_admin_headers(sso))
        assert r.status_code == 422, r.text
    r = sso.client.post(f"/api/organizations/{sso.oid}/sso/requests/{req.request_id}/decline",
                        headers=_admin_headers(sso))
    assert r.status_code == 200
    assert _requests(sso)[0].decision == "declined"


def test_deciding_requests_needs_adding_people(sso):
    from app.models import SSOAccessRequest

    req = SSOAccessRequest(organization_id=sso.oid, user_id=sso.bo.user_id)
    sso.db.add(req)
    sso.db.commit()
    r = sso.client.post(f"/api/organizations/{sso.oid}/sso/requests/{req.request_id}/approve",
                        json={"role_id": str(sso.staff.role_id)}, headers=_admin_headers(sso, sso.ada))
    assert r.status_code == 403
    assert sso.client.get(f"/api/organizations/{sso.oid}/sso/requests",
                          headers=_admin_headers(sso, sso.ada)).status_code == 403


def test_new_people_are_brought_in_only_when_the_organization_says(sso):
    from app.models import SSOConfiguration, User

    sso.svc.subject, sso.svc.claims = "dee-at-idp", {"email": f"Dee@{DOMAIN}", "email_verified": True}
    assert _round_trip(sso) == "/sign-in?sso_error=not_invited"
    assert sso.db.query(User).filter_by(email=f"dee@{DOMAIN}").count() == 0

    sso.db.query(SSOConfiguration).update({"auto_provision_users": True})
    sso.db.commit()
    _forget(sso)
    location = _round_trip(sso)
    assert parse_qs(urlparse(location).query)["sso"] == ["pending"]
    dee = sso.db.query(User).filter_by(email=f"dee@{DOMAIN}").one()
    assert dee.status == "active" and dee.password_hash is None
    assert [r.user_id for r in _requests(sso)] == [dee.user_id]
    assert _session_token(sso) is None


# ── The flow itself ────────────────────────────────────────────────────────


def test_a_state_that_doesnt_match_or_no_flow_cookie_signs_no_one_in(sso):
    _start(sso)
    assert _back(sso, "not-the-state") == "/sign-in?sso_error=expired"
    location = _start(sso)
    state = parse_qs(urlparse(location).query)["state"][0]
    jar = sso.client.cookies.jar
    for cookie in list(jar):
        if cookie.name == staff_sso.FLOW_COOKIE:
            jar.clear(cookie.domain, cookie.path, cookie.name)
    assert _back(sso, state) == "/sign-in?sso_error=expired"
    assert _session_token(sso) is None and _identities(sso) == []


def test_a_token_with_the_wrong_nonce_signs_no_one_in(sso):
    location = _start(sso, "?return=/collections")
    sso.svc.nonce = "another-nonce"
    assert _back(sso, parse_qs(urlparse(location).query)["state"][0]) == (
        "/sign-in?sso_error=refused&redirect=%2Fcollections")
    assert _session_token(sso) is None and _identities(sso) == []


def test_cancelling_at_the_service(sso):
    location = _start(sso)
    state = parse_qs(urlparse(location).query)["state"][0]
    assert _back(sso, state, code=None, error="access_denied") == "/sign-in?sso_error=cancelled"


def test_where_to_go_after_is_this_site_only(sso):
    assert _round_trip(sso, "?return=//evil.example/x") == "/"
    _forget(sso)
    assert _round_trip(sso, "?return=https://evil.example/") == "/"


def test_single_sign_on_turned_off_meanwhile(sso):
    from app.models import SSOConfiguration

    location = _start(sso)
    sso.db.query(SSOConfiguration).update({"enabled": False})
    sso.db.commit()
    assert _back(sso, parse_qs(urlparse(location).query)["state"][0]) == "/sign-in?sso_error=unavailable"


# ── Signing in again, and out ──────────────────────────────────────────────


def test_signing_in_again_renews_the_check_only_as_the_same_person(sso):
    from app.models import RefreshToken

    _round_trip(sso)
    token = _session_token(sso)
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    sso.db.query(RefreshToken).filter_by(token_id=token.token_id).update({"mfa_at": old})
    sso.db.commit()

    location = _start(sso, "?reauth=1&return=/admin/users")
    q = parse_qs(urlparse(location).query)
    assert q["prompt"] == ["login"] and q["max_age"] == ["0"]
    assert _back(sso, q["state"][0]) == "/admin/users"
    renewed = _session_token(sso)
    assert renewed.token_id == token.token_id
    assert renewed.mfa_at.replace(tzinfo=renewed.mfa_at.tzinfo or timezone.utc) > old + timedelta(hours=1)

    location = _start(sso, "?reauth=1&return=/admin/users")
    sso.svc.subject, sso.svc.claims = "admin-at-idp", {"email": f"admin@{DOMAIN}", "email_verified": True}
    assert _back(sso, parse_qs(urlparse(location).query)["state"][0]) == (
        "/sign-in?sso_error=other_person&redirect=%2Fadmin%2Fusers")
    assert _session_token(sso).token_id == token.token_id and _session_token(sso).revoked_at is None


def test_signing_in_again_needs_a_session(sso):
    r = sso.client.get("/api/auth/sso/a-lib/start?reauth=1", follow_redirects=False)
    assert r.headers["location"] == "/sign-in?sso_error=expired"


def test_signing_out_gives_the_services_sign_out_address(sso):
    _round_trip(sso)
    token = _session_token(sso)
    r = sso.client.post("/api/auth/logout")
    assert r.status_code == 200
    url = r.get_json()["sso_logout_url"]
    assert url.startswith(DOC["end_session_endpoint"] + "?")
    assert parse_qs(urlparse(url).query)["client_id"] == [CLIENT]
    sso.db.expire_all()
    assert sso.db.get(type(token), token.token_id).revoked_at is not None


def test_signing_out_of_a_password_session_says_nothing_of_a_service(sso):
    sso.client.cookies.set("refresh_token", _password_session(sso, sso.admin))
    r = sso.client.post("/api/auth/logout")
    assert r.status_code == 200 and "sso_logout_url" not in r.get_json()


# ── Requiring single sign-on ───────────────────────────────────────────────


def _require(sso, break_glass):
    from app.models import SSOConfiguration

    sso.db.query(SSOConfiguration).update({"require_sso": True, "break_glass_user_id": break_glass.user_id})
    sso.db.commit()


def test_required_refuses_passwords_on_the_domains_except_break_glass_and_platform_admins(sso, passwords):
    outsider = _user(sso.db, "volunteer@gmail.example", password="vol-password-1")
    _member(sso.db, sso.oid, outsider, sso.staff)
    sso.db.commit()
    _require(sso, sso.admin)

    r = sso.client.post("/api/auth/login", json={"email": f"ada@{DOMAIN}", "password": "ada-password-1"})
    assert r.status_code == 403
    assert r.get_json()["error"]["code"] == "sso_required"
    assert r.get_json()["error"]["details"] == {"org_slug": "a-lib", "label": "A sign-in"}
    # Wrong password or right, the answer is the same: the password isn't tried.
    r = sso.client.post("/api/auth/login", json={"email": f"nobody@{DOMAIN}", "password": "x"})
    assert r.get_json()["error"]["code"] == "sso_required"
    assert passwords == []
    assert sso.client.post("/api/auth/sso/discover", json={"email": f"ada@{DOMAIN}"}).get_json()["sso"]["required"]

    # Their passwords are tried (and, here, wrong).
    for email in (f"admin@{DOMAIN}", "volunteer@gmail.example"):
        assert sso.client.post("/api/auth/login", json={"email": email, "password": "pw"}).status_code == 401
    role = _role(sso.db, None, "platform_ops", ["platform.admin"])
    _member(sso.db, sso.other.organization_id, sso.ada, role)
    sso.db.commit()
    assert sso.client.post("/api/auth/login", json={"email": f"ada@{DOMAIN}", "password": "pw"}).status_code == 401
    assert passwords == [f"admin@{DOMAIN}", "volunteer@gmail.example", f"ada@{DOMAIN}"]


def test_turning_required_on_ends_password_sessions_it_now_refuses(sso):
    from app.models import RefreshToken

    ada_password = hash_refresh_token(_password_session(sso, sso.ada))
    ada_sso = hash_refresh_token(_password_session(sso, sso.ada, sso_org=sso.oid))
    admin_password = hash_refresh_token(_password_session(sso, sso.admin))
    body = {"enabled": True, "label": "A sign-in", "issuer": ISSUER, "client_id": CLIENT,
            "require_sso": True, "break_glass_user_id": str(sso.admin.user_id)}
    r = sso.client.put(f"/api/organizations/{sso.oid}/sso", json=body, headers=_admin_headers(sso))
    assert r.status_code == 200, r.text
    assert r.get_json()["sessions_ended"] == 1
    sso.db.expire_all()
    revoked = {t.token_hash: t.revoked_at is not None for t in sso.db.query(RefreshToken)}
    assert revoked[ada_password] and not revoked[ada_sso] and not revoked[admin_password]


def test_an_invitee_kept_to_the_service_sets_no_password(sso):
    import hashlib

    from app.models import OrganizationInvitation

    _require(sso, sso.admin)
    eve = _user(sso.db, f"eve@{DOMAIN}", status="invited")
    token = "invite-token-for-eve"
    sso.db.add(OrganizationInvitation(organization_id=sso.oid, email=eve.email, role="member", user_id=eve.user_id,
                                      token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                      invited_by=sso.admin.user_id,
                                      expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    sso.db.commit()
    r = sso.client.post("/api/auth/activate", json={"token": token, "password": "Eve-password-123!"})
    assert r.status_code == 403, r.text
    assert r.get_json()["error"]["code"] == "sso_required"


# ── Administrators' settings ───────────────────────────────────────────────


def test_settings_show_no_secret_and_the_redirect_address(sso):
    r = sso.client.get(f"/api/organizations/{sso.oid}/sso", headers=_admin_headers(sso))
    assert r.status_code == 200
    data = r.get_json()
    assert data["config"]["has_client_secret"] is True and "s3cret" not in r.text
    assert data["redirect_uri"] == staff_sso.redirect_uri()
    assert [d["domain"] for d in data["domains"]] == [DOMAIN]
    assert sso.client.get(f"/api/organizations/{sso.oid}/sso", headers=_admin_headers(sso, sso.ada)).status_code == 403


def test_settings_save_checks_the_whole(sso):
    from app.models import SSOConfiguration

    url = f"/api/organizations/{sso.oid}/sso"
    base = {"enabled": True, "label": "A sign-in", "issuer": ISSUER, "client_id": CLIENT}
    cases = [
        ({**base, "client_id": ""}, "client ID"),
        ({**base, "issuer": "http://idp.a.example.org"}, "https://"),
        ({**base, "require_sso": True}, "always sign in with a password"),
        ({**base, "require_sso": True, "break_glass_user_id": str(sso.bo.user_id)}, "active member"),
    ]
    for body, words in cases:
        r = sso.client.put(url, json=body, headers=_admin_headers(sso))
        assert r.status_code == 422, (body, r.text)
        assert words in r.get_json()["error"]["message"], r.text
    # The secret: left out is kept; given is kept encrypted under the
    # sign-in key; empty removes it.
    r = sso.client.put(url, json={**base, "issuer": f"{ISSUER}/.well-known/openid-configuration"},
                       headers=_admin_headers(sso))
    assert r.status_code == 200, r.text
    sso.db.expire_all()
    row = sso.db.query(SSOConfiguration).filter_by(organization_id=sso.oid).one()
    assert row.discovery_url == ISSUER and staff_sso.decrypt_secret(row.client_secret_encrypted) == "s3cret"
    sso.client.put(url, json={**base, "client_secret": "n3w"}, headers=_admin_headers(sso))
    sso.db.expire_all()
    row = sso.db.query(SSOConfiguration).filter_by(organization_id=sso.oid).one()
    assert staff_sso.decrypt_secret(row.client_secret_encrypted) == "n3w" and b"n3w" not in bytes(row.client_secret_encrypted)
    sso.client.put(url, json={**base, "client_secret": ""}, headers=_admin_headers(sso))
    sso.db.expire_all()
    assert sso.db.query(SSOConfiguration).filter_by(organization_id=sso.oid).one().client_secret_encrypted is None


def test_check_says_whether_the_service_answers(sso, monkeypatch):
    url = f"/api/organizations/{sso.oid}/sso/check"
    assert sso.client.post(url, json={"issuer": ISSUER}, headers=_admin_headers(sso)).get_json()["ok"] is True

    def unreachable(u):
        raise OSError("no route")

    monkeypatch.setattr(oidc_client, "_http_get_json", unreachable)
    data = sso.client.post(url, json={"issuer": ISSUER}, headers=_admin_headers(sso)).get_json()
    assert data["ok"] is False and "couldn't be reached" in data["message"]


# ── Domains ────────────────────────────────────────────────────────────────


def test_a_domain_is_the_organizations_once_its_txt_record_shows_it(sso, monkeypatch):
    from app.models import OrganizationDomain

    records: dict[str, list[str]] = {}
    monkeypatch.setattr(staff_sso, "_txt_records", lambda name: records.get(name, []))
    base = f"/api/organizations/{sso.oid}/sso/domains"
    r = sso.client.post(base, json={"domain": "@Branch.A-Library.org"}, headers=_admin_headers(sso))
    assert r.status_code == 201, r.text
    d = r.get_json()
    assert d["domain"] == "branch.a-library.org" and d["verified_at"] is None
    assert d["txt_name"] == "_madrona-verification.branch.a-library.org"
    assert d["txt_value"].startswith("madrona-domain-verification=")

    r = sso.client.post(f"{base}/{d['domain_id']}/verify", headers=_admin_headers(sso))
    assert r.status_code == 422 and "no TXT record" in r.get_json()["error"]["message"]
    records[d["txt_name"]] = ["v=spf1 -all", d["txt_value"]]
    r = sso.client.post(f"{base}/{d['domain_id']}/verify", headers=_admin_headers(sso))
    assert r.status_code == 200, r.text
    assert r.get_json()["verified_at"] is not None
    assert staff_sso.config_for_email(sso.db, "x@branch.a-library.org").org_slug == "a-lib"

    # Another organization can say it's theirs, but never show it.
    other_row = OrganizationDomain(organization_id=sso.other.organization_id, domain="branch.a-library.org", token="z")
    sso.db.add(other_row)
    sso.db.commit()
    records[staff_sso.txt_name("branch.a-library.org")].append(staff_sso.txt_value("z"))
    with pytest.raises(staff_sso.SSORefused, match="another organization's"):
        staff_sso.verify_domain(sso.db, other_row, None)
    sso.db.rollback()

    assert sso.client.post(base, json={"domain": "not a domain"}, headers=_admin_headers(sso)).status_code == 422
    r = sso.client.delete(f"{base}/{d['domain_id']}", headers=_admin_headers(sso))
    assert r.status_code == 200
    assert staff_sso.config_for_email(sso.db, "x@branch.a-library.org") is None


def test_showing_a_domain_with_single_sign_on_required_ends_password_sessions_on_it(sso, monkeypatch):
    _require(sso, sso.admin)
    fay = _user(sso.db, "fay@branch.a-library.org")
    _member(sso.db, sso.oid, fay, sso.staff)
    sso.db.commit()
    fay_session = hash_refresh_token(_password_session(sso, fay))
    records = {}
    monkeypatch.setattr(staff_sso, "_txt_records", lambda name: records.get(name, []))
    d = sso.client.post(f"/api/organizations/{sso.oid}/sso/domains", json={"domain": "branch.a-library.org"},
                        headers=_admin_headers(sso)).get_json()
    records[d["txt_name"]] = [d["txt_value"]]
    r = sso.client.post(f"/api/organizations/{sso.oid}/sso/domains/{d['domain_id']}/verify", headers=_admin_headers(sso))
    assert r.get_json()["sessions_ended"] == 1
    from app.models import RefreshToken

    sso.db.expire_all()
    assert sso.db.query(RefreshToken).filter_by(token_hash=fay_session).one().revoked_at is not None


# ── Links ──────────────────────────────────────────────────────────────────


def test_administrators_see_and_unlink_links_which_ends_those_sessions(sso):
    _round_trip(sso)
    token = _session_token(sso)
    listed = sso.client.get(f"/api/organizations/{sso.oid}/sso/identities", headers=_admin_headers(sso)).get_json()
    [link] = listed["identities"]
    assert link["email"] == f"ada@{DOMAIN}" and link["last_used_at"] and "subject" not in link
    r = sso.client.delete(f"/api/organizations/{sso.oid}/sso/identities/{link['identity_id']}",
                          headers=_admin_headers(sso))
    assert r.get_json() == {"unlinked": True, "sessions_ended": 1}
    assert _identities(sso) == []
    sso.db.expire_all()
    assert sso.db.get(type(token), token.token_id).revoked_at is not None


# ── Platform administrators' settings ──────────────────────────────────────


def test_platform_administrators_set_domains_on_their_say(sso, auth_setup):
    from app.models import OrganizationDomain

    _client, _org, user = auth_setup
    token = generate_access_token(str(user.user_id), user.email, active_organization_id=str(_org.organization_id),
                                  mfa_verified=True, mfa_at=datetime.now(timezone.utc).isoformat())
    url = f"/api/platform/organizations/{sso.other.organization_id}/sso"
    headers = {"Authorization": f"Bearer {token}"}
    r = sso.client.put(url, json={"provider": "oidc", "allowed_domains": ["B-museum.example", "b2.example"]},
                       headers=headers)
    assert r.status_code == 200, r.text
    assert sorted(r.get_json()["sso_config"]["allowed_domains"]) == ["b-museum.example", "b2.example"]
    rows = sso.db.query(OrganizationDomain).filter_by(organization_id=sso.other.organization_id).all()
    assert {(d.domain, d.verified_how) for d in rows} == {("b-museum.example", "platform_admin"),
                                                         ("b2.example", "platform_admin")}
    # Not another organization's domain, even on their say.
    r = sso.client.put(url, json={"provider": "oidc", "allowed_domains": [DOMAIN]}, headers=headers)
    assert r.status_code == 422 and "another organization's" in r.text
    r = sso.client.put(url, json={"provider": "oidc", "allowed_domains": ["b2.example"]}, headers=headers)
    assert r.get_json()["sso_config"]["allowed_domains"] == ["b2.example"]


def test_sensitive_changes_need_a_recent_check(sso):
    stale = generate_access_token(str(sso.admin.user_id), sso.admin.email, active_organization_id=str(sso.oid),
                                  mfa_verified=True,
                                  mfa_at=(datetime.now(timezone.utc) - timedelta(hours=2)).isoformat())
    headers = {"Authorization": f"Bearer {stale}"}
    r = sso.client.put(f"/api/organizations/{sso.oid}/sso", json={"enabled": False}, headers=headers)
    assert r.status_code == 403 and r.get_json()["error"]["code"] == "mfa_stale"
    r = sso.client.post(f"/api/organizations/{sso.oid}/sso/domains", json={"domain": "x.example"}, headers=headers)
    assert r.status_code == 403
    assert sso.client.get(f"/api/organizations/{sso.oid}/sso", headers=headers).status_code == 200


# ── As the application's database role, with row-level security ───────────


def test_under_row_level_security(rls_client, rls_db_session, monkeypatch):
    """Sign-in works through the owner's connection; administrators' routes
    see their own organization's domains, links and requests only."""
    from sqlalchemy import text

    from app.models import Organization, OrganizationDomain, SSOAccessRequest, SSOConfiguration

    fake = FakeService()
    oidc_client.forget_discovered()
    monkeypatch.setattr(oidc_client, "_http_get_json", fake.get_json)
    monkeypatch.setattr(oidc_client, "_http_post_form", fake.post_form)
    monkeypatch.setattr(oidc_client, "_signing_key", fake.signing_key)
    db = rls_db_session
    db.execute(text("RESET ROLE"))
    a = Organization(name="A Library", slug="a-lib", is_demo=False, status="active")
    b = Organization(name="B Museum", slug="b-mus", is_demo=False, status="active")
    db.add_all([a, b])
    db.flush()
    perms = ["org.manage_settings", "org.users.create", "collections.view"]
    a_admin_role, b_admin_role = _role(db, a.organization_id, "manager", perms), _role(db, b.organization_id, "manager_b", perms)
    staff = _role(db, a.organization_id, "staff", ["collections.view"])
    ada, bo = _user(db, f"ada@{DOMAIN}"), _user(db, f"bo@{DOMAIN}")
    a_admin, b_admin = _user(db, f"admin@{DOMAIN}"), _user(db, "admin@b-museum.example")
    _member(db, a.organization_id, ada, staff)
    _member(db, a.organization_id, a_admin, a_admin_role)
    _member(db, b.organization_id, b_admin, b_admin_role)
    db.add(SSOConfiguration(organization_id=a.organization_id, provider="oidc", enabled=True, label="A sign-in",
                            discovery_url=ISSUER, client_id=CLIENT, auto_provision_users=False))
    db.add(OrganizationDomain(organization_id=a.organization_id, domain=DOMAIN, token="tok",
                              verified_at=datetime.now(timezone.utc), verified_how="platform_admin"))
    db.add(SSOAccessRequest(organization_id=a.organization_id, user_id=bo.user_id))
    db.commit()
    db.execute(text("SET ROLE madrona_app"))
    s = SimpleNamespace(client=rls_client, db=db, svc=fake)

    location = _start(s)
    assert _back(s, parse_qs(urlparse(location).query)["state"][0]) == "/"
    assert rls_client.cookies.get("refresh_token")
    me = rls_client.get("/api/me")
    assert me.status_code == 200, me.text
    assert me.get_json()["sso"] == {"org_slug": "a-lib", "label": "A sign-in"}
    out = rls_client.post("/api/auth/logout").get_json()
    assert out["sso_logout_url"].startswith(DOC["end_session_endpoint"])
    _forget(s)
    location = _start(s)
    assert _back(s, parse_qs(urlparse(location).query)["state"][0]) == "/"
    # Passwords are refused here too (the lookup is across organizations).
    db.execute(text("RESET ROLE"))
    db.query(SSOConfiguration).update({"require_sso": True, "break_glass_user_id": a_admin.user_id})
    db.commit()
    db.execute(text("SET ROLE madrona_app"))
    r = rls_client.post("/api/auth/login", json={"email": f"ada@{DOMAIN}", "password": "x"})
    assert r.status_code == 403 and r.get_json()["error"]["code"] == "sso_required"

    def headers(user, org):
        token = generate_access_token(str(user.user_id), user.email, active_organization_id=str(org.organization_id),
                                      mfa_verified=True, mfa_at=datetime.now(timezone.utc).isoformat())
        return {"Authorization": f"Bearer {token}"}

    base_a, base_b = f"/api/organizations/{a.organization_id}/sso", f"/api/organizations/{b.organization_id}/sso"
    got = rls_client.get(base_a, headers=headers(a_admin, a)).get_json()
    assert [d["domain"] for d in got["domains"]] == [DOMAIN] and got["waiting"] == 1
    [link] = rls_client.get(f"{base_a}/identities", headers=headers(a_admin, a)).get_json()["identities"]
    [request] = rls_client.get(f"{base_a}/requests", headers=headers(a_admin, a)).get_json()["requests"]

    got = rls_client.get(base_b, headers=headers(b_admin, b)).get_json()
    assert got["domains"] == [] and got["waiting"] == 0 and got["config"] is None
    assert rls_client.get(base_a, headers=headers(b_admin, b)).status_code == 403
    assert rls_client.delete(f"{base_b}/identities/{link['identity_id']}", headers=headers(b_admin, b)).status_code == 404
    r = rls_client.post(f"{base_b}/requests/{request['request_id']}/decline", headers=headers(b_admin, b))
    assert r.status_code == 404

    r = rls_client.post(f"{base_a}/requests/{request['request_id']}/approve", json={"role_id": str(staff.role_id)},
                        headers=headers(a_admin, a))
    assert r.status_code == 200, r.text
    r = rls_client.post(f"{base_a}/domains", json={"domain": "branch.a-library.org"}, headers=headers(a_admin, a))
    assert r.status_code == 201, r.text
    oidc_client.forget_discovered()

"""The rules a new password must meet (services/password_rules.py) and the
routes that set a password: reset, activation, change. First setup is in
test_api_install.py.

The bug these guard: the hosted sign-in service (Cognito) required 12
characters with all four kinds of character while the pages asked for 8, and
when Cognito refused a password the reset page answered "Failed to reset
password. Please try again." with a 500. The rule shown and checked must be the
one applied, and a refusal must say why.
"""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.models import PasswordResetToken, User
from app.services import cognito, password_rules
from app.services.auth_utils import generate_password_reset_token, hash_password_reset_token
from app.services.cognito import InvalidPasswordError
from app.services.password_rules import (
    COGNITO_DEFAULT_RULES,
    LOCAL_RULES,
    PasswordRules,
    current_password_rules,
    describe_password_rules,
    password_problems,
)

HOSTED_POLICY = {
    "MinimumLength": 12,
    "RequireUppercase": True,
    "RequireLowercase": True,
    "RequireNumbers": True,
    "RequireSymbols": True,
}
HOSTED_RULES = PasswordRules(12, True, True, True, True)
STRONG = "Long-enough-pw-42"
COGNITO_TOO_SHORT = "Password does not conform to policy: Password not long enough"


@pytest.fixture
def provider(monkeypatch):
    """Set the resolved sign-in provider for one test."""
    from app.config import get_settings

    def set_provider(name):
        monkeypatch.setattr(type(get_settings()), "resolved_auth_provider", property(lambda self: name))
        password_rules.forget_password_rules()

    return set_provider


@pytest.fixture
def hosted_pool(monkeypatch, provider):
    """Cognito, with the hosted pool's policy. Returns the list of policy reads."""
    provider("cognito")
    reads = []

    def policy():
        reads.append(1)
        return dict(HOSTED_POLICY)

    monkeypatch.setattr(cognito, "cognito_password_policy", policy)
    password_rules.forget_password_rules()
    return reads


def _error(resp):
    body = resp.get_json()
    return body.get("error") or {}


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------


class TestRules:
    def test_local_rule_is_length_only(self):
        assert password_problems("short", LOCAL_RULES) == ["is too short"]
        assert password_problems("eightchr", LOCAL_RULES) == []

    def test_every_kind_is_checked(self):
        assert password_problems("abcdefghijkl", HOSTED_RULES) == [
            "has no uppercase letter", "has no number", "has no symbol",
        ]
        assert password_problems("ABCDEFGHIJK1!", HOSTED_RULES) == ["has no lowercase letter"]
        assert password_problems("Ab1!", HOSTED_RULES) == ["is too short"]
        assert password_problems(STRONG, HOSTED_RULES) == []

    @pytest.mark.parametrize("symbol", list("^$*.[]{}()?\"!@#%&/\\,><':;|_~`=+-"))
    def test_cognito_symbols_count(self, symbol):
        assert password_problems(f"Abcdefghijk1{symbol}", HOSTED_RULES) == []

    def test_a_space_counts_only_inside(self):
        assert password_problems("Abcdef ghijk1", HOSTED_RULES) == []
        assert "has no symbol" in password_problems("Abcdefghijk1 ", HOSTED_RULES)
        assert "has no symbol" in password_problems(" Abcdefghijk1", HOSTED_RULES)

    def test_described_in_one_sentence(self):
        assert describe_password_rules(HOSTED_RULES) == (
            "At least 12 characters, including an uppercase letter, a lowercase "
            "letter, a number and a symbol."
        )
        assert describe_password_rules(LOCAL_RULES) == "At least 8 characters."

    def test_local_sign_in_uses_madronas_rule(self, provider, monkeypatch):
        provider("local")
        monkeypatch.setattr(cognito, "cognito_password_policy", lambda: pytest.fail("asked Cognito"))
        assert current_password_rules() == LOCAL_RULES

    def test_cognito_rule_is_the_pools_policy_read_once(self, hosted_pool):
        assert current_password_rules() == HOSTED_RULES
        assert current_password_rules() == HOSTED_RULES
        assert len(hosted_pool) == 1
        password_rules.forget_password_rules()
        current_password_rules()
        assert len(hosted_pool) == 2

    def test_unreadable_policy_assumes_cognitos_default(self, provider, monkeypatch):
        provider("cognito")

        def denied():
            raise cognito.CognitoAuthError("not authorized to DescribeUserPool", "AccessDeniedException")

        monkeypatch.setattr(cognito, "cognito_password_policy", denied)
        password_rules.forget_password_rules()
        assert current_password_rules() == COGNITO_DEFAULT_RULES


# ---------------------------------------------------------------------------
# GET /api/auth/password-rules
# ---------------------------------------------------------------------------


class TestRulesEndpoint:
    def test_signed_out_page_can_read_the_hosted_rule(self, client, hosted_pool):
        resp = client.get("/api/auth/password-rules")
        assert resp.status_code == 200
        assert resp.get_json() == {
            "min_length": 12,
            "require_lowercase": True,
            "require_uppercase": True,
            "require_number": True,
            "require_symbol": True,
            "description": describe_password_rules(HOSTED_RULES),
        }

    def test_local_rule(self, client, provider):
        provider("local")
        resp = client.get("/api/auth/password-rules")
        assert resp.get_json()["min_length"] == 8
        assert resp.get_json()["description"] == "At least 8 characters."


# ---------------------------------------------------------------------------
# Password reset: the reported bug
# ---------------------------------------------------------------------------


def _reset_token(db_session, email="reset-rules@example.com"):
    user = User(email=email, password_hash="x", status="active")
    db_session.add(user)
    db_session.flush()
    raw = generate_password_reset_token()
    record = PasswordResetToken(
        user_id=user.user_id,
        token_hash=hash_password_reset_token(raw),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db_session.add(record)
    db_session.commit()
    return raw, record


def _confirm(client, token, password):
    return client.post(
        "/api/auth/password-reset/confirm",
        data=json.dumps({"token": token, "password": password}),
        content_type="application/json",
    )


class TestPasswordResetConfirm:
    @patch("app.fastapi_app.routers.auth.cognito_admin_set_user_password")
    def test_short_password_is_refused_with_the_hosted_rule(self, set_pw, client, db_session, hosted_pool):
        raw, record = _reset_token(db_session)
        resp = _confirm(client, raw, "Short-pw-1")
        assert resp.status_code == 400
        err = _error(resp)
        assert err["code"] == "password_rules"
        assert err["message"] == (
            "This password is too short. Passwords need at least 12 characters, "
            "including an uppercase letter, a lowercase letter, a number and a symbol."
        )
        assert err["details"]["rules"]["min_length"] == 12
        set_pw.assert_not_called()
        db_session.refresh(record)
        assert record.used_at is None, "a refused password must leave the link usable"

    @patch("app.fastapi_app.routers.auth.cognito_admin_set_user_password")
    def test_cognito_refusal_is_a_400_with_its_reason(self, set_pw, client, db_session, provider, monkeypatch):
        # Madrona believes 8 characters will do; the pool says otherwise.
        provider("cognito")
        reads = []
        monkeypatch.setattr(cognito, "cognito_password_policy", lambda: reads.append(1) or {"MinimumLength": 8})
        password_rules.forget_password_rules()
        set_pw.side_effect = InvalidPasswordError(COGNITO_TOO_SHORT, "InvalidPasswordException")

        raw, record = _reset_token(db_session)
        resp = _confirm(client, raw, "eight-chars")
        assert resp.status_code == 400, resp.get_json()
        err = _error(resp)
        assert err["code"] == "password_rules"
        assert err["message"].startswith(
            "The sign-in service didn't accept this password (Password not long enough)."
        )
        db_session.refresh(record)
        assert record.used_at is None
        # The refusal means the policy changed: it is read again.
        assert len(reads) == 2

    @patch("app.fastapi_app.routers.auth.cognito_admin_set_user_password")
    def test_password_meeting_the_rule_resets(self, set_pw, client, db_session, hosted_pool):
        raw, record = _reset_token(db_session)
        resp = _confirm(client, raw, STRONG)
        assert resp.status_code == 200, resp.get_json()
        set_pw.assert_called_once()
        db_session.refresh(record)
        assert record.used_at is not None

    def test_local_reset_keeps_the_8_character_rule(self, client, db_session, provider):
        provider("local")
        raw, _ = _reset_token(db_session)
        resp = _confirm(client, raw, "seven77")
        assert resp.status_code == 400
        assert "at least 8 characters" in _error(resp)["message"]
        assert _confirm(client, raw, "eight888").status_code == 200


# ---------------------------------------------------------------------------
# Activation, password change and first setup apply the same rule
# ---------------------------------------------------------------------------


@pytest.fixture
def invitation(db_session):
    from app.models import Organization, OrganizationInvitation, OrganizationMembership, Role

    org = Organization(name="Rules Org", slug="rules-org", status="active")
    role = Role(role_key="curator", display_name="Curator", description="t", is_system=True)
    db_session.add_all([org, role])
    db_session.flush()
    user = User(email="invited-rules@example.com", status="invited", password_hash="")
    db_session.add(user)
    db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=user.user_id, organization_id=org.organization_id,
        role_id=role.role_id, role="member", status="active",
    ))
    token = "rules-invite-token"
    db_session.add(OrganizationInvitation(
        organization_id=org.organization_id, user_id=user.user_id, email=user.email,
        role="curator", token_hash=hashlib.sha256(token.encode()).hexdigest(),
        expires_at=datetime.now(timezone.utc) + timedelta(days=7), invited_by=user.user_id,
    ))
    db_session.commit()
    return user, token


class TestOtherRoutes:
    @patch("app.fastapi_app.routers.auth.cognito_admin_set_user_password")
    def test_activation_refuses_a_weak_password(self, set_pw, client, db_session, hosted_pool, invitation):
        user, token = invitation
        resp = client.post("/api/auth/activate", json={"token": token, "password": "weakpassword"})
        assert resp.status_code == 400, resp.get_json()
        assert _error(resp)["code"] == "password_rules"
        set_pw.assert_not_called()
        db_session.refresh(user)
        assert user.status == "invited"

    @patch("app.fastapi_app.routers.auth.cognito_admin_set_user_password")
    def test_activation_reports_a_cognito_refusal(self, set_pw, client, db_session, hosted_pool, invitation):
        set_pw.side_effect = InvalidPasswordError(COGNITO_TOO_SHORT, "InvalidPasswordException")
        user, token = invitation
        resp = client.post("/api/auth/activate", json={"token": token, "password": STRONG})
        assert resp.status_code == 400, resp.get_json()
        assert "Password not long enough" in _error(resp)["message"]

    def test_change_password_refuses_before_asking_cognito(self, client, db_session, hosted_pool, monkeypatch):
        from app.fastapi_app.routers import auth as auth_router

        user = User(email="change-rules@example.com", status="active", password_hash="x")
        db_session.add(user)
        db_session.commit()
        monkeypatch.setattr(auth_router, "_validate_refresh_cookie", lambda request, db: (None, user))
        monkeypatch.setattr(auth_router, "cognito_initiate_auth", lambda *a, **k: pytest.fail("asked Cognito"))
        resp = client.post("/api/auth/password/change", json={
            "current_password": "whatever", "new_password": "weakpassword",
        })
        assert resp.status_code == 400, resp.get_json()
        assert _error(resp)["code"] == "password_rules"

    def test_change_password_reports_a_cognito_refusal(self, client, db_session, hosted_pool, monkeypatch):
        from app.fastapi_app.routers import auth as auth_router
        from app.services.cognito import AuthSuccess, AuthTokens

        user = User(email="change-rules2@example.com", status="active", password_hash="x")
        db_session.add(user)
        db_session.commit()
        monkeypatch.setattr(auth_router, "_validate_refresh_cookie", lambda request, db: (None, user))
        tokens = AuthTokens(access_token="a", id_token="i", refresh_token="r", expires_in=3600)
        monkeypatch.setattr(auth_router, "cognito_initiate_auth", lambda *a, **k: AuthSuccess(tokens=tokens))

        def refuse(*a, **k):
            raise InvalidPasswordError(COGNITO_TOO_SHORT, "InvalidPasswordException")

        monkeypatch.setattr(auth_router, "cognito_change_password", refuse)
        resp = client.post("/api/auth/password/change", json={
            "current_password": "whatever", "new_password": STRONG,
        })
        assert resp.status_code == 400, resp.get_json()
        assert "Password not long enough" in _error(resp)["message"]


class TestGeneratedPasswords:
    @pytest.mark.parametrize("module", [
        "app.fastapi_app.routers.organizations",
        "app.services.provisioning_service",
    ])
    def test_temporary_passwords_meet_a_longer_pool_rule(self, module, provider, monkeypatch):
        import importlib

        provider("cognito")
        monkeypatch.setattr(cognito, "cognito_password_policy", lambda: {**HOSTED_POLICY, "MinimumLength": 20})
        password_rules.forget_password_rules()
        temp = importlib.import_module(module)._generate_temp_password()
        assert password_problems(temp, PasswordRules(20, True, True, True, True)) == []

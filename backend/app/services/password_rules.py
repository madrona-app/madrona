"""The rules a new password must meet, and checking a password against them.

With local sign-in the rule is Madrona's own: at least 8 characters.

With Amazon Cognito the rule is the user pool's password policy, because
Cognito refuses any password that breaks it, whatever Madrona thinks. The
policy is read from the pool (cognito-idp:DescribeUserPool) and kept for ten
minutes, so the pages can show the rule that will actually be applied and a
password that breaks it is refused with the reason before Cognito is asked.

If the policy can't be read (most often because the server's AWS role may not
call DescribeUserPool), Cognito's default policy is assumed: 8 characters with
a lowercase letter, an uppercase letter, a number and a symbol. A pool set
stricter than that still refuses some passwords this check lets through; those
refusals reach the person with Cognito's reason (see cognito_refusal_message),
not as a server error.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import asdict, dataclass

from fastapi import HTTPException

from app.config import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PasswordRules:
    min_length: int
    require_lowercase: bool
    require_uppercase: bool
    require_number: bool
    require_symbol: bool

    def to_dict(self) -> dict:
        return {**asdict(self), "description": describe_password_rules(self)}


# Madrona's own rule, for local sign-in.
LOCAL_RULES = PasswordRules(
    min_length=8,
    require_lowercase=False,
    require_uppercase=False,
    require_number=False,
    require_symbol=False,
)

# Cognito's default policy, assumed when the pool's own can't be read.
COGNITO_DEFAULT_RULES = PasswordRules(
    min_length=8,
    require_lowercase=True,
    require_uppercase=True,
    require_number=True,
    require_symbol=True,
)

# The characters Cognito counts as symbols. A space counts too, but not at the
# start or end of a password.
# https://docs.aws.amazon.com/cognito/latest/developerguide/managing-users-passwords.html
COGNITO_SYMBOLS = frozenset("^$*.[]{}()?\"!@#%&/\\,><':;|_~`=+-")

_CACHE_SECONDS = 600
_cache_lock = threading.Lock()
_cache: tuple[float, str, PasswordRules] | None = None


def _rules_from_cognito_policy(policy: dict) -> PasswordRules:
    return PasswordRules(
        min_length=int(policy.get("MinimumLength") or COGNITO_DEFAULT_RULES.min_length),
        require_lowercase=bool(policy.get("RequireLowercase", False)),
        require_uppercase=bool(policy.get("RequireUppercase", False)),
        require_number=bool(policy.get("RequireNumbers", False)),
        require_symbol=bool(policy.get("RequireSymbols", False)),
    )


def current_password_rules() -> PasswordRules:
    """The rule a new password must meet on this instance, as it stands now."""
    global _cache
    settings = get_settings()
    if settings.resolved_auth_provider != "cognito":
        return LOCAL_RULES

    pool_id = os.environ.get("COGNITO_USER_POOL_ID", "")
    now = time.monotonic()
    with _cache_lock:
        if _cache and _cache[1] == pool_id and now - _cache[0] < _CACHE_SECONDS:
            return _cache[2]

    try:
        from app.services.cognito import cognito_password_policy

        rules = _rules_from_cognito_policy(cognito_password_policy())
    except Exception as exc:  # noqa: BLE001 - any failure falls back the same way
        logger.warning(
            "Could not read the Cognito pool's password policy (%s); assuming "
            "Cognito's default policy. Allow cognito-idp:DescribeUserPool to "
            "show and check the pool's own.",
            exc,
        )
        rules = COGNITO_DEFAULT_RULES

    with _cache_lock:
        _cache = (now, pool_id, rules)
    return rules


def forget_password_rules() -> None:
    """Read the policy afresh next time, e.g. after Cognito refused a password
    this check let through, which means the pool's policy has changed."""
    global _cache
    with _cache_lock:
        _cache = None


def _join(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _rule_phrase(rules: PasswordRules) -> str:
    kinds = []
    if rules.require_uppercase:
        kinds.append("an uppercase letter")
    if rules.require_lowercase:
        kinds.append("a lowercase letter")
    if rules.require_number:
        kinds.append("a number")
    if rules.require_symbol:
        kinds.append("a symbol")
    phrase = f"at least {rules.min_length} characters"
    if kinds:
        phrase += ", including " + _join(kinds)
    return phrase


def describe_password_rules(rules: PasswordRules) -> str:
    """The rule in one sentence, e.g. 'At least 12 characters, including an
    uppercase letter, a lowercase letter, a number and a symbol.'"""
    phrase = _rule_phrase(rules)
    return phrase[0].upper() + phrase[1:] + "."


def password_problems(password: str, rules: PasswordRules) -> list[str]:
    """What the password lacks, in words that finish 'This password ...'.
    Empty when it meets the rules."""
    problems = []
    if len(password) < rules.min_length:
        problems.append("is too short")
    if rules.require_uppercase and not any("A" <= c <= "Z" for c in password):
        problems.append("has no uppercase letter")
    if rules.require_lowercase and not any("a" <= c <= "z" for c in password):
        problems.append("has no lowercase letter")
    if rules.require_number and not any("0" <= c <= "9" for c in password):
        problems.append("has no number")
    if rules.require_symbol and not (
        any(c in COGNITO_SYMBOLS for c in password) or " " in password.strip(" ")
    ):
        problems.append("has no symbol")
    return problems


def _refusal(message: str, rules: PasswordRules) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={
            "code": "password_rules",
            "message": message,
            "details": {"rules": rules.to_dict()},
        },
    )


def check_new_password(password: str) -> None:
    """Refuse, with the reason, a new password that breaks this instance's rule."""
    rules = current_password_rules()
    problems = password_problems(password, rules)
    if problems:
        raise _refusal(
            f"This password {_join(problems)}. Passwords need {_rule_phrase(rules)}.",
            rules,
        )


def cognito_refusal_message(reason: str) -> str:
    """Cognito's refusal of a password, as something a person can act on.

    Cognito's message reads 'Password does not conform to policy: Password not
    long enough'; the part after the colon is the reason.
    """
    reason = (reason or "").split(":", 1)[-1].strip().rstrip(".") or "it breaks the password rules"
    rules = current_password_rules()
    return (
        f"The sign-in service didn't accept this password ({reason}). "
        f"Passwords need {_rule_phrase(rules)}."
    )


def cognito_refusal(reason: str) -> HTTPException:
    """The 400 to raise when Cognito refused a new password."""
    forget_password_rules()
    return _refusal(cognito_refusal_message(reason), current_password_rules())

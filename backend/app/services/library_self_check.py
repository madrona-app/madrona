"""Self-check accounts (models.LibrarySelfCheckAccount): how a self-check
machine, or another SIP2 client, signs in to the SIP2 server (app/sip2/).

Madrona makes both the login and the password. The login is ``sc`` and ten
letters and digits, unique on the server: a machine signs in before it says
which library it belongs to, so the login alone must find its account, and
a library choosing its own would learn which names other libraries use. The
password is 24 random characters, shown to staff once when it is made and
kept only as a hash; a library that loses it makes a new one, and the old
one stops working.

Signing in checks the password (a login that is no account's costs the same
time), that the account is in use, that the machine is in one of its
allowed networks, and that the library's organization is active with the
Library app on. Then the account's library is the one every message on the
connection is about.
"""

from __future__ import annotations

import ipaddress
import secrets
import string
from datetime import datetime
from functools import lru_cache

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import LibrarySelfCheckAccount, Organization
from app.services import library_settings
from app.services.auth_utils import hash_password, verify_password

LOGIN_PREFIX = "sc"
_LOGIN_ALPHABET = string.ascii_lowercase + string.digits
# Letters and digits only: nothing a SIP2 field or a machine's keypad trips on.
_PASSWORD_ALPHABET = string.ascii_letters + string.digits
PASSWORD_LENGTH = 24
#: Addresses or networks an account may list.
MAX_NETWORKS = 50


def new_login(db: Session) -> str:
    """A login no account on the server has."""
    while True:
        login = LOGIN_PREFIX + "".join(secrets.choice(_LOGIN_ALPHABET) for _ in range(10))
        taken = db.query(LibrarySelfCheckAccount.self_check_account_id).filter(
            func.lower(LibrarySelfCheckAccount.login) == login,
        ).first()
        if taken is None:
            return login


def set_new_password(account: LibrarySelfCheckAccount) -> str:
    """Give ``account`` a new password, and return it: the only time it is
    seen."""
    password = "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH))
    account.password_hash = hash_password(password)
    return password


def parse_networks(values: list[str] | None) -> list[str]:
    """``values`` as networks in their standard form ("192.0.2.7" becomes
    "192.0.2.7/32"), or ``ValueError`` saying which can't be read."""
    networks = []
    for value in values or []:
        text = (value or "").strip()
        if not text:
            continue
        try:
            network = ipaddress.ip_network(text, strict=False)
        except ValueError:
            raise ValueError(f"“{text}” is not an address or a network, like 192.0.2.10 or 192.0.2.0/24.") from None
        if str(network) not in networks:
            networks.append(str(network))
    if len(networks) > MAX_NETWORKS:
        raise ValueError(f"List at most {MAX_NETWORKS} addresses or networks.")
    return networks


def allowed_from(account: LibrarySelfCheckAccount, address: str | None) -> bool:
    """Whether a machine at ``address`` may sign in as ``account``."""
    if not account.allowed_networks:
        return True
    try:
        ip = ipaddress.ip_address((address or "").split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return any(ip in ipaddress.ip_network(n, strict=False) for n in account.allowed_networks)


@lru_cache(maxsize=1)
def _decoy_hash() -> str:
    return hash_password("not-a-self-check-password")


def sign_in(
    db: Session, login: str | None, password: str | None, address: str | None, now: datetime,
) -> LibrarySelfCheckAccount | None:
    """The account a machine signs in as, or None. Records when and from
    where; the caller commits."""
    from app.services.discovery_service import public_app_on

    login = (login or "").strip().lower()
    password = password or ""
    account = None
    if login and len(login) <= 64:
        account = db.query(LibrarySelfCheckAccount).filter(func.lower(LibrarySelfCheckAccount.login) == login).first()
    if account is None or len(password) > 200:
        verify_password(password[:200], _decoy_hash())
        return None
    if not verify_password(password, account.password_hash):
        return None
    if not account.is_active or not allowed_from(account, address):
        return None
    if not public_app_on(db, account.organization_id, "library"):
        return None
    account.last_signed_in_at = now
    account.last_signed_in_from = (address or "")[:64] or None
    return account


def institution_id(db: Session, account: LibrarySelfCheckAccount) -> str:
    """How the library is named to the machine (SIP2 field AO)."""
    if account.institution_id:
        return account.institution_id
    code = library_settings.marc_org_code(db, account.organization_id)
    if code:
        return code
    return db.query(Organization.slug).filter(Organization.organization_id == account.organization_id).scalar() or ""

"""
Authentication utilities for ORG2 browser auth.

Provides:
- Password hashing with bcrypt
- JWT access token generation/validation
- Refresh token generation/validation
- Verification code generation/hashing
"""

import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.config import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()


# ============================================================================
# Password Hashing
# ============================================================================


def hash_password(password: str) -> str:
    """
    Hash a password using bcrypt.
    
    Args:
        password: Plain text password
        
    Returns:
        Hashed password string (bcrypt format)
    """
    password_bytes = password.encode('utf-8')
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password_bytes, salt)
    return hashed.decode('utf-8')


def verify_password(password: str, password_hash: str) -> bool:
    """
    Verify a password against a bcrypt hash.
    
    Args:
        password: Plain text password to verify
        password_hash: Bcrypt hash to verify against
        
    Returns:
        True if password matches hash, False otherwise
    """
    try:
        password_bytes = password.encode('utf-8')
        hash_bytes = password_hash.encode('utf-8')
        return bcrypt.checkpw(password_bytes, hash_bytes)
    except Exception as e:
        logger.error(f"Password verification error: {e}")
        return False


# ============================================================================
# JWT Access Tokens
# ============================================================================


def generate_access_token(
    user_id: str,
    email: str,
    active_organization_id: str | None = None,
    expires_minutes: int = 15,
    mfa_verified: bool = False,
    mfa_at: str | None = None,
) -> str:
    """
    Generate a JWT access token for API authentication.

    Args:
        user_id: User UUID as string
        email: User email
        active_organization_id: Optional active org UUID
        expires_minutes: Token expiration time in minutes (default: 15)
        mfa_verified: Whether MFA was verified for this session
        mfa_at: ISO timestamp when MFA was verified

    Returns:
        JWT token string
    """
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=expires_minutes)

    payload = {
        'sub': user_id,  # Subject (user ID)
        'email': email,
        'active_organization_id': active_organization_id,
        'iat': now,  # Issued at
        'exp': expires_at,  # Expiration
        'type': 'access',
        'mfa_verified': mfa_verified,
        'mfa_at': mfa_at,
    }

    token = jwt.encode(payload, settings.secret_key, algorithm='HS256')
    return token


def decode_access_token(token: str) -> dict[str, Any] | None:
    """
    Decode and validate a JWT access token.
    
    Args:
        token: JWT token string
        
    Returns:
        Token payload dict if valid, None if invalid/expired
    """
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=['HS256'])
        
        # Verify token type
        if payload.get('type') != 'access':
            logger.warning("Invalid token type")
            return None
            
        return payload
    except jwt.ExpiredSignatureError:
        logger.debug("Access token expired")
        return None
    except jwt.InvalidTokenError as e:
        logger.warning(f"Invalid access token: {e}")
        return None


# ============================================================================
# Refresh Tokens
# ============================================================================


def generate_refresh_token() -> str:
    """
    Generate a cryptographically secure refresh token.
    
    Returns:
        Random token string (hex-encoded 32 bytes)
    """
    return secrets.token_hex(32)


def hash_refresh_token(token: str) -> str:
    """
    Hash a refresh token for storage using HMAC-SHA256.

    Uses the server secret as HMAC key so token hashes are useless
    without the key (prevents rainbow-table attacks on leaked DB).

    Args:
        token: Plain refresh token

    Returns:
        Hex-encoded HMAC-SHA256 hash
    """
    import hmac

    key_bytes = settings.secret_key.encode('utf-8')
    return hmac.new(key_bytes, token.encode('utf-8'), hashlib.sha256).hexdigest()


# ============================================================================
# Password Reset Tokens
# ============================================================================


def generate_password_reset_token() -> str:
    """
    Generate a cryptographically secure password reset token.

    Returns:
        URL-safe token string (32 bytes, base64 encoded)
    """
    return secrets.token_urlsafe(32)


def hash_password_reset_token(token: str) -> str:
    """
    Hash a password reset token for storage using HMAC-SHA256.

    Args:
        token: Plain reset token

    Returns:
        Hex-encoded HMAC-SHA256 hash
    """
    import hmac

    key_bytes = settings.secret_key.encode('utf-8')
    return hmac.new(key_bytes, token.encode('utf-8'), hashlib.sha256).hexdigest()


# ============================================================================
# Email Verification Tokens
# ============================================================================


def generate_email_verification_token() -> str:
    """
    Generate a cryptographically secure email verification token.

    Returns:
        URL-safe token string (32 bytes, base64 encoded).
    """
    return secrets.token_urlsafe(32)


def hash_email_verification_token(token: str) -> str:
    """
    Hash an email verification token for storage using HMAC-SHA256.

    Args:
        token: Plain verification token.

    Returns:
        Hex-encoded HMAC-SHA256 hash.
    """
    import hmac

    key_bytes = settings.secret_key.encode('utf-8')
    return hmac.new(key_bytes, token.encode('utf-8'), hashlib.sha256).hexdigest()


# ============================================================================
# Slug Generation
# ============================================================================


def generate_org_slug(base_name: str) -> str:
    """
    Generate a URL-safe slug for an organization.
    
    Args:
        base_name: Organization name
        
    Returns:
        Slug with random suffix (e.g., "acme-corp-a1b2c3d4")
    """
    # Normalize base name
    slug_base = base_name.lower().strip()
    slug_base = ''.join(c if c.isalnum() or c in ('-', '_') else '-' for c in slug_base)
    slug_base = slug_base[:40]  # Limit length
    
    # Add random suffix for uniqueness
    suffix = secrets.token_hex(4)
    
    return f"{slug_base}-{suffix}"


# ============================================================================
# API Keys (ORG3)
# ============================================================================


def generate_api_key() -> str:
    """
    Generate a customer API key with mkey_ prefix.
    
    Format: mkey_<40 hex chars> (total 45 chars)
    
    Returns:
        API key string to be given to customer (never stored)
    """
    random_part = secrets.token_hex(20)  # 40 hex chars
    return f"mkey_{random_part}"


def hash_api_key(api_key: str) -> str:
    """
    Hash an API key for storage using HMAC-SHA256.
    
    Uses server secret as HMAC key for additional security.
    
    Args:
        api_key: Plain API key
        
    Returns:
        Hex-encoded HMAC-SHA256 hash
    """
    import hmac
    
    key_bytes = settings.secret_key.encode('utf-8')
    message_bytes = api_key.encode('utf-8')
    
    hmac_hash = hmac.new(key_bytes, message_bytes, hashlib.sha256)
    return hmac_hash.hexdigest()


def get_api_key_prefix(api_key: str) -> str:
    """
    Extract the display prefix from an API key.
    
    Returns first 8 characters (e.g., "mkey_abc").
    
    Args:
        api_key: Full API key
        
    Returns:
        First 8 characters for display purposes
    """
    return api_key[:8]


# ============================================================================
# Portal member sessions and sign-in links
# ============================================================================
#
# Portal members (public-portal accounts for saved collections) are a separate
# identity from staff users. Their session token is signed with the same
# server secret and algorithm as staff access tokens, but carries a different
# ``type`` and an ``aud`` claim. ``decode_access_token`` rejects it (wrong
# type), and ``decode_portal_member_session`` rejects a staff access token
# (wrong type, and no audience), so neither can stand in for the other.

PORTAL_MEMBER_TOKEN_TYPE = 'portal_member'
PORTAL_MEMBER_AUDIENCE = 'madrona-portal-member'


def generate_portal_member_session(
    member_id: str,
    organization_id: str,
    session_version: int,
    auth_time: int,
    expires_minutes: int,
) -> str:
    """Signed session token for a portal member.

    ``auth_time`` is the epoch second the member signed in with a link; it is
    carried unchanged through sliding renewals so an absolute session limit
    can be enforced.
    """
    now = datetime.now(timezone.utc)
    payload = {
        'sub': member_id,
        'org': organization_id,
        'sv': session_version,
        'auth_time': auth_time,
        'iat': now,
        'exp': now + timedelta(minutes=expires_minutes),
        'type': PORTAL_MEMBER_TOKEN_TYPE,
        'aud': PORTAL_MEMBER_AUDIENCE,
    }
    return jwt.encode(payload, settings.secret_key, algorithm='HS256')


def decode_portal_member_session(token: str) -> dict[str, Any] | None:
    """Payload of a valid, unexpired portal member session token, else None."""
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=['HS256'],
            audience=PORTAL_MEMBER_AUDIENCE,
            options={'require': ['exp', 'iat', 'sub', 'aud']},
        )
    except jwt.InvalidTokenError:
        return None
    if payload.get('type') != PORTAL_MEMBER_TOKEN_TYPE:
        return None
    return payload


# ============================================================================
# Library patron sessions (the public library catalog)
# ============================================================================
#
# A library patron signed in to the public catalog is a third identity, apart
# from staff users and portal members: same secret and algorithm, its own
# ``type`` and audience, so none of the three tokens can stand in for another.
# Sign-in links use the same random token and keyed hash as portal members'.

LIBRARY_PATRON_TOKEN_TYPE = 'library_patron'
LIBRARY_PATRON_AUDIENCE = 'madrona-library-patron'


def generate_library_patron_session(
    patron_id: str,
    organization_id: str,
    session_version: int,
    auth_time: int,
    expires_minutes: int,
    via: str = 'link',
) -> str:
    """Signed session token for a library patron. ``auth_time`` is the epoch
    second they signed in, kept through renewals for the absolute limit;
    ``via`` is how: 'link' (an emailed link) or 'pin' (card number and
    PIN)."""
    now = datetime.now(timezone.utc)
    payload = {
        'sub': patron_id,
        'org': organization_id,
        'sv': session_version,
        'auth_time': auth_time,
        'via': via,
        'iat': now,
        'exp': now + timedelta(minutes=expires_minutes),
        'type': LIBRARY_PATRON_TOKEN_TYPE,
        'aud': LIBRARY_PATRON_AUDIENCE,
    }
    return jwt.encode(payload, settings.secret_key, algorithm='HS256')


def decode_library_patron_session(token: str) -> dict[str, Any] | None:
    """Payload of a valid, unexpired library patron session token, else None."""
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=['HS256'],
            audience=LIBRARY_PATRON_AUDIENCE,
            options={'require': ['exp', 'iat', 'sub', 'aud']},
        )
    except jwt.InvalidTokenError:
        return None
    if payload.get('type') != LIBRARY_PATRON_TOKEN_TYPE:
        return None
    return payload


def generate_portal_member_login_token() -> str:
    """Random one-time sign-in token (32 bytes, URL-safe)."""
    return secrets.token_urlsafe(32)


def hash_portal_member_login_token(token: str) -> str:
    """Keyed SHA-256 (HMAC) of a sign-in token, for storage and lookup.

    Same primitive as the password-reset and refresh-token hashes: a leaked
    database row cannot be turned back into a working link without the
    server secret.
    """
    import hmac

    key_bytes = settings.secret_key.encode('utf-8')
    return hmac.new(key_bytes, token.encode('utf-8'), hashlib.sha256).hexdigest()

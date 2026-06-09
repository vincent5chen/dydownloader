"""
Authentication utilities — JWT tokens + password hashing.

- create_user_token / verify_user_token: JWT with HS256, 1-year expiry
- hash_password / verify_password: bcrypt via passlib
- generate_user_id: UUID v4 for anonymous users
"""

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

logger = logging.getLogger(__name__)

# ── JWT config ────────────────────────────────────────────────────────────

_JWT_SECRET = os.getenv("JWT_SECRET", "douyin-dl-dev-secret-change-in-production")
_JWT_ALGORITHM = "HS256"
_TOKEN_EXPIRY_DAYS = 365  # 1 year for both anonymous and registered users


def create_user_token(user_id: str, user_type: str = "anonymous") -> str:
    """
    Create a signed JWT token for a user.

    Args:
        user_id: The user's public UUID.
        user_type: anonymous | registered | premium

    Returns:
        JWT string suitable for Set-Cookie.
    """
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "typ": user_type,
        "iat": now,
        "exp": now + timedelta(days=_TOKEN_EXPIRY_DAYS),
    }
    token = jwt.encode(payload, _JWT_SECRET, algorithm=_JWT_ALGORITHM)
    return token


def verify_user_token(token: str) -> dict | None:
    """
    Verify and decode a JWT token.

    Returns:
        Payload dict with keys: sub (user_id), typ (user_type), iat, exp
        None if token is invalid or expired.
    """
    try:
        payload = jwt.decode(
            token, _JWT_SECRET, algorithms=[_JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        return payload
    except jwt.ExpiredSignatureError:
        logger.debug("JWT token expired")
        return None
    except jwt.InvalidTokenError as e:
        logger.debug(f"JWT token invalid: {e}")
        return None


# ── Password hashing ──────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    """Hash a plain-text password with bcrypt (truncates to 72 bytes)."""
    # bcrypt has a 72-byte input limit
    password_bytes = password.encode("utf-8")[:72]
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password_bytes, salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain-text password against its bcrypt hash."""
    password_bytes = plain_password.encode("utf-8")[:72]
    hashed_bytes = hashed_password.encode("utf-8")
    return bcrypt.checkpw(password_bytes, hashed_bytes)


# ── User ID generation ────────────────────────────────────────────────────

def generate_user_id() -> str:
    """Generate a URL-safe unique user ID (UUID v4, 36 chars)."""
    return str(uuid.uuid4())


# ── Email validation ──────────────────────────────────────────────────────

import re as _re

_EMAIL_RE = _re.compile(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$')


def is_valid_email(email: str) -> bool:
    """Check if the string looks like a valid email address."""
    return bool(_EMAIL_RE.match(email))

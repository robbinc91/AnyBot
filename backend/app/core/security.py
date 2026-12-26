"""Argon2id password hashing, HS256 JWTs, and opaque refresh token helpers."""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jwt import InvalidTokenError

from app.core.config import Settings

JWT_ALGORITHM = "HS256"

_password_hasher = PasswordHasher()
# Precomputed dummy hash to equalize timing when a login identifier does not exist.
_DUMMY_PASSWORD_HASH = _password_hasher.hash("anybot-dummy-password-for-timing")


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: uuid.UUID
    role: str
    jti: str
    iat: int
    exp: int


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_dummy_password(password: str) -> None:
    """Run Argon2id verification against a dummy hash to reduce timing differences."""
    verify_password(password, _DUMMY_PASSWORD_HASH)


def needs_password_rehash(password_hash: str) -> bool:
    try:
        return _password_hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return False


def create_access_token(
    user_id: uuid.UUID,
    role: str,
    settings: Settings,
) -> tuple[str, int]:
    """Create a signed HS256 JWT access token and return (token, expires_in_seconds)."""
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=settings.access_token_ttl_minutes)
    exp = now + expires_delta
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token: str, settings: Settings) -> AccessTokenClaims:
    """Decode and strictly verify an HS256 JWT access token."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "role", "iat", "exp", "jti"]},
        )
        user_id = uuid.UUID(str(payload["sub"]))
        role = str(payload["role"])
        jti = str(payload["jti"])
        iat = int(payload["iat"])
        exp = int(payload["exp"])
    except (InvalidTokenError, ValueError, TypeError, KeyError) as exc:
        raise ValueError("Invalid or expired access token.") from exc
    return AccessTokenClaims(user_id=user_id, role=role, jti=jti, iat=iat, exp=exp)


def generate_refresh_token() -> str:
    """Generate a cryptographically random opaque refresh token (256-bit entropy)."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of a raw refresh token for DB storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

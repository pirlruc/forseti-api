"""Argon2id password hashing with constant-time unknown-user verification."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_HASHER = PasswordHasher()
_DUMMY_HASH = _HASHER.hash("forseti-constant-time-dummy")
_MIN_PASSWORD_LENGTH = 12


def hash_password(password: str) -> str:
    """Hash a password using Argon2id.

    Args:
        password: Plaintext password at least 12 characters long.

    Returns:
        PHC-formatted Argon2id hash string.

    Raises:
        ValueError: When password is shorter than 12 characters.
    """
    if len(password) < _MIN_PASSWORD_LENGTH:
        raise ValueError("password_too_short")
    return _HASHER.hash(password)


def password_matches(stored_hash: str | None, password: str) -> bool:
    """Verify a password against a stored hash without leaking user existence.

    Args:
        stored_hash: Stored Argon2id hash or None when user was not found.
        password: Candidate plaintext password.

    Returns:
        True when stored_hash is present and matches password.
    """
    candidate = stored_hash if stored_hash is not None else _DUMMY_HASH
    try:
        _HASHER.verify(candidate, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return stored_hash is not None

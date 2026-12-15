"""Cryptographic random token generation and HMAC-SHA256 hashing."""

from __future__ import annotations

import hashlib
import hmac
import secrets


def new_token() -> str:
    """Generate a URL-safe 256-bit random token.

    Returns:
        URL-safe random token string.
    """
    return secrets.token_urlsafe(32)


def token_hash(secret: str, raw_token: str) -> bytes:
    """Compute an HMAC-SHA256 digest of a raw token.

    Args:
        secret: Server-side session secret.
        raw_token: Raw cookie or CSRF token value.

    Returns:
        32-byte HMAC-SHA256 digest.
    """
    return hmac.new(
        secret.encode("utf-8"),
        raw_token.encode("utf-8"),
        hashlib.sha256,
    ).digest()


def tokens_match(secret: str, expected_hash: bytes, candidate: str | None) -> bool:
    """Verify a candidate token against a stored HMAC digest in constant time.

    Args:
        secret: Server-side session secret.
        expected_hash: Stored HMAC-SHA256 digest.
        candidate: Submitted candidate token or None.

    Returns:
        True when candidate matches expected_hash.
    """
    if not candidate:
        return False
    return hmac.compare_digest(expected_hash, token_hash(secret, candidate))

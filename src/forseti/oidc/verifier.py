"""GitHub Actions OIDC JWT verification, claim validation, and bounded body reader."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Request
from jwt import InvalidTokenError

from forseti.oidc.jwks import JwksCache, JwksError, JwksUnavailableError
from forseti.settings import DEFAULT_OIDC_ISSUER, Settings

MAX_REPORT_BODY_BYTES = 262_144
_LEEWAY_SECONDS = 60
# Covers the time between verifying a token and recording its jti.
_REPLAY_MARGIN_SECONDS = 300
_CLAIM_KEYS: tuple[str, ...] = (
    "repository",
    "repository_id",
    "repository_owner",
    "ref",
    "ref_type",
    "sha",
    "run_id",
    "job_workflow_ref",
)


class OidcError(RuntimeError):
    """Structured OIDC or ingest request error carrying a catalog error code."""

    def __init__(
        self,
        code: str,
        detail: str | None = None,
        *,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail
        self.retry_after = retry_after
        self.repository: str | None = None


@dataclass(frozen=True)
class OidcClaims:
    """Verified GitHub Actions OIDC claims bound to an ingested tag report."""

    jti: str
    exp: datetime
    repository: str
    repository_id: str
    repository_owner: str
    ref: str
    tag: str
    sha: str
    run_id: str
    run_attempt: str
    job_workflow_ref: str


def replay_cutoff(now: datetime) -> datetime:
    """Return the expiry before which a used jti can be forgotten.

    Args:
        now: Current UTC timestamp.

    Returns:
        Timestamp older than any `exp` that could still verify.
    """
    return now - timedelta(seconds=_LEEWAY_SECONDS + _REPLAY_MARGIN_SECONDS)


def extract_bearer_token(authorization: str | None) -> str:
    """Extract raw bearer token from an Authorization header.

    Args:
        authorization: Raw Authorization HTTP header value or None.

    Returns:
        Bearer token string.

    Raises:
        OidcError: When header is missing or not Bearer scheme.
    """
    if not authorization:
        raise OidcError("missing_token")
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].casefold() != "bearer" or not parts[1].strip():
        raise OidcError("missing_token")
    return parts[1].strip()


def _parse_rs256_kid(token: str) -> str:
    """Validate unverified JWT header enforces RS256 and a non-empty kid.

    Args:
        token: Encoded JWT string.

    Returns:
        Non-empty key ID string.

    Raises:
        OidcError: When header is unreadable, alg != RS256, or kid is missing.
    """
    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise OidcError("invalid_token") from exc
    alg = header.get("alg")
    if alg != "RS256":
        raise OidcError("invalid_algorithm")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid.strip():
        raise OidcError("invalid_token")
    return kid


def _require_str(payload: dict[str, object], key: str) -> str:
    """Read a required non-empty string claim from a decoded JWT payload.

    Args:
        payload: Decoded JWT claim dictionary.
        key: Claim name.

    Returns:
        Non-empty string claim value.

    Raises:
        OidcError: When claim is absent or empty.
    """
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise OidcError("invalid_token", f"missing claim {key}")
    return value.strip()


def verify_oidc_token(token: str, settings: Settings, jwks_cache: JwksCache) -> OidcClaims:
    """Verify a GitHub Actions OIDC RS256 JWT and enforce owner and tag policies.

    Args:
        token: Raw bearer JWT string.
        settings: Runtime settings holding audience and allowed owners.
        jwks_cache: JWKS key resolver.

    Returns:
        Verified OidcClaims dataclass.

    Raises:
        OidcError: On signature, algorithm, claim, owner, or ref_type failure.
    """
    kid = _parse_rs256_kid(token)
    try:
        signing_key = jwks_cache.get_signing_key(kid)
    except JwksUnavailableError as exc:
        raise OidcError("jwks_unavailable") from exc
    except JwksError as exc:
        raise OidcError("invalid_token", str(exc)) from exc

    try:
        decoded_raw: object = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.oidc_audience,
            issuer=DEFAULT_OIDC_ISSUER,
            leeway=_LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "nbf", "iss", "aud", "jti"]},
        )
    except InvalidTokenError as exc:
        raise OidcError("invalid_token") from exc

    if not isinstance(decoded_raw, dict):
        raise OidcError("invalid_token")
    payload: dict[str, object] = {str(k): v for k, v in decoded_raw.items()}
    return _build_claims(payload, settings)


def _extract_tag(ref_type: str, ref: str) -> str:
    """Validate that OIDC claims originate from a git tag and extract tag name.

    Args:
        ref_type: GitHub OIDC `ref_type` claim.
        ref: GitHub OIDC `ref` claim.

    Returns:
        Tag name without `refs/tags/` prefix.

    Raises:
        OidcError: With code `untagged_ref` when ref is not a tag.
    """
    if ref_type != "tag" or not ref.startswith("refs/tags/"):
        raise OidcError("untagged_ref")
    tag = ref.removeprefix("refs/tags/")
    if not tag:
        raise OidcError("untagged_ref")
    return tag


def _build_claims(payload: dict[str, object], settings: Settings) -> OidcClaims:
    """Validate required GitHub claims and authorization policy.

    Args:
        payload: Decoded JWT claim mapping.
        settings: Runtime settings.

    Returns:
        Validated OidcClaims object.

    Raises:
        OidcError: When claims fail policy checks.
    """
    vals = {key: _require_str(payload, key) for key in _CLAIM_KEYS}
    jti = _require_str(payload, "jti")
    exp_raw = payload.get("exp")
    if not isinstance(exp_raw, (int, float)):
        raise OidcError("invalid_token")
    if vals["repository_owner"].casefold() not in settings.allowed_owner_set():
        raise OidcError("forbidden_owner")
    tag = _extract_tag(vals["ref_type"], vals["ref"])
    attempt_raw = payload.get("run_attempt")
    run_attempt = str(attempt_raw).strip() if attempt_raw is not None else "1"
    return OidcClaims(
        jti=jti,
        exp=datetime.fromtimestamp(float(exp_raw), tz=UTC),
        repository=vals["repository"],
        repository_id=vals["repository_id"],
        repository_owner=vals["repository_owner"],
        ref=vals["ref"],
        tag=tag,
        sha=vals["sha"],
        run_id=vals["run_id"],
        run_attempt=run_attempt or "1",
        job_workflow_ref=vals["job_workflow_ref"],
    )


def check_claim_consistency(body: dict[str, object], claims: OidcClaims) -> None:
    """Reject body metadata keys that disagree with verified OIDC claims.

    Args:
        body: Parsed JSON request object.
        claims: Verified OIDC claims.

    Raises:
        OidcError: With code `claim_mismatch` when any present key disagrees.
    """
    expected: dict[str, str] = {
        "repository": claims.repository,
        "repository_id": claims.repository_id,
        "repository_owner": claims.repository_owner,
        "ref": claims.ref,
        "tag": claims.tag,
        "sha": claims.sha,
        "run_id": claims.run_id,
        "run_attempt": claims.run_attempt,
        "job_workflow_ref": claims.job_workflow_ref,
    }
    for key, want in expected.items():
        if key in body and str(body[key]) != want:
            raise OidcError("claim_mismatch", f"body.{key} disagrees with OIDC claim")


async def read_bounded_body(request: Request, max_bytes: int = MAX_REPORT_BODY_BYTES) -> bytes:
    """Read request body enforcing max_bytes via Content-Length and streaming.

    Args:
        request: Incoming FastAPI request.
        max_bytes: Maximum allowed body size in bytes.

    Returns:
        Raw request body bytes.

    Raises:
        OidcError: With code `body_too_large` when header or stream exceeds limit.
    """
    raw_len = request.headers.get("content-length")
    if raw_len is not None:
        try:
            declared = int(raw_len.strip())
        except ValueError as exc:
            raise OidcError("body_too_large") from exc
        if declared < 0 or declared > max_bytes:
            raise OidcError("body_too_large")

    buffer = bytearray()
    async for chunk in request.stream():
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise OidcError("body_too_large")
    return bytes(buffer)

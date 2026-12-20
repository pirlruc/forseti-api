"""RFC 9457 problem+json responses and shared security headers."""

from __future__ import annotations

from pydantic import BaseModel
from starlette.responses import JSONResponse, Response

SECURITY_HEADERS: dict[str, str] = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "geolocation=(), microphone=(), camera=()",
    "content-security-policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "form-action 'self'; "
        "base-uri 'self'"
    ),
}


class Problem(BaseModel):
    """RFC 9457 problem detail body."""

    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str | None = None


class FieldError(BaseModel):
    """Location and reason of one invalid request value, without the value itself."""

    loc: list[int | str]
    msg: str
    type: str


class ValidationProblem(BaseModel):
    """Problem body for requests that fail parameter or body validation.

    `detail` keeps the list shape published since 0.1.0.
    """

    type: str = "about:blank"
    title: str = "Request parameters or body are invalid."
    status: int = 422
    code: str = "invalid_request"
    detail: list[FieldError]


def stamp_security_headers[ResponseT: Response](
    response: ResponseT, *, no_store: bool = False
) -> ResponseT:
    """Attach baseline security headers to an HTTP response.

    Args:
        response: Starlette or FastAPI response object.
        no_store: When True, also set Cache-Control: no-store.

    Returns:
        The mutated response object.
    """
    for name, value in SECURITY_HEADERS.items():
        if name not in response.headers:
            response.headers[name] = value
    if no_store:
        response.headers["cache-control"] = "no-store"
    return response


def finish[ResponseT: Response](response: ResponseT) -> ResponseT:
    """Attach API response security headers with no-store caching.

    Args:
        response: Starlette or FastAPI response object.

    Returns:
        The same response with headers set.
    """
    return stamp_security_headers(response, no_store=True)


_CATALOG: dict[str, tuple[int, str]] = {
    "not_found": (404, "Not found."),
    "unauthenticated": (401, "Authentication required."),
    "invalid_credentials": (401, "Invalid username or password."),
    "locked": (429, "Account temporarily locked after repeated failures."),
    "disabled": (403, "Account disabled."),
    "csrf_invalid": (403, "Invalid CSRF token."),
    "rate_limited": (429, "Rate limit exceeded."),
    "body_too_large": (413, "Request body exceeds the maximum allowed size."),
    "missing_token": (401, "Missing bearer token."),
    "invalid_algorithm": (401, "Unsupported JWT signing algorithm."),
    "invalid_token": (401, "Invalid OIDC bearer token."),
    "token_replayed": (401, "OIDC token jti has already been used."),
    "forbidden_owner": (403, "Repository owner is not permitted."),
    "untagged_ref": (403, "Reports are accepted only for git tags."),
    "claim_mismatch": (400, "Payload metadata conflicts with verified OIDC claims."),
    "schema_invalid": (422, "Payload failed JSON schema validation."),
    "immutable_tag_conflict": (409, "Tag and commit already reported with different payload."),
    "version_conflict": (
        409,
        "Guardrails version tag or commit already imported with different content.",
    ),
    "invalid_request": (422, "Request parameters or body are invalid."),
    "method_not_allowed": (405, "Method not allowed."),
    "bad_request": (400, "Bad request."),
    "internal_error": (500, "Internal server error."),
    "jwks_unavailable": (503, "Token signing keys are temporarily unavailable."),
    "tag_mismatch": (422, "Release asset belongs to a different version."),
    "invalid_cursor": (422, "Pagination cursor is invalid."),
    "invalid_tag": (422, "Tag must be a valid semantic version."),
    "upstream_error": (502, "Failed to fetch release asset from upstream."),
    "checksum_mismatch": (422, "Downloaded release asset failed SHA-256 verification."),
    "token_not_configured": (503, "Guardrails read token is not configured."),
}


def json_model(model: BaseModel, *, status_code: int = 200) -> Response:
    """Serialize a Pydantic model directly to JSON with API security headers.

    Args:
        model: Pydantic model instance.
        status_code: HTTP status code.

    Returns:
        Starlette Response with application/json content type.
    """
    return finish(
        Response(
            content=model.model_dump_json(),
            status_code=status_code,
            media_type="application/json",
        )
    )


def json_model_list(
    items: list[BaseModel],
    *,
    status_code: int = 200,
) -> Response:
    """Serialize a list of Pydantic models to JSON with API security headers.

    Args:
        items: Sequence of Pydantic model instances.
        status_code: HTTP status code.

    Returns:
        Starlette Response with application/json content type.
    """
    payload = "[" + ",".join(item.model_dump_json() for item in items) + "]"
    return finish(
        Response(
            content=payload,
            status_code=status_code,
            media_type="application/json",
        )
    )


def problem(
    status: int,
    code: str,
    title: str,
    *,
    detail: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build an RFC 9457 application/problem+json response.

    Args:
        status: HTTP status code.
        code: Stable machine-readable error code.
        title: Human-readable short summary.
        detail: Optional safe explanatory detail.
        headers: Optional additional HTTP headers.

    Returns:
        JSONResponse with media type application/problem+json.
    """
    body = Problem(type="about:blank", title=title, status=status, code=code, detail=detail)
    response = JSONResponse(
        body.model_dump(exclude_none=True),
        status_code=status,
        media_type="application/problem+json",
        headers=headers,
    )
    return finish(response)


def coded(
    code: str,
    *,
    detail: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build a problem response from the shared error code catalog.

    Args:
        code: Key in the error catalog.
        detail: Optional safe detail text.
        headers: Optional extra response headers.

    Returns:
        RFC 9457 JSONResponse for the code.
    """
    status, title = _CATALOG[code]
    return problem(status, code, title, detail=detail, headers=headers)

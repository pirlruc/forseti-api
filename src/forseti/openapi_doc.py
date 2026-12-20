"""Deterministic OpenAPI 3.1 schema builder for Forseti API."""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine

from forseti.app import create_app
from forseti.errors import FieldError, Problem, ValidationProblem
from forseti.settings import Settings

_PUBLIC_PATHS = frozenset({"/api/v1/auth/login", "/api/v1/healthz", "/api/v1/readyz"})
_INGEST_PATH = "/api/v1/reports"
# These routes always required credentials, but the document did not say so. Adding the
# standard `security` field now counts as a breaking change in the APP-HTTP-004 gate, so
# the requirement is stated in an extension until a release may carry that change.
REQUIRED_SCHEMES = "x-required-security-schemes"
_SECURITY_SCHEMES: dict[str, object] = {
    "sessionCookie": {
        "type": "apiKey",
        "in": "cookie",
        "name": "__Host-forseti_session",
        "description": "Session cookie set by POST /api/v1/auth/login.",
    },
    "csrfHeader": {
        "type": "apiKey",
        "in": "header",
        "name": "x-csrf-token",
        "description": "Value of the CSRF cookie. Required with the session cookie on writes.",
    },
    "githubOidc": {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
        "description": "GitHub Actions OIDC token for the configured audience.",
    },
}


def _problem_response(description: str, schema: str = "Problem") -> dict[str, object]:
    """Describe one problem+json response.

    Args:
        description: Human-readable response description.
        schema: Name of the body schema.

    Returns:
        OpenAPI response object.
    """
    body = {"$ref": f"#/components/schemas/{schema}"}
    return {
        "description": description,
        "content": {"application/problem+json": {"schema": body}},
    }


def _as_object(value: object) -> dict[str, object]:
    """Return the same dictionary typed with string keys.

    Args:
        value: Node of the generated document.

    Returns:
        The node itself, so edits change the document.

    Raises:
        TypeError: When the node is not an object.
    """
    if not isinstance(value, dict):
        raise TypeError("expected an OpenAPI object")
    return value


def _operations(doc: dict[str, object]) -> Iterator[tuple[str, str, dict[str, object]]]:
    """Walk every operation in a document.

    Args:
        doc: OpenAPI document.

    Yields:
        `(method, path, operation)` tuples.
    """
    for path, item in _as_object(doc["paths"]).items():
        for method, operation in _as_object(item).items():
            yield method, path, _as_object(operation)


def _declare_security(doc: dict[str, object]) -> None:
    """Add security schemes and 401/403 responses to a document.

    Args:
        doc: OpenAPI document, changed in place.
    """
    components = _as_object(doc["components"])
    components["securitySchemes"] = _SECURITY_SCHEMES
    schemas = _as_object(components["schemas"])
    for unused in ("HTTPValidationError", "ValidationError"):
        schemas.pop(unused, None)
    for model in (Problem, FieldError, ValidationProblem):
        node = model.model_json_schema(ref_template="#/components/schemas/{model}")
        node.pop("$defs", None)
        schemas[model.__name__] = node
    for method, path, operation in _operations(doc):
        if "422" in _as_object(operation["responses"]):
            _as_object(operation["responses"])["422"] = _problem_response(
                "Invalid request.", "ValidationProblem"
            )
        if path in _PUBLIC_PATHS:
            continue
        responses = _as_object(operation["responses"])
        responses["401"] = _problem_response("Missing or invalid credentials.")
        if path == _INGEST_PATH:
            operation[REQUIRED_SCHEMES] = ["githubOidc"]
            responses["403"] = _problem_response("Repository or ref is not permitted.")
        elif method == "post":
            operation[REQUIRED_SCHEMES] = ["sessionCookie", "csrfHeader"]
            responses["403"] = _problem_response("Invalid CSRF token.")
        else:
            operation[REQUIRED_SCHEMES] = ["sessionCookie"]


def build_document() -> dict[str, object]:
    """Generate the OpenAPI 3.1 document without connecting to a live database.

    Returns:
        OpenAPI 3.1 schema dictionary.

    Raises:
        RuntimeError: When FastAPI returns an unexpected non-dictionary schema.
    """
    dummy_settings = Settings(
        env="test",
        oidc_audience="https://forseti.example.invalid",
        session_secret="0" * 32,
        cookie_secure=False,
        trusted_proxy=False,
    )
    dummy_engine = create_engine(dummy_settings.database_url, future=True)
    try:
        app = create_app(dummy_settings, engine=dummy_engine)
        raw: object = app.openapi()
        if not isinstance(raw, dict):
            raise RuntimeError("FastAPI returned non-dict OpenAPI schema.")
        doc = {str(k): v for k, v in raw.items()}
        _declare_security(doc)
        return doc
    finally:
        dummy_engine.dispose()

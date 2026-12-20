"""Every documented route requires credentials unless it is on the public list."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from sqlalchemy import Engine

from forseti.openapi_doc import REQUIRED_SCHEMES, _operations, build_document
from tests.support import make_client

_PUBLIC = {
    ("post", "/api/v1/auth/login"),
    ("get", "/api/v1/healthz"),
    ("get", "/api/v1/readyz"),
}
_QUERY = {"/api/v1/reports/{report_id}/diff": {"against": "1"}}
_BODY = {"/api/v1/admin/guardrail-versions/fetch": {"tag": "1.0.0"}}


@pytest.mark.parametrize(
    ("method", "path"),
    [(m, p) for m, p, _ in _operations(build_document()) if (m, p) not in _PUBLIC],
)
def test_route_refuses_anonymous_calls(
    clean_db: Engine, web_root: Path, method: str, path: str
) -> None:
    """Without a session or bearer token the answer is 401."""
    url = path.format(gid="PY-TEST-002", owner="o", name="n", report_id=1)
    resp: httpx.Response = make_client(clean_db, web_root).request(
        method, url, params=_QUERY.get(path), json=_BODY.get(path)
    )
    assert resp.status_code == 401
    assert resp.headers["content-type"].startswith("application/problem+json")


def _expected_schemes(method: str, path: str) -> list[str] | None:
    """Return the schemes a route must declare.

    Args:
        method: Lowercase HTTP method.
        path: Route path.

    Returns:
        Scheme names, or None for a public route.
    """
    if (method, path) in _PUBLIC:
        return None
    if path == "/api/v1/reports":
        return ["githubOidc"]
    return ["sessionCookie", "csrfHeader"] if method == "post" else ["sessionCookie"]


def test_document_declares_security_for_protected_routes() -> None:
    """The contract names the schemes and the 401 for each protected route."""
    for method, path, operation in _operations(build_document()):
        schemes = _expected_schemes(method, path)
        responses = operation["responses"]
        assert isinstance(responses, dict)
        assert operation.get(REQUIRED_SCHEMES) == schemes
        assert ("401" in responses) == (schemes is not None)


def test_schema_is_not_served_anonymously(clean_db: Engine, web_root: Path) -> None:
    """The running service does not publish its OpenAPI document."""
    resp = make_client(clean_db, web_root).get("/" + "openapi" + ".json")
    assert "paths" not in resp.text

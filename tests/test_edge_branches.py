"""Edge-branch tests for unauthenticated routes, CSRF enforcement, and query filters."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from forseti.app import create_app
from forseti.db import make_session_factory
from forseti.guardrails.importer import import_index_bytes
from tests.conftest import (
    MutableJwksHandler,
    OidcKeyPair,
    build_test_settings,
    seed_admin_and_login,
)


def _client(clean_db: Engine, keypair: OidcKeyPair, web_root: Path) -> TestClient:
    """Build an unauthenticated TestClient.

    Args:
        clean_db: Clean test Postgres engine.
        keypair: OIDC signing keypair.
        web_root: Temporary SPA directory.

    Returns:
        Configured TestClient.
    """
    jwks = MutableJwksHandler([keypair.jwk])
    return TestClient(
        create_app(
            build_test_settings(web_root),
            engine=clean_db,
            jwks_transport=httpx.MockTransport(jwks.handle),
        )
    )


def test_unauthenticated_endpoints_return_401(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    web_root: Path,
) -> None:
    """Verify every interactive session endpoint rejects unauthenticated requests with 401."""
    client = _client(clean_db, primary_keypair, web_root)
    paths = (
        "/api/v1/guardrails",
        "/api/v1/guardrails/facets",
        "/api/v1/guardrails/PY-TEST-002",
        "/api/v1/packs",
        "/api/v1/categories",
        "/api/v1/guardrail-versions",
        "/api/v1/repos",
        "/api/v1/repos/pirlruc/none",
        "/api/v1/repos/pirlruc/none/reports",
        "/api/v1/reports/999",
        "/api/v1/reports/999/diff?against=1",
        "/api/v1/deviations",
    )
    for path in paths:
        assert client.get(path).status_code == 401
    assert client.post("/api/v1/auth/logout").status_code == 401
    assert (
        client.post("/api/v1/admin/guardrail-versions/fetch", json={"tag": "1.0.0"}).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/admin/guardrail-versions",
            files={"file": ("x.json", b"{}", "application/json")},
        ).status_code
        == 401
    )


def test_authenticated_404s_and_csrf_guards(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    web_root: Path,
) -> None:
    """Verify authenticated missing-resource 404s, missing CSRF 403s, and error codes."""
    client = _client(clean_db, primary_keypair, web_root)
    csrf = seed_admin_and_login(client, clean_db)
    for path in (
        "/api/v1/guardrails/NO-SUCH-001",
        "/api/v1/repos/pirlruc/none",
        "/api/v1/repos/pirlruc/none/reports",
        "/api/v1/reports/999",
        "/api/v1/reports/999/diff?against=1",
    ):
        assert client.get(path).status_code == 404

    assert (
        client.post(
            "/api/v1/admin/guardrail-versions",
            files={"file": ("x.json", synthetic_index_bytes, "application/json")},
        ).status_code
        == 403
    )
    assert (
        client.post("/api/v1/admin/guardrail-versions/fetch", json={"tag": "1.21.0"}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/admin/guardrail-versions",
            files={"file": ("bad.json", b"{bad", "application/json")},
            headers={"x-csrf-token": csrf},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/admin/guardrail-versions/fetch",
            json={"tag": "1.21.0"},
            headers={"x-csrf-token": csrf},
        ).status_code
        == 503
    )


def test_catalog_and_deviation_extra_filters(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    web_root: Path,
) -> None:
    """Verify pack, kind, category, version, gid, repo, and review_before query params."""
    client = _client(clean_db, primary_keypair, web_root)
    seed_admin_and_login(client, clean_db)
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, synthetic_index_bytes)

    filtered = client.get(
        "/api/v1/guardrails",
        params={
            "pack": "python",
            "kind": "language",
            "category": "TEST",
            "version": "0.0.0-synthetic",
        },
    )
    assert [i["gid"] for i in filtered.json()["items"]] == ["PY-TEST-002"]
    assert client.get("/api/v1/guardrails/MISSING-001").status_code == 404
    devs = client.get(
        "/api/v1/deviations",
        params={"gid": "PY-TEST-002", "repo": "pirlruc/none", "review_before": "2027-01-01"},
    )
    assert devs.status_code == 200 and devs.json()["items"] == []

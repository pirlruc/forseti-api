"""Tests for TunnelScopeGate, health probes, and SPA static serving."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine

from forseti.app import create_app
from forseti.jsonutil import loads_object
from tests.conftest import MutableJwksHandler, OidcKeyPair, build_test_settings


def _assert_tunnel_blocked(client: TestClient, hdrs: dict[str, str]) -> None:
    """Assert private routes return 404 problem+json under tunnel headers.

    Args:
        client: Active FastAPI TestClient.
        hdrs: Tunnel header dictionary.
    """
    for path in (
        "/api/v1/guardrails",
        "/api/v1/readyz",
        "/api/v1/reports",
        "/api/v1/healthz/../readyz",
        "/",
    ):
        resp = client.get(path, headers=hdrs)
        assert resp.status_code == 404
        assert resp.headers["content-type"].startswith("application/problem+json")
    for path in ("/api/v1/auth/login", "/api/v1/admin/guardrail-versions"):
        resp = client.post(path, headers=hdrs)
        assert resp.status_code == 404
        assert resp.headers["content-type"].startswith("application/problem+json")


def test_tunnel_gate_blocks_private_routes(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    web_root: Path,
) -> None:
    """Verify requests carrying any tunnel header receive 404 on non-allowlisted routes."""
    cfg = build_test_settings(web_root)
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(cfg, engine=clean_db, jwks_transport=httpx.MockTransport(jwks.handle))
    )
    for header_name in ("Cf-Connecting-Ip", "CF-Ray", "CDN-Loop"):
        hdrs = {header_name: "203.0.113.10"}
        assert client.get("/api/v1/healthz", headers=hdrs).status_code == 200
        _assert_tunnel_blocked(client, hdrs)


def test_health_and_readyz_endpoints(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    web_root: Path,
) -> None:
    """Verify healthz headers, readyz healthy state, and 503 when DB is unreachable."""
    cfg = build_test_settings(web_root)
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(cfg, engine=clean_db, jwks_transport=httpx.MockTransport(jwks.handle))
    )
    health = client.get("/api/v1/healthz")
    assert health.status_code == 200 and loads_object(health.content) == {"status": "ok"}
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert client.get("/api/v1/readyz").status_code == 200

    bad_engine = create_engine("postgresql+psycopg://forseti:bad@127.0.0.1:1/forseti")
    try:
        bad_client = TestClient(
            create_app(cfg, engine=bad_engine, jwks_transport=httpx.MockTransport(jwks.handle))
        )
        resp = bad_client.get("/api/v1/readyz")
        body = loads_object(resp.content)
        assert resp.status_code == 503 and isinstance(body, dict) and body["code"] == "not_ready"
    finally:
        bad_engine.dispose()


def test_spa_static_serving_and_api_404(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    web_root: Path,
) -> None:
    """Verify SPA serves index.html, static assets, client routes, and 404 on unknown API."""
    cfg = build_test_settings(web_root)
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(cfg, engine=clean_db, jwks_transport=httpx.MockTransport(jwks.handle))
    )
    assert "Forseti" in client.get("/").text
    assert "Forseti" in client.get("/guardrails/PY-TEST-002").text
    assert "console.log" in client.get("/app.js").text
    assert client.get("/api/v1/does-not-exist").status_code == 404


def test_tunnel_gate_matches_the_routed_path(clean_db: Engine, web_root: Path) -> None:
    """A path that only looks public after normalization stays blocked."""
    client = TestClient(create_app(build_test_settings(web_root), engine=clean_db))
    for path in ("/x/%2e%2e/api/v1/healthz", "//api/v1/healthz", "/api/v1/healthz/"):
        resp = client.get(path, headers={"CF-Ray": "1"}, follow_redirects=False)
        assert resp.status_code == 404

"""Unit tests for client IP resolution, path normalization, ASGI scopes, and rate limiters."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import Request
from starlette.types import Message, Scope

from forseti.auth.client_address import client_ip
from forseti.auth.gate import SecurityHeadersMiddleware, TunnelScopeGate
from forseti.oidc.rate_limit import SlidingWindowLimiter
from forseti.settings import DEFAULT_OIDC_JWKS_URL, Settings, normalize_path
from tests.conftest import build_test_settings


def test_client_ip_and_path_helpers(web_root: Path) -> None:
    """Verify trusted_proxy IP extraction and normalize_path edge inputs."""
    assert normalize_path("api/v1/healthz/") == "/api/v1/healthz"
    trusted = Settings(
        env="production",
        oidc_audience="https://ingest.example",
        oidc_jwks_url=DEFAULT_OIDC_JWKS_URL,
        session_secret="x" * 32,
        trusted_proxy=True,
        public_paths="POST:/api/v1/reports, ,GET:/api/v1/healthz",
    )
    assert len(trusted.public_route_set()) == 2
    s_cf: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"cf-connecting-ip", b"198.51.100.5")],
        "client": ("10.0.0.1", 1),
    }
    s_xff: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"x-forwarded-for", b"10.9.9.9, 198.51.100.6")],
        "client": ("10.0.0.1", 1),
    }
    s_none: Scope = {"type": "http", "method": "GET", "path": "/", "headers": [], "client": None}
    assert client_ip(Request(s_cf), trusted) == "198.51.100.5"
    assert client_ip(Request(s_xff), trusted) == "198.51.100.6"
    assert client_ip(Request(s_none), build_test_settings(web_root)) == "unknown"


def test_non_http_asgi_scopes_and_limiter_window(web_root: Path) -> None:
    """Verify ASGI middleware forwards lifespan scopes and SlidingWindowLimiter expires."""
    called: list[str] = []

    async def _inner(scope: Scope, receive: object, send: object) -> None:
        _ = (receive, send)
        called.append(str(scope["type"]))

    async def _recv() -> Message:
        return {"type": "lifespan.startup"}

    async def _send(message: Message) -> None:
        _ = message

    cfg = build_test_settings(web_root)
    asyncio.run(TunnelScopeGate(_inner, cfg)({"type": "lifespan"}, _recv, _send))
    asyncio.run(SecurityHeadersMiddleware(_inner)({"type": "lifespan"}, _recv, _send))
    assert called == ["lifespan", "lifespan"]

    clock = [100.0]
    limiter = SlidingWindowLimiter(limit=1, window_seconds=10.0, monotonic=lambda: clock[0])
    assert limiter.check("k")[0] is True and limiter.check("k")[0] is False
    clock[0] = 115.0
    assert limiter.check("k")[0] is True

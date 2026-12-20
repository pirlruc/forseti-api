"""Targeted branch coverage tests for auth, guardrails, OIDC, CLI, and static edges."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request

from forseti.auth.client_address import client_ip
from forseti.auth.gate import authenticate_request
from forseti.auth.service import LoginDeps, attempt_login, create_user
from forseti.auth.throttle import LoginThrottle
from forseti.cli import run_cli
from forseti.db import make_session_factory
from forseti.guardrails.fetcher import (
    fetch_and_import_release,
)
from forseti.guardrails.importer import (
    ImportErrorDetail,
    _as_dict_list,
    _as_str_list,
    import_index_bytes,
)
from forseti.guardrails.schemas import validate_report_payload
from forseti.jsonutil import decode_cursor_object
from forseti.oidc.jwks import JwksCache
from forseti.oidc.verifier import (
    OidcError,
    extract_bearer_token,
    verify_oidc_token,
)
from forseti.reports.cursor import decode_deviation_cursor
from forseti.routes.health import build_health_router
from forseti.static import mount_spa
from tests.conftest import OidcKeyPair, build_test_settings, make_mock_client


def _fake_request(
    headers: list[tuple[bytes, bytes]],
    *,
    client_host: str | None = "10.0.0.1",
) -> Request:
    """Build a minimal Starlette Request for unit testing gate helpers.

    Args:
        headers: Raw ASGI header pairs.
        client_host: Optional peer IP host.

    Returns:
        Constructed Request instance.
    """
    scope: dict[str, object] = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": headers,
        "client": (client_host, 12345) if client_host is not None else None,
    }
    return Request(scope)


def test_client_ip_proxy_headers(tmp_path: Path) -> None:
    """Cover trusted_proxy header branches in client_ip."""
    trusted = build_test_settings(tmp_path, trusted_proxy=True)
    assert (
        client_ip(_fake_request([(b"cf-connecting-ip", b"198.51.100.2")]), trusted)
        == "198.51.100.2"
    )
    assert (
        client_ip(_fake_request([(b"x-forwarded-for", b"10.9.9.9, 203.0.113.5")]), trusted)
        == "203.0.113.5"
    )
    assert client_ip(_fake_request([], client_host=None), trusted) == "unknown"


def test_auth_throttle_lock_and_ip_limit() -> None:
    """Cover LoginThrottle IP rate limit and account lockout."""
    now = datetime(2026, 12, 15, tzinfo=UTC)
    throttle = LoginThrottle(now=lambda: now)
    for _ in range(5):
        assert throttle.ip_blocked("198.51.100.10") is False
    assert throttle.ip_blocked("198.51.100.10") is True

    for _ in range(5):
        throttle.record_failure("alice")
    assert throttle.locked_until("alice") is not None


def test_auth_service_validation_and_lockout(clean_db: Engine, tmp_path: Path) -> None:
    """Cover create_user validation and attempt_login locked/rate-limited branches."""
    settings = build_test_settings(tmp_path)
    factory = make_session_factory(clean_db)
    now = datetime(2026, 12, 15, tzinfo=UTC)
    with factory() as db:
        with pytest.raises(ValueError, match="password"):
            create_user(db, username="bob", display_name="Bob", password="short")
        create_user(db, username="bob", display_name="Bob", password="valid-password-123")
        with pytest.raises(IntegrityError):
            create_user(db, username="bob", display_name="Bob", password="valid-password-123")
        db.rollback()
        assert (
            authenticate_request(
                _fake_request([(b"cookie", b"forseti_session=bogus-token")]), db, settings
            )
            is None
        )

        throttle = LoginThrottle(now=lambda: now)
        deps = LoginDeps(settings=settings, throttle=throttle, now=lambda: now)
        for _ in range(5):
            attempt_login(db, deps, username="bob", password="wrong-password", ip="10.0.0.1")
        assert (
            attempt_login(db, deps, username="bob", password="wrong-password", ip="10.0.0.1")
            == "locked"
        )
        for _ in range(5):
            throttle.ip_blocked("10.0.0.9")
        assert (
            attempt_login(db, deps, username="ghost", password="x", ip="10.0.0.9") == "rate_limited"
        )


def test_importer_fetcher_schemas_and_cursors(
    clean_db: Engine,
    synthetic_index_bytes: bytes,
    tmp_path: Path,
) -> None:
    """Cover importer edge helpers, schema errors, fetcher errors, and cursor decoding."""
    assert _as_dict_list("not-a-list") == []
    assert _as_str_list("not-a-list") == []
    assert validate_report_payload({"schema_version": 1, "deviations": [{"id": "X"}]}) != []
    with pytest.raises(ValueError, match="invalid_cursor"):
        decode_cursor_object("bm90LWEtZGljdA==")
    with pytest.raises(ValueError, match="invalid_cursor"):
        decode_deviation_cursor("eyJpZCI6ICJub3QtaW50In0=", "id_asc")

    def bad_shape(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True})

    def missing_asset(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"assets": []})

    settings = build_test_settings(tmp_path, guardrails_token="ghp_test")
    factory = make_session_factory(clean_db)
    with factory() as db:
        with pytest.raises(ImportErrorDetail, match="Unexpected"):
            fetch_and_import_release(
                db, tag="1.0.0", settings=settings, transport=httpx.MockTransport(bad_shape)
            )
        with pytest.raises(ImportErrorDetail):
            fetch_and_import_release(
                db, tag="1.0.0", settings=settings, transport=httpx.MockTransport(missing_asset)
            )
        with pytest.raises(ImportErrorDetail):
            import_index_bytes(db, b"{not-json")
        res = import_index_bytes(db, synthetic_index_bytes)
        assert res.created is True


def test_oidc_verifier_edges_and_static_health(
    primary_keypair: OidcKeyPair,
    tmp_path: Path,
) -> None:
    """Cover OIDC header/kid/decode errors, missing index.html 404, and readyz 503."""
    with pytest.raises(OidcError):
        extract_bearer_token(None)
    with pytest.raises(OidcError):
        extract_bearer_token("Basic abc")

    settings = build_test_settings(tmp_path)
    cache = JwksCache(
        settings.oidc_jwks_url,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"keys": [primary_keypair.jwk]})
        ),
    )
    with pytest.raises(OidcError):
        verify_oidc_token("not-a-jwt", settings, cache)

    no_kid = jwt.encode(
        {"iss": "https://token.actions.githubusercontent.com"},
        primary_keypair.private_key,
        algorithm="RS256",
    )
    with pytest.raises(OidcError):
        verify_oidc_token(no_kid, settings, cache)

    bad_alg = jwt.encode(
        {"iss": "https://token.actions.githubusercontent.com"},
        "secret-key-at-least-32-bytes-long",
        algorithm="HS256",
        headers={"kid": primary_keypair.kid},
    )
    with pytest.raises(OidcError):
        verify_oidc_token(bad_alg, settings, cache)

    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    bad_sig = jwt.encode(
        {
            "iss": "https://token.actions.githubusercontent.com",
            "aud": settings.oidc_audience,
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
            "iat": int(datetime.now(UTC).timestamp()),
            "nbf": int(datetime.now(UTC).timestamp()),
            "jti": "jti-bad-sig",
        },
        other_key,
        algorithm="RS256",
        headers={"kid": primary_keypair.kid},
    )
    with pytest.raises(OidcError):
        verify_oidc_token(bad_sig, settings, cache)

    empty_web = tmp_path / "empty_web"
    empty_web.mkdir()
    app = FastAPI()
    mount_spa(app, str(empty_web))
    client = TestClient(app)
    assert client.get("/").status_code == 404
    assert client.get("/api/v1/missing").status_code == 404

    assert run_cli(["unknown-cmd"], settings=settings) == 2
    assert run_cli([], settings=settings) == 2


def test_health_readyz_unreachable_and_reports_not_found(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    tmp_path: Path,
) -> None:
    """Cover readyz 503 on broken DB and 401 on unauthenticated report."""
    bad_engine = create_engine("postgresql+psycopg://forseti@127.0.0.1:1/forseti")
    app = FastAPI()
    app.include_router(build_health_router(build_test_settings(tmp_path), bad_engine))
    assert TestClient(app).get("/api/v1/readyz").status_code == 503
    bad_engine.dispose()

    client = make_mock_client(clean_db, tmp_path, primary_keypair)
    assert client.get("/api/v1/reports/9999").status_code == 401

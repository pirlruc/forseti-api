"""Unit tests for JWKS error branches, expired sessions, and missing web_root fallback."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from forseti.app import create_app
from forseti.auth.service import create_user, find_user, open_session, resolve_user
from forseti.db import make_session_factory
from forseti.guardrails.fetcher import fetch_and_import_release
from forseti.guardrails.importer import ImportErrorDetail, import_index_bytes, semver_sort_key
from forseti.oidc.jwks import JwksCache, JwksError
from forseti.oidc.verifier import OidcError, extract_bearer_token
from forseti.reports.findings import serialize_threshold_value
from forseti.settings import Settings
from tests.conftest import MutableJwksHandler, OidcKeyPair, build_test_settings, mint_jwt


def test_jwks_error_responses() -> None:
    """Verify JWKS cache raises JwksError on HTTP failure, non-object, missing keys, or bad key."""
    responses = (
        (httpx.Response(500), "jwks_fetch_failed"),
        (httpx.Response(200, json=["bad"]), "jwks_invalid_payload"),
        (httpx.Response(200, json={"other": 1}), "jwks_missing_keys"),
        (
            httpx.Response(200, json={"keys": ["skip", {"kid": ""}, {"kid": "b", "kty": "X"}]}),
            "jwks_no_usable_keys",
        ),
    )
    for resp, expected in responses:
        cache = JwksCache(
            "https://jwks.invalid",
            transport=httpx.MockTransport(lambda _r, out=resp: out),
        )
        with pytest.raises(JwksError, match=expected):
            cache.get_signing_key("b")


def test_misc_helpers_sessions_and_missing_web_root(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    tmp_path: Path,
) -> None:
    """Cover bearer parse errors, threshold serialization, expired sessions, and missing root."""
    with pytest.raises(OidcError):
        extract_bearer_token("Basic abc")
    assert serialize_threshold_value(True) == "true" and serialize_threshold_value(3.5) == "3.5"
    assert serialize_threshold_value(["a", "b"]) == '["a","b"]' and semver_sort_key("bad")[0] == -1

    with make_session_factory(clean_db)() as db:
        with pytest.raises(ImportErrorDetail):
            import_index_bytes(db, b'{"schema_version": 2}')
        bad_cfg = Settings(
            env="test",
            oidc_audience="https://a",
            session_secret="x" * 32,
            cookie_secure=False,
            guardrails_token="tok",
            guardrails_repo="not valid",
        )
        with pytest.raises(ImportErrorDetail):
            fetch_and_import_release(db, tag="1.0.0", settings=bad_cfg)
        create_user(db, username="expuser", display_name="Exp", password="long-password-123")
        user = find_user(db, "expuser")
        assert user is not None
        now = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
        tok, _ = open_session(db, bad_cfg, user, now)
        assert resolve_user(db, bad_cfg, tok, now + timedelta(days=5)) is None

    client = TestClient(
        create_app(
            build_test_settings(tmp_path / "absent"),
            engine=clean_db,
            jwks_transport=httpx.MockTransport(MutableJwksHandler([primary_keypair.jwk]).handle),
        )
    )
    assert client.get("/").status_code == 404
    for bad_body in (b"[]", b"{broken"):
        res = client.post(
            "/api/v1/reports",
            content=bad_body,
            headers={"Authorization": f"Bearer {mint_jwt(primary_keypair)}"},
        )
        assert res.status_code == 422

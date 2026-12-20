"""Negative security tests for OIDC JWT verification, replay, rotation, caps, and limits."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import jwt
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from forseti.app import create_app
from tests.conftest import (
    MutableJwksHandler,
    OidcKeyPair,
    build_test_settings,
    make_rsa_keypair,
    mint_jwt,
)


def _client(
    clean_db: Engine,
    jwks: MutableJwksHandler,
    web_root: Path,
    *,
    ip_limit: int = 60,
    repo_limit: int = 30,
) -> TestClient:
    """Build a TestClient with configurable OIDC rate limits.

    Args:
        clean_db: Clean Postgres test engine.
        jwks: Mutable JWKS handler.
        web_root: Temporary SPA directory.
        ip_limit: Per-IP requests per minute.
        repo_limit: Per-repo requests per minute.

    Returns:
        Configured FastAPI TestClient.
    """
    cfg = build_test_settings(web_root, ip_rate_limit=ip_limit, repo_rate_limit=repo_limit)
    return TestClient(
        create_app(cfg, engine=clean_db, jwks_transport=httpx.MockTransport(jwks.handle))
    )


def test_oidc_rejects_bad_algorithms_and_claims(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Verify missing bearer, alg=none, HS256, expired, wrong aud/iss are rejected."""
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)
    assert client.post("/api/v1/reports", json=sample_report_payload).status_code == 401

    none_hdr = base64.urlsafe_b64encode(b'{"alg":"none","kid":"key-1"}').decode().rstrip("=")
    none_bdy = base64.urlsafe_b64encode(b'{"sub":"x"}').decode().rstrip("=")
    hs_tok = jwt.encode(
        {"sub": "x"}, "symmetric-secret-at-least-32-bytes", algorithm="HS256", headers={"kid": "k"}
    )
    for bad_tok in (f"{none_hdr}.{none_bdy}.", hs_tok):
        res = client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {bad_tok}"},
        )
        assert res.status_code == 401 and res.json()["code"] == "invalid_algorithm"

    past = int((datetime.now(UTC) - timedelta(hours=1)).timestamp())
    bad_overrides = (
        {"exp": past, "iat": past - 10, "nbf": past - 10},
        {"aud": "https://wrong.invalid"},
        {"iss": "https://evil.invalid"},
    )
    for overrides in bad_overrides:
        tok = mint_jwt(primary_keypair, overrides=overrides)
        res = client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert res.status_code == 401


def test_oidc_rejects_owner_branch_mismatch_and_replay(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Verify disallowed owner, branch ref, body/claim mismatch, and replayed jti."""
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)
    tok_owner = mint_jwt(primary_keypair, overrides={"repository_owner": "other-org"})
    assert (
        client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {tok_owner}"},
        ).status_code
        == 403
    )

    tok_branch = mint_jwt(
        primary_keypair, overrides={"ref_type": "branch", "ref": "refs/heads/main"}
    )
    assert (
        client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {tok_branch}"},
        ).status_code
        == 403
    )

    mismatched = {**sample_report_payload, "repository": "pirlruc/spoofed"}
    assert (
        client.post(
            "/api/v1/reports",
            json=mismatched,
            headers={"Authorization": f"Bearer {mint_jwt(primary_keypair)}"},
        ).status_code
        == 400
    )

    fixed = mint_jwt(primary_keypair, overrides={"jti": "fixed-jti-1"})
    assert (
        client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {fixed}"},
        ).status_code
        == 202
    )
    replay = client.post(
        "/api/v1/reports", json=sample_report_payload, headers={"Authorization": f"Bearer {fixed}"}
    )
    assert replay.status_code == 401 and replay.json()["code"] == "token_replayed"


def test_oidc_kid_rotation_and_body_cap(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Verify unknown-kid JWKS refetch and 256 KiB Content-Length + chunked stream cap."""
    rotated = make_rsa_keypair("key-2")
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = _client(clean_db, jwks, web_root)

    assert (
        client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {mint_jwt(primary_keypair)}"},
        ).status_code
        == 202
    )
    assert (
        client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {mint_jwt(rotated)}"},
        ).status_code
        == 401
    )
    jwks.keys.append(rotated.jwk)
    tok_rot = mint_jwt(rotated, overrides={"ref": "refs/tags/v0.3.0"})
    assert (
        client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {tok_rot}"},
        ).status_code
        == 202
    )
    assert jwks.request_count == 3

    oversized = b"{" + b" " * 262_200 + b"}"
    assert (
        client.post(
            "/api/v1/reports",
            content=oversized,
            headers={"Authorization": f"Bearer {mint_jwt(primary_keypair)}"},
        ).status_code
        == 413
    )

    def _chunks() -> Iterator[bytes]:
        yield b"{"
        for _ in range(30):
            yield b" " * 10_000
        yield b"}"

    assert (
        client.post(
            "/api/v1/reports",
            content=_chunks(),
            headers={"Authorization": f"Bearer {mint_jwt(primary_keypair)}"},
        ).status_code
        == 413
    )
    assert (
        client.post(
            "/api/v1/reports",
            json={"schema_version": 99},
            headers={"Authorization": f"Bearer {mint_jwt(primary_keypair)}"},
        ).status_code
        == 422
    )


def test_oidc_repo_and_ip_rate_limits(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Verify per-repository (post-verify) and per-IP (pre-crypto) 429 rate limits."""
    client = _client(
        clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root, ip_limit=3, repo_limit=1
    )
    t1 = mint_jwt(primary_keypair, overrides={"ref": "refs/tags/v0.4.0"})
    t2 = mint_jwt(primary_keypair, overrides={"ref": "refs/tags/v0.5.0"})
    assert (
        client.post(
            "/api/v1/reports", json=sample_report_payload, headers={"Authorization": f"Bearer {t1}"}
        ).status_code
        == 202
    )
    repo_lim = client.post(
        "/api/v1/reports", json=sample_report_payload, headers={"Authorization": f"Bearer {t2}"}
    )
    assert repo_lim.status_code == 429 and "retry-after" in repo_lim.headers
    client.post("/api/v1/reports", json=sample_report_payload)
    assert client.post("/api/v1/reports", json=sample_report_payload).status_code == 429

"""Tests for OIDC ingest: accept, idempotency, conflict, pending promotion, and rename."""

from __future__ import annotations

import json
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
    mint_jwt,
    seed_admin_and_login,
)


def _client(clean_db: Engine, jwks: MutableJwksHandler, web_root: Path) -> TestClient:
    """Create a TestClient backed by the provided JWKS handler.

    Args:
        clean_db: Clean Postgres test engine.
        jwks: Mutable JWKS handler.
        web_root: Temporary SPA directory.

    Returns:
        Configured FastAPI TestClient.
    """
    cfg = build_test_settings(web_root)
    return TestClient(
        create_app(cfg, engine=clean_db, jwks_transport=httpx.MockTransport(jwks.handle))
    )


def test_ingest_accepted_idempotent_and_conflict(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Verify 201 accept, 200 idempotent repeat, and 409 immutable tag conflict."""
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, synthetic_index_bytes)
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)

    raw = json.dumps(sample_report_payload).encode("utf-8")
    first = client.post(
        "/api/v1/reports",
        content=raw,
        headers={
            "Authorization": f"Bearer {mint_jwt(primary_keypair)}",
            "Content-Type": "application/json",
        },
    )
    assert first.status_code == 201
    assert first.json()["findings_summary"] == {"review_due_30d": 1}

    repeat = client.post(
        "/api/v1/reports",
        content=raw,
        headers={
            "Authorization": f"Bearer {mint_jwt(primary_keypair)}",
            "Content-Type": "application/json",
        },
    )
    assert repeat.status_code == 200 and repeat.json()["report_id"] == first.json()["report_id"]

    mutated = {**sample_report_payload, "deviations_file_sha256": "c" * 64}
    conflict = client.post(
        "/api/v1/reports",
        json=mutated,
        headers={"Authorization": f"Bearer {mint_jwt(primary_keypair)}"},
    )
    assert conflict.status_code == 409 and conflict.json()["code"] == "immutable_tag_conflict"


def test_ingest_tracks_repository_rename_by_github_id(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Verify repository rename updates full_name without creating duplicate repos."""
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, synthetic_index_bytes)
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)

    tok1 = mint_jwt(primary_keypair)
    tok2 = mint_jwt(
        primary_keypair,
        overrides={
            "repository": "pirlruc/renamed-repo",
            "ref": "refs/tags/v0.2.0",
            "sha": "d" * 40,
        },
    )
    assert (
        client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {tok1}"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/reports",
            json=sample_report_payload,
            headers={"Authorization": f"Bearer {tok2}"},
        ).status_code
        == 201
    )

    seed_admin_and_login(client, clean_db)
    repos = client.get("/api/v1/repos").json()
    assert len(repos) == 1 and repos[0]["full_name"] == "pirlruc/renamed-repo"


def test_ingest_pending_version_promoted_on_index_import(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Verify unknown guardrails commit stores 202 pending_version then resolves on import."""
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)
    resp = client.post(
        "/api/v1/reports",
        json=sample_report_payload,
        headers={"Authorization": f"Bearer {mint_jwt(primary_keypair)}"},
    )
    assert resp.status_code == 202 and resp.json()["status"] == "pending_version"
    report_id = resp.json()["report_id"]

    csrf = seed_admin_and_login(client, clean_db)
    upload = client.post(
        "/api/v1/admin/guardrail-versions",
        files={"file": ("catalog.json", synthetic_index_bytes, "application/json")},
        headers={"x-csrf-token": csrf},
    )
    assert upload.status_code == 201 and upload.json()["resolved_reports"] == 1
    assert client.get(f"/api/v1/reports/{report_id}").json()["status"] == "accepted"

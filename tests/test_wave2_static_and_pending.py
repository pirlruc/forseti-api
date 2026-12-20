"""Tests for Wave 2 security fixes, schema refinements, and additive API enablers."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from forseti.app import create_app
from forseti.db import make_session_factory
from forseti.guardrails.importer import import_index_bytes
from forseti.reports.queries import (
    get_report_detail,
    list_repo_reports,
)
from tests.conftest import (
    MutableJwksHandler,
    OidcKeyPair,
    build_test_settings,
    mint_jwt,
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


def test_pending_report_alongside_accepted_report(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Cover pending report detail and listing alongside an accepted report."""
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, synthetic_index_bytes)
    tok = mint_jwt(
        primary_keypair,
        overrides={"repository": "pirlruc/empty-repo", "repository_id": "999"},
    )
    rep = client.post(
        "/api/v1/reports",
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
        content=json.dumps(sample_report_payload).encode("utf-8"),
    )
    assert rep.status_code == 201
    pending_payload = {
        **sample_report_payload,
        "guardrails": {"commit": "f" * 40, "path": "docs/guardrails"},
        "deviations": [],
    }
    tok_pending = mint_jwt(
        primary_keypair,
        overrides={
            "repository": "pirlruc/empty-repo",
            "repository_id": "999",
            "tag": "v0.0.1",
            "sha": "e" * 40,
        },
    )
    pend_resp = client.post(
        "/api/v1/reports",
        headers={"Authorization": f"Bearer {tok_pending}", "Content-Type": "application/json"},
        content=json.dumps(pending_payload).encode("utf-8"),
    )
    assert pend_resp.status_code == 202
    with make_session_factory(clean_db)() as db:
        pend_detail = get_report_detail(db, pend_resp.json()["report_id"])
        assert pend_detail is not None and pend_detail.guardrails_version_tag is None
        reports_all = list_repo_reports(db, "pirlruc/empty-repo")
        assert reports_all is not None and len(reports_all) == 2


def test_pending_only_repo_reports_and_detail(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Verify listing reports when every report for a repo has a pending version."""
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)
    pending_payload = {
        **sample_report_payload,
        "guardrails": {"commit": "f" * 40, "path": "docs/guardrails"},
        "deviations": [],
    }
    tok_pending_only = mint_jwt(
        primary_keypair,
        overrides={
            "repository": "pirlruc/pending-only-repo",
            "repository_id": "998",
            "tag": "v0.0.1",
            "sha": "d" * 40,
        },
    )
    pend_only_resp = client.post(
        "/api/v1/reports",
        headers={"Authorization": f"Bearer {tok_pending_only}", "Content-Type": "application/json"},
        content=json.dumps(pending_payload).encode("utf-8"),
    )
    assert pend_only_resp.status_code == 202
    with make_session_factory(clean_db)() as db:
        reports_pending_only = list_repo_reports(db, "pirlruc/pending-only-repo")
        assert reports_pending_only is not None and len(reports_pending_only) == 1


def test_static_assets_immutable_cache(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    web_root: Path,
) -> None:
    """Verify /assets/main.js returns 200 with immutable cache-control."""
    assets_dir = web_root / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (assets_dir / "main.js").write_text("console.log('ok');", encoding="utf-8")
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)
    asset_resp = client.get("/assets/main.js")
    assert asset_resp.status_code == 200
    assert asset_resp.headers["cache-control"] == "public, max-age=31536000, immutable"

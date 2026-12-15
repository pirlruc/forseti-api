"""Tests for Wave 2 security fixes, schema refinements, and additive API enablers."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from conftest import (
    MutableJwksHandler,
    OidcKeyPair,
    build_test_settings,
    mint_jwt,
    seed_admin_and_login,
)
from forseti.app import create_app
from forseti.auth.service import LoginDeps, attempt_login
from forseti.auth.throttle import LoginThrottle
from forseti.db import make_session_factory
from forseti.guardrails.fetcher import _parse_expected_sha256
from forseti.guardrails.importer import ImportErrorDetail, import_index_bytes
from forseti.jsonutil import loads_object
from forseti.models import Threshold
from forseti.oidc.rate_limit import SlidingWindowLimiter
from forseti.reports.queries import DeviationFilter, get_report_diff, query_current_deviations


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


def test_attempt_login_runs_dummy_hash_on_unknown_user(
    clean_db: Engine,
    web_root: Path,
) -> None:
    """Unknown usernames still execute password verification without short-circuiting."""
    cfg = build_test_settings(web_root)
    with make_session_factory(clean_db)() as db:
        deps = LoginDeps(
            settings=cfg,
            throttle=LoginThrottle(lambda: datetime.now(UTC)),
            now=lambda: datetime.now(UTC),
        )
        res = attempt_login(
            db,
            deps,
            username="nonexistent-user",
            password="wrong-password",
            ip="127.0.0.1",
        )
        assert res == "invalid_credentials"


def test_throttle_and_limiter_prune_stale_buckets() -> None:
    """In-memory limiters prune stale keys when bucket count exceeds 1024."""
    now = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    throttle = LoginThrottle(lambda: now)
    for idx in range(1030):
        assert not throttle.ip_blocked(f"10.0.{idx // 256}.{idx % 256}")
    now = now + timedelta(seconds=120)
    assert not throttle.ip_blocked("192.0.2.1")

    tick = 100.0
    limiter = SlidingWindowLimiter(limit=5, window_seconds=60.0, monotonic=lambda: tick)
    for idx in range(1030):
        ok, _ = limiter.check(f"key-{idx}")
        assert ok
    tick = 200.0
    ok, _ = limiter.check("fresh-key")
    assert ok


def test_empty_sha256_raises_checksum_mismatch() -> None:
    """Empty .sha256 files raise ImportErrorDetail instead of IndexError."""
    with pytest.raises(ImportErrorDetail) as exc_info:
        _parse_expected_sha256(b"   \n")
    assert exc_info.value.code == "checksum_mismatch"


def test_shared_threshold_key_and_version_conflict(
    clean_db: Engine,
    synthetic_index_bytes: bytes,
) -> None:
    """Multiple guardrails sharing a threshold key are preserved; tag conflicts raise 409."""
    idx = loads_object(synthetic_index_bytes)
    assert isinstance(idx, dict)
    guardrails = idx["guardrails"]
    assert isinstance(guardrails, list)
    guardrails.append({
        "id": "PY-TEST-003",
        "pack": "python",
        "kind": "language",
        "prefix": "PY",
        "category": "TEST",
        "section": "Testing",
        "text": "Secondary branch coverage threshold check.",
        "languages": ["python"],
        "thresholds": [{"key": "branch_coverage", "default": 95}],
        "source": {"path": "python/guardrails.md", "line": 42},
        "deprecated": False,
    })
    raw = json.dumps(idx).encode("utf-8")
    with make_session_factory(clean_db)() as db:
        res = import_index_bytes(db, raw)
        assert res.created
        rows = db.scalars(
            select(Threshold).where(
                Threshold.version_id == res.version_id,
                Threshold.key == "branch_coverage",
            )
        ).all()
        assert len(rows) == 2

        idx_conflict = dict(idx)
        idx_conflict["commit"] = "b" * 40
        with pytest.raises(ImportErrorDetail) as exc_info:
            import_index_bytes(db, json.dumps(idx_conflict).encode("utf-8"))
        assert exc_info.value.code == "version_conflict"


def test_search_total_filtered_facets_and_ilike_escape(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    web_root: Path,
) -> None:
    """Search returns total, escapes LIKE wildcards, and facets honor active filters."""
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)
    csrf = seed_admin_and_login(client, clean_db)
    resp = client.post(
        "/api/v1/admin/guardrail-versions",
        headers={"x-csrf-token": csrf},
        files={"file": ("index.json", synthetic_index_bytes, "application/json")},
    )
    assert resp.status_code in {200, 201}

    wildcard = client.get("/api/v1/guardrails", params={"q": "%"})
    assert wildcard.status_code == 200
    assert wildcard.json()["total"] == 0

    all_res = client.get("/api/v1/guardrails")
    assert all_res.status_code == 200
    assert all_res.json()["total"] >= 1

    facets = client.get("/api/v1/guardrails/facets", params={"pack": "python"})
    assert facets.status_code == 200
    assert len(facets.json()["packs"]) == 1


def test_canonical_idempotency_dynamic_findings_and_cross_repo_diff(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Canonical JSON idempotency, dynamic review findings, and cross-repo diff guard work."""
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, synthetic_index_bytes)
    client = _client(clean_db, MutableJwksHandler([primary_keypair.jwk]), web_root)
    seed_admin_and_login(client, clean_db)

    tok1 = mint_jwt(
        primary_keypair,
        overrides={"repository": "pirlruc/canon-a", "repository_id": "901"},
    )
    r1 = client.post(
        "/api/v1/reports",
        headers={"Authorization": f"Bearer {tok1}", "Content-Type": "application/json"},
        content=json.dumps(sample_report_payload, indent=2).encode("utf-8"),
    )
    assert r1.status_code == 201
    rep_a = r1.json()["report_id"]

    tok2 = mint_jwt(
        primary_keypair,
        overrides={"repository": "pirlruc/canon-a", "repository_id": "901"},
    )
    r2 = client.post(
        "/api/v1/reports",
        headers={"Authorization": f"Bearer {tok2}", "Content-Type": "application/json"},
        content=json.dumps(sample_report_payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        ),
    )
    assert r2.status_code == 200

    tok3 = mint_jwt(
        primary_keypair,
        overrides={"repository": "pirlruc/canon-b", "repository_id": "902", "sha": "d" * 40},
    )
    r3 = client.post(
        "/api/v1/reports",
        headers={"Authorization": f"Bearer {tok3}", "Content-Type": "application/json"},
        content=json.dumps(sample_report_payload).encode("utf-8"),
    )
    assert r3.status_code == 201
    rep_b = r3.json()["report_id"]

    diff_resp = client.get(f"/api/v1/reports/{rep_b}/diff", params={"against": rep_a})
    assert diff_resp.status_code == 404

    with make_session_factory(clean_db)() as db:
        assert get_report_diff(db, target_id=rep_b, against_id=rep_a) is None
        page = query_current_deviations(
            db,
            DeviationFilter(
                review_after=datetime.now(UTC).date(),
                review_before=datetime.now(UTC).date() + timedelta(days=30),
                sort="review_asc",
            ),
        )
        assert page.total >= 1

    missing_asset = client.get("/assets/does-not-exist.js")
    assert missing_asset.status_code == 404

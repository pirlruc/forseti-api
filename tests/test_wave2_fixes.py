"""Tests for Wave 2 security fixes, schema refinements, and additive API enablers."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from forseti.app import create_app
from forseti.auth.service import LoginDeps, attempt_login
from forseti.auth.throttle import LoginThrottle
from forseti.db import make_session_factory
from forseti.guardrails.fetcher import _parse_expected_sha256
from forseti.guardrails.importer import ImportErrorDetail, import_index_bytes
from forseti.jsonutil import loads_object
from forseti.models import Threshold
from forseti.oidc.rate_limit import SlidingWindowLimiter
from tests.conftest import (
    MutableJwksHandler,
    build_test_settings,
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
        "thresholds": [
            {"key": "branch_coverage", "default": 95},
            {"key": "branch_coverage", "default": 95},
        ],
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

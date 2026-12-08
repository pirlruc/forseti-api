"""Tests for guardrail detail history, repo dashboard, report diffs, and deviations view."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from conftest import (
    MutableJwksHandler,
    OidcKeyPair,
    build_test_settings,
    mint_jwt,
    seed_admin_and_login,
)
from forseti.app import create_app
from forseti.jsonutil import loads_object


def _seed_versions_and_reports(
    client: TestClient,
    clean_db: Engine,
    keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
) -> tuple[int, int]:
    """Import two synthetic versions and submit two tag reports for diff/dashboard tests.

    Args:
        client: Active FastAPI TestClient.
        clean_db: Test database engine.
        keypair: OIDC signing keypair.
        synthetic_index_bytes: Base synthetic index fixture bytes.

    Returns:
        Tuple `(report_1_id, report_2_id)`.
    """
    csrf = seed_admin_and_login(client, clean_db)
    hdrs = {"x-csrf-token": csrf}
    client.post(
        "/api/v1/admin/guardrail-versions",
        files={"file": ("v1.json", synthetic_index_bytes, "application/json")},
        headers=hdrs,
    )
    v2 = loads_object(synthetic_index_bytes)
    assert isinstance(v2, dict)
    v2["guardrails_version"] = "0.1.0-synthetic"
    v2["commit"] = "2" * 40
    client.post(
        "/api/v1/admin/guardrail-versions",
        files={"file": ("v2.json", json.dumps(v2).encode("utf-8"), "application/json")},
        headers=hdrs,
    )
    expired = (datetime.now(UTC).date() - timedelta(days=5)).isoformat()
    future = (datetime.now(UTC).date() + timedelta(days=90)).isoformat()
    rep1 = {
        "schema_version": 1,
        "generator": "forseti-report-action@1.0.0",
        "guardrails": {"commit": "2" * 40, "path": "docs/guardrails"},
        "deviations": [
            {
                "id": "PY-TEST-002",
                "key": "branch_coverage",
                "org_default": 90,
                "repo_value": 85,
                "why": "Expired and mismatched.",
                "owner": "pirlruc",
                "epic": "E-1",
                "approved_by": "Lead",
                "review": expired,
            },
            {
                "id": "SYN-DEP-001",
                "why": "Deprecated rule.",
                "owner": "pirlruc",
                "epic": "E-2",
                "review": future,
            },
        ],
        "deviations_file_sha256": "1" * 64,
    }
    rep2 = {
        "schema_version": 1,
        "generator": "forseti-report-action@1.0.0",
        "guardrails": {"commit": "2" * 40, "path": "docs/guardrails"},
        "deviations": [
            {
                "id": "PY-TEST-002",
                "key": "branch_coverage",
                "org_default": 95,
                "repo_value": 92,
                "why": "Raised coverage.",
                "owner": "pirlruc",
                "epic": "E-1",
                "approved_by": "Lead",
                "review": future,
            },
            {
                "id": "UNK-001",
                "why": "Unknown ID.",
                "owner": "pirlruc",
                "epic": "E-3",
                "review": future,
            },
        ],
        "deviations_file_sha256": "2" * 64,
    }
    t1 = mint_jwt(keypair, overrides={"ref": "refs/tags/v1.0.0"})
    t2 = mint_jwt(keypair, overrides={"ref": "refs/tags/v1.1.0", "sha": "e" * 40})
    r1 = client.post("/api/v1/reports", json=rep1, headers={"Authorization": f"Bearer {t1}"})
    r2 = client.post("/api/v1/reports", json=rep2, headers={"Authorization": f"Bearer {t2}"})
    assert r1.status_code == 201 and r2.status_code == 201
    return int(r1.json()["report_id"]), int(r2.json()["report_id"])


def test_guardrail_detail_and_repo_diff(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    web_root: Path,
) -> None:
    """Verify guardrail detail deviations/history, repo overview, and tag report diff."""
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(
            build_test_settings(web_root),
            engine=clean_db,
            jwks_transport=httpx.MockTransport(jwks.handle),
        )
    )
    r1_id, r2_id = _seed_versions_and_reports(
        client, clean_db, primary_keypair, synthetic_index_bytes
    )

    detail = client.get("/api/v1/guardrails/PY-TEST-002").json()
    assert len(detail["thresholds"]) == 1 and len(detail["history"]) == 2
    assert detail["current_deviations"][0]["repo_full_name"] == "pirlruc/sample-repo"

    repo = client.get("/api/v1/repos/pirlruc/sample-repo").json()
    assert repo["latest_tag"] == "v1.1.0"
    assert len(client.get("/api/v1/repos/pirlruc/sample-repo/reports").json()) == 2

    diff = client.get(f"/api/v1/reports/{r2_id}/diff", params={"against": r1_id}).json()
    assert [d["gid"] for d in diff["added"]] == ["UNK-001"]
    assert [d["gid"] for d in diff["removed"]] == ["SYN-DEP-001"]
    assert [c["gid"] for c in diff["changed"]] == ["PY-TEST-002"]


def test_deviations_dashboard_filters_and_cursor(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    web_root: Path,
) -> None:
    """Verify current_deviations filtering by finding and opaque cursor pagination."""
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(
            build_test_settings(web_root),
            engine=clean_db,
            jwks_transport=httpx.MockTransport(jwks.handle),
        )
    )
    _seed_versions_and_reports(client, clean_db, primary_keypair, synthetic_index_bytes)

    unk = client.get("/api/v1/deviations", params={"finding": "unknown_id"}).json()
    assert [d["gid"] for d in unk["items"]] == ["UNK-001"]
    p1 = client.get("/api/v1/deviations", params={"limit": 1}).json()
    p2 = client.get("/api/v1/deviations", params={"limit": 1, "cursor": p1["next_cursor"]}).json()
    assert len(p1["items"]) == 1 and len(p2["items"]) == 1
    assert client.get("/api/v1/deviations", params={"cursor": "bad"}).status_code == 422

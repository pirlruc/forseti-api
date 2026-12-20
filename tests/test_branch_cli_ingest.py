"""Branch coverage tests for CLI, ingest, diff, and oversized requests."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine

from forseti.models import Deviation
from forseti.oidc.verifier import (
    OidcClaims,
    OidcError,
    check_claim_consistency,
)
from forseti.reports.diff import compute_diff
from forseti.reports.findings import serialize_threshold_value
from forseti.reports.ingest import _extract_guardrails_commit
from forseti.settings import normalize_path
from tests.conftest import OidcKeyPair, make_mock_client, seed_admin_and_login


def test_oidc_claim_consistency_and_settings_edges() -> None:
    """Cover claim consistency mismatches, normalize_path, and threshold serialization."""
    assert normalize_path("") == "/"
    assert serialize_threshold_value(None) is None
    assert _extract_guardrails_commit({}) is None
    assert _extract_guardrails_commit({"guardrails": {"commit": 123}}) is None

    claims = OidcClaims(
        jti="j1",
        repository="pirlruc/repo",
        repository_id="1",
        repository_owner="pirlruc",
        tag="v1.0.0",
        sha="a" * 40,
        ref="refs/tags/v1.0.0",
        job_workflow_ref="pirlruc/repo/.github/workflows/rel.yml@refs/tags/v1.0.0",
        run_id="1",
        run_attempt="1",
        exp=datetime.now(UTC) + timedelta(minutes=5),
    )
    check_claim_consistency({}, claims)
    with pytest.raises(OidcError):
        check_claim_consistency({"repository": "pirlruc/other"}, claims)
    with pytest.raises(OidcError):
        check_claim_consistency({"tag": "v2.0.0"}, claims)
    with pytest.raises(OidcError):
        check_claim_consistency({"sha": "b" * 40}, claims)


def test_oversized_upload_and_report_body_branches(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    tmp_path: Path,
) -> None:
    """Cover body_too_large 413 branches on report ingest and index upload."""
    client = make_mock_client(clean_db, tmp_path, primary_keypair)
    resp = client.post(
        "/api/v1/reports",
        content=b"x" * (1024 * 1024 + 16),
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 413

    csrf = seed_admin_and_login(client, clean_db)
    big = client.post(
        "/api/v1/admin/guardrail-versions",
        files={"file": ("big.json", b"x" * (16 * 1024 * 1024 + 16), "application/json")},
        headers={"x-csrf-token": csrf},
    )
    assert big.status_code == 413
    assert (
        client.get(
            "/api/v1/repos/pirlruc/nonexistent/reports", headers={"x-csrf-token": csrf}
        ).status_code
        == 404
    )


def test_diff_unchanged_and_threshold_scalars() -> None:
    """Cover normalize_path root, string/float thresholds, and unchanged compute_diff."""
    assert normalize_path("/") == "/"
    assert serialize_threshold_value("hello") == "hello"
    assert serialize_threshold_value(3.14) == "3.14"
    assert _extract_guardrails_commit({"guardrails": "not-a-dict"}) is None
    base_item = Deviation(
        id=1,
        report_id=1,
        gid="G1",
        key=None,
        org_default=None,
        repo_value=None,
        why="w",
        owner="o",
        epic="e",
        approved_by=None,
        review=date(2026, 12, 31),
        details=None,
        findings=[],
    )
    assert compute_diff([base_item], [base_item], date(2026, 12, 15)) == ([], [], [])

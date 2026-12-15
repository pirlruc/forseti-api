"""Tests for Wave 2 security fixes, schema refinements, and additive API enablers."""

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
from forseti.db import make_session_factory
from forseti.guardrails.importer import import_index_bytes
from forseti.guardrails.search import _semver_sort_key
from forseti.models import Repo
from forseti.reports.queries import (
    DeviationFilter,
    get_report_diff,
    list_repo_reports,
    list_repos,
    query_current_deviations,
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


def test_empty_repos_list_and_semver_fallback(clean_db: Engine) -> None:
    """Cover empty repos list and semver fallback."""
    assert _semver_sort_key("non-semver") == (0, 0, 0, 0, 0, "non-semver")
    with make_session_factory(clean_db)() as db:
        assert list_repos(db) == []
        db.add(
            Repo(
                github_repository_id="999",
                full_name="pirlruc/empty-repo",
                first_seen=datetime.now(UTC),
            )
        )
        db.commit()
        assert list_repo_reports(db, "pirlruc/empty-repo") == []


def test_finding_filters_and_review_desc_sort(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    sample_report_payload: dict[str, object],
    web_root: Path,
) -> None:
    """Cover finding filters and review_desc sort."""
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

    with make_session_factory(clean_db)() as db:
        reports = list_repo_reports(db, "pirlruc/empty-repo")
        assert reports is not None
        assert len(reports) == 1
        assert query_current_deviations(db, DeviationFilter(finding="review_expired")).total == 0
        assert (
            query_current_deviations(
                db, DeviationFilter(finding="review_due_30d", sort="review_desc")
            ).total
            >= 1
        )
        assert query_current_deviations(db, DeviationFilter(finding="unknown_id")).total == 0

"""Branch coverage tests for CLI admin, disabled users, and ingest edges."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from conftest import build_test_settings
from forseti.auth.gate import SecurityHeadersMiddleware
from forseti.auth.service import open_session, resolve_user
from forseti.cli import run_cli
from forseti.db import make_session_factory
from forseti.models import User
from forseti.oidc.verifier import (
    OidcClaims,
)
from forseti.reports.ingest import _store_deviations, ingest_report
from forseti.reports.queries import (
    get_report_diff,
)


def test_cli_create_admin_and_disabled_user(clean_db: Engine, tmp_path: Path) -> None:
    """Cover CLI create-admin success/error and disabled user resolve_user."""
    settings = build_test_settings(tmp_path)
    base_args = ["create-admin", "--username", "cliadmin", "--display-name", "CLI", "--password"]
    assert run_cli([*base_args, "cli-password-123"], settings=settings) == 0
    assert run_cli([*base_args, "short"], settings=settings) == 2
    factory = make_session_factory(clean_db)
    now = datetime.now(UTC)
    with factory() as db:
        user = db.scalar(select(User).where(User.username == "cliadmin"))
        assert user is not None
        raw_tok, _ = open_session(db, settings, user, now)
        user.disabled_at = now
        db.commit()
        assert resolve_user(db, settings, raw_tok, now) is None


def test_ingest_details_and_malformed_deviations(clean_db: Engine) -> None:
    """Cover deviation details, missing diff targets, and non-dict deviation items."""
    factory = make_session_factory(clean_db)
    now = datetime.now(UTC)
    with factory() as db:
        claims = OidcClaims(
            jti="jti-details",
            repository="pirlruc/repo",
            repository_id="1",
            repository_owner="pirlruc",
            tag="v1.0.0",
            sha="c" * 40,
            ref="refs/tags/v1.0.0",
            job_workflow_ref="pirlruc/repo/.github/workflows/rel.yml@refs/tags/v1.0.0",
            run_id="1",
            run_attempt="1",
            exp=now + timedelta(minutes=5),
        )
        payload: dict[str, object] = {
            "schema_version": 1,
            "generator": "forseti-report-action@1.0.0",
            "guardrails": {"commit": "1" * 40, "path": "docs/guardrails"},
            "deviations": [
                {
                    "id": "G1",
                    "why": "w",
                    "owner": "o",
                    "epic": "e",
                    "review": "2026-12-31",
                    "details": "extra details",
                }
            ],
            "deviations_file_sha256": "d" * 64,
        }
        out = ingest_report(
            db,
            claims=claims,
            payload=payload,
            raw_body=json.dumps(payload).encode("utf-8"),
            now=now,
            today=now.date(),
        )
        assert out.http_status == 202
        assert get_report_diff(db, target_id=9999, against_id=1) is None
        assert get_report_diff(db, target_id=out.report_id, against_id=9999) is None
        _store_deviations(
            db,
            report_id=out.report_id,
            payload={"deviations": "not-a-list"},
            catalog=None,
            today=now.date(),
        )
        _store_deviations(
            db,
            report_id=out.report_id,
            payload={"deviations": ["not-a-dict"]},
            catalog=None,
            today=now.date(),
        )

    hdr_app = FastAPI()
    hdr_app.add_middleware(SecurityHeadersMiddleware)

    @hdr_app.get("/api/v1/pre")
    def _pre() -> Response:
        return Response(
            content="ok",
            headers={"cache-control": "private", "x-content-type-options": "nosniff"},
        )

    assert TestClient(hdr_app).get("/api/v1/pre").headers["cache-control"] == "private"
    assert "cache-control" not in TestClient(hdr_app).get("/other").headers

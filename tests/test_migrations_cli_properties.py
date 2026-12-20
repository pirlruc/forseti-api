"""Migration replay, OpenAPI validation, and CLI tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import uvicorn
from alembic import command
from openapi_spec_validator import validate
from sqlalchemy import Engine

from forseti.cli import run_cli
from forseti.db import (
    alembic_config,
    current_db_revision,
    expected_head_revision,
    make_session_factory,
)
from forseti.models import OidcJti
from forseti.openapi_doc import build_document
from tests.conftest import FIXTURE_INDEX_PATH, TEST_DB_URL, build_test_settings


def test_migration_replay_upgrade_downgrade_upgrade(clean_db: Engine) -> None:
    """Verify APP-SQL-001 migration replay: upgrade head -> downgrade base -> upgrade head."""
    cfg = alembic_config(TEST_DB_URL)
    head = expected_head_revision(TEST_DB_URL)
    command.upgrade(cfg, "head")
    assert current_db_revision(clean_db) == head
    command.downgrade(cfg, "base")
    assert current_db_revision(clean_db) is None
    command.upgrade(cfg, "head")
    assert current_db_revision(clean_db) == head


def test_openapi_document_validates_openapi_31() -> None:
    """Verify exported OpenAPI document conforms to OpenAPI 3.1."""
    doc = build_document()
    validate(doc)
    paths = doc.get("paths")
    assert isinstance(paths, dict) and "/api/v1/reports" in paths and "/api/v1/guardrails" in paths


def test_cli_commands_and_error_paths(clean_db: Engine, web_root: Path) -> None:
    """Verify CLI migrate, create-admin, import-index, purge-jti, and error handling."""
    cfg = build_test_settings(web_root)
    assert run_cli([], cfg) == 2 and run_cli(["unknown-cmd"], cfg) == 2
    assert run_cli(["migrate"], cfg) == 0
    assert (
        run_cli(
            [
                "create-admin",
                "--username",
                "cliadmin",
                "--display-name",
                "CLI Admin",
                "--password",
                "cli-admin-password-123",
            ],
            cfg,
        )
        == 0
    )
    assert run_cli(["import-index", str(FIXTURE_INDEX_PATH)], cfg) == 0
    assert run_cli(["import-index"], cfg) == 2
    with make_session_factory(clean_db)() as db:
        db.add(OidcJti(jti="expired-jti", exp=datetime.now(UTC) - timedelta(hours=1)))
        db.commit()
    assert run_cli(["purge-jti"], cfg) == 0


def test_cli_serve_migrates_and_runs_uvicorn(
    monkeypatch: pytest.MonkeyPatch,
    web_root: Path,
) -> None:
    """Verify `forseti serve` runs migrations and hands off to uvicorn.run."""
    events: list[tuple[str, object]] = []

    def _fake_migrate(database_url: str, target: str) -> None:
        events.append(("migrate", (database_url, target)))

    def _fake_run(
        app: str,
        *,
        factory: bool,
        host: str,
        port: int,
        proxy_headers: bool,
    ) -> None:
        assert proxy_headers is False
        events.append(("uvicorn", (app, factory, host, port)))

    monkeypatch.setattr("forseti.cli.run_migrations", _fake_migrate)
    monkeypatch.setattr(uvicorn, "run", _fake_run)
    monkeypatch.setenv("FORSETI_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("FORSETI_BIND_PORT", "8123")
    cfg = build_test_settings(web_root)
    assert run_cli(["serve"], cfg) == 0
    assert events == [
        ("migrate", (cfg.database_url, "head")),
        ("uvicorn", ("forseti.app:create_runtime_app", True, "127.0.0.1", 8123)),
    ]

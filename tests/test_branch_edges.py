"""Additional branch coverage tests for CLI, ingest, diff, and queries."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine

from forseti.cli import run_cli
from forseti.db import make_session_factory
from forseti.guardrails.fetcher import (
    _find_asset_url,
    _parse_expected_sha256,
    fetch_and_import_release,
)
from forseti.guardrails.importer import (
    ImportErrorDetail,
    _refresh_latest_flag,
    import_index_bytes,
)
from forseti.guardrails.search import decode_search_cursor
from forseti.jsonutil import decode_cursor_object, loads_object
from forseti.models import Repo
from forseti.oidc.verifier import (
    OidcError,
    _extract_tag,
    _require_str,
    extract_bearer_token,
)
from forseti.reports.findings import serialize_threshold_value
from forseti.reports.queries import (
    get_report_detail,
    list_repo_reports,
    list_repos,
)
from forseti.settings import normalize_path
from tests.conftest import build_test_settings


def test_repo_queries_fetcher_errors_and_cli_commands(
    clean_db: Engine,
    synthetic_index_bytes: bytes,
    tmp_path: Path,
) -> None:
    """Cover empty repo summary, fetcher input errors, and CLI commands."""
    factory = make_session_factory(clean_db)
    settings = build_test_settings(tmp_path)
    with factory() as db:
        _refresh_latest_flag(db)
        assert get_report_detail(db, 9999) is None
        db.add(
            Repo(
                github_repository_id="999",
                full_name="pirlruc/empty-repo",
                first_seen=datetime.now(UTC),
            )
        )
        db.commit()
        assert len(list_repos(db)) == 1

        with pytest.raises(ImportErrorDetail):
            fetch_and_import_release(db, tag="1.0.0", settings=settings)
        with pytest.raises(ImportErrorDetail):
            fetch_and_import_release(
                db, tag="bad tag!", settings=build_test_settings(tmp_path, guardrails_token="tok")
            )

    idx_path = tmp_path / "idx.json"
    idx_path.write_bytes(synthetic_index_bytes)
    assert run_cli(["import-index", str(idx_path)], settings=settings) == 0
    assert run_cli(["import-index", str(tmp_path / "missing.json")], settings=settings) == 2
    assert run_cli(["purge-jti"], settings=settings) == 0
    assert run_cli(["migrate"], settings=settings) == 0


def test_cursor_fetcher_and_verifier_helper_errors() -> None:
    """Cover cursor, fetcher, and verifier helper validation errors."""
    assert normalize_path("api/v1/") == "/api/v1"
    assert serialize_threshold_value(["a", "b"]) == '["a","b"]'
    assert serialize_threshold_value(True) == "true"
    with pytest.raises(ValueError, match="invalid_cursor"):
        decode_cursor_object("MTIz")
    with pytest.raises(ValueError, match="invalid_cursor"):
        decode_search_cursor("eyJyIjogIm5vdC1mbG9hdCJ9")
    with pytest.raises(ImportErrorDetail):
        _find_asset_url(["bad", {"name": "x", "browser_download_url": 123}], "x")
    with pytest.raises(ImportErrorDetail):
        _parse_expected_sha256(b"not-a-sha256")
    with pytest.raises(OidcError):
        extract_bearer_token("Bearer   ")
    with pytest.raises(OidcError):
        _require_str({"k": "  "}, "k")
    with pytest.raises(OidcError):
        _extract_tag("branch", "refs/heads/main")
    with pytest.raises(OidcError):
        _extract_tag("tag", "refs/heads/main")


def test_duplicate_thresholds_and_missing_repo_reports(
    clean_db: Engine,
    synthetic_index_bytes: bytes,
) -> None:
    """Cover duplicate threshold deduplication and nonexistent repo report list."""
    idx_obj = loads_object(synthetic_index_bytes)
    assert isinstance(idx_obj, dict)
    items = idx_obj["guardrails"]
    assert isinstance(items, list) and len(items) >= 2
    first, second = items[0], items[1]
    assert isinstance(first, dict) and isinstance(second, dict)
    second["thresholds"] = first["thresholds"]

    factory = make_session_factory(clean_db)
    with factory() as db:
        res = import_index_bytes(db, json.dumps(idx_obj).encode("utf-8"))
        assert res.created is True
        assert list_repo_reports(db, "pirlruc/nonexistent") is None

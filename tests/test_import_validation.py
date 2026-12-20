"""Catalog import rejects ambiguous indexes and compares the right threshold."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Engine

from forseti.db import make_session_factory
from forseti.guardrails.fetcher import fetch_and_import_release
from forseti.guardrails.importer import ImportErrorDetail, import_index_bytes
from forseti.reports.ingest import ingest_report
from tests.conftest import build_test_settings
from tests.support import edited_index, make_claims, make_deviation, make_payload

_ASSET = "-".join(("guardrails", "index.json"))


@pytest.mark.parametrize("section", ["packs", "categories", "guardrails"])
def test_duplicate_entries_are_schema_errors(
    clean_db: Engine, synthetic_index_bytes: bytes, section: str
) -> None:
    """Duplicate packs, categories, or IDs give a client error, not a crash."""
    index = edited_index(synthetic_index_bytes)
    entries = index[section]
    assert isinstance(entries, list)
    entries.append(entries[0])
    with make_session_factory(clean_db)() as db, pytest.raises(ImportErrorDetail) as caught:
        import_index_bytes(db, json.dumps(index).encode())
    assert caught.value.code == "schema_invalid" and "uplicate" in caught.value.detail


@pytest.mark.parametrize(("stated", "expected"), [(95, {}), (80, {"threshold_mismatch": 1})])
def test_threshold_is_compared_for_the_deviating_guardrail(
    clean_db: Engine, synthetic_index_bytes: bytes, stated: int, expected: dict[str, int]
) -> None:
    """Two guardrails in one pack may give the same key different defaults."""
    index = edited_index(synthetic_index_bytes)
    rules = index["guardrails"]
    assert isinstance(rules, list) and isinstance(rules[0], dict)
    rules.append({
        **rules[0],
        "id": "PY-TEST-900",
        "thresholds": [{"key": "branch_coverage", "default": 80}],
    })
    review = datetime.now(UTC).date() + timedelta(days=90)
    entry = make_deviation("PY-TEST-002", review, key="branch_coverage", org_default=stated)
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, json.dumps(index).encode())
        outcome = ingest_report(
            db,
            claims=make_claims(),
            payload=make_payload([entry]),
            raw_body=b"",
            now=datetime.now(UTC),
        )
    assert outcome.findings_summary == expected


def _release_transport(index: bytes) -> httpx.MockTransport:
    """Serve one release whose checksum matches its index.

    Args:
        index: Index asset bytes.

    Returns:
        Mock transport.
    """
    digest = hashlib.sha256(index).hexdigest().encode()

    def _handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/index"):
            return httpx.Response(200, content=index)
        if request.url.path.endswith("/sum"):
            return httpx.Response(200, content=digest)
        base = "https://api.github.test.invalid"
        return httpx.Response(
            200,
            json={
                "assets": [
                    {"name": _ASSET, "url": f"{base}/index"},
                    {"name": f"{_ASSET}.sha256", "url": f"{base}/sum"},
                ]
            },
        )

    return httpx.MockTransport(_handle)


def test_fetched_index_must_match_requested_tag(
    clean_db: Engine, synthetic_index_bytes: bytes, tmp_path: Path
) -> None:
    """A release that ships another version's index is refused."""
    settings = build_test_settings(tmp_path, guardrails_token="tok")
    with make_session_factory(clean_db)() as db, pytest.raises(ImportErrorDetail) as caught:
        fetch_and_import_release(
            db,
            tag="2.0.0",
            settings=settings,
            transport=_release_transport(synthetic_index_bytes),
        )
    assert caught.value.code == "tag_mismatch"


def test_fetch_holds_no_connection_during_download(
    clean_db: Engine, synthetic_index_bytes: bytes, tmp_path: Path
) -> None:
    """The download phase leaves the connection pool untouched."""
    inner = _release_transport(synthetic_index_bytes)
    in_use: list[str] = []

    def _spy(request: httpx.Request) -> httpx.Response:
        in_use.append(clean_db.pool.status())
        return inner.handle_request(request)

    settings = build_test_settings(tmp_path, guardrails_token="tok")
    with make_session_factory(clean_db)() as db:
        fetch_and_import_release(
            db, tag="0.0.0-synthetic", settings=settings, transport=httpx.MockTransport(_spy)
        )
    assert in_use and all("Current Checked out connections: 0" in line for line in in_use)

"""Errors are problem+json, and hostile input never causes a 500."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine

from forseti.db import make_session_factory
from forseti.guardrails.importer import import_index_bytes
from forseti.jsonutil import loads_object
from tests.conftest import OidcKeyPair, make_mock_client, seed_admin_and_login
from tests.support import make_client, make_deviation, make_payload, post_report


def _assert_problem(resp: httpx.Response, status: int, code: str) -> None:
    """Assert a problem+json response with the expected status and code.

    Args:
        resp: HTTP response.
        status: Expected status.
        code: Expected problem code.
    """
    assert resp.status_code == status
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.headers["x-content-type-options"] == "nosniff"
    body = loads_object(resp.content)
    assert isinstance(body, dict) and body["code"] == code


def test_framework_errors_use_problem_json(clean_db: Engine, web_root: Path) -> None:
    """Validation and method errors share the problem format and hide input."""
    client = make_client(clean_db, web_root)
    bad = client.post("/api/v1/auth/login", json={"username": "u", "password": ["s3cret-value"]})
    _assert_problem(bad, 422, "invalid_request")
    assert "s3cret-value" not in bad.text
    assert bad.json()["detail"][0]["loc"] == ["body", "password"]
    _assert_problem(client.put("/api/v1/auth/login"), 405, "method_not_allowed")


def test_unexpected_failure_is_a_problem(web_root: Path) -> None:
    """A database outage gives a generic 500 without internals."""
    engine = create_engine("postgresql+psycopg://forseti:hidden@127.0.0.1:1/forseti")
    client = make_client(engine, web_root)
    client.cookies.set("forseti_session", "x")
    resp = client.get("/api/v1/repos")
    _assert_problem(resp, 500, "internal_error")
    assert "hidden" not in resp.text and "127.0.0.1" not in resp.text


@pytest.fixture(name="signed_in")
def _signed_in(clean_db: Engine, web_root: Path, synthetic_index_bytes: bytes) -> TestClient:
    """Return a signed-in client over an imported catalog.

    Returns:
        TestClient with a session cookie.
    """
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, synthetic_index_bytes)
    client = make_client(clean_db, web_root)
    seed_admin_and_login(client, clean_db)
    return client


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/guardrails?q=%00",
        "/api/v1/guardrails?version=%00",
        "/api/v1/guardrails/%00",
        "/api/v1/repos/o/%00",
        "/api/v1/deviations?gid=%00",
        "/api/v1/reports/99999999999999999999",
        "/api/v1/reports/-1",
        "/api/v1/reports/1/diff?against=99999999999999999999",
        "/api/v1/deviations?cursor=eyJpZCI6OTk5OTk5OTk5OTk5OTk5OTk5OTk5OX0=",
        "/api/v1/guardrails?cursor=eyJyIjoxZTQwMCwiZyI6ImEifQ==",
    ],
)
def test_hostile_values_are_client_errors(signed_in: TestClient, url: str) -> None:
    """NUL characters and out-of-range numbers give a 4xx."""
    assert 400 <= signed_in.get(url).status_code < 500


def test_nul_login_and_report_are_client_errors(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    web_root: Path,
) -> None:
    """NUL in a username or a stored report field gives a 4xx."""
    client = make_client(clean_db, web_root)
    login = client.post("/api/v1/auth/login", json={"username": "a\0b", "password": "x"})
    assert 400 <= login.status_code < 500
    ingest = make_mock_client(clean_db, web_root, primary_keypair)
    review = datetime.now(UTC).date() + timedelta(days=60)
    payload = make_payload([make_deviation("SYN-001", review, why="a\0b")])
    _assert_problem(post_report(ingest, primary_keypair, payload), 422, "schema_invalid")


def test_ingest_rejections_are_logged(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    web_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Schema and rate-limit rejections leave an audit record."""
    client = make_mock_client(clean_db, web_root, primary_keypair)
    seen: list[str] = []

    def _collect(_logger: logging.Logger, event: str, **fields: object) -> None:
        seen.append(f"{event} {fields}")

    monkeypatch.setattr("forseti.reports.routes.log_event", _collect)
    bad = make_payload([{"id": "nope"}])
    statuses = {post_report(client, primary_keypair, bad).status_code for _ in range(61)}
    assert statuses == {422, 429}
    assert len(seen) == 61 and all(line.startswith("report_rejected") for line in seen)
    assert "schema_invalid" in seen[0] and "pirlruc/sample-repo" in seen[0]
    assert "rate_limited" in seen[-1]

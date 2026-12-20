"""Keyset paging over review dates must visit every deviation exactly once."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from forseti.jsonutil import loads_object
from tests.conftest import OidcKeyPair, make_mock_client, seed_admin_and_login
from tests.support import make_deviation, make_payload, post_report

_OFFSETS = (40, 10, 25, 10, 40, 3, 25, 10)


def _walk(client: TestClient, sort: str, limit: int) -> list[tuple[str, int]]:
    """Follow next_cursor until the last page.

    Args:
        client: Signed-in client.
        sort: Sort order under test.
        limit: Page size.

    Returns:
        `(review, id)` pairs in the order served.
    """
    seen: list[tuple[str, int]] = []
    cursor: str | None = None
    for _ in range(len(_OFFSETS) + 1):
        params = {"sort": sort, "limit": str(limit)}
        if cursor is not None:
            params["cursor"] = cursor
        page = loads_object(client.get("/api/v1/deviations", params=params).content)
        assert isinstance(page, dict)
        seen.extend((str(i["review"]), int(i["id"])) for i in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    return seen


@pytest.fixture(name="paged_client")
def _paged_client(clean_db: Engine, primary_keypair: OidcKeyPair, web_root: Path) -> TestClient:
    """Store deviations whose ids do not follow review order.

    Returns:
        Signed-in client.
    """
    client = make_mock_client(clean_db, web_root, primary_keypair)
    today = datetime.now(UTC).date()
    devs = [
        make_deviation(f"SYN-{i:03d}", today + timedelta(days=d)) for i, d in enumerate(_OFFSETS)
    ]
    assert post_report(client, primary_keypair, make_payload(devs)).status_code == 202
    seed_admin_and_login(client, clean_db)
    return client


@pytest.mark.parametrize("sort", ["id_asc", "review_asc", "review_desc"])
@pytest.mark.parametrize("limit", [1, 3])
def test_paging_visits_every_row_once(paged_client: TestClient, sort: str, limit: int) -> None:
    """Tied and unordered review dates are neither skipped nor repeated."""
    walked = _walk(paged_client, sort, limit)
    assert walked == _walk(paged_client, sort, 200)
    assert sorted(row_id for _, row_id in walked) == list(range(1, len(_OFFSETS) + 1))


def test_cursor_is_bound_to_its_sort(paged_client: TestClient) -> None:
    """A cursor from one sort order is rejected by another."""
    first = paged_client.get("/api/v1/deviations", params={"limit": "1"}).json()
    resp = paged_client.get(
        "/api/v1/deviations", params={"sort": "review_asc", "cursor": str(first["next_cursor"])}
    )
    assert resp.status_code == 422 and resp.json()["code"] == "invalid_cursor"

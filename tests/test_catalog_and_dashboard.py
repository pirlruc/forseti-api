"""Tests for catalog upload, search, facets, detail, history, and admin release fetch."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from conftest import (
    MutableJwksHandler,
    OidcKeyPair,
    build_test_settings,
    seed_admin_and_login,
)
from forseti.app import create_app
from forseti.jsonutil import loads_object

_ASSET_JSON = "-".join(("guardrails", "index.json"))
_ASSET_SHA = f"{_ASSET_JSON}.sha256"


def _make_v2_index(base_bytes: bytes) -> bytes:
    """Create a second synthetic version with updated text for PY-TEST-002.

    Args:
        base_bytes: Raw bytes of the base synthetic index fixture.

    Returns:
        UTF-8 JSON bytes for version `0.1.0-synthetic`.
    """
    data = loads_object(base_bytes)
    assert isinstance(data, dict)
    data["guardrails_version"] = "0.1.0-synthetic"
    data["commit"] = "2" * 40
    items = data["guardrails"]
    assert isinstance(items, list)
    items[0]["text"] = "Updated synthetic coverage rule in v0.1.0."
    return json.dumps(data).encode("utf-8")


def test_empty_catalog_and_idempotent_upload(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    web_root: Path,
) -> None:
    """Verify empty catalog responses and idempotent multipart index uploads."""
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(
            build_test_settings(web_root),
            engine=clean_db,
            jwks_transport=httpx.MockTransport(jwks.handle),
        )
    )
    csrf = seed_admin_and_login(client, clean_db)
    assert client.get("/api/v1/guardrails").json()["items"] == []
    assert client.get("/api/v1/packs").json() == []
    assert client.get("/api/v1/categories").json() == []
    assert client.get("/api/v1/guardrails/facets").json()["packs"] == []

    files = {"file": ("catalog.json", synthetic_index_bytes, "application/json")}
    assert (
        client.post(
            "/api/v1/admin/guardrail-versions", files=files, headers={"x-csrf-token": csrf}
        ).status_code
        == 201
    )
    repeat = client.post(
        "/api/v1/admin/guardrail-versions", files=files, headers={"x-csrf-token": csrf}
    )
    assert repeat.status_code == 200 and repeat.json()["created"] is False


def test_catalog_search_facets_and_pagination(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    web_root: Path,
) -> None:
    """Verify ranked search, language/deprecated filters, facets, and cursor pagination."""
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(
            build_test_settings(web_root),
            engine=clean_db,
            jwks_transport=httpx.MockTransport(jwks.handle),
        )
    )
    csrf = seed_admin_and_login(client, clean_db)
    hdrs = {"x-csrf-token": csrf}
    client.post(
        "/api/v1/admin/guardrail-versions",
        files={"file": ("v1.json", synthetic_index_bytes, "application/json")},
        headers=hdrs,
    )
    client.post(
        "/api/v1/admin/guardrail-versions",
        files={"file": ("v2.json", _make_v2_index(synthetic_index_bytes), "application/json")},
        headers=hdrs,
    )

    cov = client.get("/api/v1/guardrails", params={"q": "coverage", "language": "python"}).json()
    assert cov["version_tag"] == "0.1.0-synthetic"
    assert [i["gid"] for i in cov["items"]] == ["PY-TEST-002"]

    page1 = client.get("/api/v1/guardrails", params={"limit": 2}).json()
    page2 = client.get(
        "/api/v1/guardrails", params={"limit": 2, "cursor": page1["next_cursor"]}
    ).json()
    assert len(page1["items"]) == 2 and len(page2["items"]) == 2
    assert client.get("/api/v1/guardrails", params={"cursor": "bad"}).status_code == 422


def test_catalog_facets_packs_and_deprecated(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    web_root: Path,
) -> None:
    """Verify facets, packs, categories, version listing, and deprecated filter."""
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(
            build_test_settings(web_root),
            engine=clean_db,
            jwks_transport=httpx.MockTransport(jwks.handle),
        )
    )
    hdrs = {"x-csrf-token": seed_admin_and_login(client, clean_db)}
    client.post(
        "/api/v1/admin/guardrail-versions",
        files={"file": ("v1.json", synthetic_index_bytes, "application/json")},
        headers=hdrs,
    )
    client.post(
        "/api/v1/admin/guardrail-versions",
        files={"file": ("v2.json", _make_v2_index(synthetic_index_bytes), "application/json")},
        headers=hdrs,
    )
    facets = client.get("/api/v1/guardrails/facets").json()
    assert any(b["value"] == "python" and b["count"] == 2 for b in facets["languages"])
    assert len(client.get("/api/v1/packs").json()) == 3
    assert len(client.get("/api/v1/categories").json()) == 3
    assert len(client.get("/api/v1/guardrail-versions").json()) == 2
    dep = client.get("/api/v1/guardrails", params={"deprecated": "true"}).json()
    assert [i["gid"] for i in dep["items"]] == ["SYN-DEP-001"]


def test_admin_fetch_release_verification_and_errors(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    synthetic_index_bytes: bytes,
    web_root: Path,
) -> None:
    """Verify admin GitHub Release fetch validates tags, SHA-256, and imports cleanly."""
    good_sha = hashlib.sha256(synthetic_index_bytes).hexdigest()
    checksum_state = [f"{good_sha}  {_ASSET_JSON}\n"]
    status_state = [200]

    def _github_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/releases/tags/1.21.0"):
            if status_state[0] != 200:
                return httpx.Response(status_state[0])
            return httpx.Response(
                200,
                json={
                    "assets": [
                        {"name": _ASSET_JSON, "url": "https://api.github.test.invalid/assets/1"},
                        {"name": _ASSET_SHA, "url": "https://api.github.test.invalid/assets/2"},
                    ]
                },
            )
        if request.url.path.endswith("/assets/1"):
            return httpx.Response(200, content=synthetic_index_bytes)
        if request.url.path.endswith("/assets/2"):
            return httpx.Response(200, content=checksum_state[0].encode("utf-8"))
        return httpx.Response(404)

    jwks = MutableJwksHandler([primary_keypair.jwk])
    cfg = build_test_settings(web_root, guardrails_token="ghp_test_read_token")
    app = create_app(
        cfg,
        engine=clean_db,
        jwks_transport=httpx.MockTransport(jwks.handle),
        github_transport=httpx.MockTransport(_github_handler),
    )
    client = TestClient(app)
    hdrs = {"x-csrf-token": seed_admin_and_login(client, clean_db)}

    assert (
        client.post(
            "/api/v1/admin/guardrail-versions/fetch", json={"tag": "../bad"}, headers=hdrs
        ).status_code
        == 422
    )
    checksum_state[0] = f"{'0' * 64}  {_ASSET_JSON}\n"
    assert (
        client.post(
            "/api/v1/admin/guardrail-versions/fetch", json={"tag": "1.21.0"}, headers=hdrs
        ).status_code
        == 422
    )
    status_state[0] = 500
    assert (
        client.post(
            "/api/v1/admin/guardrail-versions/fetch", json={"tag": "1.21.0"}, headers=hdrs
        ).status_code
        == 502
    )
    status_state[0] = 200
    checksum_state[0] = f"{good_sha}  {_ASSET_JSON}\n"
    good = client.post(
        "/api/v1/admin/guardrail-versions/fetch", json={"tag": "1.21.0"}, headers=hdrs
    )
    assert good.status_code == 201 and good.json()["guardrail_count"] == 4

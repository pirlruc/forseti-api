"""Shared builders for report, deviation, and client test setup."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from forseti.app import create_app
from forseti.jsonutil import loads_object
from forseti.oidc.verifier import OidcClaims
from tests.conftest import MutableJwksHandler, OidcKeyPair, build_test_settings, mint_jwt


def make_claims(**overrides: str) -> OidcClaims:
    """Build verified claims with a fresh jti.

    Args:
        **overrides: String claim fields to replace.

    Returns:
        OidcClaims for a synthetic tag build.
    """
    fields: dict[str, str] = {
        "jti": f"jti-{uuid4()}",
        "repository": "pirlruc/sample",
        "repository_id": "700",
        "tag": "v1.0.0",
        "sha": "a" * 40,
    }
    fields.update(overrides)
    return OidcClaims(
        jti=fields["jti"],
        exp=datetime.now(UTC) + timedelta(minutes=5),
        repository=fields["repository"],
        repository_id=fields["repository_id"],
        repository_owner="pirlruc",
        ref=f"refs/tags/{fields['tag']}",
        tag=fields["tag"],
        sha=fields["sha"],
        run_id="1",
        run_attempt="1",
        job_workflow_ref="pirlruc/sample/.github/workflows/r.yml@refs/tags/v1",
    )


def make_deviation(gid: str, review: date, **extra: object) -> dict[str, object]:
    """Build one schema-valid deviation entry.

    Args:
        gid: Guardrail ID.
        review: Review deadline.
        **extra: Additional or replacement fields.

    Returns:
        Deviation payload object.
    """
    entry: dict[str, object] = {
        "id": gid,
        "why": "Synthetic reason.",
        "owner": "pirlruc",
        "epic": "SYN-001",
        "review": review.isoformat(),
    }
    entry.update(extra)
    return entry


def make_payload(deviations: list[dict[str, object]]) -> dict[str, object]:
    """Wrap deviations in a v1 report payload for the synthetic catalog commit.

    Args:
        deviations: Deviation entries.

    Returns:
        Report payload object.
    """
    return {
        "schema_version": 1,
        "generator": "forseti-report-action@1.0.0",
        "guardrails": {"commit": "1" * 40, "path": "docs/guardrails"},
        "deviations": deviations,
        "deviations_file_sha256": "b" * 64,
    }


def edited_index(raw: bytes, **top_level: object) -> dict[str, object]:
    """Decode the synthetic index and replace top-level fields.

    Args:
        raw: Synthetic index bytes.
        **top_level: Replacement top-level values.

    Returns:
        Decoded index object.

    Raises:
        TypeError: When the fixture is not a JSON object.
    """
    parsed = loads_object(raw)
    if not isinstance(parsed, dict):
        raise TypeError("index fixture must be an object")
    return {**{str(k): v for k, v in parsed.items()}, **top_level}


def make_client(engine: Engine, web_root: Path, **overrides: object) -> TestClient:
    """Create a TestClient that returns 500 responses instead of raising.

    Args:
        engine: Clean test engine.
        web_root: Temporary SPA directory.
        **overrides: Settings overrides.

    Returns:
        Configured TestClient.
    """
    jwks = MutableJwksHandler([])
    app = create_app(
        build_test_settings(web_root, **overrides),
        engine=engine,
        jwks_transport=httpx.MockTransport(jwks.handle),
    )
    return TestClient(app, raise_server_exceptions=False)


def post_report(
    client: TestClient,
    keypair: OidcKeyPair,
    payload: dict[str, object],
    **claims: object,
) -> httpx.Response:
    """Post a report signed with the test keypair.

    Args:
        client: Active TestClient.
        keypair: Signing keypair.
        payload: Report payload.
        **claims: OIDC claim overrides.

    Returns:
        HTTP response.
    """
    resp: httpx.Response = client.post(
        "/api/v1/reports",
        content=json.dumps(payload),
        headers={"Authorization": f"Bearer {mint_jwt(keypair, overrides=claims)}"},
    )
    return resp

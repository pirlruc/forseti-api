"""Shared pytest fixtures, runtime RSA OIDC signer, and DB reset helpers."""

from __future__ import annotations

import os
import socket
from collections.abc import Generator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from forseti.app import create_app
from forseti.auth.service import create_user
from forseti.db import create_db_engine, make_session_factory, run_migrations
from forseti.jsonutil import loads_object
from forseti.settings import DEFAULT_OIDC_ISSUER, Settings


def _dict_val(obj: object, key: str) -> object:
    """Return dict value for key when obj is a dict, else None."""
    return obj.get(key) if isinstance(obj, dict) else None


def _find_postgres_container_id(client: httpx.Client) -> str | None:
    """Return the running Postgres container ID from the Docker daemon.

    Args:
        client: Docker socket HTTP client.

    Returns:
        Container ID string when found, else None.
    """
    containers = loads_object(client.get("/containers/json").content)
    if not isinstance(containers, list):
        return None
    for entry in containers:
        if not isinstance(entry, dict):
            continue
        names = entry.get("Names")
        if isinstance(names, list) and any("postgres" in str(n) for n in names):
            cid = entry.get("Id")
            if isinstance(cid, str):
                return cid
    return None


def _docker_bridge_db_url() -> str | None:
    """Connect the running Postgres test container to our Docker network via socket.

    Returns:
        Resolved Postgres connection URL on the shared Docker network, or None.
    """
    sock = Path("/var/run/docker.sock")
    if not sock.exists():
        return None
    my_id = Path("/etc/hostname").read_text(encoding="utf-8").strip()
    with httpx.Client(
        transport=httpx.HTTPTransport(uds=str(sock)), base_url="http://docker"
    ) as client:
        me_obj = loads_object(client.get(f"/containers/{my_id}/json").content)
        nets = _dict_val(_dict_val(me_obj, "NetworkSettings"), "Networks")
        if not isinstance(nets, dict) or not nets:
            return None
        net_name = str(next(iter(nets)))
        pg_id = _find_postgres_container_id(client)
        if pg_id is None:
            return None
        client.post(f"/networks/{net_name}/connect", json={"Container": pg_id})
        pg_obj = loads_object(client.get(f"/containers/{pg_id}/json").content)
        pg_nets = _dict_val(_dict_val(pg_obj, "NetworkSettings"), "Networks")
        ip_addr = _dict_val(_dict_val(pg_nets, net_name), "IPAddress")
        if isinstance(ip_addr, str) and ip_addr:
            return f"postgresql+psycopg://forseti@{ip_addr}:5432/forseti"
    return None


def _resolve_test_db_url() -> str:
    """Resolve the Postgres URL for host-native or containerized CI test runs.

    Returns:
        SQLAlchemy Postgres connection URL.
    """
    explicit = os.environ.get("FORSETI_DATABASE_URL")
    if explicit:
        return explicit
    default_url = "postgresql+psycopg://forseti:forseti-test-password@127.0.0.1:54330/forseti"
    try:
        with socket.create_connection(("127.0.0.1", 54330), timeout=0.5):
            return default_url
    except OSError:
        return _docker_bridge_db_url() or default_url


TEST_DB_URL = _resolve_test_db_url()
TEST_AUDIENCE = "https://forseti-ingest.example.invalid"
TEST_SECRET = "forseti-test-session-secret-at-least-32-bytes"
FIXTURE_INDEX_PATH = Path(__file__).parent / "fixtures" / "synthetic_index.json"


@dataclass
class OidcKeyPair:
    """Ephemeral RSA keypair used solely inside unit tests."""

    kid: str
    private_key: rsa.RSAPrivateKey
    jwk: dict[str, object]


def make_rsa_keypair(kid: str) -> OidcKeyPair:
    """Generate a fresh 2048-bit RSA keypair and public JWK dict.

    Args:
        kid: Key identifier string placed in JWKS and JWT headers.

    Returns:
        OidcKeyPair holding private key and public JWK.

    Raises:
        RuntimeError: When JWK export returns an unexpected shape.
    """
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    raw_jwk = loads_object(RSAAlgorithm.to_jwk(private_key.public_key()))
    if not isinstance(raw_jwk, dict):
        raise RuntimeError("Failed to export public JWK.")
    jwk_dict: dict[str, object] = {str(k): v for k, v in raw_jwk.items()}
    jwk_dict["kid"] = kid
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"
    return OidcKeyPair(kid=kid, private_key=private_key, jwk=jwk_dict)


def mint_jwt(
    keypair: OidcKeyPair,
    *,
    overrides: Mapping[str, object] | None = None,
    header_overrides: Mapping[str, object] | None = None,
) -> str:
    """Mint a signed GitHub Actions-shaped OIDC JWT for testing.

    Args:
        keypair: RSA signing keypair.
        overrides: Optional claim overrides.
        header_overrides: Optional JWT header overrides.

    Returns:
        Compact JWT string.
    """
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "iss": DEFAULT_OIDC_ISSUER,
        "aud": TEST_AUDIENCE,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()) - 5,
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        "jti": f"jti-{uuid4()}",
        "repository": "pirlruc/sample-repo",
        "repository_id": "99001122",
        "repository_owner": "pirlruc",
        "ref": "refs/tags/v0.1.0",
        "ref_type": "tag",
        "sha": "a" * 40,
        "run_id": "123456789",
        "run_attempt": "1",
        "job_workflow_ref": "pirlruc/sample-repo/.github/workflows/report.yml@refs/tags/v0.1.0",
    }
    if overrides:
        claims.update(overrides)
    headers: dict[str, object] = {"kid": keypair.kid, "alg": "RS256"}
    if header_overrides:
        headers.update(header_overrides)
    return jwt.encode(claims, keypair.private_key, algorithm="RS256", headers=headers)


class MutableJwksHandler:
    """Controllable httpx.MockTransport handler serving JWKS responses."""

    def __init__(self, keys: list[dict[str, object]]) -> None:
        self.keys = list(keys)
        self.request_count = 0
        self.fail_next = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Serve current JWKS keys or simulate a 500 error.

        Args:
            request: Outgoing httpx request.

        Returns:
            Mock httpx.Response.
        """
        _ = request
        self.request_count += 1
        if self.fail_next:
            return httpx.Response(500, json={"error": "boom"})
        return httpx.Response(200, json={"keys": self.keys})


@pytest.fixture(scope="session", name="db_engine")
def _session_db_engine() -> Generator[Engine]:
    """Run migrations once per test session and provide a shared Engine.

    Yields:
        SQLAlchemy Engine bound to the test Postgres database.
    """
    run_migrations(TEST_DB_URL, "head")
    engine = create_db_engine(TEST_DB_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def clean_db(db_engine: Engine) -> Generator[Engine]:
    """Truncate all Forseti tables before each test for clean isolation.

    Args:
        db_engine: Session-scoped SQLAlchemy engine.

    Yields:
        Same SQLAlchemy engine with empty tables.
    """
    tables = (
        "deviations, reports, repos, thresholds, guardrails, categories, packs, "
        "guardrail_versions, sessions, login_attempts, users, oidc_jti"
    )
    with db_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
    yield db_engine


@pytest.fixture(scope="session")
def primary_keypair() -> OidcKeyPair:
    """Return a session-scoped primary RSA keypair for OIDC tests.

    Returns:
        OidcKeyPair with kid `key-1`.
    """
    return make_rsa_keypair("key-1")


@pytest.fixture
def synthetic_index_bytes() -> bytes:
    """Load the committed synthetic catalog index fixture bytes.

    Returns:
        Raw UTF-8 JSON bytes of `tests/fixtures/synthetic_index.json`.
    """
    return FIXTURE_INDEX_PATH.read_bytes()


@pytest.fixture
def sample_report_payload() -> dict[str, object]:
    """Return a valid v1 deviation report referencing the synthetic index commit.

    Returns:
        Dictionary conforming to `report-v1.schema.json`.
    """
    future = (datetime.now(UTC).date() + timedelta(days=15)).isoformat()
    return {
        "schema_version": 1,
        "generator": "forseti-report-action@1.0.0",
        "guardrails": {
            "commit": "1111111111111111111111111111111111111111",
            "path": "docs/guardrails",
        },
        "deviations": [
            {
                "id": "PY-TEST-002",
                "key": "branch_coverage",
                "org_default": 95,
                "repo_value": 90,
                "why": "Synthetic test deviation.",
                "owner": "pirlruc",
                "epic": "SYN-001",
                "approved_by": "Engineering Lead",
                "review": future,
            }
        ],
        "deviations_file_sha256": "b" * 64,
    }


@pytest.fixture
def web_root(tmp_path: Path) -> Path:
    """Create a minimal synthetic SPA directory for static serving tests.

    Args:
        tmp_path: Pytest temporary directory.

    Returns:
        Path to temporary SPA directory.
    """
    root = tmp_path / "web"
    root.mkdir()
    (root / "index.html").write_text("<!doctype html><html><body>Forseti</body></html>", "utf-8")
    (root / "app.js").write_text("console.log('ok');", "utf-8")
    return root


def build_test_settings(
    spa_root: Path,
    *,
    env: str = "test",
    trusted_proxy: bool = False,
    cookie_secure: bool = False,
    guardrails_token: str = "",
    ip_rate_limit: int = 60,
    repo_rate_limit: int = 30,
) -> Settings:
    """Create a Settings instance tailored for isolated test execution.

    Args:
        spa_root: Temporary web root path.
        env: Environment name (`test` or `production`).
        trusted_proxy: Whether to honor proxy headers.
        cookie_secure: Whether cookies require HTTPS.
        guardrails_token: Optional mock GitHub token for release fetch tests.
        ip_rate_limit: Per-IP OIDC ingest limit per minute.
        repo_rate_limit: Per-repository OIDC ingest limit per minute.

    Returns:
        Frozen Settings instance.
    """
    return Settings(
        env=env,
        database_url=TEST_DB_URL,
        oidc_audience=TEST_AUDIENCE,
        oidc_jwks_url="https://jwks.test.invalid/.well-known/jwks",
        allowed_owners="pirlruc",
        guardrails_token=guardrails_token,
        guardrails_repo="pirlruc/guardrails",
        guardrails_api_base="https://api.github.test.invalid",
        session_secret=TEST_SECRET,
        cookie_secure=cookie_secure,
        trusted_proxy=trusted_proxy,
        web_root=str(spa_root),
        ip_rate_limit_per_min=ip_rate_limit,
        repo_rate_limit_per_min=repo_rate_limit,
    )


DEFAULT_ADMIN_PW = "super-secret-password-123"


def seed_admin_and_login(
    client: TestClient,
    engine: Engine,
    *,
    username: str = "admin",
    password: str = DEFAULT_ADMIN_PW,
) -> str:
    """Create an admin account, log in through the API, and return CSRF token.

    Args:
        client: Active FastAPI TestClient.
        engine: Bound SQLAlchemy engine.
        username: Username to create.
        password: Password (min 12 chars).

    Returns:
        CSRF token string from issued cookie.
    """
    factory = make_session_factory(engine)
    db: Session
    with factory() as db:
        create_user(db, username=username, display_name="Admin User", password=password)
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200
    csrf = resp.cookies.get("forseti_csrf") or resp.cookies.get("__Host-forseti_csrf")
    assert csrf is not None
    return str(csrf)


def make_mock_client(
    engine: Engine,
    spa_root: Path,
    keypair: OidcKeyPair,
) -> TestClient:
    """Create a FastAPI TestClient wired to a mock JWKS handler.

    Args:
        engine: Bound SQLAlchemy test engine.
        spa_root: Temporary web root directory.
        keypair: OIDC signing keypair.

    Returns:
        Configured FastAPI TestClient.
    """
    jwks = MutableJwksHandler([keypair.jwk])
    return TestClient(
        create_app(
            build_test_settings(spa_root),
            engine=engine,
            jwks_transport=httpx.MockTransport(jwks.handle),
        )
    )


def upload_synthetic_index(
    client: TestClient,
    csrf: str,
    index_bytes: bytes,
    filename: str = "v1.json",
) -> None:
    """Upload a synthetic guardrails index via the admin endpoint.

    Args:
        client: Authenticated FastAPI TestClient.
        csrf: Active session CSRF token.
        index_bytes: Raw JSON index payload bytes.
        filename: Multipart upload filename.
    """
    client.post(
        "/api/v1/admin/guardrail-versions",
        files={"file": (filename, index_bytes, "application/json")},
        headers={"x-csrf-token": csrf},
    )

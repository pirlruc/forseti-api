"""Tests for interactive Argon2id auth, CSRF protection, and login lockout."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, update

from forseti.app import create_app
from forseti.auth.passwords import hash_password, password_matches
from forseti.auth.service import create_user
from forseti.db import make_session_factory
from forseti.models import User
from tests.conftest import (
    MutableJwksHandler,
    OidcKeyPair,
    build_test_settings,
    seed_admin_and_login,
)


def test_password_hashing_and_short_password_rejection() -> None:
    """Verify Argon2id rejects short passwords and verifies unknown users safely."""
    with pytest.raises(ValueError, match="password_too_short"):
        hash_password("short")
    hashed = hash_password("valid-long-password")
    assert password_matches(hashed, "valid-long-password")
    assert not password_matches(hashed, "wrong-long-password")
    assert not password_matches(None, "valid-long-password")


def test_login_me_and_csrf_protected_logout(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    web_root: Path,
) -> None:
    """Verify login, /me, CSRF enforcement on logout, and session revocation."""
    cfg = build_test_settings(web_root)
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(cfg, engine=clean_db, jwks_transport=httpx.MockTransport(jwks.handle))
    )
    assert client.get("/api/v1/auth/me").status_code == 401
    csrf = seed_admin_and_login(client, clean_db)
    assert client.get("/api/v1/auth/me").json()["username"] == "admin"
    assert client.post("/api/v1/auth/logout").status_code == 403
    assert client.post("/api/v1/auth/logout", headers={"x-csrf-token": "wrong"}).status_code == 403
    assert client.post("/api/v1/auth/logout", headers={"x-csrf-token": csrf}).status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_login_lockout_and_disabled_account(
    clean_db: Engine,
    primary_keypair: OidcKeyPair,
    web_root: Path,
) -> None:
    """Verify fifth bad password locks account and disabled accounts receive 403."""
    clock = [datetime(2026, 12, 8, 12, 0, tzinfo=UTC)]
    cfg = build_test_settings(web_root)
    jwks = MutableJwksHandler([primary_keypair.jwk])
    client = TestClient(
        create_app(
            cfg,
            engine=clean_db,
            jwks_transport=httpx.MockTransport(jwks.handle),
            now_fn=lambda: clock[0],
        )
    )
    with make_session_factory(clean_db)() as db:
        create_user(db, username="alice", display_name="Alice", password="alice-password-123")
        create_user(db, username="bob", display_name="Bob", password="bob-password-1234")
        db.execute(update(User).where(User.username == "bob").values(disabled_at=clock[0]))
        db.commit()

    for idx in range(4):
        resp = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": f"bad-{idx}"}
        )
        assert resp.status_code == 401
    fifth = client.post("/api/v1/auth/login", json={"username": "alice", "password": "bad-5"})
    assert fifth.status_code == 429 and fifth.json()["code"] == "locked"

    clock[0] += timedelta(minutes=2)
    assert (
        client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": "alice-password-123"}
        ).status_code
        == 200
    )
    disabled = client.post(
        "/api/v1/auth/login", json={"username": "bob", "password": "bob-password-1234"}
    )
    assert disabled.status_code == 403 and disabled.json()["code"] == "disabled"

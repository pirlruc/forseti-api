"""Tests for startup security assertions."""

from __future__ import annotations

from forseti.auth.startup import StartupRefusal, check_runtime
from forseti.settings import DEFAULT_OIDC_JWKS_URL, Settings


def _assert_refused(cfg: Settings, expected_reason: str) -> None:
    """Assert check_runtime refuses cfg with expected_reason.

    Args:
        cfg: Candidate settings.
        expected_reason: Expected StartupRefusal reason string.

    Raises:
        AssertionError: When check_runtime fails to raise StartupRefusal.
    """
    try:
        check_runtime(cfg)
    except StartupRefusal as exc:
        assert exc.reason == expected_reason
        return
    raise AssertionError(f"Expected StartupRefusal({expected_reason})")


def test_startup_refuses_invalid_configs() -> None:
    """Verify startup assertions refuse weak secrets, missing aud, and unsafe overrides."""
    _assert_refused(
        Settings(env="production", oidc_audience="https://a", session_secret="short"),
        "weak_session_secret",
    )
    _assert_refused(
        Settings(env="production", oidc_audience=" ", session_secret="x" * 32),
        "missing_oidc_audience",
    )
    _assert_refused(
        Settings(
            env="production",
            oidc_audience="https://a",
            oidc_jwks_url="http://127.0.0.1:8081/.well-known/jwks",
            session_secret="x" * 32,
        ),
        "unsafe_oidc_jwks_override",
    )
    _assert_refused(
        Settings(
            env="test",
            oidc_audience="https://a",
            oidc_jwks_url="http://127.0.0.1:8081/.well-known/jwks",
            session_secret="x" * 32,
            trusted_proxy=True,
        ),
        "test_env_with_trusted_proxy",
    )
    _assert_refused(
        Settings(
            env="production",
            oidc_audience="https://a",
            oidc_jwks_url=DEFAULT_OIDC_JWKS_URL,
            session_secret="x" * 32,
            cookie_secure=False,
        ),
        "insecure_cookie_in_production",
    )


def test_startup_accepts_hardened_production_settings() -> None:
    """Verify valid production settings pass check_runtime and use __Host- cookie names."""
    cfg = Settings(
        env="production",
        oidc_audience="https://ingest.example",
        oidc_jwks_url=DEFAULT_OIDC_JWKS_URL,
        session_secret="x" * 32,
        cookie_secure=True,
        trusted_proxy=True,
        public_paths="/api/v1/reports,/api/v1/healthz",
    )
    check_runtime(cfg)
    assert cfg.session_cookie_name() == "__Host-forseti_session"
    assert cfg.csrf_cookie_name() == "__Host-forseti_csrf"
    routes = cfg.public_route_set()
    assert ("POST", "/api/v1/reports") in routes and ("GET", "/api/v1/healthz") in routes

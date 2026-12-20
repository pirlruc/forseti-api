"""FastAPI application factory wiring middleware, routers, and SPA static serving."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime

import httpx
from fastapi import FastAPI
from sqlalchemy import Engine

from forseti import __version__
from forseti.auth.gate import SecurityHeadersMiddleware, TunnelScopeGate
from forseti.auth.routes import build_auth_router
from forseti.auth.service import LoginDeps, utc_now
from forseti.auth.startup import check_runtime
from forseti.auth.throttle import LoginThrottle
from forseti.db import create_db_engine, make_session_factory
from forseti.error_handlers import install_error_handlers
from forseti.guardrails.routes import build_guardrails_router
from forseti.logging import configure_logging
from forseti.oidc.jwks import JwksCache
from forseti.oidc.rate_limit import SlidingWindowLimiter
from forseti.reports.routes import build_reports_router
from forseti.routes.health import build_health_router
from forseti.settings import Settings
from forseti.static import mount_spa


def _make_jwks_cache(
    cfg: Settings,
    monotonic_fn: Callable[[], float],
    jwks_transport: httpx.BaseTransport | None,
    jwks_refresh_cooldown: float | None,
) -> JwksCache:
    """Construct the JwksCache with environment-appropriate refresh cooldown.

    Args:
        cfg: Runtime settings.
        monotonic_fn: Injectable monotonic clock.
        jwks_transport: Optional httpx transport override.
        jwks_refresh_cooldown: Optional cooldown override in seconds.

    Returns:
        Configured JwksCache instance.
    """
    cooldown = (
        jwks_refresh_cooldown
        if jwks_refresh_cooldown is not None
        else (0.0 if cfg.env == "test" else 60.0)
    )
    return JwksCache(
        cfg.oidc_jwks_url,
        refresh_cooldown_seconds=cooldown,
        monotonic=monotonic_fn,
        transport=jwks_transport,
    )


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    jwks_transport: httpx.BaseTransport | None = None,
    github_transport: httpx.BaseTransport | None = None,
    now_fn: Callable[[], datetime] = utc_now,
    monotonic_fn: Callable[[], float] = time.monotonic,
    jwks_refresh_cooldown: float | None = None,
) -> FastAPI:
    """Create and configure the Forseti FastAPI ASGI application.

    Args:
        settings: Optional Settings override (defaults to FORSETI_* env).
        engine: Optional pre-created SQLAlchemy Engine.
        jwks_transport: Optional httpx transport for offline JWKS testing.
        github_transport: Optional httpx transport for offline GitHub release tests.
        now_fn: Injectable UTC clock for deterministic tests.
        monotonic_fn: Injectable monotonic clock for rate-limit and JWKS TTL tests.
        jwks_refresh_cooldown: Optional override for unknown-kid refresh cooldown seconds.

    Returns:
        Configured FastAPI application instance.
    """
    configure_logging()
    cfg = settings if settings is not None else Settings()
    check_runtime(cfg)

    db_engine = engine if engine is not None else create_db_engine(cfg.database_url)
    session_factory = make_session_factory(db_engine)
    jwks_cache = _make_jwks_cache(cfg, monotonic_fn, jwks_transport, jwks_refresh_cooldown)
    ip_limiter = SlidingWindowLimiter(
        limit=cfg.ip_rate_limit_per_min,
        window_seconds=60.0,
        monotonic=monotonic_fn,
    )
    repo_limiter = SlidingWindowLimiter(
        limit=cfg.repo_rate_limit_per_min,
        window_seconds=60.0,
        monotonic=monotonic_fn,
    )
    login_deps = LoginDeps(settings=cfg, throttle=LoginThrottle(now_fn), now=now_fn)

    app = FastAPI(
        title="Forseti API",
        version=__version__,
        description="Guardrails catalog browser and OIDC deviation tracker API.",
        openapi_url=None,  # published as a release asset, not served anonymously
        docs_url=None,
        redoc_url=None,
    )
    install_error_handlers(app)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(TunnelScopeGate, settings=cfg)

    app.include_router(build_health_router(cfg, db_engine))
    app.include_router(build_auth_router(cfg, login_deps, session_factory))
    app.include_router(
        build_guardrails_router(cfg, session_factory, github_transport=github_transport)
    )
    app.include_router(
        build_reports_router(
            cfg,
            session_factory,
            jwks_cache=jwks_cache,
            ip_limiter=ip_limiter,
            repo_limiter=repo_limiter,
        )
    )
    mount_spa(app, cfg.web_root)
    return app


def create_runtime_app() -> FastAPI:
    """ASGI factory entrypoint for `uvicorn --factory forseti.app:create_runtime_app`.

    Returns:
        Configured production FastAPI application.
    """
    return create_app()

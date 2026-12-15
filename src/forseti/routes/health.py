"""Liveness and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from forseti.db import current_db_revision, expected_head_revision
from forseti.errors import json_model, problem
from forseti.settings import Settings


class HealthResponse(BaseModel):
    """Liveness response payload."""

    status: str


class ReadyResponse(BaseModel):
    """Readiness response payload with verified migration revision."""

    status: str
    revision: str


class _HealthController:
    """Route handlers for liveness and readiness probes."""

    def __init__(self, settings: Settings, engine: Engine) -> None:
        self._settings = settings
        self._engine = engine
        self._expected_head = expected_head_revision(self._settings.database_url)

    def healthz(self) -> Response:
        """Return 200 OK when the HTTP process is alive.

        Returns:
            JSONResponse with status ok.
        """
        return json_model(HealthResponse(status="ok"), status_code=200)

    def readyz(self) -> Response:
        """Verify Postgres connectivity and that Alembic schema is at head.

        Returns:
            200 ReadyResponse when ready, or 503 problem+json when unready.
        """
        try:
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            current = current_db_revision(self._engine)
            expected = self._expected_head
        except (SQLAlchemyError, OSError):
            return problem(503, "not_ready", "Database is unreachable.")
        if current != expected:
            return problem(
                503,
                "not_ready",
                "Database migrations are not at head.",
                detail=f"current={current} expected={expected}",
            )
        body = ReadyResponse(status="ready", revision=current)
        return json_model(body, status_code=200)


def build_health_router(settings: Settings, engine: Engine) -> APIRouter:
    """Build `/api/v1/healthz` and `/api/v1/readyz` router.

    Args:
        settings: Runtime settings used to determine expected Alembic head.
        engine: Bound SQLAlchemy Engine.

    Returns:
        Configured FastAPI APIRouter.
    """
    ctrl = _HealthController(settings, engine)
    router = APIRouter(prefix="/api/v1", tags=["health"])
    router.add_api_route("/healthz", ctrl.healthz, methods=["GET"], response_model=HealthResponse)
    router.add_api_route("/readyz", ctrl.readyz, methods=["GET"], response_model=ReadyResponse)
    return router

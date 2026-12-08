"""Deterministic OpenAPI 3.1 schema builder for Forseti API."""

from __future__ import annotations

from sqlalchemy import create_engine

from forseti.app import create_app
from forseti.settings import Settings


def build_document() -> dict[str, object]:
    """Generate the OpenAPI 3.1 document without connecting to a live database.

    Returns:
        OpenAPI 3.1 schema dictionary.

    Raises:
        RuntimeError: When FastAPI returns an unexpected non-dictionary schema.
    """
    dummy_settings = Settings(
        env="test",
        oidc_audience="https://forseti.example.invalid",
        session_secret="0" * 32,
        cookie_secure=False,
        trusted_proxy=False,
    )
    dummy_engine = create_engine(dummy_settings.database_url, future=True)
    try:
        app = create_app(dummy_settings, engine=dummy_engine)
        raw: object = app.openapi()
        if not isinstance(raw, dict):
            raise RuntimeError("FastAPI returned non-dict OpenAPI schema.")
        return {str(k): v for k, v in raw.items()}
    finally:
        dummy_engine.dispose()

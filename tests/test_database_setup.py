"""Database URLs, error text, migrations, and versions behave in production."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import SQLAlchemyError

import forseti
from forseti.db import alembic_config, create_db_engine, expected_head_revision
from forseti.models import GuardrailVersion, Threshold
from forseti.openapi_doc import build_document
from tests.conftest import TEST_DB_URL

_ROOT = Path(__file__).parents[1]


def test_percent_encoded_password_is_accepted() -> None:
    """A URL with an escaped password character reaches Alembic unchanged."""
    url = "postgresql+psycopg://forseti:p%40ss%25@db/forseti"
    assert alembic_config(url).get_main_option("sqlalchemy.url") == url
    assert expected_head_revision(url)


def test_driver_errors_hide_parameters() -> None:
    """Exception text never repeats bound values."""
    engine = create_db_engine(TEST_DB_URL)
    try:
        with engine.connect() as conn, pytest.raises(SQLAlchemyError) as caught:
            conn.execute(text("SELECT CAST(:v AS INTEGER) / 0"), {"v": "81723"})
    finally:
        engine.dispose()
    assert "81723" not in str(caught.value)


def test_downgrade_survives_shared_threshold_keys(clean_db: Engine) -> None:
    """Rows only the new schema allows do not block a rollback."""
    cfg = alembic_config(TEST_DB_URL)
    with clean_db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO guardrail_versions (tag, commit_sha, index_sha256, imported_at) "
                "VALUES ('1.0.0', 'abc1234', repeat('a', 64), now())"
            )
        )
        conn.execute(
            text(
                "INSERT INTO thresholds (version_id, pack_dir, key, default_value, gid) "
                "SELECT id, 'python', 'cov', '95', g FROM guardrail_versions, "
                "unnest(ARRAY['A-001', 'B-001']) g"
            )
        )
    try:
        command.downgrade(cfg, "0001_initial_schema")
        with clean_db.connect() as conn:
            assert conn.scalar(select(func.count(Threshold.id))) == 1
    finally:
        command.upgrade(cfg, "head")
    assert not logging.getLogger("forseti.ingest").disabled
    with clean_db.connect() as conn:
        assert conn.scalar(select(GuardrailVersion.commit_sha)) == "abc1234"


def test_reported_version_matches_the_package() -> None:
    """The API document and package agree on one version."""
    project = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    info = build_document()["info"]
    assert isinstance(info, dict)
    assert f'\nversion = "{forseti.__version__}"\n' in project
    assert forseti.__version__ == info["version"]

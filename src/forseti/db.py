"""Database engine, session factory, and advisory-locked Alembic runner."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

_MIGRATE_LOCK_KEY = "forseti_alembic_migrate"


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine for Postgres.

    Args:
        database_url: SQLAlchemy Postgres connection URL.

    Returns:
        Configured SQLAlchemy Engine with pool pre-ping enabled.
    """
    return create_engine(database_url, pool_pre_ping=True, hide_parameters=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create an expire-on-commit-false session factory.

    Args:
        engine: Bound SQLAlchemy engine.

    Returns:
        Configured sessionmaker instance.
    """
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def alembic_config(database_url: str) -> Config:
    """Build an Alembic Config pointing at the repository migrations tree.

    Args:
        database_url: Target SQLAlchemy database URL.

    Returns:
        Alembic Config object with script_location and sqlalchemy.url set.
    """
    cwd = Path.cwd()
    repo_root = cwd if (cwd / "migrations").is_dir() else Path(__file__).resolve().parents[2]
    ini_path = repo_root / "alembic.ini"
    cfg = Config(str(ini_path)) if ini_path.exists() else Config()
    cfg.set_main_option("script_location", str(repo_root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return cfg


def expected_head_revision(database_url: str) -> str:
    """Return the single expected Alembic head revision ID.

    Args:
        database_url: Target database URL.

    Returns:
        Head revision string.

    Raises:
        RuntimeError: When no Alembic head revision exists.
    """
    script = ScriptDirectory.from_config(alembic_config(database_url))
    head = script.get_current_head()
    if head is None:
        raise RuntimeError("No Alembic head revision found.")
    return head


def current_db_revision(engine: Engine) -> str | None:
    """Read the current revision from alembic_version if present.

    Args:
        engine: Connected SQLAlchemy engine.

    Returns:
        Current revision string, or None when unmigrated.
    """
    with engine.connect() as conn:
        exists = conn.execute(
            text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
        ).scalar()
        if not exists:
            return None
        value = conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar()
        return str(value) if value is not None else None


def run_migrations(database_url: str, target: str = "head") -> None:
    """Run Alembic upgrade under a Postgres session advisory lock.

    Args:
        database_url: Target Postgres connection URL.
        target: Alembic revision target (default `head`).
    """
    engine = create_db_engine(database_url)
    cfg = alembic_config(database_url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(hashtext(:k))"), {"k": _MIGRATE_LOCK_KEY})
            conn.commit()
            try:
                command.upgrade(cfg, target)
            finally:
                conn.execute(
                    text("SELECT pg_advisory_unlock(hashtext(:k))"),
                    {"k": _MIGRATE_LOCK_KEY},
                )
                conn.commit()
    finally:
        engine.dispose()

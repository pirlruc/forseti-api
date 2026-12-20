"""Advisory locks that order report ingest against catalog import."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

_CATALOG_LOCK_KEY = "forseti_catalog"


def lock_catalog_shared(db: Session) -> None:
    """Block catalog imports until the caller's transaction ends.

    Args:
        db: Session whose transaction reads the catalog.
    """
    db.execute(
        text("SELECT pg_advisory_xact_lock_shared(hashtext(:key))"), {"key": _CATALOG_LOCK_KEY}
    )


def lock_catalog_exclusive(db: Session) -> None:
    """Wait for open ingests and block new ones until the caller's transaction ends.

    Args:
        db: Session whose transaction changes the catalog.
    """
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": _CATALOG_LOCK_KEY})

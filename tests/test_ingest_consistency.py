"""Ingest and catalog import must agree no matter how they interleave."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from forseti.cli import run_cli
from forseti.db import make_session_factory
from forseti.guardrails.importer import import_index_bytes
from forseti.models import OidcJti, Report
from forseti.oidc.verifier import OidcError
from forseti.reports.ingest import IngestOutcome, ingest_report
from tests.conftest import build_test_settings
from tests.support import make_claims, make_deviation, make_payload


def _ingest(db: Session, payload: dict[str, object], **claims: str) -> IngestOutcome:
    """Ingest one report with fresh claims.

    Args:
        db: Active session.
        payload: Report payload.
        **claims: Claim overrides.

    Returns:
        Ingest outcome.
    """
    return ingest_report(
        db, claims=make_claims(**claims), payload=payload, raw_body=b"", now=datetime.now(UTC)
    )


def _payload() -> dict[str, object]:
    """Return a one-deviation payload.

    Returns:
        Report payload.
    """
    review = datetime.now(UTC).date() + timedelta(days=90)
    return make_payload([make_deviation("PY-TEST-002", review)])


def test_import_waits_for_open_ingest(
    clean_db: Engine, synthetic_index_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A report committed while an import runs is never left pending."""
    factory = make_session_factory(clean_db)
    started = threading.Event()

    def _import() -> None:
        with factory() as other:
            started.set()
            import_index_bytes(other, synthetic_index_bytes)

    worker = threading.Thread(target=_import)
    with factory() as db:
        real_commit = db.commit

        def _commit_after_import_attempt() -> None:
            worker.start()
            started.wait(timeout=5)
            worker.join(timeout=1.0)
            real_commit()

        monkeypatch.setattr(db, "commit", _commit_after_import_attempt)
        _ingest(db, _payload())
    worker.join(timeout=10)
    with factory() as db:
        assert db.scalars(select(Report.status)).all() == ["accepted"]


def test_reimport_resolves_stranded_reports(clean_db: Engine, synthetic_index_bytes: bytes) -> None:
    """Re-importing a known index repairs reports still marked pending."""
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, synthetic_index_bytes)
        _ingest(db, _payload())
        db.execute(update(Report).values(status="pending_version", guardrails_version_id=None))
        db.commit()
        again = import_index_bytes(db, synthetic_index_bytes)
        assert (again.created, again.resolved_reports) == (False, 1)
        db.expire_all()
        assert db.scalars(select(Report.status)).all() == ["accepted"]


def test_repeat_of_report_with_older_hash_is_idempotent(clean_db: Engine) -> None:
    """An identical payload stored under a different hash scheme returns 200."""
    with make_session_factory(clean_db)() as db:
        assert _ingest(db, _payload()).http_status == 202
        db.execute(update(Report).values(payload_sha256="0" * 64))
        db.commit()
        assert _ingest(db, _payload()).http_status == 200


def test_used_token_outlives_leeway(clean_db: Engine) -> None:
    """A jti stays recorded while a token could still verify inside the leeway."""
    now = datetime.now(UTC)
    with make_session_factory(clean_db)() as db:
        db.add(OidcJti(jti="inside-leeway", exp=now - timedelta(seconds=45)))
        db.add(OidcJti(jti="long-gone", exp=now - timedelta(hours=1)))
        db.commit()
        _ingest(db, _payload())
        kept = set(db.scalars(select(OidcJti.jti)).all())
        assert "inside-leeway" in kept and "long-gone" not in kept


def test_purge_command_respects_leeway(clean_db: Engine, tmp_path: Path) -> None:
    """`forseti purge-jti` keeps tokens that could still verify."""
    with make_session_factory(clean_db)() as db:
        db.add(OidcJti(jti="inside-leeway", exp=datetime.now(UTC) - timedelta(seconds=45)))
        db.commit()
        assert run_cli(["purge-jti"], build_test_settings(tmp_path)) == 0
        assert db.scalars(select(OidcJti.jti)).all() == ["inside-leeway"]


def test_conflicting_payload_still_rejected(clean_db: Engine) -> None:
    """A changed payload for the same tag and commit is a conflict."""
    changed = _payload()
    changed["generator"] = "forseti-report-action@9.9.9"
    with make_session_factory(clean_db)() as db:
        _ingest(db, _payload())
        with pytest.raises(OidcError, match="immutable_tag_conflict"):
            _ingest(db, changed)

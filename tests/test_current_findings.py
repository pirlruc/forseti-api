"""Review findings follow today's date on every endpoint, and facets stay open."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, update

from forseti.db import make_session_factory
from forseti.guardrails.importer import import_index_bytes
from forseti.guardrails.search import SearchFilters, compute_facets, get_guardrail_detail
from forseti.models import Deviation, Repo
from forseti.reports.ingest import ingest_report
from forseti.reports.queries import get_repo_by_name, get_report_diff, list_repo_reports
from tests.support import make_claims, make_deviation, make_payload


def test_diff_and_guardrail_detail_reevaluate_review(
    clean_db: Engine, synthetic_index_bytes: bytes
) -> None:
    """Stored review findings are stale; both endpoints recompute them."""
    now = datetime.now(UTC)
    payload = make_payload([make_deviation("PY-TEST-002", now.date() + timedelta(days=90))])
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, synthetic_index_bytes)
        for tag, sha in (("v1.0.0", "a" * 40), ("v1.1.0", "b" * 40)):
            ingest_report(
                db, claims=make_claims(tag=tag, sha=sha), payload=payload, raw_body=b"", now=now
            )
        db.execute(update(Deviation).values(review=now.date() - timedelta(days=1)))
        db.execute(update(Deviation).where(Deviation.report_id == 1).values(epic="OLD-1"))
        db.commit()
        diff = get_report_diff(db, target_id=2, against_id=1)
        detail = get_guardrail_detail(db, gid="PY-TEST-002")
    assert diff is not None and diff.changed[0].after.findings == ["review_expired"]
    assert diff.changed[0].before.findings == ["review_expired"]
    assert detail is not None
    assert detail.current_deviations[0].findings == ["review_expired"]


def test_facet_keeps_its_own_alternatives(clean_db: Engine, synthetic_index_bytes: bytes) -> None:
    """Selecting a pack narrows other facets but still lists the other packs."""
    with make_session_factory(clean_db)() as db:
        import_index_bytes(db, synthetic_index_bytes)
        packs = compute_facets(db, filters=SearchFilters(pack="python"))
        langs = compute_facets(db, filters=SearchFilters(language="python"))
    assert [b.value for b in packs.packs] == ["ci", "docker", "python"]
    assert [b.value for b in packs.languages] == ["python"]
    assert len(langs.languages) > 1 and [b.value for b in langs.packs] == ["python"]


def test_reused_repository_name_resolves_to_latest(clean_db: Engine) -> None:
    """When a name moved to a new repository ID, the active one answers."""
    now = datetime.now(UTC)
    with make_session_factory(clean_db)() as db:
        for repo_id, last in (("2", None), ("3", now), ("1", now - timedelta(days=400))):
            db.add(
                Repo(
                    github_repository_id=repo_id,
                    full_name="pirlruc/reused",
                    first_seen=now,
                    last_report_at=last,
                )
            )
            db.flush()
        db.commit()
        found = get_repo_by_name(db, "pirlruc/reused")
        assert found is not None and found.github_repository_id == "3"
        assert list_repo_reports(db, "pirlruc/reused") == []

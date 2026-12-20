"""Transactional report ingestion, replay protection, and pending-version resolution."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from forseti.catalog_lock import lock_catalog_shared
from forseti.models import Deviation, Guardrail, GuardrailVersion, Repo, Report, Threshold
from forseti.oidc.verifier import OidcClaims, OidcError, replay_cutoff
from forseti.reports.findings import (
    CatalogLookup,
    DeviationInput,
    GuardrailSnapshot,
    compute_findings,
    effective_findings,
    parse_deviation_entry,
    summarize_findings,
)


@dataclass(frozen=True)
class IngestOutcome:
    """Result returned by transactional report ingestion."""

    http_status: int
    report_id: int
    status: str
    findings_summary: dict[str, int]


def load_catalog_lookup(db: Session, version_id: int) -> CatalogLookup:
    """Load guardrails and thresholds for a single version_id into memory.

    Args:
        db: Active database session.
        version_id: GuardrailVersion primary key.

    Returns:
        CatalogLookup holding guardrails and threshold defaults.
    """
    rule_rows = db.scalars(select(Guardrail).where(Guardrail.version_id == version_id)).all()
    guardrails = {
        row.gid: GuardrailSnapshot(gid=row.gid, pack_dir=row.pack_dir, deprecated=row.deprecated)
        for row in rule_rows
    }
    thresh_rows = db.scalars(select(Threshold).where(Threshold.version_id == version_id)).all()
    thresholds: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for row in thresh_rows:
        thresholds[row.pack_dir, row.key][row.gid or ""] = row.default_value
    return CatalogLookup(guardrails=guardrails, thresholds=dict(thresholds))


def _consume_jti(db: Session, claims: OidcClaims) -> None:
    """Insert jti into oidc_jti or raise OidcError(token_replayed).

    Args:
        db: Active database session inside transaction.
        claims: Verified OIDC claims.

    Raises:
        OidcError: With code `token_replayed` when jti already exists.
    """
    inserted = db.execute(
        text(
            "INSERT INTO oidc_jti (jti, exp) VALUES (:jti, :exp) "
            "ON CONFLICT (jti) DO NOTHING RETURNING jti"
        ),
        {"jti": claims.jti, "exp": claims.exp},
    ).scalar()
    if inserted is None:
        raise OidcError("token_replayed")


def _upsert_repo(db: Session, claims: OidcClaims, now: datetime) -> Repo:
    """Insert or update the repository row keyed by github_repository_id.

    Args:
        db: Active database session.
        claims: Verified OIDC claims.
        now: Current UTC timestamp.

    Returns:
        Managed Repo ORM row.

    Raises:
        OidcError: When the repository row cannot be loaded after upsert.
    """
    stmt = (
        pg_insert(Repo)
        .values(
            github_repository_id=claims.repository_id,
            full_name=claims.repository,
            first_seen=now,
            last_report_at=now,
        )
        .on_conflict_do_update(
            index_elements=[Repo.github_repository_id],
            set_={"full_name": claims.repository, "last_report_at": now},
        )
        .returning(Repo.id)
    )
    repo_id = db.execute(stmt).scalar_one()
    repo = db.get(Repo, repo_id)
    if repo is None:
        raise OidcError("claim_mismatch", "Repository row missing after upsert.")
    return repo


def _purge_expired_jti_batch(db: Session, now: datetime) -> None:
    """Delete up to 50 oidc_jti rows whose tokens can no longer verify.

    Args:
        db: Active database session.
        now: Current UTC timestamp.
    """
    db.execute(
        text(
            "DELETE FROM oidc_jti WHERE jti IN "
            "(SELECT jti FROM oidc_jti WHERE exp < :cutoff LIMIT 50)"
        ),
        {"cutoff": replay_cutoff(now)},
    )


def _parse_deviations(payload: dict[str, object]) -> list[DeviationInput]:
    """Extract typed DeviationInput entries from a validated report payload.

    Args:
        payload: Validated JSON report dictionary.

    Returns:
        List of DeviationInput items.
    """
    raw_list = payload.get("deviations")
    if not isinstance(raw_list, list):
        return []
    result: list[DeviationInput] = []
    for item in raw_list:
        if isinstance(item, dict):
            typed_item: dict[str, object] = {str(k): v for k, v in item.items()}
            result.append(parse_deviation_entry(typed_item))
    return result


def _extract_guardrails_commit(payload: dict[str, object]) -> str | None:
    """Read optional guardrails.commit from a validated payload.

    Args:
        payload: Validated report payload dictionary.

    Returns:
        Commit SHA string when present, otherwise None.
    """
    guardrails_obj = payload.get("guardrails")
    if isinstance(guardrails_obj, dict):
        commit = guardrails_obj.get("commit")
        if isinstance(commit, str) and commit.strip():
            return commit.strip()
    return None


def _payload_digest(payload: dict[str, object]) -> str:
    """Hash a payload independently of key order and whitespace.

    Args:
        payload: Report payload dictionary.

    Returns:
        SHA-256 hex digest of the canonical JSON.
    """
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _existing_outcome(
    db: Session,
    existing: Report,
    payload_sha256: str,
    today: date,
) -> IngestOutcome:
    """Handle idempotent repeat (200) or conflicting tag payload (409).

    Args:
        db: Active database session.
        existing: Existing Report row for `(repo_id, tag, sha)`.
        payload_sha256: Canonical digest of the submitted payload.
        today: Current UTC date.

    Returns:
        IngestOutcome with HTTP 200 for identical payload.

    Raises:
        OidcError: With code `immutable_tag_conflict` when the payload differs.
    """
    # Reports stored before 0.2.0 hashed the raw body, so compare the payload as well.
    if payload_sha256 not in {existing.payload_sha256, _payload_digest(existing.payload)}:
        raise OidcError("immutable_tag_conflict")
    rows = db.scalars(select(Deviation).where(Deviation.report_id == existing.id)).all()
    summary = summarize_findings([effective_findings(r.findings, r.review, today) for r in rows])
    return IngestOutcome(
        http_status=200,
        report_id=existing.id,
        status=existing.status,
        findings_summary=summary,
    )


def _store_deviations(
    db: Session,
    *,
    report_id: int,
    payload: dict[str, object],
    catalog: CatalogLookup | None,
    today: date,
) -> dict[str, int]:
    """Persist deviation rows and return summarized finding counts.

    Args:
        db: Active database session.
        report_id: Parent Report primary key.
        payload: Validated report payload dict.
        catalog: Resolved version catalog or None.
        today: Current UTC date.

    Returns:
        Mapping of finding code to occurrence count.
    """
    all_findings: list[list[str]] = []
    for entry in _parse_deviations(payload):
        findings = compute_findings(entry, catalog, today)
        all_findings.append(findings)
        db.add(
            Deviation(
                report_id=report_id,
                gid=entry.gid,
                key=entry.key,
                org_default=entry.org_default,
                repo_value=entry.repo_value,
                why=entry.why,
                owner=entry.owner,
                epic=entry.epic,
                approved_by=entry.approved_by,
                review=entry.review,
                details=entry.details,
                findings=findings,
            )
        )
    return summarize_findings(all_findings)


@dataclass(frozen=True)
class _NewReportInput:
    """Bundled parameters for creating a new Report row."""

    repo_id: int
    claims: OidcClaims
    payload: dict[str, object]
    payload_sha256: str
    now: datetime
    today: date


def _create_new_report(db: Session, spec: _NewReportInput) -> IngestOutcome:
    """Create a new Report row plus its Deviation entries inside caller's transaction.

    Args:
        db: Active database session.
        spec: Bundled report creation inputs.

    Returns:
        IngestOutcome with status 201 or 202.
    """
    gr_commit = _extract_guardrails_commit(spec.payload)
    version = (
        db.scalar(select(GuardrailVersion).where(GuardrailVersion.commit_sha == gr_commit))
        if gr_commit is not None
        else None
    )
    catalog = load_catalog_lookup(db, version.id) if version is not None else None
    status = "accepted" if version is not None else "pending_version"
    report = Report(
        repo_id=spec.repo_id,
        tag=spec.claims.tag,
        sha=spec.claims.sha,
        ref=spec.claims.ref,
        workflow_ref=spec.claims.job_workflow_ref,
        run_id=spec.claims.run_id,
        run_attempt=spec.claims.run_attempt,
        guardrails_commit=gr_commit,
        guardrails_version_id=version.id if version is not None else None,
        payload_sha256=spec.payload_sha256,
        payload=spec.payload,
        received_at=spec.now,
        status=status,
    )
    db.add(report)
    db.flush()
    summary = _store_deviations(
        db, report_id=report.id, payload=spec.payload, catalog=catalog, today=spec.today
    )
    return IngestOutcome(
        http_status=201 if status == "accepted" else 202,
        report_id=report.id,
        status=status,
        findings_summary=summary,
    )


def ingest_report(
    db: Session,
    *,
    claims: OidcClaims,
    payload: dict[str, object],
    raw_body: bytes,
    now: datetime,
) -> IngestOutcome:
    """Persist an OIDC-authenticated tag report inside a single DB transaction.

    Args:
        db: Active database session.
        claims: Verified OIDC claims.
        payload: Schema-validated JSON payload dictionary.
        raw_body: Raw request body bytes for idempotency hashing.
        now: Current UTC timestamp.

    Returns:
        IngestOutcome with status 200, 201, or 202.

    Raises:
        OidcError: On replayed jti (401) or immutable tag conflict (409).
        IntegrityError: When concurrent report insertion fails outside conflict handling.
    """
    _ = raw_body
    payload_sha256 = _payload_digest(payload)
    try:
        lock_catalog_shared(db)
        _consume_jti(db, claims)
        _purge_expired_jti_batch(db, now)
        repo = _upsert_repo(db, claims, now)
        existing = db.scalar(
            select(Report).where(
                Report.repo_id == repo.id,
                Report.tag == claims.tag,
                Report.sha == claims.sha,
            )
        )
        if existing is not None:
            outcome = _existing_outcome(db, existing, payload_sha256, now.date())
        else:
            try:
                with db.begin_nested():
                    outcome = _create_new_report(
                        db,
                        _NewReportInput(
                            repo_id=repo.id,
                            claims=claims,
                            payload=payload,
                            payload_sha256=payload_sha256,
                            now=now,
                            today=now.date(),
                        ),
                    )
            except IntegrityError:
                existing = db.scalar(
                    select(Report).where(
                        Report.repo_id == repo.id,
                        Report.tag == claims.tag,
                        Report.sha == claims.sha,
                    )
                )
                if existing is None:
                    raise
                outcome = _existing_outcome(db, existing, payload_sha256, now.date())
        db.commit()
        return outcome
    except OidcError:
        db.rollback()
        raise


def recompute_pending_reports(
    db: Session,
    *,
    version_id: int,
    commit_sha: str,
    today: date,
) -> int:
    """Resolve pending_version reports matching commit_sha inside caller's transaction.

    Args:
        db: Active database session (caller owns commit/rollback).
        version_id: Newly imported GuardrailVersion primary key.
        commit_sha: Guardrails git commit SHA of the imported version.
        today: Reference UTC date for review findings.

    Returns:
        Number of reports promoted from pending_version to accepted.
    """
    pending = db.scalars(
        select(Report).where(
            Report.status == "pending_version",
            Report.guardrails_commit == commit_sha,
        )
    ).all()
    if not pending:
        return 0
    catalog = load_catalog_lookup(db, version_id)
    for report in pending:
        report.guardrails_version_id = version_id
        report.status = "accepted"
        rows = db.scalars(select(Deviation).where(Deviation.report_id == report.id)).all()
        for row in rows:
            entry = DeviationInput(
                gid=row.gid,
                key=row.key,
                org_default=row.org_default,
                repo_value=row.repo_value,
                why=row.why,
                owner=row.owner,
                epic=row.epic,
                approved_by=row.approved_by,
                review=row.review,
                details=row.details,
            )
            row.findings = compute_findings(entry, catalog, today)
    db.flush()
    return len(pending)

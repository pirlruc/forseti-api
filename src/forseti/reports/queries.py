"""Read queries for repositories, report history, report details, diffs, and deviations."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, literal, select
from sqlalchemy.orm import Session

from forseti.jsonutil import decode_cursor_object
from forseti.models import CurrentDeviationView, Deviation, Repo, Report
from forseti.reports.diff import (
    DeviationFields,
    DeviationSummary,
    ReportDiffResponse,
    compute_diff,
    deviation_fields_from_row,
    to_summary,
)


class RepoSummary(BaseModel):
    """Repository overview with latest tag, deviation count, and findings count."""

    id: int
    github_repository_id: str
    full_name: str
    first_seen: str
    last_report_at: str | None
    latest_report_id: int | None
    latest_tag: str | None
    latest_status: str | None
    deviation_count: int
    findings_count: int


class ReportListItem(BaseModel):
    """Summary of one tag report in repository history."""

    id: int
    repo_full_name: str
    tag: str
    sha: str
    ref: str
    workflow_ref: str
    run_id: str
    run_attempt: str
    guardrails_commit: str | None
    status: str
    received_at: str
    deviation_count: int
    findings_count: int


class ReportDetail(BaseModel):
    """Full tag report metadata with all deviations and findings."""

    id: int
    repo_full_name: str
    tag: str
    sha: str
    ref: str
    workflow_ref: str
    run_id: str
    run_attempt: str
    guardrails_commit: str | None
    status: str
    received_at: str
    deviations: list[DeviationSummary]


class CurrentDeviationItem(DeviationFields):
    """Single row returned by GET /api/v1/deviations."""

    id: int
    report_id: int
    repo_full_name: str
    report_tag: str
    report_received_at: str
    report_status: str


class DeviationsPage(BaseModel):
    """Cursor-paginated list of current deviations."""

    items: list[CurrentDeviationItem]
    next_cursor: str | None


def encode_id_cursor(last_id: int) -> str:
    """Encode an integer row ID into an opaque URL-safe cursor.

    Args:
        last_id: Last returned row primary key.

    Returns:
        Base64 URL-safe cursor string.
    """
    raw = json.dumps({"id": last_id}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_id_cursor(cursor: str) -> int:
    """Decode an opaque cursor into an integer ID.

    Args:
        cursor: Base64 URL-safe cursor string.

    Returns:
        Decoded integer ID.

    Raises:
        ValueError: When cursor is malformed.
    """
    parsed = decode_cursor_object(cursor)
    id_val = parsed.get("id")
    if not isinstance(id_val, int):
        raise ValueError("invalid_cursor")
    return id_val


def _repo_summary_from_row(db: Session, repo: Repo) -> RepoSummary:
    """Build RepoSummary by inspecting the repository's latest report.

    Args:
        db: Active database session.
        repo: Persisted Repo row.

    Returns:
        Populated RepoSummary DTO.
    """
    latest = db.scalar(
        select(Report)
        .where(Report.repo_id == repo.id)
        .order_by(Report.received_at.desc(), Report.id.desc())
        .limit(1)
    )
    dev_count = 0
    finding_count = 0
    if latest is not None:
        devs = db.scalars(select(Deviation).where(Deviation.report_id == latest.id)).all()
        dev_count = len(devs)
        finding_count = sum(len(d.findings) for d in devs)
    return RepoSummary(
        id=repo.id,
        github_repository_id=repo.github_repository_id,
        full_name=repo.full_name,
        first_seen=repo.first_seen.isoformat(),
        last_report_at=repo.last_report_at.isoformat() if repo.last_report_at else None,
        latest_report_id=latest.id if latest is not None else None,
        latest_tag=latest.tag if latest is not None else None,
        latest_status=latest.status if latest is not None else None,
        deviation_count=dev_count,
        findings_count=finding_count,
    )


def list_repos(db: Session) -> list[RepoSummary]:
    """List all tracked repositories ordered alphabetically by full_name.

    Args:
        db: Active database session.

    Returns:
        List of RepoSummary items.
    """
    repos = db.scalars(select(Repo).order_by(Repo.full_name.asc())).all()
    return [_repo_summary_from_row(db, repo) for repo in repos]


def get_repo_by_name(db: Session, full_name: str) -> RepoSummary | None:
    """Fetch a single repository summary by owner/name.

    Args:
        db: Active database session.
        full_name: Repository full name (`owner/name`).

    Returns:
        RepoSummary when found, otherwise None.
    """
    repo = db.scalar(select(Repo).where(Repo.full_name == full_name))
    return _repo_summary_from_row(db, repo) if repo is not None else None


def list_repo_reports(db: Session, full_name: str) -> list[ReportListItem] | None:
    """List tag reports for a repository newest first.

    Args:
        db: Active database session.
        full_name: Repository full name (`owner/name`).

    Returns:
        List of ReportListItem, or None when repository does not exist.
    """
    repo = db.scalar(select(Repo).where(Repo.full_name == full_name))
    if repo is None:
        return None
    reports = db.scalars(
        select(Report)
        .where(Report.repo_id == repo.id)
        .order_by(Report.received_at.desc(), Report.id.desc())
    ).all()
    items: list[ReportListItem] = []
    for report in reports:
        devs = db.scalars(select(Deviation).where(Deviation.report_id == report.id)).all()
        items.append(
            ReportListItem(
                id=report.id,
                repo_full_name=repo.full_name,
                tag=report.tag,
                sha=report.sha,
                ref=report.ref,
                workflow_ref=report.workflow_ref,
                run_id=report.run_id,
                run_attempt=report.run_attempt,
                guardrails_commit=report.guardrails_commit,
                status=report.status,
                received_at=report.received_at.isoformat(),
                deviation_count=len(devs),
                findings_count=sum(len(d.findings) for d in devs),
            )
        )
    return items


def get_report_detail(db: Session, report_id: int) -> ReportDetail | None:
    """Fetch a single report and all of its deviations.

    Args:
        db: Active database session.
        report_id: Report primary key.

    Returns:
        ReportDetail or None when missing.
    """
    report = db.get(Report, report_id)
    if report is None:
        return None
    repo = db.get(Repo, report.repo_id)
    if repo is None:
        return None
    devs = db.scalars(
        select(Deviation).where(Deviation.report_id == report.id).order_by(Deviation.id.asc())
    ).all()
    return ReportDetail(
        id=report.id,
        repo_full_name=repo.full_name,
        tag=report.tag,
        sha=report.sha,
        ref=report.ref,
        workflow_ref=report.workflow_ref,
        run_id=report.run_id,
        run_attempt=report.run_attempt,
        guardrails_commit=report.guardrails_commit,
        status=report.status,
        received_at=report.received_at.isoformat(),
        deviations=[to_summary(d) for d in devs],
    )


def get_report_diff(
    db: Session,
    *,
    target_id: int,
    against_id: int,
) -> ReportDiffResponse | None:
    """Compute the deviation diff between two reports.

    Args:
        db: Active database session.
        target_id: Newer or target report ID.
        against_id: Baseline report ID to compare against.

    Returns:
        ReportDiffResponse or None when either report does not exist.
    """
    target = db.get(Report, target_id)
    base = db.get(Report, against_id)
    if target is None or base is None:
        return None
    base_rows = db.scalars(select(Deviation).where(Deviation.report_id == base.id)).all()
    target_rows = db.scalars(select(Deviation).where(Deviation.report_id == target.id)).all()
    added, removed, changed = compute_diff(list(base_rows), list(target_rows))
    return ReportDiffResponse(
        base_report_id=base.id,
        base_tag=base.tag,
        target_report_id=target.id,
        target_tag=target.tag,
        added=added,
        removed=removed,
        changed=changed,
    )


@dataclass(frozen=True)
class DeviationFilter:
    """Filter parameters for querying current deviations."""

    gid: str | None = None
    repo: str | None = None
    finding: str | None = None
    review_before: date | None = None
    after_id: int | None = None


def _deviation_predicates(flt: DeviationFilter) -> list[ColumnElement[bool]]:
    """Build optional WHERE predicates for a current_deviations query.

    Args:
        flt: Deviation filter parameters.

    Returns:
        List of SQLAlchemy boolean column expressions.
    """
    view = CurrentDeviationView
    preds: list[ColumnElement[bool]] = []
    if flt.gid:
        preds.append(view.gid == flt.gid)
    if flt.repo:
        preds.append(view.repo_full_name == flt.repo)
    if flt.finding:
        preds.append(literal(flt.finding) == func.any(view.findings))
    if flt.review_before is not None:
        preds.append(view.review <= flt.review_before)
    if flt.after_id is not None:
        preds.append(view.id > flt.after_id)
    return preds


def query_current_deviations(
    db: Session,
    flt: DeviationFilter | None = None,
    *,
    limit: int = 50,
) -> DeviationsPage:
    """Query the current_deviations SQL view with filters and cursor pagination.

    Args:
        db: Active database session.
        flt: Optional deviation filter parameters.
        limit: Maximum page size (1..200).

    Returns:
        DeviationsPage with items and optional next_cursor.
    """
    preds = _deviation_predicates(flt or DeviationFilter())
    rows = db.scalars(
        select(CurrentDeviationView)
        .where(*preds)
        .order_by(CurrentDeviationView.id.asc())
        .limit(limit + 1)
    ).all()
    has_more = len(rows) > limit
    items = [
        CurrentDeviationItem.model_validate({
            "id": row.id,
            "report_id": row.report_id,
            "repo_full_name": row.repo_full_name,
            "report_tag": row.report_tag,
            "report_received_at": row.report_received_at.isoformat(),
            "report_status": row.report_status,
            **deviation_fields_from_row(row),
        })
        for row in rows[:limit]
    ]
    next_cursor = encode_id_cursor(items[-1].id) if has_more and items else None
    return DeviationsPage(items=items, next_cursor=next_cursor)

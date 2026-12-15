"""Read queries for repositories, report history, report details, diffs, and deviations."""

from __future__ import annotations

import base64
import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import ColumnElement, func, literal, select
from sqlalchemy.orm import Session

from forseti.jsonutil import decode_cursor_object
from forseti.models import CurrentDeviationView, Deviation, GuardrailVersion, Repo, Report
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
    guardrails_version_tag: str | None = None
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
    guardrails_version_tag: str | None = None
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

    total: int = 0
    items: list[CurrentDeviationItem]
    next_cursor: str | None


def _utc_today() -> date:
    """Return the current UTC calendar date.

    Returns:
        Current UTC date.
    """
    return datetime.now(UTC).date()


def _effective_findings(
    stored_findings: Sequence[str],
    review_date: date,
    today: date,
) -> list[str]:
    """Re-evaluate time-dependent review findings against today's UTC date.

    Args:
        stored_findings: Findings stored at ingest time.
        review_date: Deviation review deadline date.
        today: Current UTC date.

    Returns:
        Effective finding codes for today.
    """
    out = [f for f in stored_findings if f not in {"review_expired", "review_due_30d"}]
    if review_date < today:
        out.append("review_expired")
    elif (review_date - today).days <= 30:
        out.append("review_due_30d")
    return out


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


def _build_repo_summary(
    repo: Repo,
    latest: Report | None,
    devs: Sequence[Deviation],
    today: date,
) -> RepoSummary:
    """Build RepoSummary from preloaded latest report and deviations.

    Args:
        repo: Persisted Repo row.
        latest: Latest Report row for the repository, if any.
        devs: Deviations belonging to the latest report.
        today: Current UTC date.

    Returns:
        Populated RepoSummary DTO.
    """
    finding_count = sum(len(_effective_findings(d.findings, d.review, today)) for d in devs)
    return RepoSummary(
        id=repo.id,
        github_repository_id=repo.github_repository_id,
        full_name=repo.full_name,
        first_seen=repo.first_seen.isoformat(),
        last_report_at=repo.last_report_at.isoformat() if repo.last_report_at else None,
        latest_report_id=latest.id if latest is not None else None,
        latest_tag=latest.tag if latest is not None else None,
        latest_status=latest.status if latest is not None else None,
        deviation_count=len(devs),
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
    if not repos:
        return []
    latest_rows = db.scalars(
        select(Report)
        .prefix_with("DISTINCT ON (reports.repo_id)")
        .order_by(Report.repo_id.asc(), Report.received_at.desc(), Report.id.desc())
    ).all()
    latest_by_repo = {r.repo_id: r for r in latest_rows}
    report_ids = [r.id for r in latest_rows]
    devs_by_report: dict[int, list[Deviation]] = defaultdict(list)
    if report_ids:
        for dev in db.scalars(select(Deviation).where(Deviation.report_id.in_(report_ids))).all():
            devs_by_report[dev.report_id].append(dev)
    today = _utc_today()
    return [
        _build_repo_summary(
            repo,
            latest_by_repo.get(repo.id),
            devs_by_report.get(latest_by_repo[repo.id].id, []) if repo.id in latest_by_repo else [],
            today,
        )
        for repo in repos
    ]


def get_repo_by_name(db: Session, full_name: str) -> RepoSummary | None:
    """Fetch a single repository summary by owner/name.

    Args:
        db: Active database session.
        full_name: Repository full name (`owner/name`).

    Returns:
        RepoSummary when found, otherwise None.
    """
    repo = db.scalar(select(Repo).where(Repo.full_name == full_name))
    if repo is None:
        return None
    latest = db.scalar(
        select(Report)
        .where(Report.repo_id == repo.id)
        .order_by(Report.received_at.desc(), Report.id.desc())
        .limit(1)
    )
    devs = (
        db.scalars(select(Deviation).where(Deviation.report_id == latest.id)).all()
        if latest is not None
        else []
    )
    return _build_repo_summary(repo, latest, devs, _utc_today())


def _load_version_tags(db: Session, reports: Sequence[Report]) -> dict[int, str]:
    """Batch-load GuardrailVersion tags referenced by a list of reports.

    Args:
        db: Active database session.
        reports: Report ORM rows.

    Returns:
        Mapping from version_id to tag string.
    """
    version_ids = {r.guardrails_version_id for r in reports if r.guardrails_version_id is not None}
    if not version_ids:
        return {}
    rows = db.scalars(select(GuardrailVersion).where(GuardrailVersion.id.in_(version_ids))).all()
    return {ver.id: ver.tag for ver in rows}


def _to_report_list_item(
    repo_full_name: str,
    report: Report,
    devs: Sequence[Deviation],
    version_tags: dict[int, str],
    today: date,
) -> ReportListItem:
    """Build a ReportListItem DTO from a report and its preloaded deviations.

    Args:
        repo_full_name: Repository full name.
        report: Report ORM row.
        devs: Deviations belonging to the report.
        version_tags: Preloaded GuardrailVersion id-to-tag map.
        today: Current UTC date.

    Returns:
        Populated ReportListItem DTO.
    """
    ver_id = report.guardrails_version_id
    return ReportListItem(
        id=report.id,
        repo_full_name=repo_full_name,
        tag=report.tag,
        sha=report.sha,
        ref=report.ref,
        workflow_ref=report.workflow_ref,
        run_id=report.run_id,
        run_attempt=report.run_attempt,
        guardrails_commit=report.guardrails_commit,
        guardrails_version_tag=version_tags.get(ver_id) if ver_id is not None else None,
        status=report.status,
        received_at=report.received_at.isoformat(),
        deviation_count=len(devs),
        findings_count=sum(len(_effective_findings(d.findings, d.review, today)) for d in devs),
    )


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
    if not reports:
        return []
    report_ids = [r.id for r in reports]
    version_tags = _load_version_tags(db, reports)
    devs_by_report: dict[int, list[Deviation]] = defaultdict(list)
    for dev in db.scalars(select(Deviation).where(Deviation.report_id.in_(report_ids))).all():
        devs_by_report[dev.report_id].append(dev)
    today = _utc_today()
    return [
        _to_report_list_item(
            repo.full_name,
            report,
            devs_by_report.get(report.id, []),
            version_tags,
            today,
        )
        for report in reports
    ]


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
    version_tag: str | None = None
    if report.guardrails_version_id is not None:
        ver = db.get(GuardrailVersion, report.guardrails_version_id)
        version_tag = ver.tag if ver is not None else None
    today = _utc_today()
    summaries: list[DeviationSummary] = []
    for dev in devs:
        summary = to_summary(dev)
        summaries.append(
            summary.model_copy(
                update={"findings": _effective_findings(summary.findings, dev.review, today)}
            )
        )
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
        guardrails_version_tag=version_tag,
        status=report.status,
        received_at=report.received_at.isoformat(),
        deviations=summaries,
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
    if target is None or base is None or target.repo_id != base.repo_id:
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


class DeviationFilter(BaseModel):
    """Filter parameters for querying current deviations."""

    model_config = ConfigDict(frozen=True)

    gid: str | None = None
    repo: str | None = None
    finding: str | None = None
    review_before: date | None = None
    review_after: date | None = None
    sort: Literal["id_asc", "review_asc", "review_desc"] = "id_asc"
    after_id: int | None = None


def _finding_predicate(finding: str, today: date) -> ColumnElement[bool]:
    """Build SQL predicate for a deviation finding filter.

    Args:
        finding: Finding code string.
        today: Current UTC date.

    Returns:
        SQLAlchemy boolean predicate.
    """
    view = CurrentDeviationView
    if finding == "review_expired":
        return view.review < today
    if finding == "review_due_30d":
        return (view.review >= today) & (view.review <= today + timedelta(days=30))
    return literal(finding) == func.any(view.findings)


def _deviation_predicates(
    flt: DeviationFilter,
    today: date,
    *,
    include_cursor: bool = True,
) -> list[ColumnElement[bool]]:
    """Build optional WHERE predicates for a current_deviations query.

    Args:
        flt: Deviation filter parameters.
        today: Current UTC date for dynamic review findings.
        include_cursor: Whether to include keyset cursor predicate.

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
        preds.append(_finding_predicate(flt.finding, today))
    if flt.review_before is not None:
        preds.append(view.review <= flt.review_before)
    if flt.review_after is not None:
        preds.append(view.review >= flt.review_after)
    if include_cursor and flt.after_id is not None:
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
        DeviationsPage with items, total count, and optional next_cursor.
    """
    active = flt or DeviationFilter()
    today = _utc_today()
    base_preds = _deviation_predicates(active, today, include_cursor=False)
    total = int(db.scalar(select(func.count(CurrentDeviationView.id)).where(*base_preds)) or 0)
    preds = _deviation_predicates(active, today, include_cursor=True)
    order_cols = (
        (CurrentDeviationView.review.asc(), CurrentDeviationView.id.asc())
        if active.sort == "review_asc"
        else (CurrentDeviationView.review.desc(), CurrentDeviationView.id.asc())
        if active.sort == "review_desc"
        else (CurrentDeviationView.id.asc(),)
    )
    rows = db.scalars(
        select(CurrentDeviationView).where(*preds).order_by(*order_cols).limit(limit + 1)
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
            "findings": _effective_findings(row.findings, row.review, today),
        })
        for row in rows[:limit]
    ]
    next_cursor = encode_id_cursor(items[-1].id) if has_more and items else None
    return DeviationsPage(total=total, items=items, next_cursor=next_cursor)

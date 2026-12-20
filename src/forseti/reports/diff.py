"""Deviation diff computation between two reports of the same repository."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel

from forseti.models import CurrentDeviationView, Deviation
from forseti.reports.findings import effective_findings


class DeviationCore(BaseModel):
    """Core deviation fields shared between report summaries and guardrail refs."""

    key: str | None
    org_default: str | None
    repo_value: str | None
    why: str
    owner: str
    epic: str
    review: str
    findings: list[str]


class DeviationFields(DeviationCore):
    """Shared deviation attributes across report summaries and dashboard items."""

    gid: str
    approved_by: str | None
    details: str | None


class DeviationSummary(DeviationFields):
    """Serialized deviation item used in report detail and diffs."""

    id: int


class DeviationChange(BaseModel):
    """Represents a deviation present in both reports whose attributes changed."""

    gid: str
    key: str | None
    before: DeviationSummary
    after: DeviationSummary
    changed_fields: list[str]


class ReportDiffResponse(BaseModel):
    """Deviation diff between base (`against`) and target report."""

    base_report_id: int
    base_tag: str
    target_report_id: int
    target_tag: str
    added: list[DeviationSummary]
    removed: list[DeviationSummary]
    changed: list[DeviationChange]


def deviation_core_from_row(
    row: Deviation | CurrentDeviationView, today: date
) -> dict[str, object]:
    """Extract core deviation keyword values from a row or view.

    Args:
        row: Deviation ORM row or CurrentDeviationView projection.
        today: UTC date used for the review findings.

    Returns:
        Dictionary of core field values.
    """
    return {
        "key": row.key,
        "org_default": row.org_default,
        "repo_value": row.repo_value,
        "why": row.why,
        "owner": row.owner,
        "epic": row.epic,
        "review": row.review.isoformat(),
        "findings": effective_findings(row.findings, row.review, today),
    }


def deviation_fields_from_row(
    row: Deviation | CurrentDeviationView,
    today: date,
) -> dict[str, object]:
    """Extract shared DeviationFields keyword values from a row or view.

    Args:
        row: Deviation ORM row or CurrentDeviationView projection.
        today: UTC date used for the review findings.

    Returns:
        Dictionary of shared field values.
    """
    return {
        **deviation_core_from_row(row, today),
        "gid": row.gid,
        "approved_by": row.approved_by,
        "details": row.details,
    }


def to_summary(row: Deviation, today: date) -> DeviationSummary:
    """Convert a Deviation ORM row into a DeviationSummary DTO.

    Args:
        row: Persisted Deviation row.
        today: UTC date used for the review findings.

    Returns:
        DeviationSummary Pydantic model.
    """
    return DeviationSummary.model_validate({
        "id": row.id,
        **deviation_fields_from_row(row, today),
    })


def _index_deviations(
    rows: list[Deviation],
    today: date,
) -> dict[tuple[str, str, int], DeviationSummary]:
    """Index deviations by `(gid, key_or_empty, occurrence)` without dropping duplicates.

    Args:
        rows: Deviation ORM rows from a report.
        today: UTC date used for the review findings.

    Returns:
        Mapping from unique identity key to DeviationSummary.
    """
    counts: dict[tuple[str, str], int] = {}
    indexed: dict[tuple[str, str, int], DeviationSummary] = {}
    for row in sorted(rows, key=lambda r: (r.gid, r.key or "", r.id)):
        summary = to_summary(row, today)
        base_key = (summary.gid, summary.key or "")
        occ = counts.get(base_key, 0)
        counts[base_key] = occ + 1
        indexed[(base_key[0], base_key[1], occ)] = summary
    return indexed


def _changed_fields(before: DeviationSummary, after: DeviationSummary) -> list[str]:
    """Compare significant fields between two summaries.

    Args:
        before: Earlier report deviation summary.
        after: Later report deviation summary.

    Returns:
        List of field names whose values changed.
    """
    pairs: tuple[tuple[str, object, object], ...] = (
        ("org_default", before.org_default, after.org_default),
        ("repo_value", before.repo_value, after.repo_value),
        ("why", before.why, after.why),
        ("owner", before.owner, after.owner),
        ("epic", before.epic, after.epic),
        ("approved_by", before.approved_by, after.approved_by),
        ("review", before.review, after.review),
        ("details", before.details, after.details),
        ("findings", before.findings, after.findings),
    )
    return [name for name, left, right in pairs if left != right]


def _find_changes(
    base_map: dict[tuple[str, str, int], DeviationSummary],
    target_map: dict[tuple[str, str, int], DeviationSummary],
) -> list[DeviationChange]:
    """Identify deviations present in both reports with modified attributes.

    Args:
        base_map: Keyed deviations from baseline report.
        target_map: Keyed deviations from target report.

    Returns:
        List of DeviationChange entries.
    """
    changed: list[DeviationChange] = []
    for key in sorted(base_map.keys() & target_map.keys()):
        before = base_map[key]
        after = target_map[key]
        fields = _changed_fields(before, after)
        if fields:
            changed.append(
                DeviationChange(
                    gid=after.gid,
                    key=after.key,
                    before=before,
                    after=after,
                    changed_fields=fields,
                )
            )
    return changed


def compute_diff(
    base_rows: list[Deviation],
    target_rows: list[Deviation],
    today: date,
) -> tuple[list[DeviationSummary], list[DeviationSummary], list[DeviationChange]]:
    """Compute added, removed, and changed deviations between two reports.

    Args:
        base_rows: Deviations from the baseline (`against`) report.
        target_rows: Deviations from the target report.
        today: UTC date used for the review findings.

    Returns:
        Tuple `(added, removed, changed)`.
    """
    base_map = _index_deviations(base_rows, today)
    target_map = _index_deviations(target_rows, today)
    added = [target_map[k] for k in sorted(target_map.keys() - base_map.keys())]
    removed = [base_map[k] for k in sorted(base_map.keys() - target_map.keys())]
    return added, removed, _find_changes(base_map, target_map)

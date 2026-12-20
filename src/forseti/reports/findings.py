"""Pure deviation findings calculation and summary helpers."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

DUE_SOON_DAYS = 30
_REVIEW_CODES = frozenset({"review_expired", "review_due_30d"})


@dataclass(frozen=True)
class GuardrailSnapshot:
    """Minimal catalog metadata for a guardrail within one version."""

    gid: str
    pack_dir: str
    deprecated: bool


@dataclass(frozen=True)
class CatalogLookup:
    """In-memory lookup tables for a resolved guardrail version."""

    guardrails: dict[str, GuardrailSnapshot]
    thresholds: dict[tuple[str, str], dict[str, str]] = field(default_factory=dict)

    def expected_default(self, rule: GuardrailSnapshot, key: str) -> str | None:
        """Find the default a guardrail sets for a threshold key.

        The guardrail's own value wins. When it sets none, a value shared by the whole
        pack still applies, but guardrails that disagree give no answer.

        Args:
            rule: Guardrail being deviated from.
            key: Threshold key.

        Returns:
            Serialized default, or None when no single value applies.
        """
        by_gid = self.thresholds.get((rule.pack_dir, key), {})
        if rule.gid in by_gid:
            return by_gid[rule.gid]
        shared = set(by_gid.values())
        return shared.pop() if len(shared) == 1 else None


@dataclass(frozen=True)
class DeviationInput:
    """Normalized deviation entry parsed from a v1 report payload."""

    gid: str
    key: str | None
    org_default: str | None
    repo_value: str | None
    why: str
    owner: str
    epic: str
    approved_by: str | None
    review: date
    details: str | None


def serialize_threshold_value(value: object) -> str | None:
    """Serialize a scalar or list threshold value into a canonical string.

    Args:
        value: Raw JSON value (string, int, float, bool, list, or None).

    Returns:
        Canonical string representation, or None when value is None.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, str):
        return value.strip()
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def parse_deviation_entry(raw: dict[str, object]) -> DeviationInput:
    """Convert a validated JSON deviation object into a typed DeviationInput.

    Args:
        raw: Validated deviation dictionary from payload v1.

    Returns:
        Typed DeviationInput dataclass.
    """
    review_str = str(raw["review"])
    approved = raw.get("approved_by")
    details = raw.get("details")
    key = raw.get("key")
    return DeviationInput(
        gid=str(raw["id"]),
        key=str(key) if isinstance(key, str) else None,
        org_default=serialize_threshold_value(raw.get("org_default")),
        repo_value=serialize_threshold_value(raw.get("repo_value")),
        why=str(raw["why"]),
        owner=str(raw["owner"]),
        epic=str(raw["epic"]),
        approved_by=str(approved) if isinstance(approved, str) else None,
        review=date.fromisoformat(review_str),
        details=str(details) if isinstance(details, str) else None,
    )


def _catalog_findings(entry: DeviationInput, catalog: CatalogLookup) -> list[str]:
    """Evaluate catalog-dependent findings against a resolved version.

    Args:
        entry: Normalized deviation entry.
        catalog: Resolved version catalog.

    Returns:
        List of catalog-specific finding tokens.
    """
    rule = catalog.guardrails.get(entry.gid)
    if rule is None:
        return ["unknown_id"]
    found: list[str] = []
    if rule.deprecated:
        found.append("deprecated_id")
    if entry.key is not None and entry.org_default is not None:
        expected = catalog.expected_default(rule, entry.key)
        if expected is not None and expected != entry.org_default:
            found.append("threshold_mismatch")
    return found


def review_findings(review: date, today: date) -> list[str]:
    """Evaluate the review deadline against a date.

    Args:
        review: Deviation review deadline.
        today: Reference UTC date.

    Returns:
        At most one review finding code.
    """
    if review < today:
        return ["review_expired"]
    if review <= today + timedelta(days=DUE_SOON_DAYS):
        return ["review_due_30d"]
    return []


def effective_findings(stored: Sequence[str], review: date, today: date) -> list[str]:
    """Replace stored review findings with their value for today.

    Args:
        stored: Findings saved at ingest time.
        review: Deviation review deadline.
        today: Current UTC date.

    Returns:
        Sorted finding codes for today.
    """
    kept = {code for code in stored if code not in _REVIEW_CODES}
    return sorted(kept.union(review_findings(review, today)))


def compute_findings(
    entry: DeviationInput,
    catalog: CatalogLookup | None,
    today: date,
) -> list[str]:
    """Compute sorted finding codes for one deviation entry.

    Args:
        entry: Parsed deviation record.
        catalog: Resolved version catalog, or None when version is pending.
        today: Reference UTC date for review-window checks.

    Returns:
        Sorted list of unique finding codes.
    """
    findings = review_findings(entry.review, today)
    if not entry.epic.strip():
        findings.append("missing_epic")
    if catalog is not None:
        findings.extend(_catalog_findings(entry, catalog))
    return sorted(set(findings))


def summarize_findings(all_findings: list[list[str]]) -> dict[str, int]:
    """Count occurrences of each finding code across a report's deviations.

    Args:
        all_findings: List of finding lists, one per deviation.

    Returns:
        Sorted dictionary mapping finding code to count.
    """
    counts: dict[str, int] = {}
    for items in all_findings:
        for code in items:
            counts[code] = counts.get(code, 0) + 1
    return dict(sorted(counts.items()))

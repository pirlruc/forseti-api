# Vendored from pirlruc/commondevops@v6.19.0 (1a22d46de18ac1d0d427c708d455329da387fada).
"""Citation and review-window checks for suppression markers.

Validates that every added suppression marker cites an unexpired, approved
entry in ``docs/guardrail-deviations.yml`` within ``lint_exception_max_days``.
"""

from __future__ import annotations

import datetime as dt

from suppression_markers import marker_labels
from suppression_patterns import _DEVIATION_CITE, _EXCEPT_ONLY, _PASS_LINE

# Exact repo-relative paths. A file with the same basename elsewhere is scanned.
_DEFAULT_EXEMPT = {
    "scripts/check_suppressions.py",
    "scripts/test_check_suppressions.py",
}


def _review_problem(entry: dict[str, str], today: dt.date, max_days: int) -> str | None:
    """Return a validation error for a deviation entry's review metadata.

    Args:
        entry: Parsed deviation dictionary.
        today: Reference UTC/local date for window validation.
        max_days: Maximum allowed days ahead for ``review``.

    Returns:
        Error reason string, or None when the entry is valid.
    """
    if "epic" not in entry or "approved_by" not in entry:
        return "needs epic and approved_by"
    try:
        review_date = dt.date.fromisoformat(entry.get("review", ""))
    except ValueError:
        return "needs a review date"
    if review_date < today:
        return "review date is past"
    if (review_date - today).days > max_days:
        return f"review date is more than {max_days} days away"
    return None


def _citation_problem(
    path: str,
    line: str,
    by_id: dict[str, dict[str, str]],
    today: dt.date,
    max_days: int,
) -> str | None:
    """Validate deviation citation on one added line if it carries a marker.

    Args:
        path: Repo-relative file path.
        line: Added source line text.
        by_id: Deviation entries indexed by id.
        today: Reference date for review window checks.
        max_days: Maximum allowed review horizon in days.

    Returns:
        Formatted error message, or None when the line is compliant.
    """
    labels = marker_labels(path, line)
    if not labels:
        return None
    cited = _DEVIATION_CITE.search(line)
    if cited is None:
        return f"{path}: suppression has no deviation citation ({labels[0]})"
    entry = by_id.get(cited.group(1))
    if entry is None:
        return f"{path}: {cited.group(1)} is not in docs/guardrail-deviations.yml"
    reason = _review_problem(entry, today, max_days)
    return f"{path}: {cited.group(1)} {reason}" if reason else None


def suppression_problems(
    added: list[tuple[str, str]],
    deviations: list[dict[str, str]],
    *,
    today: dt.date,
    max_days: int,
    exempt: set[str] | None = None,
) -> list[str]:
    """Return problems for markers that lack a valid deviation citation.

    Args:
        added: Added ``(path, line)`` pairs from the diff.
        deviations: Parsed deviation entries from ``docs/guardrail-deviations.yml``.
        today: Reference date for review window checks.
        max_days: Maximum allowed review horizon in days.
        exempt: Optional override set of exempt repo-relative paths.

    Returns:
        List of formatted suppression failure messages.
    """
    skipped = _DEFAULT_EXEMPT if exempt is None else exempt
    by_id = {entry["id"]: entry for entry in deviations}
    problems: list[str] = []
    pending_except = False
    for path, line in added:
        if path.replace("\\", "/") in skipped:
            pending_except = False
            continue
        if pending_except and _PASS_LINE.match(line):
            problems.append(f"{path}: empty except/pass")
        pending_except = bool(_EXCEPT_ONLY.match(line))
        problem = _citation_problem(path, line, by_id, today, max_days)
        if problem:
            problems.append(problem)
    return problems

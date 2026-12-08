# Vendored from pirlruc/commondevops@v6.19.0 (1a22d46de18ac1d0d427c708d455329da387fada).
"""Threshold lowering, deviation gap, and assertion advisory checks.

Evaluates changed threshold files, guardrail deviation files, and test
assertion counts against org-default direction and completeness rules.
"""

from __future__ import annotations

import re

from suppression_diff import deleted_paths
from suppression_markers import is_test_path
from suppression_parse import parse_deviations, parse_thresholds
from suppression_patterns import _ASSERTION

_SMALLER_IS_WEAKER = re.compile(r"(coverage|_min|score_min)$")
_LARGER_IS_WEAKER = re.compile(
    r"(^max_|_max$|_max_|max_errors|max_days|timeout|limit_lines)"
)


def weaker_change(key: str, old: float, new: float) -> bool:
    """Return True when the new number is a lower bar for a known key.

    Args:
        key: Threshold key name from ``profile.thresholds.yml``.
        old: Previous numeric value.
        new: Updated numeric value.

    Returns:
        True when ``new`` weakens the threshold relative to ``old``.
    """
    if _SMALLER_IS_WEAKER.search(key):
        return new < old
    if _LARGER_IS_WEAKER.search(key):
        return new > old
    return False


def threshold_problems(old_text: str, new_text: str, path: str) -> list[str]:
    """Return numeric lowerings between ``old_text`` and ``new_text``.

    A stricter number and an unknown key are allowed.

    Args:
        old_text: Baseline thresholds YAML contents.
        new_text: Updated thresholds YAML contents.
        path: Repo-relative path included in error messages.

    Returns:
        List of formatted lowering errors.
    """
    old = parse_thresholds(old_text)
    new = parse_thresholds(new_text)
    return [
        f"{path}: {key} lowered from {old[key]:g} to {new_value:g}"
        for key, new_value in new.items()
        if key in old and weaker_change(key, old[key], new_value)
    ]


def deviation_gap_problems(old_text: str, new_text: str) -> list[str]:
    """Check that new deviation entries name an epic and an approver.

    Args:
        old_text: Baseline ``docs/guardrail-deviations.yml`` contents.
        new_text: Updated ``docs/guardrail-deviations.yml`` contents.

    Returns:
        List of missing-field errors for newly added deviation entries.
    """
    old_ids = {entry["id"] for entry in parse_deviations(old_text)}
    problems: list[str] = []
    for entry in parse_deviations(new_text):
        if entry["id"] in old_ids:
            continue
        if "epic" not in entry or "approved_by" not in entry:
            problems.append(
                f"docs/guardrail-deviations.yml: {entry['id']} needs epic and approved_by"
            )
    return problems


def _assertion_counts(pairs: list[tuple[str, str]]) -> dict[str, int]:
    """Count assertion lines per test file path.

    Args:
        pairs: ``(path, line)`` pairs from a unified diff.

    Returns:
        Mapping from test file path to assertion count.
    """
    found: dict[str, int] = {}
    for path, line in pairs:
        if is_test_path(path) and _ASSERTION.search(line):
            found[path] = found.get(path, 0) + 1
    return found


def assertion_advisories(
    added: list[tuple[str, str]], removed: list[tuple[str, str]]
) -> list[str]:
    """Emit advisories when a test file drops more assertions than it adds.

    Args:
        added: Added ``(path, line)`` pairs.
        removed: Removed ``(path, line)`` pairs.

    Returns:
        List of advisory messages.
    """
    added_counts = _assertion_counts(added)
    return [
        f"advisory: {path} removes assertions without replacements"
        for path, removed_count in _assertion_counts(removed).items()
        if removed_count > added_counts.get(path, 0)
    ]


def deleted_test_advisories(diff: str, removed: list[tuple[str, str]]) -> list[str]:
    """Emit advisories when a deleted test file carried assertions.

    Does not fail the check.

    Args:
        diff: Unified git diff text.
        removed: Removed ``(path, line)`` pairs.

    Returns:
        List of advisory messages for deleted test files.
    """
    messages: list[str] = []
    for path in deleted_paths(diff):
        if not is_test_path(path):
            continue
        count = sum(
            1 for item, line in removed if item == path and _ASSERTION.search(line)
        )
        messages.append(f"advisory: deleted test file {path} had {count} assertions")
    return messages

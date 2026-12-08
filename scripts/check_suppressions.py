#!/usr/bin/env python3
# Vendored from pirlruc/commondevops@v6.19.0 (1a22d46de18ac1d0d427c708d455329da387fada).
"""Fail a diff that adds a suppression or lowers a numeric gate.

A suppression marker on an added line is allowed only when that line cites
``deviation: <ID>`` and ``docs/guardrail-deviations.yml`` has that entry with
``epic``, ``approved_by``, and a ``review`` date that is not past and not
further out than ``lint_exception_max_days``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from suppression_diff import (
    _read,
    added_and_removed,
    changed_paths,
    deleted_paths,
    git_diff,
    git_show,
)
from suppression_gates import (
    assertion_advisories,
    deleted_test_advisories,
    deviation_gap_problems,
    threshold_problems,
    weaker_change,
)
from suppression_markers import is_test_path, marker_labels
from suppression_parse import (
    _SKIP_PARTS,
    lint_window_days,
    parse_deviations,
    parse_thresholds,
)
from suppression_rules import _DEFAULT_EXEMPT, suppression_problems

__all__ = [
    "_DEFAULT_EXEMPT",
    "_SKIP_PARTS",
    "_read",
    "added_and_removed",
    "assertion_advisories",
    "changed_paths",
    "deleted_paths",
    "deleted_test_advisories",
    "deviation_gap_problems",
    "evaluate",
    "git_diff",
    "git_show",
    "is_test_path",
    "lint_window_days",
    "main",
    "marker_labels",
    "parse_deviations",
    "parse_thresholds",
    "suppression_problems",
    "threshold_problems",
    "weaker_change",
]


def _changed_file_problems(root: Path, base: str, diff: str) -> list[str]:
    """Check changed threshold and deviation files for lowerings or gaps."""
    problems: list[str] = []
    for path in changed_paths(diff):
        if path.endswith("profile.thresholds.yml"):
            problems.extend(
                threshold_problems(git_show(base, path, root), _read(root, path), path)
            )
        if path.endswith("guardrail-deviations.yml"):
            problems.extend(
                deviation_gap_problems(git_show(base, path, root), _read(root, path))
            )
    return problems


def evaluate(
    root: Path,
    base: str,
    *,
    today: dt.date | None = None,
    exempt: set[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Return ``(problems, advisories)`` for ``base...HEAD``."""
    diff = git_diff(base, root)
    added, removed = added_and_removed(diff)
    deviations_text = _read(root, "docs/guardrail-deviations.yml")
    problems = suppression_problems(
        added,
        parse_deviations(deviations_text),
        today=today or dt.date.today(),
        max_days=lint_window_days(root),
        exempt=exempt,
    )
    problems.extend(_changed_file_problems(root, base, diff))
    advisories = assertion_advisories(added, removed)
    advisories.extend(deleted_test_advisories(diff, removed))
    return problems, advisories


def _build_parser() -> argparse.ArgumentParser:
    """Return the CLI argument parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Git ref to diff against")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument(
        "--exempt",
        action="append",
        default=[],
        help="Extra repo-relative path whose markers are not findings. Repeatable.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry. Prints problems to stderr and advisories to stdout."""
    args = _build_parser().parse_args(argv)
    exempt = set(_DEFAULT_EXEMPT)
    exempt.update(args.exempt)
    try:
        problems, advisories = evaluate(args.root.resolve(), args.base, exempt=exempt)
    except (RuntimeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for advisory in advisories:
        print(advisory)
    if problems:
        print("suppression check failed:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print("suppression check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

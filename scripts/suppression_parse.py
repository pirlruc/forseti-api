# Vendored from pirlruc/commondevops@v6.19.0 (1a22d46de18ac1d0d427c708d455329da387fada).
"""YAML deviation and threshold parsing for suppression checks."""

from __future__ import annotations

import re
from pathlib import Path

_ENTRY_ID = re.compile(r"^\s*- id:\s*(\S+)\s*$")
_ENTRY_FIELD = re.compile(r"^\s+(epic|approved_by|review|key):\s*(.+?)\s*$")
_THRESHOLD = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(-?\d+(?:\.\d+)?)\s*(?:#.*)?$")
# Used only while scanning profile.thresholds.yml on disk. A tracked path in
# the diff is always scanned, including one under build/.
_SKIP_PARTS = {".git", ".venv", "node_modules", "build", "build-host"}


def parse_deviations(text: str) -> list[dict[str, str]]:
    """Parse the flat deviation entries this check needs."""
    entries: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in text.splitlines():
        matched = _ENTRY_ID.match(line)
        if matched:
            current = {"id": matched.group(1)}
            entries.append(current)
            continue
        if current is None:
            continue
        field = _ENTRY_FIELD.match(line)
        if field:
            current[field.group(1)] = field.group(2).strip("'\"")
    return entries


def parse_thresholds(text: str) -> dict[str, float]:
    """Read top-level numeric keys. Nested blocks are ignored."""
    values: dict[str, float] = {}
    for line in text.splitlines():
        matched = _THRESHOLD.match(line)
        if matched:
            values[matched.group(1)] = float(matched.group(2))
    return values


def lint_window_days(root: Path) -> int:
    """Smallest ``lint_exception_max_days`` in the tree, or 14."""
    found: list[int] = []
    for path in root.rglob("*profile.thresholds.yml"):
        if _SKIP_PARTS.intersection(path.parts):
            continue
        values = parse_thresholds(path.read_text(encoding="utf-8"))
        if "lint_exception_max_days" in values:
            found.append(int(values["lint_exception_max_days"]))
    return min(found) if found else 14

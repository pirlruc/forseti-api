# Vendored from pirlruc/commondevops@v6.19.0 (1a22d46de18ac1d0d427c708d455329da387fada).
"""Path classification and line-level suppression marker detection.

Maps changed file paths and added diff lines to suppression labels defined in
``suppression_patterns``.
"""

from __future__ import annotations

from suppression_patterns import (
    _BASELINE_NAMES,
    _IGNORE_FILES,
    _MARKERS,
    _SLEEP,
)


def _suffix(path: str) -> str:
    """Return the dotted filename extension of ``path``, or ``""``.

    Args:
        path: Repo-relative POSIX or Windows file path.

    Returns:
        File extension including the leading dot, or empty string.
    """
    name = path.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return name[dot:] if dot >= 0 else ""


def is_test_path(path: str) -> bool:
    """Return True when the path is a test file or lives under a test directory.

    Args:
        path: Repo-relative file path.

    Returns:
        True when ``path`` matches common test directory or filename conventions.
    """
    name = path.rsplit("/", 1)[-1]
    lowered = path.replace("\\", "/")
    checks = (
        "/test" in f"/{lowered}",
        name.startswith("test_"),
        name.endswith(("_test.py", ".spec.ts", ".spec.js")),
        "Test." in name,
        "androidTest" in lowered,
    )
    return any(checks)


def _ignore_file_line(name: str, stripped: str) -> bool:
    """Return True when an added ignore-file line records a suppression.

    Args:
        name: Basename of the modified file.
        stripped: Whitespace-stripped added line text.

    Returns:
        True when the line adds an active ignore entry rather than a comment or header.
    """
    if name not in _IGNORE_FILES or not stripped:
        return False
    if stripped.startswith(("#", "---")) or stripped.endswith(":"):
        return False
    if stripped in {"ignore: []", "ignored: []"}:
        return False
    return stripped.startswith("-") if name == ".hadolint.yaml" else True


def _extra_labels(path: str, line: str) -> list[str]:
    """Return non-regex suppression labels (sleep, baseline, ignore-file).

    Args:
        path: Repo-relative file path.
        line: Single added line from the diff.

    Returns:
        List of matching extra suppression labels.
    """
    labels: list[str] = []
    if is_test_path(path) and _SLEEP.search(line):
        labels.append("sleep")
    name = path.rsplit("/", 1)[-1]
    stripped = line.strip()
    if name in _BASELINE_NAMES and stripped and not stripped.startswith("<?"):
        labels.append("baseline")
    if _ignore_file_line(name, stripped):
        labels.append("ignore-file")
    return labels


def marker_labels(path: str, line: str) -> list[str]:
    """Return suppression labels matched on one added line.

    Args:
        path: Repo-relative file path.
        line: Single added line from the diff.

    Returns:
        Combined regex pattern labels and extra classification labels.
    """
    suffix = _suffix(path)
    labels = [
        pattern.pattern
        for wanted, pattern in _MARKERS
        if wanted in ("", suffix) and pattern.search(line)
    ]
    return labels + _extra_labels(path, line)

# Vendored from pirlruc/commondevops@v6.19.0 (1a22d46de18ac1d0d427c708d455329da387fada).
"""Git diff helpers and path extraction for suppression checks.

Wraps ``git diff`` / ``git show`` and extracts added, removed, changed, and
deleted repo-relative paths from unified diffs.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def _is_valid_diff_path(path: str) -> bool:
    """Return True when a diff header path refers to a real file.

    Args:
        path: Parsed path from a ``+++`` or ``---`` diff header.

    Returns:
        True when ``path`` is non-empty and not ``/dev/null``.
    """
    return bool(path) and path != "/dev/null"


def _step_diff_line(
    line: str,
    add_path: str,
    del_path: str,
    added: list[tuple[str, str]],
    removed: list[tuple[str, str]],
) -> tuple[str, str]:
    """Process one unified diff line and return updated ``(add_path, del_path)``.

    Args:
        line: Single line from a unified diff.
        add_path: Active target path from the latest ``+++`` header.
        del_path: Active source path from the latest ``---`` header.
        added: Accumulator for added ``(path, text)`` pairs.
        removed: Accumulator for removed ``(path, text)`` pairs.

    Returns:
        Updated ``(add_path, del_path)`` tuple.
    """
    if line.startswith("+++ "):
        return line[4:].removeprefix("b/"), del_path
    if line.startswith("--- "):
        return add_path, line[4:].removeprefix("a/")
    if line.startswith("+") and _is_valid_diff_path(add_path):
        added.append((add_path, line[1:]))
    elif line.startswith("-") and _is_valid_diff_path(del_path):
        removed.append((del_path, line[1:]))
    return add_path, del_path


def added_and_removed(diff: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Return ``(added, removed)`` as ``(path, line)`` pairs.

    Removals keep the ``--- a/`` path. A deleted file (``+++ /dev/null``)
    does not attribute those lines to the previous file.

    Args:
        diff: Unified git diff text.

    Returns:
        Two-tuple of ``(added, removed)`` line pairs.
    """
    add_path = ""
    del_path = ""
    added: list[tuple[str, str]] = []
    removed: list[tuple[str, str]] = []
    for line in diff.splitlines():
        add_path, del_path = _step_diff_line(line, add_path, del_path, added, removed)
    return added, removed


def deleted_paths(diff: str) -> list[str]:
    """Return paths removed from the tree (``+++ /dev/null``).

    Args:
        diff: Unified git diff text.

    Returns:
        Ordered list of deleted repo-relative paths.
    """
    old = ""
    found: list[str] = []
    for line in diff.splitlines():
        if line.startswith("--- a/"):
            old = line[6:]
        elif line.startswith("+++ /dev/null") and old and old not in found:
            found.append(old)
    return found


def changed_paths(diff: str) -> list[str]:
    """Return paths touched by the diff, omitting deleted paths.

    Args:
        diff: Unified git diff text.

    Returns:
        Ordered list of added or modified repo-relative paths.
    """
    paths: list[str] = []
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
            if path != "/dev/null" and path not in paths:
                paths.append(path)
    return paths


def git_show(ref: str, path: str, root: Path) -> str:
    """Return file contents at ``ref``, or ``""`` when absent.

    Args:
        ref: Git ref or commit SHA.
        path: Repo-relative file path.
        root: Repository root directory.

    Returns:
        File contents at ``ref``, or empty string if missing.
    """
    result = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    return result.stdout if result.returncode == 0 else ""


def git_diff(base: str, root: Path) -> str:
    """Return three-dot unified diff from ``base`` to HEAD.

    Args:
        base: Base git ref or commit SHA.
        root: Repository root directory.

    Returns:
        Unified diff stdout text.

    Raises:
        RuntimeError: When ``git diff`` exits non-zero.
    """
    result = subprocess.run(
        ["git", "diff", "--unified=0", f"{base}...HEAD"],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git diff failed")
    return result.stdout


def _read(root: Path, path: str) -> str:
    """Read UTF-8 text of ``root / path``, returning ``""`` when absent.

    Args:
        root: Repository root directory.
        path: Repo-relative file path.

    Returns:
        UTF-8 file contents, or empty string when missing.
    """
    file = root / path
    return file.read_text(encoding="utf-8") if file.is_file() else ""

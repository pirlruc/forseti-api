#!/usr/bin/env python3
"""Parse YAML files and fail if an expected path is missing.

Usage:
  python3 validate-yaml.py [--root DIR] [--glob PATTERN] FILE [FILE ...]
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class CliArgs:
    """Typed CLI arguments for YAML validation."""

    root: Path
    globs: list[str]
    files: list[str]


def parse_args(argv: list[str] | None) -> CliArgs:
    """Parse CLI arguments."""
    items = list(sys.argv[1:] if argv is None else argv)
    root = Path(".")
    globs: list[str] = []
    files: list[str] = []
    index = 0
    while index < len(items):
        item = items[index]
        nxt = items[index + 1] if index + 1 < len(items) else ""
        if item == "--root" and nxt:
            root, index = Path(nxt), index + 2
        elif item.startswith("--root="):
            root, index = Path(item.removeprefix("--root=")), index + 1
        elif item == "--glob" and nxt:
            globs.append(nxt)
            index += 2
        elif item.startswith("--glob="):
            globs.append(item.removeprefix("--glob="))
            index += 1
        else:
            files.append(item)
            index += 1
    return CliArgs(root=root, globs=globs, files=files)


def _existing_files(root: Path, files: list[str]) -> tuple[list[Path], list[str]]:
    """Return found files and missing relative paths."""
    found: list[Path] = []
    missing: list[str] = []
    for rel in files:
        path = root / rel
        if path.is_file():
            found.append(path)
        else:
            missing.append(rel)
    return found, missing


def _glob_files(root: Path, globs: list[str]) -> tuple[list[Path], list[str]]:
    """Return glob matches and patterns that matched nothing."""
    found: list[Path] = []
    empty: list[str] = []
    for pattern in globs:
        matched = sorted(p for p in root.glob(pattern) if p.is_file())
        if not matched:
            empty.append(pattern)
        found.extend(matched)
    return found, empty


def collect_paths(root: Path, files: list[str], globs: list[str]) -> list[Path]:
    """Resolve expected files and glob matches; missing expected files raise."""
    paths, missing = _existing_files(root, files)
    globbed, empty_globs = _glob_files(root, globs)
    paths.extend(globbed)
    if missing:
        raise FileNotFoundError("missing YAML file(s): " + ", ".join(missing))
    if empty_globs:
        raise FileNotFoundError("glob matched nothing: " + ", ".join(empty_globs))
    if not paths:
        raise FileNotFoundError("no YAML files to parse")
    return paths


def parse_files(paths: list[Path]) -> None:
    """Parse each YAML file with yaml.safe_load."""
    for path in paths:
        _parsed: object = yaml.safe_load(path.read_text(encoding="utf-8"))
        del _parsed
        print("ok", path)


def main(argv: list[str] | None = None) -> int:
    """Parse YAML files; return 0 on success, 1 on error."""
    args = parse_args(argv)
    root = args.root.expanduser().resolve()
    try:
        paths = collect_paths(root, args.files, args.globs)
        parse_files(paths)
    except (FileNotFoundError, yaml.YAMLError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

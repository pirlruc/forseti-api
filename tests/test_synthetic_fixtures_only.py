"""Amendment A1 guard test ensuring no real guardrails content enters this public repo."""

from __future__ import annotations

from pathlib import Path

from forseti.jsonutil import loads_object

_FORBIDDEN_TOKEN = "-".join(("guardrails", "index"))


def test_all_index_fixtures_are_synthetic() -> None:
    """Verify every committed catalog index fixture carries the synthetic version marker."""
    fixtures_dir = Path(__file__).parent / "fixtures"
    files = sorted(fixtures_dir.glob("*.json"))
    assert files, "Expected at least one synthetic index fixture"
    for path in files:
        data = loads_object(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        assert data.get("guardrails_version") == "0.0.0-synthetic"


def test_repo_contains_no_real_index_filename_references() -> None:
    """Verify tracked source and test files contain no forbidden index filename token."""
    repo_root = Path(__file__).resolve().parents[1]
    for folder in ("src", "tests", "docs", "scripts"):
        base = repo_root / folder
        if not base.exists():
            continue
        for file_path in base.rglob("*"):
            if not file_path.is_file():
                continue
            if "docs/guardrails/" in file_path.as_posix():
                continue
            if file_path.suffix not in {".py", ".json", ".md", ".yml", ".yaml", ".sh"}:
                continue
            content = file_path.read_text(encoding="utf-8", errors="ignore")
            assert _FORBIDDEN_TOKEN not in content, f"Forbidden token in {file_path}"

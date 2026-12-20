"""Hypothesis property tests for findings, cursors, and semver ordering (APP-PARSE-001)."""

from __future__ import annotations

from datetime import date, timedelta

from hypothesis import given
from hypothesis import strategies as st

from forseti.guardrails.importer import semver_sort_key
from forseti.guardrails.search import decode_search_cursor, encode_search_cursor
from forseti.reports.cursor import (
    DeviationCursor,
    decode_deviation_cursor,
    encode_deviation_cursor,
)
from forseti.reports.findings import (
    CatalogLookup,
    DeviationInput,
    GuardrailSnapshot,
    compute_findings,
    serialize_threshold_value,
)


@given(days_offset=st.integers(min_value=-365, max_value=365), epic=st.sampled_from(["E-1", "   "]))
def test_property_review_window_and_epic_findings(days_offset: int, epic: str) -> None:
    """Verify review window boundaries and missing_epic detection across date offsets."""
    today = date(2026, 12, 8)
    entry = DeviationInput(
        gid="PY-TEST-002",
        key=None,
        org_default=None,
        repo_value=None,
        why="Property test.",
        owner="pirlruc",
        epic=epic,
        approved_by="Lead",
        review=today + timedelta(days=days_offset),
        details=None,
    )
    findings = compute_findings(entry, None, today)
    assert findings == sorted(set(findings))
    assert ("review_expired" in findings) == (days_offset < 0)
    assert ("review_due_30d" in findings) == (0 <= days_offset <= 30)
    assert ("missing_epic" in findings) == (not epic.strip())


@given(
    deprecated=st.booleans(),
    known=st.booleans(),
    org_default=st.sampled_from(["95", "90", None]),
)
def test_property_catalog_findings(deprecated: bool, known: bool, org_default: str | None) -> None:
    """Verify unknown_id, deprecated_id, and threshold_mismatch against catalog state."""
    today = date(2026, 12, 8)
    entry = DeviationInput(
        gid="PY-TEST-002",
        key="branch_coverage" if org_default is not None else None,
        org_default=org_default,
        repo_value="85" if org_default is not None else None,
        why="Property test.",
        owner="pirlruc",
        epic="E-1",
        approved_by="Lead",
        review=today + timedelta(days=90),
        details=None,
    )
    catalog = CatalogLookup(
        guardrails=(
            {
                "PY-TEST-002": GuardrailSnapshot(
                    gid="PY-TEST-002", pack_dir="python", deprecated=deprecated
                )
            }
            if known
            else {}
        ),
        thresholds={("python", "branch_coverage"): {"PY-TEST-002": "95"}},
    )
    findings = compute_findings(entry, catalog, today)
    assert ("unknown_id" in findings) == (not known)
    assert ("deprecated_id" in findings) == (known and deprecated)
    assert ("threshold_mismatch" in findings) == (known and org_default == "90")


@given(
    rank=st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
    gid=st.from_regex(r"^[A-Z]{2,4}-[A-Z]{2,6}-\d{3}$", fullmatch=True),
)
def test_property_search_cursor_roundtrip(rank: float, gid: str) -> None:
    """Verify opaque search cursor encoding roundtrips losslessly to 8 decimals."""
    dec_rank, dec_gid = decode_search_cursor(encode_search_cursor(rank, gid))
    assert dec_gid == gid and abs(dec_rank - round(rank, 8)) < 1e-9


@given(row_id=st.integers(min_value=1, max_value=1_000_000_000))
def test_property_id_cursor_roundtrip(row_id: int) -> None:
    """Verify opaque ID cursor encoding roundtrips losslessly."""
    position = DeviationCursor("id_asc", row_id)
    assert decode_deviation_cursor(encode_deviation_cursor(position), "id_asc") == position


@given(
    major=st.integers(min_value=0, max_value=50),
    minor=st.integers(min_value=0, max_value=50),
    patch=st.integers(min_value=0, max_value=50),
)
def test_property_semver_final_outranks_prerelease(major: int, minor: int, patch: int) -> None:
    """Verify final semver releases always sort above prereleases of the same version."""
    assert semver_sort_key(f"{major}.{minor}.{patch}") > semver_sort_key(
        f"{major}.{minor}.{patch}-rc.1"
    )
    assert serialize_threshold_value(float(major)) == str(major)

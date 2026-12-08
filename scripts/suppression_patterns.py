# Vendored from pirlruc/commondevops@v6.19.0 (1a22d46de18ac1d0d427c708d455329da387fada).
"""Compiled suppression marker regex patterns for diff checks."""

from __future__ import annotations

import re


def _re(*parts: str) -> re.Pattern[str]:
    """Compile regex fragments joined together to avoid self-matching."""
    return re.compile("".join(parts))


_DEVIATION_CITE = _re(r"deviation:\s*([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d{3})")
_SLEEP = _re(
    r"\b(?:time\.",
    "sleep",
    r"|Thread\.",
    "sleep",
    r"|this_thread::",
    "sleep",
    r"_for|",
    "sleep",
    r")\s*\(",
)
_EMPTY_CATCH = _re(r"catch\s*(\([^)]*\))?\s*\{\s*\}")
_EXCEPT_PASS = _re(r"except\b[^:\n]*:\s*", "pass", r"\b")
_EXCEPT_ONLY = _re(r"\s*except\b[^:]*:\s*$")
_PASS_LINE = _re(r"\s*", "pass", r"\b")

# (suffix, pattern). An empty suffix matches every text file.
# Fragments keep this file from matching its own marker table.
_MARKERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "",
        _re(
            r"#\s*",
            "noqa",
            r"\b|#\s*",
            "type",
            r":\s*",
            "ignore",
            r"\b|#\s*",
            "pragma",
            r":\s*",
            "no",
            r"\s+",
            "cover",
            r"\b",
        ),
    ),
    (
        "",
        _re(
            r"\b",
            "NO",
            "LINT",
            r"\b|",
            "cppcheck",
            r"-suppress\b|#",
            "pragma",
            r"\b[^;\n]*diagnostic\s+",
            "ignored",
        ),
    ),
    (
        "",
        _re(
            r"\b",
            "eslint",
            r"-disable\b|@",
            "ts-ignore",
            r"\b|@",
            "ts-expect-error",
            r"\b",
        ),
    ),
    (
        "",
        _re(
            r"@",
            "Suppress",
            r"\b|",
            "ktlint",
            r"-disable\b|",
            "swiftlint",
            r":disable\b",
        ),
    ),
    ("", _re(r"shellcheck\s+", "disable", r"\b")),
    (
        "",
        _re(
            r"pytest\.mark\.(?:",
            "skip",
            r"|",
            "xfail",
            r")\b|@",
            "Ignore",
            r"\b|@",
            "Disabled",
            r"\b|\.",
            "skip",
            r"\s*\(",
        ),
    ),
    (".py", _EXCEPT_PASS),
    (".cpp", _re(r"\b", "GTEST_SKIP", r"\b|\b", "DISABLED_")),
    (".cc", _re(r"\b", "GTEST_SKIP", r"\b|\b", "DISABLED_")),
    (".h", _re(r"\b", "GTEST_SKIP", r"\b|\b", "DISABLED_")),
    (".hpp", _re(r"\b", "GTEST_SKIP", r"\b|\b", "DISABLED_")),
    (".rs", _re(r"#\[", "allow", r"\b|#\[", "ignore", r"\b")),
    (
        ".lean",
        _re(
            r"\b(?:",
            "sorry",
            r"|",
            "admit",
            r"|",
            "native_decide",
            r"|",
            "axiom",
            r")\b",
        ),
    ),
    ("", _EMPTY_CATCH),
    ("", _re(r"hadolint\s+", "ignore", r"\b")),
    ("", _re(r"kics-scan\s+", "disable", r"\b")),
    ("", _re(r"\b", "no", "semgrep", r"\b|\b", "no", "sec", r"\b")),
    ("", _re(r"gitleaks\s*:\s*", "allow", r"\b")),
    ("", _re(r"@", "SuppressLint", r"\b|@", "SuppressWarnings", r"\b")),
    ("", _re(r"swiftformat\s*:\s*", "disable", r"\b")),
    ("", _re(r"checkov\s*:\s*", "skip", r"\b|trivy\s*:\s*", "ignore", r"\b")),
)
_BASELINE_NAMES = {"detekt-baseline.xml", "lint-baseline.xml"}
_IGNORE_FILES = {".trivyignore", ".trivyignore.yaml", ".grype.yaml", ".hadolint.yaml"}
_ASSERTION = re.compile(
    r"\b(?:assert|ASSERT_|EXPECT_|XCTAssert|assertEquals|assertThat|shouldBe|require)\b"
)

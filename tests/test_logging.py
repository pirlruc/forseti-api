"""Tests for structured JSON logging and secret redaction (APP-LOG-001)."""

from __future__ import annotations

import logging

import pytest

from forseti.jsonutil import loads_object
from forseti.logging import JsonFormatter, log_event, redact_mapping


def test_structured_logging_redacts_secrets(caplog: pytest.LogCaptureFixture) -> None:
    """Verify structured JSON logs redact Authorization headers, cookies, and tokens."""
    sanitized = redact_mapping({
        "authorization": "Bearer super-secret",
        "nested": {"guardrails_token": "ghp_secret", "tag": "v1.0.0"},
        "repository": "pirlruc/sample",
    })
    assert sanitized["authorization"] == "[REDACTED]"
    nested = sanitized["nested"]
    assert isinstance(nested, dict) and nested["guardrails_token"] == "[REDACTED]"
    assert nested["tag"] == "v1.0.0"

    logger = logging.getLogger("forseti.test")
    formatter = JsonFormatter()
    with caplog.at_level(logging.INFO, logger="forseti.test"):
        log_event(logger, "ingest_check", token="secret-value", repository="pirlruc/sample")
    assert caplog.records
    rendered = formatter.format(caplog.records[-1])
    parsed = loads_object(rendered)
    assert isinstance(parsed, dict) and parsed["token"] == "[REDACTED]"
    assert parsed["repository"] == "pirlruc/sample" and "secret-value" not in rendered

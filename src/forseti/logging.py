"""Structured JSON logging with sensitive field redaction (APP-LOG-001)."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

_REDACTED_KEYS: frozenset[str] = frozenset({
    "authorization",
    "cookie",
    "set-cookie",
    "x-csrf-token",
    "token",
    "secret",
    "password",
    "session_secret",
    "guardrails_token",
    "forseti_guardrails_token",
})


def redact_mapping(fields: dict[str, object]) -> dict[str, object]:
    """Return a shallow copy of fields with sensitive keys redacted.

    Args:
        fields: Raw structured log fields.

    Returns:
        Sanitized mapping safe to serialize into logs.
    """
    clean: dict[str, object] = {}
    for key, value in fields.items():
        lowered = key.casefold()
        if lowered in _REDACTED_KEYS or any(
            marker in lowered for marker in ("token", "secret", "password", "authorization")
        ):
            clean[key] = "[REDACTED]"
        elif isinstance(value, dict):
            nested = {str(k): v for k, v in value.items()}
            clean[key] = redact_mapping(nested)
        else:
            clean[key] = value
    return clean


class JsonFormatter(logging.Formatter):
    """Format log records as single-line redacted JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        """Render a LogRecord as a JSON line.

        Args:
            record: Standard logging record.

        Returns:
            JSON string with timestamp, level, logger, message, and redacted extras.
        """
        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        raw_fields = getattr(record, "forseti_fields", None)
        if isinstance(raw_fields, dict):
            str_fields = {str(k): v for k, v in raw_fields.items()}
            payload.update(redact_mapping(str_fields))
        return json.dumps(payload, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    """Attach the structured JSON formatter to the forseti logger.

    Args:
        level: Logging level threshold.
    """
    logger = logging.getLogger("forseti")
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.propagate = False


def log_event(logger: logging.Logger, event: str, **fields: object) -> None:
    """Emit a structured JSON event with automatic redaction.

    Args:
        logger: Target logger instance.
        event: Event identifier string.
        **fields: Structured event attributes.
    """
    merged: dict[str, object] = {"event": event, **fields}
    logger.info(event, extra={"forseti_fields": redact_mapping(merged)})

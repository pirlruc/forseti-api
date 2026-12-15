"""Vendored JSON Schema validators for reports, deviations, and catalog indexes."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from forseti.jsonutil import loads_object

_SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas"


@lru_cache(maxsize=4)
def _load_validator(filename: str) -> Draft202012Validator:
    """Load and compile a vendored JSON Schema Draft 2020-12 validator.

    Args:
        filename: Basename inside `forseti.schemas`.

    Returns:
        Compiled Draft202012Validator with format checking enabled.

    Raises:
        RuntimeError: When the vendored schema file is not a JSON object.
    """
    text = (_SCHEMAS_DIR / filename).read_text(encoding="utf-8")
    schema_obj = loads_object(text)
    if not isinstance(schema_obj, dict):
        raise RuntimeError(f"Invalid schema document: {filename}")
    return Draft202012Validator(schema_obj, format_checker=FormatChecker())


def validate_report_payload(payload: object) -> list[str]:
    """Validate an ingested report body against report-v1.schema.json.

    Args:
        payload: Parsed JSON object.

    Returns:
        Sorted list of human-readable validation error messages (empty when valid).
    """
    validator = _load_validator("report-v1.schema.json")
    errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.path))
    if errors:
        return [err.message for err in errors]
    if isinstance(payload, dict):
        dev_validator = _load_validator("guardrail-deviations.schema.json")
        dev_errors = sorted(
            dev_validator.iter_errors({"deviations": payload.get("deviations", [])}),
            key=lambda err: list(err.path),
        )
        return [err.message for err in dev_errors]
    return []


def validate_catalog_index(payload: object) -> list[str]:
    """Validate a guardrails catalog index JSON object.

    Args:
        payload: Parsed JSON object.

    Returns:
        Sorted list of validation error messages (empty when valid).
    """
    validator = _load_validator("catalog-index.schema.json")
    errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.path))
    return [err.message for err in errors]

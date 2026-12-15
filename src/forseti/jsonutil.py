"""Strictly typed JSON parsing helper avoiding stdlib json.loads Any return type."""

from __future__ import annotations

import base64

from pydantic import TypeAdapter, ValidationError

_OBJECT_ADAPTER: TypeAdapter[object] = TypeAdapter(object)


def loads_object(data: str | bytes) -> object:
    """Parse UTF-8 JSON into a strictly typed `object` without introducing `Any`.

    Args:
        data: JSON string or UTF-8 bytes.

    Returns:
        Decoded JSON value typed as `object`.

    Raises:
        ValueError: When input is not valid UTF-8 JSON.
    """
    try:
        return _OBJECT_ADAPTER.validate_json(data)
    except ValidationError as exc:
        raise ValueError("invalid_json") from exc


def decode_cursor_object(cursor: str) -> dict[str, object]:
    """Decode a URL-safe base64 JSON cursor into a string-keyed dictionary.

    Args:
        cursor: URL-safe base64 cursor string.

    Returns:
        Decoded dictionary payload.

    Raises:
        ValueError: When cursor is malformed or not a JSON object.
    """
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        parsed = loads_object(raw)
    except Exception as exc:
        raise ValueError("invalid_cursor") from exc
    if not isinstance(parsed, dict):
        raise ValueError("invalid_cursor")
    return {str(k): v for k, v in parsed.items()}

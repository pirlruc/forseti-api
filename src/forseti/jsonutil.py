"""Strictly typed JSON parsing helper avoiding stdlib json.loads Any return type."""

from __future__ import annotations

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

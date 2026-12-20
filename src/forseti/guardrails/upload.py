"""Size-limited multipart reader for catalog index uploads."""

from __future__ import annotations

from fastapi import Request
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.types import Message, Receive

from forseti.guardrails.importer import ImportErrorDetail

MAX_INDEX_UPLOAD_BYTES = 16 * 1024 * 1024
_FORM_OVERHEAD_BYTES = 64 * 1024

UPLOAD_REQUEST_BODY: dict[str, object] = {
    "required": True,
    "content": {
        "multipart/form-data": {
            "schema": {
                "type": "object",
                "title": "Body_upload_version_api_v1_admin_guardrail_versions_post",
                "properties": {
                    "file": {
                        "type": "string",
                        "title": "File",
                        "contentMediaType": "application/octet-stream",
                        "format": "binary",
                    }
                },
                "required": ["file"],
            }
        }
    },
}


_TOO_LARGE = ("body_too_large", "Index file exceeds 16 MiB.")


def _limited(receive: Receive, max_bytes: int) -> Receive:
    """Wrap an ASGI receive callable with a running size check.

    Args:
        receive: Original receive callable.
        max_bytes: Largest accepted body.

    Returns:
        Receive callable that raises once the body exceeds the limit.
    """
    total = 0

    async def _receive() -> Message:
        nonlocal total
        message = await receive()
        total += len(message.get("body", b""))
        if total > max_bytes:
            raise ImportErrorDetail(*_TOO_LARGE)
        return message

    return _receive


async def read_index_upload(request: Request) -> bytes:
    """Read the `file` part of an upload without accepting an unbounded body.

    Args:
        request: Authenticated multipart request.

    Returns:
        Uploaded file bytes.

    Raises:
        ImportErrorDetail: When the body is too large, malformed, or has no file.
    """
    max_bytes = MAX_INDEX_UPLOAD_BYTES + _FORM_OVERHEAD_BYTES
    declared = request.headers.get("content-length", "0")
    if not declared.isdecimal() or int(declared) > max_bytes:
        raise ImportErrorDetail(*_TOO_LARGE)
    limited = Request(request.scope, _limited(request.receive, max_bytes))
    try:
        async with limited.form(max_files=1, max_fields=1) as form:
            part = form.get("file")
            if not isinstance(part, UploadFile):
                raise ImportErrorDetail("schema_invalid", "Form field 'file' is required.")
            raw = await part.read()
    except HTTPException as exc:
        raise ImportErrorDetail("schema_invalid", "Body must be multipart form data.") from exc
    if len(raw) > MAX_INDEX_UPLOAD_BYTES:
        raise ImportErrorDetail(*_TOO_LARGE)
    return raw

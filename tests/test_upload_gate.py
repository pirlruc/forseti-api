"""Uploads are authenticated and size-limited before the body is parsed."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import Engine

from tests.conftest import seed_admin_and_login
from tests.support import make_client

_URL = "/api/v1/admin/guardrail-versions"


def _chunks(count: int) -> Generator[bytes]:
    """Yield an unfinished multipart upload in 1 MiB chunks.

    Args:
        count: Number of chunks.

    Yields:
        Body chunks.
    """
    yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a"\r\n\r\n'
    for _ in range(count):
        yield b"x" * 1_048_576


def test_anonymous_upload_is_refused_before_parsing(clean_db: Engine, web_root: Path) -> None:
    """A malformed body from an anonymous caller gets 401, not a parser error."""
    resp = make_client(clean_db, web_root).post(
        _URL, content=b"junk", headers={"content-type": "multipart/form-data; boundary=b"}
    )
    assert resp.status_code == 401


@pytest.mark.parametrize("declared", [True, False])
def test_oversized_upload_is_cut_off(
    clean_db: Engine,
    web_root: Path,
    declared: bool,
) -> None:
    """Both declared and chunked bodies over the limit give 413."""
    client = make_client(clean_db, web_root)
    headers = {
        "x-csrf-token": seed_admin_and_login(client, clean_db),
        "content-type": "multipart/form-data; boundary=b",
    }
    body: bytes | Generator[bytes] = b"".join(_chunks(18)) if declared else _chunks(18)
    resp = client.post(_URL, content=body, headers=headers)
    assert resp.status_code == 413 and resp.json()["code"] == "body_too_large"


@pytest.mark.parametrize(
    ("content", "content_type"),
    [
        (b"junk", "multipart/form-data; boundary=b"),
        (b"{}", "application/json"),
        (
            b'--b\r\nContent-Disposition: form-data; name="other"\r\n\r\nv\r\n--b--\r\n',
            "multipart/form-data; boundary=b",
        ),
    ],
)
def test_upload_without_a_file_is_a_client_error(
    clean_db: Engine, web_root: Path, content: bytes, content_type: str
) -> None:
    """Broken or empty forms give a 422 problem."""
    client = make_client(clean_db, web_root)
    headers = {
        "x-csrf-token": seed_admin_and_login(client, clean_db),
        "content-type": content_type,
    }
    resp = client.post(_URL, content=content, headers=headers)
    assert resp.status_code == 422 and resp.json()["code"] == "schema_invalid"

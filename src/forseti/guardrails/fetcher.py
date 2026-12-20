"""Admin release fetcher for downloading and verifying a guardrails release index."""

from __future__ import annotations

import hashlib
import re

import httpx
from sqlalchemy.orm import Session

from forseti.guardrails.importer import ImportErrorDetail, ImportResult, import_index_bytes
from forseti.jsonutil import loads_object
from forseti.settings import Settings

_TAG_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9.]+)?$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_ASSET_BASENAME = "-".join(("guardrails", "index.json"))
_CHECKSUM_BASENAME = f"{_ASSET_BASENAME}.sha256"
_TIMEOUT_SECONDS = 20.0


def _validate_inputs(tag: str, settings: Settings) -> tuple[str, str]:
    """Validate semver tag, repo pattern, and presence of read token.

    Args:
        tag: Requested semantic version tag.
        settings: Runtime settings.

    Returns:
        Tuple `(clean_tag, clean_repo)`.

    Raises:
        ImportErrorDetail: On invalid tag, repo, or missing token.
    """
    clean_tag = tag.strip()
    if not _TAG_RE.match(clean_tag):
        raise ImportErrorDetail("invalid_tag", "Tag must match semantic versioning.")
    clean_repo = settings.guardrails_repo.strip()
    if not _REPO_RE.match(clean_repo):
        raise ImportErrorDetail("upstream_error", "Configured guardrails repository is invalid.")
    if not settings.guardrails_token.strip():
        raise ImportErrorDetail("token_not_configured", "FORSETI_GUARDRAILS_TOKEN is not set.")
    return clean_tag, clean_repo


def _find_asset_url(assets: list[object], target_name: str) -> str:
    """Locate a GitHub Release asset API URL by filename.

    Args:
        assets: Release JSON assets list.
        target_name: Expected asset basename.

    Returns:
        GitHub API asset URL string.

    Raises:
        ImportErrorDetail: When asset is missing from release.
    """
    for item in assets:
        if not isinstance(item, dict):
            continue
        if item.get("name") == target_name and isinstance(item.get("url"), str):
            return str(item["url"])
    raise ImportErrorDetail("upstream_error", f"Release asset {target_name} not found.")


def _parse_expected_sha256(checksum_bytes: bytes) -> str:
    """Extract lowercase 64-hex SHA-256 digest from a sha256sum file.

    Args:
        checksum_bytes: Raw `.sha256` file bytes.

    Returns:
        64-character lowercase hex digest.

    Raises:
        ImportErrorDetail: When digest format is invalid.
    """
    tokens = checksum_bytes.decode("utf-8", errors="replace").strip().split()
    first_token = tokens[0].lower() if tokens else ""
    if len(first_token) != 64 or any(ch not in "0123456789abcdef" for ch in first_token):
        raise ImportErrorDetail("checksum_mismatch", "Checksum file does not contain a SHA-256.")
    return first_token


def _download_release_assets(
    release_url: str,
    headers: dict[str, str],
    transport: httpx.BaseTransport | None,
) -> tuple[bytes, bytes]:
    """Download the catalog index and its SHA-256 checksum from a GitHub Release.

    Args:
        release_url: GitHub Releases tag API URL.
        headers: Authenticated GitHub API headers.
        transport: Optional httpx transport override.

    Returns:
        Tuple `(index_bytes, sha_bytes)`.

    Raises:
        ImportErrorDetail: On upstream HTTP or payload shape failure.
    """
    try:
        with httpx.Client(
            timeout=_TIMEOUT_SECONDS,
            transport=transport,
            follow_redirects=True,
        ) as client:
            rel_resp = client.get(release_url, headers=headers)
            rel_resp.raise_for_status()
            rel_obj = loads_object(rel_resp.content)
            if not isinstance(rel_obj, dict) or not isinstance(rel_obj.get("assets"), list):
                raise ImportErrorDetail("upstream_error", "Unexpected release response shape.")
            index_url = _find_asset_url(rel_obj["assets"], _ASSET_BASENAME)
            sha_url = _find_asset_url(rel_obj["assets"], _CHECKSUM_BASENAME)
            bin_headers = {**headers, "Accept": "application/octet-stream"}
            index_resp = client.get(index_url, headers=bin_headers)
            index_resp.raise_for_status()
            sha_resp = client.get(sha_url, headers=bin_headers)
            sha_resp.raise_for_status()
    except (httpx.HTTPError, ValueError) as exc:
        raise ImportErrorDetail(
            "upstream_error", "Upstream GitHub Releases request failed."
        ) from exc
    return index_resp.content, sha_resp.content


def fetch_and_import_release(
    db: Session,
    *,
    tag: str,
    settings: Settings,
    transport: httpx.BaseTransport | None = None,
) -> ImportResult:
    """Download, verify SHA-256, and import a guardrails release from GitHub Releases.

    Args:
        db: Active database session.
        tag: Semantic version tag (e.g. `1.21.0`).
        settings: Runtime settings carrying token, repo, and API base URL.
        transport: Optional httpx transport override for offline tests.

    Returns:
        ImportResult from importing the verified catalog bytes.

    Raises:
        ImportErrorDetail: On invalid tag, missing token, upstream failure, or bad checksum.
    """
    clean_tag, clean_repo = _validate_inputs(tag, settings)
    base_url = settings.guardrails_api_base.rstrip("/")
    release_url = f"{base_url}/repos/{clean_repo}/releases/tags/{clean_tag}"
    headers = {
        "Authorization": f"Bearer {settings.guardrails_token.strip()}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    index_bytes, sha_bytes = _download_release_assets(release_url, headers, transport)
    expected_sha = _parse_expected_sha256(sha_bytes)
    actual_sha = hashlib.sha256(index_bytes).hexdigest()
    if actual_sha != expected_sha:
        raise ImportErrorDetail("checksum_mismatch", "Downloaded index SHA-256 mismatch.")
    return import_index_bytes(db, index_bytes, expected_tag=clean_tag)

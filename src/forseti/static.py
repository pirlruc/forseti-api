"""Single-origin SPA static file handler with strict path-traversal checks."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Response
from starlette.responses import FileResponse

from forseti.errors import coded, stamp_security_headers


def _collect_assets(root_dir: Path) -> dict[str, Path]:
    """Index all regular files under root_dir by POSIX relative path.

    Args:
        root_dir: Resolved SPA root directory.

    Returns:
        Mapping from relative POSIX path to resolved file Path.
    """
    return {p.relative_to(root_dir).as_posix(): p for p in root_dir.rglob("*") if p.is_file()}


def _serve_asset(assets: dict[str, Path], full_path: str) -> Response | None:
    """Return a FileResponse for a known static asset, or 404 for missing `/assets/*`.

    Args:
        assets: Pre-indexed static asset map.
        full_path: Requested URL path segment.

    Returns:
        FileResponse or 404 problem+json, or None to fall back to index.html.
    """
    candidate = assets.get(full_path)
    if candidate is not None:
        resp = FileResponse(candidate)
        if full_path.startswith("assets/"):
            resp.headers["cache-control"] = "public, max-age=31536000, immutable"
        return stamp_security_headers(resp)
    if full_path.startswith("assets/"):
        return coded("not_found")
    return None


def _resolve_static_response(
    root_dir: Path,
    assets: dict[str, Path],
    full_path: str,
) -> Response:
    """Resolve a static asset or SPA fallback response under root_dir.

    Args:
        root_dir: Resolved SPA root directory.
        assets: Pre-indexed static asset map.
        full_path: Requested URL path segment.

    Returns:
        FileResponse for assets/index.html or 404 problem+json.
    """
    if full_path == "api" or full_path.startswith("api/") or not root_dir.is_dir():
        return coded("not_found")
    if full_path:
        asset_resp = _serve_asset(assets, full_path)
        if asset_resp is not None:
            return asset_resp
    index_file = root_dir / "index.html"
    if index_file.is_file():
        return stamp_security_headers(FileResponse(index_file), no_store=True)
    return coded("not_found")


def mount_spa(app: FastAPI, web_root: str) -> None:
    """Register fallback routes serving the built forseti-web SPA from web_root.

    Args:
        app: FastAPI application instance.
        web_root: Directory containing `index.html` and built static assets.
    """
    root_dir = Path(web_root).resolve()
    assets = _collect_assets(root_dir) if root_dir.is_dir() else {}

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_spa(full_path: str = "") -> Response:
        """Serve a static asset under web_root or fall back to index.html.

        Args:
            full_path: Requested URL path segment.

        Returns:
            FileResponse for SPA assets/index.html or 404 problem+json for API/missing asset paths.
        """
        return _resolve_static_response(root_dir, assets, full_path)

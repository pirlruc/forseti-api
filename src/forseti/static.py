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


def mount_spa(app: FastAPI, web_root: str) -> None:
    """Register fallback routes serving the built forseti-web SPA from web_root.

    Args:
        app: FastAPI application instance.
        web_root: Directory containing `index.html` and built static assets.
    """
    root_dir = Path(web_root).resolve()

    @app.get("/", include_in_schema=False)
    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str = "") -> Response:
        """Serve a static asset under web_root or fall back to index.html.

        Args:
            full_path: Requested URL path segment.

        Returns:
            FileResponse for SPA assets/index.html or 404 problem+json for API paths.
        """
        if full_path == "api" or full_path.startswith("api/"):
            return coded("not_found")
        if not root_dir.is_dir():
            return coded("not_found")
        if full_path:
            candidate = _collect_assets(root_dir).get(full_path)
            if candidate is not None:
                return stamp_security_headers(FileResponse(candidate))
        index_file = root_dir / "index.html"
        if index_file.is_file():
            return stamp_security_headers(FileResponse(index_file), no_store=True)
        return coded("not_found")

"""HTTP endpoints for searching guardrails, facets, versions, and admin imports."""

from __future__ import annotations

from typing import Annotated

import anyio
import httpx
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from forseti.auth.gate import authenticate_request, require_auth_and_csrf
from forseti.errors import coded, json_model, json_model_list
from forseti.guardrails.fetcher import fetch_and_import_release
from forseti.guardrails.importer import ImportErrorDetail, ImportResult, import_index_bytes
from forseti.guardrails.search import (
    CategoryItem,
    FacetsResponse,
    GuardrailDetailResponse,
    GuardrailSearchPage,
    GuardrailVersionItem,
    PackItem,
    SearchFilters,
    compute_facets,
    decode_search_cursor,
    get_guardrail_detail,
    list_categories,
    list_packs,
    list_versions,
    search_guardrails,
)
from forseti.guardrails.upload import UPLOAD_REQUEST_BODY, read_index_upload
from forseti.settings import Settings


class SearchQueryParams(SearchFilters):
    """Query parameters for GET /api/v1/guardrails."""

    cursor: str | None = None
    limit: int = Field(default=50, ge=1, le=200)


class FetchVersionRequest(BaseModel):
    """Request body for POST /api/v1/admin/guardrail-versions/fetch."""

    tag: Annotated[str, Field(min_length=1, max_length=64)]


class ImportVersionResponse(BaseModel):
    """Response body returned after importing or fetching a guardrails index."""

    version_id: int
    tag: str
    commit_sha: str
    index_sha256: str
    created: bool
    guardrail_count: int
    resolved_reports: int


def _import_response(result: ImportResult) -> Response:
    """Serialize an ImportResult into HTTP 201 (new) or 200 (idempotent).

    Args:
        result: Completed import metadata.

    Returns:
        JSON Response with status 201 or 200.
    """
    body = ImportVersionResponse(
        version_id=result.version_id,
        tag=result.tag,
        commit_sha=result.commit_sha,
        index_sha256=result.index_sha256,
        created=result.created,
        guardrail_count=result.guardrail_count,
        resolved_reports=result.resolved_reports,
    )
    status = 201 if result.created else 200
    return json_model(body, status_code=status)


class _GuardrailsController:
    """Route handlers for guardrails catalog reads and admin imports."""

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        github_transport: httpx.BaseTransport | None,
    ) -> None:
        self._settings = settings
        self._sessions = session_factory
        self._transport = github_transport

    def get_guardrails(
        self,
        request: Request,
        params: Annotated[SearchQueryParams, Query()],
    ) -> Response:
        """Search guardrails with ranking, filters, and cursor pagination.

        Args:
            request: Authenticated HTTP request.
            params: Query filter and pagination parameters.

        Returns:
            GuardrailSearchPage JSON response.
        """
        decoded_cursor: tuple[float, str] | None = None
        if params.cursor is not None:
            try:
                decoded_cursor = decode_search_cursor(params.cursor)
            except ValueError:
                return coded("invalid_cursor")
        filters = SearchFilters(
            q=params.q,
            pack=params.pack,
            kind=params.kind,
            language=params.language,
            category=params.category,
            version=params.version,
            deprecated=params.deprecated,
        )
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            page = search_guardrails(db, filters, cursor=decoded_cursor, limit=params.limit)
        return json_model(page, status_code=200)

    def get_facets(
        self,
        request: Request,
        params: Annotated[SearchFilters, Query()],
    ) -> Response:
        """Return facet counts for packs, kinds, languages, and categories.

        Args:
            request: Authenticated HTTP request.
            params: Active search and facet filter parameters.

        Returns:
            FacetsResponse JSON response.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            facets = compute_facets(db, filters=params)
        return json_model(facets, status_code=200)

    def get_guardrail(
        self,
        gid: str,
        request: Request,
        version: str | None = None,
    ) -> Response:
        """Return guardrail detail, thresholds, deviating repos, and text history.

        Args:
            gid: Guardrail ID (e.g. `PY-TEST-002`).
            request: Authenticated HTTP request.
            version: Optional version tag.

        Returns:
            GuardrailDetailResponse JSON or 404 problem.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            detail = get_guardrail_detail(db, gid=gid, version_tag=version)
        if detail is None:
            return coded("not_found")
        return json_model(detail, status_code=200)

    def get_packs(self, request: Request, version: str | None = None) -> Response:
        """List guardrail packs for a version.

        Args:
            request: Authenticated HTTP request.
            version: Optional version tag.

        Returns:
            JSON list of PackItem objects.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            items = list_packs(db, version_tag=version)
        return json_model_list(list(items), status_code=200)

    def get_categories(self, request: Request, version: str | None = None) -> Response:
        """List guardrail categories for a version.

        Args:
            request: Authenticated HTTP request.
            version: Optional version tag.

        Returns:
            JSON list of CategoryItem objects.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            items = list_categories(db, version_tag=version)
        return json_model_list(list(items), status_code=200)

    def get_versions(self, request: Request) -> Response:
        """List all imported guardrail versions.

        Args:
            request: Authenticated HTTP request.

        Returns:
            JSON list of GuardrailVersionItem objects.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            items = list_versions(db)
        return json_model_list(list(items), status_code=200)

    def _refuse_mutation(self, request: Request) -> Response | None:
        """Check session and CSRF for a mutating request.

        Args:
            request: Incoming request.

        Returns:
            Error response, or None when the caller may proceed.
        """
        with self._sessions() as db:
            return require_auth_and_csrf(request, db, self._settings)[1]

    def _import_bytes(self, raw: bytes) -> ImportResult:
        """Import an index in its own session.

        Args:
            raw: Index file bytes.

        Returns:
            Import result.
        """
        with self._sessions() as db:
            return import_index_bytes(db, raw)

    async def upload_version(self, request: Request) -> Response:
        """Import a guardrails catalog index uploaded as a multipart JSON file.

        The caller is authenticated before the body is read.

        Args:
            request: Authenticated session request with CSRF header and a `file` part.

        Returns:
            ImportVersionResponse JSON (201 created or 200 idempotent).
        """
        refusal = await anyio.to_thread.run_sync(self._refuse_mutation, request)
        if refusal is not None:
            return refusal
        try:
            raw = await read_index_upload(request)
            result = await anyio.to_thread.run_sync(self._import_bytes, raw)
        except ImportErrorDetail as exc:
            return coded(exc.code, detail=exc.detail)
        return _import_response(result)

    def fetch_version(self, body: FetchVersionRequest, request: Request) -> Response:
        """Fetch, verify SHA-256, and import a guardrails release from GitHub Releases.

        Args:
            body: Requested semantic version tag.
            request: Authenticated session request with CSRF header.

        Returns:
            ImportVersionResponse JSON (201 created or 200 idempotent).
        """
        with self._sessions() as db:
            _, err = require_auth_and_csrf(request, db, self._settings)
            if err is not None:
                return err
            try:
                result = fetch_and_import_release(
                    db,
                    tag=body.tag,
                    settings=self._settings,
                    transport=self._transport,
                )
            except ImportErrorDetail as exc:
                return coded(exc.code, detail=exc.detail)
        return _import_response(result)


def build_guardrails_router(
    settings: Settings,
    session_factory: sessionmaker[Session],
    *,
    github_transport: httpx.BaseTransport | None = None,
) -> APIRouter:
    """Build `/api/v1` router for guardrails catalog reads and admin imports.

    Args:
        settings: Runtime settings.
        session_factory: SQLAlchemy session factory.
        github_transport: Optional httpx transport for testing admin release fetch.

    Returns:
        Configured APIRouter.
    """
    ctrl = _GuardrailsController(settings, session_factory, github_transport)
    router = APIRouter(prefix="/api/v1", tags=["guardrails"])
    router.add_api_route(
        "/guardrails", ctrl.get_guardrails, methods=["GET"], response_model=GuardrailSearchPage
    )
    router.add_api_route(
        "/guardrails/facets", ctrl.get_facets, methods=["GET"], response_model=FacetsResponse
    )
    router.add_api_route(
        "/guardrails/{gid}",
        ctrl.get_guardrail,
        methods=["GET"],
        response_model=GuardrailDetailResponse,
    )
    router.add_api_route("/packs", ctrl.get_packs, methods=["GET"], response_model=list[PackItem])
    router.add_api_route(
        "/categories", ctrl.get_categories, methods=["GET"], response_model=list[CategoryItem]
    )
    router.add_api_route(
        "/guardrail-versions",
        ctrl.get_versions,
        methods=["GET"],
        response_model=list[GuardrailVersionItem],
    )
    router.add_api_route(
        "/admin/guardrail-versions",
        ctrl.upload_version,
        methods=["POST"],
        response_model=ImportVersionResponse,
        status_code=201,
        responses={200: {"model": ImportVersionResponse}},
        openapi_extra={"requestBody": UPLOAD_REQUEST_BODY},
    )
    router.add_api_route(
        "/admin/guardrail-versions/fetch",
        ctrl.fetch_version,
        methods=["POST"],
        response_model=ImportVersionResponse,
        status_code=201,
        responses={200: {"model": ImportVersionResponse}},
    )
    return router

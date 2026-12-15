"""HTTP endpoints for OIDC report ingest, repositories, diffs, and deviations."""

from __future__ import annotations

import logging
import time
from datetime import date
from typing import Annotated, Literal

import anyio
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from forseti.auth.gate import authenticate_request, client_ip
from forseti.auth.service import utc_now
from forseti.errors import coded, json_model, json_model_list
from forseti.guardrails.schemas import validate_report_payload
from forseti.jsonutil import loads_object
from forseti.logging import log_event
from forseti.oidc.jwks import JwksCache
from forseti.oidc.rate_limit import SlidingWindowLimiter
from forseti.oidc.verifier import (
    OidcError,
    check_claim_consistency,
    extract_bearer_token,
    read_bounded_body,
    verify_oidc_token,
)
from forseti.reports.diff import ReportDiffResponse
from forseti.reports.ingest import IngestOutcome, ingest_report
from forseti.reports.queries import (
    DeviationFilter,
    DeviationsPage,
    ReportDetail,
    ReportListItem,
    RepoSummary,
    decode_id_cursor,
    get_repo_by_name,
    get_report_detail,
    get_report_diff,
    list_repo_reports,
    list_repos,
    query_current_deviations,
)
from forseti.settings import Settings

_LOGGER = logging.getLogger("forseti.ingest")


class DeviationQueryParams(BaseModel):
    """Query parameters for GET /api/v1/deviations."""

    gid: str | None = None
    repo: str | None = None
    finding: str | None = None
    review_before: date | None = None
    review_after: date | None = None
    sort: Literal["id_asc", "review_asc", "review_desc"] = "id_asc"
    cursor: str | None = None
    limit: int = Field(default=50, ge=1, le=200)


class IngestResponse(BaseModel):
    """Response body returned by POST /api/v1/reports."""

    report_id: int
    status: str
    findings_summary: dict[str, int]


def _parse_json_object(raw_body: bytes) -> dict[str, object]:
    """Decode raw UTF-8 JSON bytes and require a top-level JSON object.

    Args:
        raw_body: Request body bytes.

    Returns:
        Decoded dictionary with string keys.

    Raises:
        OidcError: With code `schema_invalid` when JSON is invalid or not an object.
    """
    try:
        parsed = loads_object(raw_body)
    except ValueError as exc:
        raise OidcError("schema_invalid", "Body must be valid UTF-8 JSON.") from exc
    if not isinstance(parsed, dict):
        raise OidcError("schema_invalid", "Body must be a JSON object.")
    return {str(k): v for k, v in parsed.items()}


class _ReportsController:
    """Route handlers for OIDC report ingest and dashboard reads."""

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        *,
        jwks_cache: JwksCache,
        ip_limiter: SlidingWindowLimiter,
        repo_limiter: SlidingWindowLimiter,
    ) -> None:
        self._settings = settings
        self._sessions = session_factory
        self._jwks = jwks_cache
        self._ip_limiter = ip_limiter
        self._repo_limiter = repo_limiter

    async def _ingest_from_request(self, request: Request) -> Response:
        """Verify OIDC token, validate payload, and persist the report.

        Args:
            request: Incoming HTTP request with Bearer JWT and JSON body.

        Returns:
            JSONResponse with status 201, 200, or 202, or RFC 9457 error.
        """
        started = time.monotonic()
        raw_body = await read_bounded_body(request)
        token = extract_bearer_token(request.headers.get("authorization"))
        claims = await anyio.to_thread.run_sync(
            verify_oidc_token, token, self._settings, self._jwks
        )
        repo_ok, repo_wait = self._repo_limiter.check(claims.repository_id)
        if not repo_ok:
            return coded("rate_limited", headers={"Retry-After": str(repo_wait)})
        body = _parse_json_object(raw_body)
        check_claim_consistency(body, claims)
        errors = validate_report_payload(body)
        if errors:
            return coded("schema_invalid", detail=errors[0])
        now = utc_now()

        def _persist() -> IngestOutcome:
            with self._sessions() as db:
                return ingest_report(db, claims=claims, payload=body, raw_body=raw_body, now=now)

        outcome = await anyio.to_thread.run_sync(_persist)
        log_event(
            _LOGGER,
            "report_ingested",
            jti=claims.jti,
            repository=claims.repository,
            tag=claims.tag,
            status=outcome.status,
            http_status=outcome.http_status,
            report_id=outcome.report_id,
            duration_ms=round((time.monotonic() - started) * 1000, 2),
        )
        return json_model(
            IngestResponse(
                report_id=outcome.report_id,
                status=outcome.status,
                findings_summary=outcome.findings_summary,
            ),
            status_code=outcome.http_status,
        )

    async def post_report(self, request: Request) -> Response:
        """Ingest a tag-time deviation report authenticated by GitHub Actions OIDC.

        Args:
            request: Incoming HTTP request with Bearer JWT and JSON body.

        Returns:
            JSONResponse with status 201, 200, or 202, or RFC 9457 error.
        """
        allowed, retry_after = self._ip_limiter.check(client_ip(request, self._settings))
        if not allowed:
            return coded("rate_limited", headers={"Retry-After": str(retry_after)})
        try:
            return await self._ingest_from_request(request)
        except OidcError as exc:
            log_event(
                _LOGGER,
                "report_rejected",
                code=exc.code,
                detail=exc.detail,
                ip=client_ip(request, self._settings),
            )
            return coded(exc.code, detail=exc.detail)

    def get_repos(self, request: Request) -> Response:
        """List all tracked repositories with latest tag and counts.

        Args:
            request: Incoming authenticated session request.

        Returns:
            JSON list of RepoSummary objects.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            items = list_repos(db)
        return json_model_list(list(items), status_code=200)

    def get_repo(self, owner: str, name: str, request: Request) -> Response:
        """Return summary metadata for a single repository.

        Args:
            owner: GitHub owner or organization.
            name: Repository name.
            request: Incoming authenticated session request.

        Returns:
            RepoSummary JSON response or 404 problem.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            summary = get_repo_by_name(db, f"{owner}/{name}")
        if summary is None:
            return coded("not_found")
        return json_model(summary, status_code=200)

    def get_repo_reports(self, owner: str, name: str, request: Request) -> Response:
        """Return tag report history for a repository newest first.

        Args:
            owner: GitHub owner or organization.
            name: Repository name.
            request: Incoming authenticated session request.

        Returns:
            JSON list of ReportListItem or 404 problem.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            items = list_repo_reports(db, f"{owner}/{name}")
        if items is None:
            return coded("not_found")
        return json_model_list(list(items), status_code=200)

    def get_report(self, report_id: int, request: Request) -> Response:
        """Return full detail for one report.

        Args:
            report_id: Report primary key.
            request: Incoming authenticated session request.

        Returns:
            ReportDetail JSON response or 404 problem.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            detail = get_report_detail(db, report_id)
        if detail is None:
            return coded("not_found")
        return json_model(detail, status_code=200)

    def diff_reports(
        self,
        report_id: int,
        request: Request,
        against: Annotated[int, Query(ge=1)],
    ) -> Response:
        """Compare deviations between baseline report (`against`) and `report_id`.

        Args:
            report_id: Target report primary key.
            request: Incoming authenticated session request.
            against: Baseline report primary key.

        Returns:
            ReportDiffResponse JSON or 404 problem.
        """
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            result = get_report_diff(db, target_id=report_id, against_id=against)
        if result is None:
            return coded("not_found")
        return json_model(result, status_code=200)

    def get_deviations(
        self,
        request: Request,
        params: Annotated[DeviationQueryParams, Query()],
    ) -> Response:
        """List current deviations across all tracked repositories.

        Args:
            request: Incoming authenticated session request.
            params: Query filter and pagination parameters.

        Returns:
            Cursor-paginated DeviationsPage JSON response.
        """
        after_id: int | None = None
        if params.cursor is not None:
            try:
                after_id = decode_id_cursor(params.cursor)
            except ValueError:
                return coded("invalid_cursor")
        with self._sessions() as db:
            if authenticate_request(request, db, self._settings) is None:
                return coded("unauthenticated")
            page = query_current_deviations(
                db,
                DeviationFilter(
                    gid=params.gid,
                    repo=params.repo,
                    finding=params.finding,
                    review_before=params.review_before,
                    review_after=params.review_after,
                    sort=params.sort,
                    after_id=after_id,
                ),
                limit=params.limit,
            )
        return json_model(page, status_code=200)


def build_reports_router(
    settings: Settings,
    session_factory: sessionmaker[Session],
    *,
    jwks_cache: JwksCache,
    ip_limiter: SlidingWindowLimiter,
    repo_limiter: SlidingWindowLimiter,
) -> APIRouter:
    """Build `/api/v1` router for reports, repositories, and deviations.

    Args:
        settings: Runtime settings.
        session_factory: SQLAlchemy session factory.
        jwks_cache: OIDC JWKS cache instance.
        ip_limiter: Pre-crypto per-IP rate limiter.
        repo_limiter: Post-verify per-repository rate limiter.

    Returns:
        Configured FastAPI APIRouter.
    """
    ctrl = _ReportsController(
        settings,
        session_factory,
        jwks_cache=jwks_cache,
        ip_limiter=ip_limiter,
        repo_limiter=repo_limiter,
    )
    router = APIRouter(prefix="/api/v1", tags=["reports"])
    router.add_api_route(
        "/reports",
        ctrl.post_report,
        methods=["POST"],
        response_model=IngestResponse,
        status_code=201,
        responses={200: {"model": IngestResponse}, 202: {"model": IngestResponse}},
    )
    router.add_api_route(
        "/repos", ctrl.get_repos, methods=["GET"], response_model=list[RepoSummary]
    )
    router.add_api_route(
        "/repos/{owner}/{name}", ctrl.get_repo, methods=["GET"], response_model=RepoSummary
    )
    router.add_api_route(
        "/repos/{owner}/{name}/reports",
        ctrl.get_repo_reports,
        methods=["GET"],
        response_model=list[ReportListItem],
    )
    router.add_api_route(
        "/reports/{report_id}", ctrl.get_report, methods=["GET"], response_model=ReportDetail
    )
    router.add_api_route(
        "/reports/{report_id}/diff",
        ctrl.diff_reports,
        methods=["GET"],
        response_model=ReportDiffResponse,
    )
    router.add_api_route(
        "/deviations", ctrl.get_deviations, methods=["GET"], response_model=DeviationsPage
    )
    return router

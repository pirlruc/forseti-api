"""Full-text ranked search, facet counts, detail, and version history for guardrails."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import ColumnElement, Float, Numeric, case, cast, func, literal, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from forseti.jsonutil import loads_object
from forseti.models import (
    Category,
    CurrentDeviationView,
    Guardrail,
    GuardrailVersion,
    Pack,
    Threshold,
)


class GuardrailVersionItem(BaseModel):
    """Imported guardrails version summary."""

    id: int
    tag: str
    commit_sha: str
    index_sha256: str
    imported_at: str
    is_latest: bool


class PackItem(BaseModel):
    """Guardrail pack metadata."""

    dir: str
    prefix: str
    kind: str
    title: str
    languages: list[str]


class CategoryItem(BaseModel):
    """Guardrail category token and label."""

    token: str
    label: str


class ThresholdItem(BaseModel):
    """Threshold default attached to a guardrail or pack."""

    pack_dir: str
    key: str
    default_value: str
    gid: str | None


class GuardrailListItem(BaseModel):
    """Guardrail search result row."""

    id: int
    gid: str
    version_tag: str
    pack_dir: str
    kind: str
    prefix: str
    category: str
    section: str
    text: str
    rationale: str | None
    languages: list[str]
    deprecated: bool
    source_path: str
    source_line: int
    rank: float


class FacetBucket(BaseModel):
    """Single facet value and matching count."""

    value: str
    count: int


class FacetsResponse(BaseModel):
    """Facet counts across pack, kind, language, and category."""

    version_tag: str | None
    packs: list[FacetBucket]
    kinds: list[FacetBucket]
    languages: list[FacetBucket]
    categories: list[FacetBucket]


class GuardrailSearchPage(BaseModel):
    """Cursor-paginated search response for guardrails."""

    version_tag: str | None
    items: list[GuardrailListItem]
    next_cursor: str | None


class GuardrailHistoryEntry(BaseModel):
    """Text snapshot of a guardrail across an imported version."""

    version_tag: str
    commit_sha: str
    section: str
    text: str
    rationale: str | None
    deprecated: bool
    source_path: str
    source_line: int


class GuardrailDeviationRef(BaseModel):
    """Current deviation reference shown on a guardrail detail page."""

    repo_full_name: str
    report_id: int
    report_tag: str
    key: str | None
    org_default: str | None
    repo_value: str | None
    why: str
    owner: str
    epic: str
    review: str
    findings: list[str]


class GuardrailDetailResponse(BaseModel):
    """Full guardrail detail with thresholds, current deviations, and version history."""

    guardrail: GuardrailListItem
    thresholds: list[ThresholdItem]
    current_deviations: list[GuardrailDeviationRef]
    history: list[GuardrailHistoryEntry]


@dataclass(frozen=True)
class SearchFilters:
    """Filter inputs for guardrail catalog queries."""

    q: str | None = None
    pack: str | None = None
    kind: str | None = None
    language: str | None = None
    category: str | None = None
    version: str | None = None
    deprecated: bool | None = None


def encode_search_cursor(rank: float, gid: str) -> str:
    """Encode `(rank, gid)` into an opaque base64 cursor.

    Args:
        rank: Search relevance score of the last item.
        gid: Guardrail ID of the last item.

    Returns:
        URL-safe base64 cursor string.
    """
    payload = json.dumps({"r": round(rank, 8), "g": gid}).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def decode_search_cursor(cursor: str) -> tuple[float, str]:
    """Decode an opaque search cursor into `(rank, gid)`.

    Args:
        cursor: URL-safe base64 cursor string.

    Returns:
        Tuple `(rank, gid)`.

    Raises:
        ValueError: When cursor is malformed.
    """
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        parsed = loads_object(raw)
    except Exception as exc:
        raise ValueError("invalid_cursor") from exc
    if (
        not isinstance(parsed, dict)
        or not isinstance(parsed.get("r"), (int, float))
        or not isinstance(parsed.get("g"), str)
    ):
        raise ValueError("invalid_cursor")
    return float(parsed["r"]), str(parsed["g"])


def resolve_version(db: Session, version_tag: str | None) -> GuardrailVersion | None:
    """Resolve an explicit version tag or fall back to the latest imported version.

    Args:
        db: Active database session.
        version_tag: Optional requested version tag.

    Returns:
        Matching GuardrailVersion row or None when catalog is empty or tag missing.
    """
    if version_tag:
        return db.scalar(select(GuardrailVersion).where(GuardrailVersion.tag == version_tag))
    return db.scalar(select(GuardrailVersion).where(GuardrailVersion.is_latest.is_(True)))


def _rank_expression(query: str) -> ColumnElement[float]:
    """Build SQLAlchemy search relevance expression for query.

    Args:
        query: Trimmed search query string (may be empty).

    Returns:
        Float SQL expression computing combined exact/prefix GID and ts_rank_cd score.
    """
    if not query:
        return cast(literal(0.0), Float)
    tsq = func.websearch_to_tsquery("english", query)
    boost = case(
        (func.upper(Guardrail.gid) == query.upper(), literal(10.0)),
        (Guardrail.gid.ilike(f"%{query}%"), literal(2.0)),
        else_=literal(0.0),
    )
    return cast(boost + func.ts_rank_cd(Guardrail.search, tsq), Float)


def _search_predicates(
    version_id: int,
    filters: SearchFilters,
) -> list[ColumnElement[bool]]:
    """Build version and optional filter predicates for a Guardrail query.

    Args:
        version_id: Target GuardrailVersion ID.
        filters: SearchFilters instance.

    Returns:
        List of SQLAlchemy boolean column expressions.
    """
    preds: list[ColumnElement[bool]] = [Guardrail.version_id == version_id]
    query = (filters.q or "").strip()
    if query:
        tsq = func.websearch_to_tsquery("english", query)
        preds.append(
            or_(
                Guardrail.search.op("@@")(tsq),
                Guardrail.gid.ilike(f"%{query}%"),
            )
        )
    if filters.pack:
        preds.append(Guardrail.pack_dir == filters.pack)
    if filters.kind:
        preds.append(Guardrail.kind == filters.kind)
    if filters.language:
        preds.append(literal(filters.language) == func.any(Guardrail.languages))
    if filters.category:
        preds.append(Guardrail.category == filters.category)
    if filters.deprecated is not None:
        preds.append(Guardrail.deprecated == filters.deprecated)
    return preds


def _to_guardrail_item(row: Guardrail, version_tag: str, rank: float) -> GuardrailListItem:
    """Convert a Guardrail ORM row and rank into a GuardrailListItem DTO.

    Args:
        row: Persisted Guardrail row.
        version_tag: Tag string of the row's version.
        rank: Computed relevance score.

    Returns:
        Populated GuardrailListItem DTO.
    """
    return GuardrailListItem(
        id=row.id,
        gid=row.gid,
        version_tag=version_tag,
        pack_dir=row.pack_dir,
        kind=row.kind,
        prefix=row.prefix,
        category=row.category,
        section=row.section,
        text=row.text,
        rationale=row.rationale,
        languages=list(row.languages),
        deprecated=row.deprecated,
        source_path=row.source_path,
        source_line=row.source_line,
        rank=rank,
    )


def search_guardrails(
    db: Session,
    filters: SearchFilters,
    *,
    cursor: tuple[float, str] | None = None,
    limit: int = 50,
) -> GuardrailSearchPage:
    """Search guardrails with full-text ranking, filters, and cursor pagination.

    Args:
        db: Active database session.
        filters: Query and facet filters.
        cursor: Optional `(rank, gid)` continuation cursor.
        limit: Page size limit (1..200).

    Returns:
        GuardrailSearchPage with matching items and optional next_cursor.
    """
    version = resolve_version(db, filters.version)
    if version is None:
        return GuardrailSearchPage(version_tag=None, items=[], next_cursor=None)

    query = (filters.q or "").strip()
    rank_expr = _rank_expression(query)
    rounded_rank = func.round(cast(rank_expr, Numeric), 8)
    preds = _search_predicates(version.id, filters)
    stmt = select(Guardrail, rank_expr.label("rank")).where(*preds)
    if cursor is not None:
        cursor_rank = func.round(cast(literal(cursor[0]), Numeric), 8)
        stmt = stmt.where(
            or_(
                rounded_rank < cursor_rank,
                (rounded_rank == cursor_rank) & (Guardrail.gid > cursor[1]),
            )
        )
    rows = db.execute(
        stmt.order_by(rounded_rank.desc(), Guardrail.gid.asc()).limit(limit + 1)
    ).all()
    has_more = len(rows) > limit
    items = [_to_guardrail_item(row[0], version.tag, float(row[1])) for row in rows[:limit]]
    next_cursor = (
        encode_search_cursor(items[-1].rank, items[-1].gid) if has_more and items else None
    )
    return GuardrailSearchPage(version_tag=version.tag, items=items, next_cursor=next_cursor)


def _facet_counts(
    db: Session,
    version_id: int,
    filters: SearchFilters,
    column: InstrumentedAttribute[str],
) -> list[FacetBucket]:
    """Aggregate sorted facet counts for one Guardrail column.

    Args:
        db: Active database session.
        version_id: Target version ID.
        filters: Active search query filters.
        column: Column expression to group by.

    Returns:
        Sorted list of FacetBucket items.
    """
    preds = _search_predicates(version_id, filters)
    stmt = select(column, func.count(Guardrail.id)).where(*preds)
    rows = db.execute(stmt.group_by(column).order_by(column.asc())).all()
    return [FacetBucket(value=str(val), count=int(cnt)) for val, cnt in rows]


def compute_facets(
    db: Session,
    *,
    version_tag: str | None = None,
    q: str | None = None,
) -> FacetsResponse:
    """Compute facet counts per pack, kind, language, and category.

    Args:
        db: Active database session.
        version_tag: Optional version tag (defaults to latest).
        q: Optional search query restricting the facet universe.

    Returns:
        FacetsResponse with sorted facet buckets.
    """
    version = resolve_version(db, version_tag)
    if version is None:
        return FacetsResponse(version_tag=None, packs=[], kinds=[], languages=[], categories=[])
    filters = SearchFilters(q=q, version=version.tag)
    preds = _search_predicates(version.id, filters)
    lang_lists = db.scalars(select(Guardrail.languages).where(*preds)).all()
    lang_counts: dict[str, int] = {}
    for langs in lang_lists:
        for lang in langs:
            lang_counts[lang] = lang_counts.get(lang, 0) + 1
    languages = [FacetBucket(value=k, count=v) for k, v in sorted(lang_counts.items())]
    return FacetsResponse(
        version_tag=version.tag,
        packs=_facet_counts(db, version.id, filters, Guardrail.pack_dir),
        kinds=_facet_counts(db, version.id, filters, Guardrail.kind),
        languages=languages,
        categories=_facet_counts(db, version.id, filters, Guardrail.category),
    )


def _current_deviations_for_gid(db: Session, gid: str) -> list[GuardrailDeviationRef]:
    """Query current_deviations rows matching a specific guardrail ID.

    Args:
        db: Active database session.
        gid: Target guardrail ID.

    Returns:
        Sorted list of GuardrailDeviationRef items.
    """
    rows = db.scalars(
        select(CurrentDeviationView)
        .where(CurrentDeviationView.gid == gid)
        .order_by(CurrentDeviationView.repo_full_name.asc(), CurrentDeviationView.id.asc())
    ).all()
    return [
        GuardrailDeviationRef(
            repo_full_name=row.repo_full_name,
            report_id=row.report_id,
            report_tag=row.report_tag,
            key=row.key,
            org_default=row.org_default,
            repo_value=row.repo_value,
            why=row.why,
            owner=row.owner,
            epic=row.epic,
            review=row.review.isoformat(),
            findings=list(row.findings),
        )
        for row in rows
    ]


def get_guardrail_detail(
    db: Session,
    *,
    gid: str,
    version_tag: str | None = None,
) -> GuardrailDetailResponse | None:
    """Fetch full guardrail detail, thresholds, current deviations, and version history.

    Args:
        db: Active database session.
        gid: Guardrail ID (e.g. `PY-TEST-002`).
        version_tag: Optional version tag (defaults to latest).

    Returns:
        GuardrailDetailResponse or None when guardrail does not exist in target version.
    """
    version = resolve_version(db, version_tag)
    if version is None:
        return None
    row = db.scalar(
        select(Guardrail).where(Guardrail.version_id == version.id, Guardrail.gid == gid)
    )
    if row is None:
        return None

    item = _to_guardrail_item(row, version.tag, 1.0)
    thresh_rows = db.scalars(
        select(Threshold)
        .where(Threshold.version_id == version.id, Threshold.gid == gid)
        .order_by(Threshold.key.asc())
    ).all()
    thresholds = [
        ThresholdItem(pack_dir=t.pack_dir, key=t.key, default_value=t.default_value, gid=t.gid)
        for t in thresh_rows
    ]
    hist_rows = db.execute(
        select(GuardrailVersion, Guardrail)
        .join(Guardrail, Guardrail.version_id == GuardrailVersion.id)
        .where(Guardrail.gid == gid)
        .order_by(GuardrailVersion.imported_at.desc(), GuardrailVersion.id.desc())
    ).all()
    history = [
        GuardrailHistoryEntry(
            version_tag=ver.tag,
            commit_sha=ver.commit_sha,
            section=gr.section,
            text=gr.text,
            rationale=gr.rationale,
            deprecated=gr.deprecated,
            source_path=gr.source_path,
            source_line=gr.source_line,
        )
        for ver, gr in hist_rows
    ]
    return GuardrailDetailResponse(
        guardrail=item,
        thresholds=thresholds,
        current_deviations=_current_deviations_for_gid(db, gid),
        history=history,
    )


def list_versions(db: Session) -> list[GuardrailVersionItem]:
    """List all imported guardrail versions newest first.

    Args:
        db: Active database session.

    Returns:
        List of GuardrailVersionItem DTOs.
    """
    rows = db.scalars(
        select(GuardrailVersion).order_by(
            GuardrailVersion.is_latest.desc(),
            GuardrailVersion.imported_at.desc(),
            GuardrailVersion.id.desc(),
        )
    ).all()
    return [
        GuardrailVersionItem(
            id=r.id,
            tag=r.tag,
            commit_sha=r.commit_sha,
            index_sha256=r.index_sha256,
            imported_at=r.imported_at.isoformat(),
            is_latest=r.is_latest,
        )
        for r in rows
    ]


def list_packs(db: Session, version_tag: str | None = None) -> list[PackItem]:
    """List packs for the target or latest version.

    Args:
        db: Active database session.
        version_tag: Optional version tag.

    Returns:
        Sorted list of PackItem objects.
    """
    version = resolve_version(db, version_tag)
    if version is None:
        return []
    rows = db.scalars(
        select(Pack).where(Pack.version_id == version.id).order_by(Pack.dir.asc())
    ).all()
    return [
        PackItem(
            dir=r.dir,
            prefix=r.prefix,
            kind=r.kind,
            title=r.title,
            languages=list(r.languages),
        )
        for r in rows
    ]


def list_categories(db: Session, version_tag: str | None = None) -> list[CategoryItem]:
    """List categories for the target or latest version.

    Args:
        db: Active database session.
        version_tag: Optional version tag.

    Returns:
        Sorted list of CategoryItem objects.
    """
    version = resolve_version(db, version_tag)
    if version is None:
        return []
    rows = db.scalars(
        select(Category).where(Category.version_id == version.id).order_by(Category.token.asc())
    ).all()
    return [CategoryItem(token=r.token, label=r.label) for r in rows]

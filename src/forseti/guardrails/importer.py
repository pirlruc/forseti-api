"""Schema-validated, idempotent guardrails catalog importer."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from forseti.auth.service import utc_now
from forseti.catalog_lock import lock_catalog_exclusive
from forseti.guardrails.schemas import validate_catalog_index
from forseti.jsonutil import loads_object
from forseti.models import Category, Guardrail, GuardrailVersion, Pack, Threshold
from forseti.reports.findings import serialize_threshold_value
from forseti.reports.ingest import recompute_pending_reports

_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([A-Za-z0-9.]+))?$")


class ImportErrorDetail(RuntimeError):
    """Raised when an index payload fails JSON or schema validation."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def semver_sort_key(tag: str) -> tuple[int, int, int, int, str]:
    """Build a deterministic ordering key for semantic version tags.

    Args:
        tag: Version tag string (e.g. `1.21.0` or `0.0.0-synthetic`).

    Returns:
        Sortable tuple where final releases sort higher than prereleases.
    """
    match = _SEMVER_RE.match(tag.strip())
    if match is None:
        return (-1, -1, -1, 0, tag)
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    prerelease = match.group(4)
    is_final = 1 if prerelease is None else 0
    return (major, minor, patch, is_final, prerelease or "")


@dataclass(frozen=True)
class ImportResult:
    """Outcome of importing a guardrails catalog index."""

    version_id: int
    tag: str
    commit_sha: str
    index_sha256: str
    created: bool
    guardrail_count: int
    resolved_reports: int


def _refresh_latest_flag(db: Session) -> None:
    """Set is_latest=True on the highest semantic version row only."""
    versions = list(db.scalars(select(GuardrailVersion)).all())
    if not versions:
        return
    winner = max(versions, key=lambda v: (semver_sort_key(v.tag), v.imported_at, v.id))
    db.execute(update(GuardrailVersion).values(is_latest=False))
    db.flush()
    db.execute(
        update(GuardrailVersion).where(GuardrailVersion.id == winner.id).values(is_latest=True)
    )
    db.flush()


def _parse_index(raw_bytes: bytes) -> dict[str, object]:
    """Decode and JSON-Schema-validate raw index bytes.

    Args:
        raw_bytes: Raw UTF-8 JSON bytes.

    Returns:
        Validated top-level dictionary.

    Raises:
        ImportErrorDetail: On JSON syntax or schema validation failure.
    """
    try:
        parsed = loads_object(raw_bytes)
    except ValueError as exc:
        raise ImportErrorDetail("schema_invalid", "Index must be valid UTF-8 JSON.") from exc
    errors = validate_catalog_index(parsed)
    if errors or not isinstance(parsed, dict):
        msg = errors[0] if errors else "Index must be a JSON object."
        raise ImportErrorDetail("schema_invalid", msg)
    return {str(k): v for k, v in parsed.items()}


def _reject_duplicates(payload: dict[str, object]) -> None:
    """Refuse an index that repeats a pack, category, or guardrail.

    Args:
        payload: Validated index dictionary.

    Raises:
        ImportErrorDetail: With code `schema_invalid` naming the first duplicate.
    """
    for section, field in (("packs", "dir"), ("categories", "token"), ("guardrails", "id")):
        seen: set[str] = set()
        for entry in _as_dict_list(payload.get(section)):
            value = str(entry[field])
            if value in seen:
                raise ImportErrorDetail("schema_invalid", f"Duplicate {field} {value!r}.")
            seen.add(value)


def _as_dict_list(value: object) -> list[dict[str, object]]:
    """Coerce a validated list of JSON objects into typed dicts.

    Args:
        value: Candidate list object.

    Returns:
        List of string-keyed dictionaries.
    """
    if not isinstance(value, list):
        return []
    return [{str(k): v for k, v in item.items()} for item in value if isinstance(item, dict)]


def _as_str_list(value: object) -> list[str]:
    """Coerce a validated list of strings into list[str].

    Args:
        value: Candidate list object.

    Returns:
        List of strings.
    """
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _insert_guardrails_and_thresholds(
    db: Session,
    version_id: int,
    entries: list[dict[str, object]],
) -> int:
    """Insert guardrail rows and deduplicated pack thresholds for a version.

    Args:
        db: Active database session.
        version_id: GuardrailVersion primary key.
        entries: Validated list of guardrail dictionaries.

    Returns:
        Number of inserted guardrail rows.
    """
    seen_thresholds: set[tuple[str, str, str]] = set()
    for item in entries:
        source_obj = item.get("source")
        source_dict: dict[str, object] = (
            {str(k): v for k, v in source_obj.items()} if isinstance(source_obj, dict) else {}
        )
        rationale_raw = item.get("rationale")
        gid = str(item["id"])
        pack_dir = str(item["pack"])
        db.add(
            Guardrail(
                version_id=version_id,
                gid=gid,
                pack_dir=pack_dir,
                kind=str(item["kind"]),
                prefix=str(item["prefix"]),
                category=str(item["category"]),
                section=str(item["section"]),
                text=str(item["text"]),
                rationale=str(rationale_raw) if isinstance(rationale_raw, str) else None,
                languages=_as_str_list(item.get("languages")),
                deprecated=bool(item.get("deprecated", False)),
                source_path=str(source_dict.get("path", "")),
                source_line=int(str(source_dict.get("line", 1))),
            )
        )
        for thresh in _as_dict_list(item.get("thresholds")):
            key = str(thresh["key"])
            pair = (pack_dir, key, gid)
            if pair in seen_thresholds:
                continue
            seen_thresholds.add(pair)
            default_str = serialize_threshold_value(thresh.get("default")) or ""
            db.add(
                Threshold(
                    version_id=version_id,
                    pack_dir=pack_dir,
                    key=key,
                    default_value=default_str,
                    gid=gid,
                )
            )
    return len(entries)


def _reuse_version(db: Session, existing: GuardrailVersion, today: date) -> ImportResult:
    """Finish an import whose content is already stored.

    Reports that an earlier race left pending for this version are resolved here.

    Args:
        db: Active database session.
        existing: Version with the same index digest.
        today: Reference UTC date for review findings.

    Returns:
        ImportResult with `created=False`.
    """
    count = db.scalar(select(func.count(Guardrail.id)).where(Guardrail.version_id == existing.id))
    resolved = recompute_pending_reports(
        db, version_id=existing.id, commit_sha=existing.commit_sha, today=today
    )
    db.commit()
    return ImportResult(
        version_id=existing.id,
        tag=existing.tag,
        commit_sha=existing.commit_sha,
        index_sha256=existing.index_sha256,
        created=False,
        guardrail_count=count or 0,
        resolved_reports=resolved,
    )


def _check_tag(tag: str, expected: str | None) -> None:
    """Refuse an index published under another version's tag.

    Args:
        tag: Version declared by the index.
        expected: Requested tag, or None when the caller did not ask for one.

    Raises:
        ImportErrorDetail: With code `tag_mismatch` when they differ.
    """
    if expected is not None and tag.removeprefix("v") != expected.removeprefix("v"):
        raise ImportErrorDetail(
            "tag_mismatch", f"Release {expected!r} contains the index of version {tag!r}."
        )


def import_index_bytes(
    db: Session,
    raw_bytes: bytes,
    *,
    expected_tag: str | None = None,
    now: datetime | None = None,
) -> ImportResult:
    """Validate and idempotently import a guardrails catalog index into Postgres.

    Args:
        db: Active database session.
        raw_bytes: Raw UTF-8 JSON bytes of the catalog index.
        expected_tag: Version tag the index must declare, when known.
        now: Optional UTC timestamp override.

    Returns:
        ImportResult summarizing version metadata and resolved pending reports.

    Raises:
        ImportErrorDetail: On invalid JSON/schema, an unexpected tag, or a version conflict.
    """
    payload = _parse_index(raw_bytes)
    _reject_duplicates(payload)
    tag = str(payload["guardrails_version"])
    _check_tag(tag, expected_tag)
    ts = now or utc_now()
    lock_catalog_exclusive(db)
    digest = hashlib.sha256(raw_bytes).hexdigest()
    existing = db.scalar(select(GuardrailVersion).where(GuardrailVersion.index_sha256 == digest))
    if existing is not None:
        return _reuse_version(db, existing, ts.date())

    commit_sha = str(payload["commit"])
    if (
        db.scalar(
            select(GuardrailVersion.id).where(
                or_(GuardrailVersion.tag == tag, GuardrailVersion.commit_sha == commit_sha)
            )
        )
        is not None
    ):
        raise ImportErrorDetail(
            "version_conflict",
            f"Version {tag!r} or commit {commit_sha!r} already imported.",
        )
    version = GuardrailVersion(
        tag=tag,
        commit_sha=commit_sha,
        index_sha256=digest,
        imported_at=ts,
        is_latest=False,
    )
    db.add(version)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ImportErrorDetail(
            "version_conflict",
            f"Version tag {tag!r} or commit {commit_sha!r} conflicts with existing import.",
        ) from exc

    for pack in _as_dict_list(payload.get("packs")):
        db.add(
            Pack(
                version_id=version.id,
                dir=str(pack["dir"]),
                prefix=str(pack["prefix"]),
                kind=str(pack["kind"]),
                title=str(pack["title"]),
                languages=_as_str_list(pack.get("languages")),
            )
        )
    for cat in _as_dict_list(payload.get("categories")):
        db.add(Category(version_id=version.id, token=str(cat["token"]), label=str(cat["label"])))

    count = _insert_guardrails_and_thresholds(
        db, version.id, _as_dict_list(payload.get("guardrails"))
    )
    _refresh_latest_flag(db)
    resolved = recompute_pending_reports(
        db,
        version_id=version.id,
        commit_sha=commit_sha,
        today=ts.date(),
    )
    db.commit()
    return ImportResult(
        version_id=version.id,
        tag=tag,
        commit_sha=commit_sha,
        index_sha256=digest,
        created=True,
        guardrail_count=count,
        resolved_reports=resolved,
    )

"""ORM models for tracked repos, tag reports, deviations, and current_deviations view."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from forseti.models.base import Base, ViewBase


class Repo(Base):
    """Consuming GitHub repository keyed by stable GitHub repository ID."""

    __tablename__ = "repos"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    github_repository_id: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_report_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Report(Base):
    """Tag-time deviation report submitted via GitHub Actions OIDC."""

    __tablename__ = "reports"
    __table_args__ = (
        UniqueConstraint("repo_id", "tag", "sha", name="uq_reports_repo_tag_sha"),
        CheckConstraint("status IN ('accepted', 'pending_version')", name="ck_reports_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    repo_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("repos.id", ondelete="CASCADE"),
        nullable=False,
    )
    tag: Mapped[str] = mapped_column(Text, nullable=False)
    sha: Mapped[str] = mapped_column(Text, nullable=False)
    ref: Mapped[str] = mapped_column(Text, nullable=False)
    workflow_ref: Mapped[str] = mapped_column(Text, nullable=False)
    run_id: Mapped[str] = mapped_column(Text, nullable=False)
    run_attempt: Mapped[str] = mapped_column(Text, nullable=False)
    guardrails_commit: Mapped[str | None] = mapped_column(Text, nullable=True)
    guardrails_version_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("guardrail_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    payload_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)


class Deviation(Base):
    """Individual guardrail deviation entry stored for a report."""

    __tablename__ = "deviations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("reports.id", ondelete="CASCADE"),
        nullable=False,
    )
    gid: Mapped[str] = mapped_column(Text, nullable=False)
    key: Mapped[str | None] = mapped_column(Text, nullable=True)
    org_default: Mapped[str | None] = mapped_column(Text, nullable=True)
    repo_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    why: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    epic: Mapped[str] = mapped_column(Text, nullable=False)
    approved_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    review: Mapped[date] = mapped_column(Date, nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    findings: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)


class CurrentDeviationView(ViewBase):
    """Read-only ORM mapping for the current_deviations SQL view."""

    __tablename__ = "current_deviations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    report_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    repo_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    repo_full_name: Mapped[str] = mapped_column(Text, nullable=False)
    report_tag: Mapped[str] = mapped_column(Text, nullable=False)
    report_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    report_status: Mapped[str] = mapped_column(Text, nullable=False)
    gid: Mapped[str] = mapped_column(Text, nullable=False)
    key: Mapped[str | None] = mapped_column(Text, nullable=True)
    org_default: Mapped[str | None] = mapped_column(Text, nullable=True)
    repo_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    why: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    epic: Mapped[str] = mapped_column(Text, nullable=False)
    approved_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    review: Mapped[date] = mapped_column(Date, nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    findings: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)

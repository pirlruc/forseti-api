"""Guardrails catalog ORM models: versions, packs, categories, guardrails, thresholds."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from forseti.models.base import Base


class GuardrailVersion(Base):
    """Imported snapshot of a guardrails release index."""

    __tablename__ = "guardrail_versions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tag: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    commit_sha: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    index_sha256: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Pack(Base):
    """Guardrail pack belonging to a specific imported version."""

    __tablename__ = "packs"

    version_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("guardrail_versions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    dir: Mapped[str] = mapped_column(Text, primary_key=True)
    prefix: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    languages: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)


class Category(Base):
    """Guardrail category token belonging to a specific imported version."""

    __tablename__ = "categories"

    version_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("guardrail_versions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    token: Mapped[str] = mapped_column(Text, primary_key=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)


class Guardrail(Base):
    """Individual guardrail principle within an imported version."""

    __tablename__ = "guardrails"
    __table_args__ = (UniqueConstraint("version_id", "gid", name="uq_guardrails_version_gid"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("guardrail_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    gid: Mapped[str] = mapped_column(Text, nullable=False)
    pack_dir: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    prefix: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    section: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    languages: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    deprecated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_path: Mapped[str] = mapped_column(Text, nullable=False)
    source_line: Mapped[int] = mapped_column(Integer, nullable=False)
    search: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('english', coalesce(gid, '')), 'A') || "
            "setweight(to_tsvector('english', coalesce(section, '')), 'B') || "
            "setweight(to_tsvector('english', coalesce(text, '')), 'C')",
            persisted=True,
        ),
    )


class Threshold(Base):
    """Numeric or enum default threshold for a pack within an imported version."""

    __tablename__ = "thresholds"
    __table_args__ = (
        UniqueConstraint(
            "version_id",
            "pack_dir",
            "key",
            "gid",
            name="uq_thresholds_version_pack_key_gid",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("guardrail_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    pack_dir: Mapped[str] = mapped_column(Text, nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    default_value: Mapped[str] = mapped_column(Text, nullable=False)
    gid: Mapped[str | None] = mapped_column(Text, nullable=True)

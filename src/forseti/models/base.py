"""Declarative base classes for Forseti tables and read-only views."""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base for Forseti Postgres tables managed by Alembic."""


class ViewBase(DeclarativeBase):
    """Separate declarative base for read-only Postgres views managed by Alembic."""

"""Opaque keyset cursors for the deviations list."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy import ColumnElement, UnaryExpression

from forseti.jsonutil import decode_cursor_object
from forseti.models import CurrentDeviationView

DeviationSort = Literal["id_asc", "review_asc", "review_desc"]
MAX_ROW_ID = 2**63 - 1


@dataclass(frozen=True)
class DeviationCursor:
    """Position of the last served row: every column the sort order uses."""

    sort: DeviationSort
    row_id: int
    review: date | None = None


def encode_deviation_cursor(cursor: DeviationCursor) -> str:
    """Encode a page position into an opaque URL-safe cursor.

    Args:
        cursor: Position of the last returned row.

    Returns:
        Base64 URL-safe cursor string.
    """
    body: dict[str, object] = {"id": cursor.row_id}
    if cursor.sort != "id_asc" and cursor.review is not None:
        body |= {"sort": cursor.sort, "review": cursor.review.isoformat()}
    return base64.urlsafe_b64encode(json.dumps(body).encode("utf-8")).decode("ascii")


def decode_deviation_cursor(raw: str, sort: DeviationSort) -> DeviationCursor:
    """Decode a cursor and check that it belongs to the requested sort order.

    Args:
        raw: Base64 URL-safe cursor string.
        sort: Sort order of the current request.

    Returns:
        Decoded page position.

    Raises:
        ValueError: When the cursor is malformed or was issued for another sort order.
    """
    parsed = decode_cursor_object(raw)
    row_id = parsed.get("id")
    if type(row_id) is not int or not 0 <= row_id <= MAX_ROW_ID:
        raise ValueError("invalid_cursor")
    if parsed.get("sort", "id_asc") != sort:
        raise ValueError("invalid_cursor")
    if sort == "id_asc":
        return DeviationCursor(sort=sort, row_id=row_id)
    review = date.fromisoformat(str(parsed.get("review")))
    return DeviationCursor(sort=sort, row_id=row_id, review=review)


def after_cursor(cursor: DeviationCursor) -> ColumnElement[bool]:
    """Build the predicate that selects rows after a page position.

    Args:
        cursor: Position of the last returned row.

    Returns:
        SQLAlchemy boolean predicate.
    """
    view = CurrentDeviationView
    if cursor.review is None:
        return view.id > cursor.row_id
    beyond = (
        view.review > cursor.review if cursor.sort == "review_asc" else view.review < cursor.review
    )
    return beyond | ((view.review == cursor.review) & (view.id > cursor.row_id))


def order_columns(
    sort: DeviationSort,
) -> tuple[UnaryExpression[date] | UnaryExpression[int], ...]:
    """Return ORDER BY columns matching `after_cursor` for a sort order.

    Args:
        sort: Requested sort order.

    Returns:
        ORDER BY expressions ending in the unique row ID.
    """
    view = CurrentDeviationView
    if sort == "review_asc":
        return (view.review.asc(), view.id.asc())
    if sort == "review_desc":
        return (view.review.desc(), view.id.asc())
    return (view.id.asc(),)

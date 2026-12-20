"""Exception handlers that keep framework errors in problem+json format."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DataError
from starlette.exceptions import HTTPException
from starlette.responses import Response

from forseti.errors import FieldError, ValidationProblem, coded, finish, problem
from forseti.logging import log_event

_LOGGER = logging.getLogger("forseti.errors")
_STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    404: "not_found",
    405: "method_not_allowed",
    413: "body_too_large",
}


def _on_invalid_request(_request: Request, exc: Exception) -> Response:
    """Answer requests that fail parameter or body validation.

    Args:
        _request: Incoming request.
        exc: RequestValidationError.

    Returns:
        422 problem response that never repeats the submitted values.
    """
    errors: Sequence[object] = exc.errors() if isinstance(exc, RequestValidationError) else ()
    body = ValidationProblem(detail=[FieldError.model_validate(error) for error in errors])
    return finish(
        Response(body.model_dump_json(), status_code=422, media_type="application/problem+json")
    )


def _on_unstorable_value(_request: Request, _exc: Exception) -> Response:
    """Answer values Postgres cannot represent, such as NUL characters.

    Args:
        _request: Incoming request.
        _exc: SQLAlchemy DataError.

    Returns:
        422 problem response.
    """
    return coded("invalid_request")


def _on_http_exception(_request: Request, exc: Exception) -> Response:
    """Answer routing errors such as an unknown path or method.

    Args:
        _request: Incoming request.
        exc: Starlette HTTPException.

    Returns:
        Problem response with the original status and headers.
    """
    if not isinstance(exc, HTTPException):
        return coded("internal_error")
    headers = dict(exc.headers) if exc.headers else None
    code = _STATUS_CODES.get(exc.status_code)
    if code is not None:
        return coded(code, headers=headers)
    return problem(exc.status_code, "http_error", str(exc.detail), headers=headers)


def _on_unexpected(request: Request, exc: Exception) -> Response:
    """Log an unhandled exception and answer without internals.

    Args:
        request: Incoming request.
        exc: Unhandled exception.

    Returns:
        500 problem response.
    """
    log_event(
        _LOGGER,
        "unhandled_error",
        error=type(exc).__name__,
        method=request.method,
        path=request.url.path,
    )
    return coded("internal_error")


def install_error_handlers(app: FastAPI) -> None:
    """Register every exception handler on the application.

    Args:
        app: FastAPI application.
    """
    app.add_exception_handler(RequestValidationError, _on_invalid_request)
    app.add_exception_handler(DataError, _on_unstorable_value)
    app.add_exception_handler(HTTPException, _on_http_exception)
    app.add_exception_handler(Exception, _on_unexpected)

"""Interactive authentication endpoints: login, logout, and current user."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from forseti.auth.gate import authenticate_request, client_ip, csrf_valid
from forseti.auth.service import LoginDeps, UserView, attempt_login, drop_session
from forseti.errors import coded, finish, json_model
from forseti.settings import Settings


class LoginRequest(BaseModel):
    """Credentials submitted to POST /api/v1/auth/login."""

    username: Annotated[str, Field(min_length=1, max_length=128)]
    password: Annotated[str, Field(min_length=1, max_length=256)]


class LoginResponse(BaseModel):
    """Response returned on successful sign-in."""

    user: UserView


def _set_auth_cookies(
    response: Response,
    settings: Settings,
    session_token: str,
    csrf_token: str,
) -> None:
    """Attach session and CSRF cookies with secure defaults.

    Args:
        response: Outgoing HTTP response.
        settings: Runtime settings.
        session_token: Raw session token value.
        csrf_token: Raw CSRF token value.
    """
    max_age = settings.session_ttl_hours * 3600
    response.set_cookie(
        key=settings.session_cookie_name(),
        value=session_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
        max_age=max_age,
    )
    response.set_cookie(
        key=settings.csrf_cookie_name(),
        value=csrf_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
        max_age=max_age,
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    """Clear session and CSRF cookies on sign-out.

    Args:
        response: Outgoing HTTP response.
        settings: Runtime settings.
    """
    response.delete_cookie(
        key=settings.session_cookie_name(),
        path="/",
        secure=settings.cookie_secure,
        samesite="strict",
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name(),
        path="/",
        secure=settings.cookie_secure,
        samesite="strict",
    )


class _AuthController:
    """Route handlers for interactive session authentication."""

    def __init__(
        self,
        settings: Settings,
        deps: LoginDeps,
        session_factory: sessionmaker[Session],
    ) -> None:
        self._settings = settings
        self._deps = deps
        self._sessions = session_factory

    def login(self, body: LoginRequest, request: Request) -> Response:
        """Sign in with username and password and issue session + CSRF cookies.

        Args:
            body: Submitted username and password.
            request: Incoming FastAPI request.

        Returns:
            JSONResponse with user profile and cookies, or RFC 9457 error.
        """
        with self._sessions() as db:
            outcome = attempt_login(
                db,
                self._deps,
                username=body.username,
                password=body.password,
                ip=client_ip(request, self._settings),
            )
        if isinstance(outcome, str):
            return coded(outcome)
        user, raw_session, raw_csrf = outcome
        resp = json_model(LoginResponse(user=user), status_code=200)
        _set_auth_cookies(resp, self._settings, raw_session, raw_csrf)
        return resp

    def logout(self, request: Request) -> Response:
        """Revoke the active session and clear cookies.

        Args:
            request: Incoming FastAPI request.

        Returns:
            Empty 204 response or RFC 9457 error.
        """
        with self._sessions() as db:
            auth = authenticate_request(request, db, self._settings)
            if auth is None:
                return coded("unauthenticated")
            if not csrf_valid(request, auth, self._settings):
                return coded("csrf_invalid")
            drop_session(db, self._settings, auth.raw_token)
        resp = finish(Response(status_code=204))
        _clear_auth_cookies(resp, self._settings)
        return resp

    def me(self, request: Request) -> Response:
        """Return the currently authenticated user profile.

        Args:
            request: Incoming FastAPI request.

        Returns:
            UserView JSON response or 401 problem response.
        """
        with self._sessions() as db:
            auth = authenticate_request(request, db, self._settings)
        if auth is None:
            return coded("unauthenticated")
        return json_model(auth.user, status_code=200)


def build_auth_router(
    settings: Settings,
    deps: LoginDeps,
    session_factory: sessionmaker[Session],
) -> APIRouter:
    """Build the `/api/v1/auth` FastAPI router.

    Args:
        settings: Runtime settings.
        deps: Login dependencies including throttle and clock.
        session_factory: SQLAlchemy session factory.

    Returns:
        Configured APIRouter instance.
    """
    ctrl = _AuthController(settings, deps, session_factory)
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
    router.add_api_route("/login", ctrl.login, methods=["POST"], response_model=LoginResponse)
    router.add_api_route("/logout", ctrl.logout, methods=["POST"], status_code=204)
    router.add_api_route("/me", ctrl.me, methods=["GET"], response_model=UserView)
    return router

"""Tunnel scoping middleware, client IP resolution, and session/CSRF dependencies."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request, Response
from sqlalchemy.orm import Session
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from forseti.auth.service import UserView, resolve_user, utc_now
from forseti.auth.tokens import tokens_match
from forseti.errors import SECURITY_HEADERS, coded
from forseti.settings import Settings, normalize_path

_TUNNEL_HEADERS: tuple[str, ...] = ("cf-connecting-ip", "cf-ray", "cdn-loop")


class TunnelScopeGate:
    """ASGI middleware enforcing §5.2 dual-layer (method, path) tunnel isolation."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self._app = app
        self._allowed = settings.public_route_set()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Reject non-allowlisted requests arriving with Cloudflare Tunnel headers.

        Args:
            scope: ASGI connection scope.
            receive: ASGI receive callable.
            send: ASGI send callable.
        """
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if any(name in headers for name in _TUNNEL_HEADERS):
            method = str(scope.get("method", "")).upper()
            path = normalize_path(str(scope.get("path", "/")))
            if (method, path) not in self._allowed:
                response = coded("not_found")
                await response(scope, receive, send)
                return
        await self._app(scope, receive, send)


class SecurityHeadersMiddleware:
    """ASGI middleware ensuring every HTTP response carries baseline security headers."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Stamp baseline security headers onto every HTTP response start message.

        Args:
            scope: ASGI connection scope.
            receive: ASGI receive callable.
            send: ASGI send callable.
        """
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path = str(scope.get("path", "/"))
        is_api = path.startswith("/api/")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for key, value in SECURITY_HEADERS.items():
                    if key not in headers:
                        headers[key] = value
                if is_api and "cache-control" not in headers:
                    headers["cache-control"] = "no-store"
            await send(message)

        await self._app(scope, receive, send_with_headers)


def client_ip(request: Request, settings: Settings) -> str:
    """Resolve client IP respecting the FORSETI_TRUSTED_PROXY setting.

    Args:
        request: Incoming FastAPI request.
        settings: Runtime settings.

    Returns:
        Client IP address string.
    """
    if settings.trusted_proxy:
        cf_ip = request.headers.get("cf-connecting-ip", "").strip()
        if cf_ip:
            return cf_ip
        xff = request.headers.get("x-forwarded-for", "").strip()
        if xff:
            return xff.split(",", 1)[0].strip()
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


@dataclass(frozen=True)
class AuthContext:
    """Resolved authenticated user and session CSRF digest."""

    user: UserView
    csrf_hash: bytes
    raw_token: str


def authenticate_request(
    request: Request,
    db: Session,
    settings: Settings,
) -> AuthContext | None:
    """Authenticate an interactive request from its session cookie.

    Args:
        request: Incoming HTTP request.
        db: Active database session.
        settings: Runtime settings.

    Returns:
        AuthContext when a live session cookie is present, otherwise None.
    """
    raw_token = request.cookies.get(settings.session_cookie_name())
    if not raw_token:
        return None
    resolved = resolve_user(db, settings, raw_token, utc_now())
    if resolved is None:
        return None
    user, csrf_hash = resolved
    return AuthContext(user=user, csrf_hash=csrf_hash, raw_token=raw_token)


def csrf_valid(request: Request, auth: AuthContext, settings: Settings) -> bool:
    """Verify the x-csrf-token header matches the active session CSRF digest.

    Args:
        request: Incoming mutating request.
        auth: Authenticated session context.
        settings: Runtime settings.

    Returns:
        True when header matches stored CSRF HMAC digest.
    """
    submitted = request.headers.get("x-csrf-token")
    return tokens_match(settings.session_secret, auth.csrf_hash, submitted)


def require_auth_and_csrf(
    request: Request,
    db: Session,
    settings: Settings,
) -> tuple[AuthContext | None, Response | None]:
    """Authenticate an interactive request and verify its CSRF token.

    Args:
        request: Incoming mutating HTTP request.
        db: Active database session.
        settings: Runtime settings.

    Returns:
        `(auth, None)` on success, or `(None, error_response)` on failure.
    """
    auth = authenticate_request(request, db, settings)
    if auth is None:
        return None, coded("unauthenticated")
    if not csrf_valid(request, auth, settings):
        return None, coded("csrf_invalid")
    return auth, None

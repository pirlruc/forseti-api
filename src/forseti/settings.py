"""Application configuration loaded from FORSETI_* environment variables."""

from __future__ import annotations

import posixpath
from ipaddress import IPv4Network, IPv6Network, ip_network

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_OIDC_JWKS_URL = "https://token.actions.githubusercontent.com/.well-known/jwks"
DEFAULT_OIDC_ISSUER = "https://token.actions.githubusercontent.com"
DEFAULT_PUBLIC_PATHS = "POST:/api/v1/reports,GET:/api/v1/healthz"
_BARE_PATH_DEFAULT_METHODS: dict[str, str] = {
    "/api/v1/reports": "POST",
    "/api/v1/healthz": "GET",
}


def normalize_path(path: str) -> str:
    """Normalize a URL path for allow-list matching.

    Args:
        path: Raw HTTP request path.

    Returns:
        Normalized POSIX path without trailing slash (except root).
    """
    normalized = posixpath.normpath(path or "/")
    if not normalized.startswith("/"):
        normalized = "/" + normalized
    if len(normalized) > 1 and normalized.endswith("/"):
        normalized = normalized[:-1]
    return normalized


class Settings(BaseSettings):
    """Runtime settings for the Forseti API service."""

    model_config = SettingsConfigDict(
        env_prefix="FORSETI_",
        extra="ignore",
        frozen=True,
    )

    env: str = Field(default="production")
    database_url: str = Field(
        default="postgresql+psycopg://forseti:forseti-test-password@127.0.0.1:54330/forseti"
    )
    oidc_audience: str = Field(default="")
    oidc_jwks_url: str = Field(default=DEFAULT_OIDC_JWKS_URL)
    allowed_owners: str = Field(default="pirlruc")
    public_paths: str = Field(default=DEFAULT_PUBLIC_PATHS)
    guardrails_token: str = Field(default="")
    guardrails_repo: str = Field(default="pirlruc/guardrails")
    guardrails_api_base: str = Field(default="https://api.github.com")
    session_secret: str = Field(default="")
    session_ttl_hours: int = Field(default=24)
    cookie_secure: bool = Field(default=True)
    trusted_proxy: bool = Field(default=False)
    trusted_proxies: str = Field(default="")
    web_root: str = Field(default="/app/web")
    ip_rate_limit_per_min: int = Field(default=60)
    repo_rate_limit_per_min: int = Field(default=30)

    def allowed_owner_set(self) -> frozenset[str]:
        """Parse comma-separated allowed GitHub repository owners.

        Returns:
            Case-folded set of allowed owner names.
        """
        return frozenset(
            item.strip().casefold() for item in self.allowed_owners.split(",") if item.strip()
        )

    def public_route_set(self) -> frozenset[tuple[str, str]]:
        """Parse allowed (method, path) pairs for tunnel-originated requests.

        Returns:
            Frozen set of uppercase HTTP method and normalized path tuples.
        """
        routes: set[tuple[str, str]] = set()
        for raw in self.public_paths.split(","):
            entry = raw.strip()
            if not entry:
                continue
            if ":" in entry:
                method, path = entry.split(":", 1)
                routes.add((method.strip().upper(), normalize_path(path.strip())))
            else:
                norm = normalize_path(entry)
                method = _BARE_PATH_DEFAULT_METHODS.get(norm, "GET")
                routes.add((method, norm))
        return frozenset(routes)

    def trusted_proxy_networks(self) -> tuple[IPv4Network | IPv6Network, ...]:
        """Parse the addresses and CIDR ranges allowed to forward client IPs.

        Returns:
            Parsed networks, empty when none are configured. A malformed entry
            raises ValueError, which `check_runtime` turns into a startup refusal.
        """
        entries = (item.strip() for item in self.trusted_proxies.split(","))
        return tuple(ip_network(entry) for entry in entries if entry)

    def session_cookie_name(self) -> str:
        """Return the session cookie name appropriate for cookie_secure.

        Returns:
            `__Host-forseti_session` when secure, else `forseti_session`.
        """
        return "__Host-forseti_session" if self.cookie_secure else "forseti_session"

    def csrf_cookie_name(self) -> str:
        """Return the CSRF cookie name appropriate for cookie_secure.

        Returns:
            `__Host-forseti_csrf` when secure, else `forseti_csrf`.
        """
        return "__Host-forseti_csrf" if self.cookie_secure else "forseti_csrf"

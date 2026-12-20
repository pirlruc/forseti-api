"""Client address resolution behind reverse proxies."""

from __future__ import annotations

from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address

from fastapi import Request

from forseti.settings import Settings

type _Address = IPv4Address | IPv6Address
type _Networks = tuple[IPv4Network | IPv6Network, ...]


def _parse(raw: str) -> _Address | None:
    """Parse an address, unwrapping IPv4-mapped IPv6.

    Args:
        raw: Candidate address text.

    Returns:
        Parsed address or None.
    """
    try:
        parsed = ip_address(raw.strip())
    except ValueError:
        return None
    return getattr(parsed, "ipv4_mapped", None) or parsed


def _is_trusted(address: _Address, networks: _Networks) -> bool:
    """Report whether an address belongs to a configured proxy.

    Args:
        address: Parsed address.
        networks: Trusted proxy networks.

    Returns:
        True when any network contains the address.
    """
    return any(address in network for network in networks)


def _forwarded_client(hops: list[str], networks: _Networks) -> str | None:
    """Walk forwarded hops from the trusted end to the first unknown address.

    Args:
        hops: `X-Forwarded-For` entries, client first.
        networks: Trusted proxy networks.

    Returns:
        Client address, or None when no hop is a usable address.
    """
    client: str | None = None
    for hop in reversed(hops):
        address = _parse(hop)
        if address is None:
            break
        client = str(address)
        if not _is_trusted(address, networks):
            break
    return client


def _split_hops(request: Request) -> list[str]:
    """Collect forwarded hops across repeated headers.

    Args:
        request: Incoming request.

    Returns:
        Non-empty entries in header order.
    """
    joined = ",".join(request.headers.getlist("x-forwarded-for"))
    return [hop.strip() for hop in joined.split(",") if hop.strip()]


def _may_forward(peer: str, settings: Settings, networks: _Networks) -> bool:
    """Report whether forwarding headers from a peer count.

    Args:
        peer: TCP peer address text.
        settings: Runtime settings.
        networks: Trusted proxy networks.

    Returns:
        True when the peer is a configured proxy, or the legacy flag accepts any peer.
    """
    if not networks:
        return settings.trusted_proxy
    address = _parse(peer)
    return address is not None and _is_trusted(address, networks)


def _cloudflare_client(request: Request) -> str | None:
    """Read the address Cloudflare reports when no hop list was forwarded.

    Args:
        request: Incoming request.

    Returns:
        Client address or None.
    """
    address = _parse(request.headers.get("cf-connecting-ip", ""))
    return str(address) if address is not None else None


def client_ip(request: Request, settings: Settings) -> str:
    """Resolve the client address without believing values a client can set.

    `trusted_proxies` limits forwarding headers to known peers. The older
    `trusted_proxy` flag accepts any peer, so it reads only the last hop, which
    the nearest proxy appended.

    Args:
        request: Incoming request.
        settings: Runtime settings.

    Returns:
        Client IP address string, or `unknown`.
    """
    peer = request.client.host if request.client is not None else ""
    networks = settings.trusted_proxy_networks()
    forwarded: str | None = None
    if _may_forward(peer, settings, networks):
        forwarded = _forwarded_client(_split_hops(request), networks)
        forwarded = forwarded or _cloudflare_client(request)
    return forwarded or peer or "unknown"

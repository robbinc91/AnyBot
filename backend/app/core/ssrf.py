"""SSRF validation for user- and admin-supplied provider base URLs (architecture §13)."""

import asyncio
import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urlparse

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
ResolverFunc = Callable[[str, int], list[IPAddress]]

_BLOCKED_METADATA_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "metadata.azure.internal",
        "metadata.tencentyun.com",
        "metadata.aliyun.com",
    }
)

_ALWAYS_BLOCKED_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("169.254.0.0/16"),  # IPv4 link-local / cloud metadata
    ipaddress.ip_network("fe80::/10"),  # IPv6 link-local
    ipaddress.ip_network("0.0.0.0/8"),  # unspecified / "this host"
    ipaddress.ip_network("::/128"),  # IPv6 unspecified
    ipaddress.ip_network("100.100.100.200/32"),  # Alibaba Cloud metadata
    ipaddress.ip_network("fd00:ec2::254/128"),  # AWS EC2 IPv6 metadata
)

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")


class SSRFBlockedError(ValueError):
    """Raised when a URL fails SSRF safety checks."""


def _unwrap_ip(ip: IPAddress) -> IPAddress:
    """Unwrap IPv4-mapped IPv6 addresses (e.g. ::ffff:169.254.169.254)."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _is_always_blocked(ip: IPAddress) -> bool:
    unwrapped = _unwrap_ip(ip)
    if unwrapped.is_link_local or unwrapped.is_unspecified or unwrapped.is_multicast:
        return True
    return any(unwrapped in net for net in _ALWAYS_BLOCKED_NETWORKS)


def _is_private_or_loopback(ip: IPAddress) -> bool:
    unwrapped = _unwrap_ip(ip)
    if unwrapped.is_loopback or unwrapped.is_private or unwrapped.is_reserved:
        return True
    if isinstance(unwrapped, ipaddress.IPv4Address) and unwrapped in _CGNAT_NETWORK:
        return True
    return False


def check_ip_allowed(ip: IPAddress, *, allow_private: bool) -> None:
    """Raise SSRFBlockedError if an IP violates the SSRF policy."""
    if _is_always_blocked(ip):
        raise SSRFBlockedError(
            "Provider base URL targets a blocked link-local or metadata address."
        )
    if not allow_private and _is_private_or_loopback(ip):
        raise SSRFBlockedError(
            "Provider base URL targets a private or loopback address, which is not permitted."
        )


def _default_sync_resolve(host: str, port: int) -> list[IPAddress]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips: list[IPAddress] = []
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        raw_ip = sockaddr[0]
        # Strip IPv6 zone identifier if present (e.g. fe80::1%eth0).
        if "%" in raw_ip:
            raw_ip = raw_ip.split("%", 1)[0]
        ips.append(ipaddress.ip_address(raw_ip))
    return ips


async def validate_provider_base_url(
    url: str,
    *,
    allow_private: bool,
    resolver: ResolverFunc | None = None,
    require_resolution: bool = False,
) -> str:
    """Validate scheme, host, and resolved IPs of a provider base_url.

    Link-local and cloud metadata addresses are blocked for everyone.
    Loopback and RFC1918 private addresses are allowed only when allow_private=True
    (Admin providers, or standard users when allow_user_local_providers is enabled).
    """
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise SSRFBlockedError("Provider base URL must use http:// or https://.")
    if not parsed.hostname:
        raise SSRFBlockedError("Provider base URL must include a valid hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise SSRFBlockedError("Provider base URL must not contain embedded credentials.")

    host = parsed.hostname.strip().lower().rstrip(".")
    if host in _BLOCKED_METADATA_HOSTS:
        raise SSRFBlockedError("Provider base URL targets a blocked cloud metadata host.")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    # Check literal IP directly (also handles decimal/hex? ip_address handles standard IPv4/IPv6).
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        check_ip_allowed(literal_ip, allow_private=allow_private)
        return cleaned.rstrip("/")

    # Block obvious localhost names for standard users even if DNS resolution is skipped.
    if not allow_private and (host == "localhost" or host.endswith(".localhost")):
        raise SSRFBlockedError(
            "Provider base URL targets a private or loopback address, which is not permitted."
        )

    # Resolve hostname and verify every returned address.
    try:
        if resolver is not None:
            ips = resolver(host, port)
        else:
            loop = asyncio.get_running_loop()
            ips = await loop.run_in_executor(None, _default_sync_resolve, host, port)
    except (socket.gaierror, OSError) as exc:
        if require_resolution:
            raise SSRFBlockedError("Provider host could not be resolved safely.") from exc
        return cleaned.rstrip("/")

    for ip in ips:
        check_ip_allowed(ip, allow_private=allow_private)

    return cleaned.rstrip("/")

"""SSRF validation for provider base URLs (§13) and strict pinned-IP web_fetch (§10.4, §14)."""

import asyncio
import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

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
_IPV6_ULA_NETWORK = ipaddress.ip_network("fc00::/7")


class SSRFBlockedError(ValueError):
    """Raised when a URL fails SSRF safety checks."""


@dataclass(frozen=True)
class PinnedURL:
    url: str
    scheme: str
    host: str
    port: int
    pinned_ip: IPAddress
    path_and_query: str


@dataclass(frozen=True)
class PinnedFetchResponse:
    final_url: str
    status_code: int
    content_type: str
    body: bytes
    truncated: bool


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
    if isinstance(unwrapped, ipaddress.IPv6Address) and unwrapped in _IPV6_ULA_NETWORK:
        return True
    return False


def check_ip_allowed(ip: IPAddress, *, allow_private: bool, context: str = "URL") -> None:
    """Raise SSRFBlockedError if an IP violates the SSRF policy."""
    if _is_always_blocked(ip):
        raise SSRFBlockedError(f"{context} targets a blocked link-local or metadata address.")
    if not allow_private and _is_private_or_loopback(ip):
        raise SSRFBlockedError(
            f"{context} targets a private or loopback address, which is not permitted."
        )


def _default_sync_resolve(host: str, port: int) -> list[IPAddress]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips: list[IPAddress] = []
    seen: set[IPAddress] = set()
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        raw_ip = sockaddr[0]
        if "%" in raw_ip:
            raw_ip = raw_ip.split("%", 1)[0]
        addr = ipaddress.ip_address(raw_ip)
        if addr not in seen:
            seen.add(addr)
            ips.append(addr)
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

    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        check_ip_allowed(literal_ip, allow_private=allow_private, context="Provider base URL")
        return cleaned.rstrip("/")

    if not allow_private and (host == "localhost" or host.endswith(".localhost")):
        raise SSRFBlockedError(
            "Provider base URL targets a private or loopback address, which is not permitted."
        )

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
        check_ip_allowed(ip, allow_private=allow_private, context="Provider base URL")

    return cleaned.rstrip("/")


async def validate_and_resolve_public_url(
    url: str,
    *,
    resolver: ResolverFunc | None = None,
) -> PinnedURL:
    """Strictly validate a public URL for web_fetch (NO admin bypass, §10.4 & §14).

    Blocks non-HTTP(S) schemes, embedded credentials, cloud metadata hosts, localhost,
    loopback, RFC1918, CGNAT, link-local, IPv6 ULA, multicast, unspecified, reserved,
    and IPv4-mapped IPv6 equivalents. Fails closed if DNS resolution returns no IPs or fails.
    """
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise SSRFBlockedError("Only http:// and https:// URLs are permitted.")
    if not parsed.hostname:
        raise SSRFBlockedError("URL must include a valid hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise SSRFBlockedError("URLs with embedded credentials are not permitted.")

    host = parsed.hostname.strip().lower().rstrip(".")
    if host in _BLOCKED_METADATA_HOSTS:
        raise SSRFBlockedError("URL targets a blocked cloud metadata host.")
    if host == "localhost" or host.endswith(".localhost"):
        raise SSRFBlockedError("URL targets a loopback address, which is not permitted.")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    path_and_query = f"{path}?{parsed.query}" if parsed.query else path

    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        check_ip_allowed(literal_ip, allow_private=False, context="Fetch URL")
        unwrapped = _unwrap_ip(literal_ip)
        return PinnedURL(
            url=cleaned,
            scheme=parsed.scheme,
            host=host,
            port=port,
            pinned_ip=unwrapped,
            path_and_query=path_and_query,
        )

    try:
        if resolver is not None:
            ips = resolver(host, port)
        else:
            loop = asyncio.get_running_loop()
            ips = await loop.run_in_executor(None, _default_sync_resolve, host, port)
    except (socket.gaierror, OSError) as exc:
        raise SSRFBlockedError("Hostname could not be resolved.") from exc

    if not ips:
        raise SSRFBlockedError("Hostname did not resolve to any IP address.")

    for ip in ips:
        check_ip_allowed(ip, allow_private=False, context="Fetch URL")

    pinned = _unwrap_ip(ips[0])
    return PinnedURL(
        url=cleaned,
        scheme=parsed.scheme,
        host=host,
        port=port,
        pinned_ip=pinned,
        path_and_query=path_and_query,
    )


def _format_ip_for_url(ip: IPAddress) -> str:
    if isinstance(ip, ipaddress.IPv6Address):
        return f"[{ip}]"
    return str(ip)


def _build_host_header(scheme: str, host: str, port: int) -> str:
    host_part = f"[{host}]" if ":" in host else host
    default_port = 443 if scheme == "https" else 80
    if port == default_port:
        return host_part
    return f"{host_part}:{port}"


async def pinned_fetch(
    url: str,
    *,
    timeout: float = 15.0,  # noqa: ASYNC109
    max_bytes: int = 2_000_000,
    max_redirects: int = 5,
    resolver: ResolverFunc | None = None,
    transport_override: httpx.AsyncBaseTransport | None = None,
    user_agent: str = "AnyBot/0.2 (+self-hosted)",
) -> PinnedFetchResponse:
    """Fetch a public URL while pinning each hop to its validated IP (DNS-rebinding safe)."""
    current_url = url.strip()
    timeout_cfg = httpx.Timeout(timeout, connect=min(timeout, 10.0))

    async with httpx.AsyncClient(
        timeout=timeout_cfg,
        follow_redirects=False,
        transport=transport_override,
    ) as client:
        for hop in range(max_redirects + 1):
            pinned = await validate_and_resolve_public_url(current_url, resolver=resolver)
            ip_host = _format_ip_for_url(pinned.pinned_ip)
            default_port = 443 if pinned.scheme == "https" else 80
            netloc = ip_host if pinned.port == default_port else f"{ip_host}:{pinned.port}"

            parsed = urlparse(pinned.url)
            connect_url = urlunparse(
                (pinned.scheme, netloc, parsed.path or "/", parsed.params, parsed.query, "")
            )
            headers = {
                "Host": _build_host_header(pinned.scheme, pinned.host, pinned.port),
                "User-Agent": user_agent,
                "Accept": (
                    "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.5"
                ),
            }
            extensions: dict[str, object] = {}
            if pinned.scheme == "https":
                extensions["sni_hostname"] = pinned.host

            async with client.stream(
                "GET",
                connect_url,
                headers=headers,
                extensions=extensions,
            ) as resp:
                if resp.is_redirect:
                    location = resp.headers.get("location")
                    if not location:
                        raise SSRFBlockedError("Redirect response missing Location header.")
                    if hop >= max_redirects:
                        raise SSRFBlockedError(f"Exceeded maximum redirects ({max_redirects}).")
                    current_url = urljoin(pinned.url, location)
                    continue

                content_type = resp.headers.get("content-type", "")
                chunks: list[bytes] = []
                total = 0
                truncated = False
                async for chunk in resp.aiter_bytes():
                    remaining = max_bytes - total
                    if remaining <= 0:
                        truncated = True
                        break
                    if len(chunk) > remaining:
                        chunks.append(chunk[:remaining])
                        total += remaining
                        truncated = True
                        break
                    chunks.append(chunk)
                    total += len(chunk)

                return PinnedFetchResponse(
                    final_url=pinned.url,
                    status_code=resp.status_code,
                    content_type=content_type,
                    body=b"".join(chunks),
                    truncated=truncated,
                )

    raise SSRFBlockedError(f"Exceeded maximum redirects ({max_redirects}).")

"""Strict SSRF-hardened HTTP(S) PDF downloader."""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx

ALLOWED_SCHEMES = {"http", "https"}
DEFAULT_MAX_BYTES = 20 * 1024 * 1024  # 20 MB
DEFAULT_TIMEOUT = 25.0
DEFAULT_MAX_REDIRECTS = 5
USER_AGENT = "PDFTableExtractorActor/1.0 (+https://apify.com/pabloian92/pdf-table-extractor)"

# Explicit CGNAT & cloud metadata ranges in addition to ipaddress.is_global
BLOCKED_NETWORKS = (
    ipaddress.ip_network("100.64.0.0/10"),    # Shared Address Space (RFC 6598 / Tailscale)
    ipaddress.ip_network("169.254.0.0/16"),   # IPv4 Link-Local / Cloud Metadata
    ipaddress.ip_network("192.0.0.0/24"),     # IETF Protocol Assignments
    ipaddress.ip_network("192.0.2.0/24"),     # TEST-NET-1
    ipaddress.ip_network("198.18.0.0/15"),    # Benchmarking
    ipaddress.ip_network("198.51.100.0/24"),  # TEST-NET-2
    ipaddress.ip_network("203.0.113.0/24"),   # TEST-NET-3
    ipaddress.ip_network("fc00::/7"),         # IPv6 Unique Local
    ipaddress.ip_network("fe80::/10"),        # IPv6 Link-Local
)


class SSRFBlockedError(ValueError):
    """Raised when a URL or resolved IP violates SSRF safety rules."""


class PDFDownloadError(RuntimeError):
    """Raised when downloading or validating a remote PDF fails."""


def _pin_request(url: str, ips: list[str]) -> tuple[str, dict[str, str], dict[str, str]]:
    """Return (pinned_url, extra_headers, extensions) so the connection goes to the
    exact IP that was validated, closing the DNS-rebinding window between check and connect.

    TLS SNI and certificate verification keep using the original hostname via the
    ``sni_hostname`` extension; the Host header is preserved.
    """
    parsed = urlparse(url)
    host = parsed.hostname or ""
    try:
        ipaddress.ip_address(host)
        return url, {}, {}  # already an IP literal; nothing to pin
    except ValueError:
        pass
    ip = ips[0]
    ip_host = f"[{ip}]" if ":" in ip else ip
    default_port = 443 if parsed.scheme.lower() == "https" else 80
    netloc = f"{ip_host}:{parsed.port}" if parsed.port else ip_host
    host_header = f"{host}:{parsed.port}" if parsed.port and parsed.port != default_port else host
    pinned = parsed._replace(netloc=netloc).geturl()
    extensions = {"sni_hostname": host} if parsed.scheme.lower() == "https" else {}
    return pinned, {"Host": host_header}, extensions


@dataclass
class DownloadedPDF:
    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    content: bytes


def is_ip_public(ip_str: str) -> bool:
    """Return True only if IP is a globally routable public unicast address."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    # Handle IPv4-mapped IPv6 addresses (e.g. ::ffff:127.0.0.1)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False

    for net in BLOCKED_NETWORKS:
        if ip.version == net.version and ip in net:
            return False

    return True


def validate_public_url(url: str, resolver=socket.getaddrinfo) -> tuple[str, list[str]]:
    """Validate URL syntax and ensure every DNS-resolved IP is globally public."""
    if not isinstance(url, str) or not url.strip():
        raise SSRFBlockedError("URL must be a non-empty string.")

    cleaned = url.strip()
    parsed = urlparse(cleaned)

    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise SSRFBlockedError(f"Unsupported URL scheme '{parsed.scheme}'. Only http and https are allowed.")

    if parsed.username or parsed.password:
        raise SSRFBlockedError("URLs with embedded credentials are not allowed.")

    host = parsed.hostname
    if not host:
        raise SSRFBlockedError("URL is missing a valid hostname.")

    lower_host = host.lower().rstrip(".")
    if lower_host in {"localhost", "localhost.localdomain", "metadata.google.internal"} or lower_host.endswith(
        (".localhost", ".local", ".internal")
    ):
        raise SSRFBlockedError(f"Blocked internal hostname: '{host}'.")

    # Direct IP literal check
    try:
        ipaddress.ip_address(host)
        if not is_ip_public(host):
            raise SSRFBlockedError(f"Blocked non-public IP address: '{host}'.")
        return cleaned, [host]
    except ValueError:
        pass

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        infos = resolver(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise PDFDownloadError(f"DNS resolution failed for '{host}': {exc}") from exc

    resolved_ips = sorted({info[4][0] for info in infos if info and len(info) >= 5})
    if not resolved_ips:
        raise PDFDownloadError(f"No DNS records resolved for '{host}'.")

    for ip_str in resolved_ips:
        if not is_ip_public(ip_str):
            raise SSRFBlockedError(f"Host '{host}' resolved to non-public IP '{ip_str}'.")

    return cleaned, resolved_ips


def _is_pdf_bytes(data: bytes) -> bool:
    """Verify PDF magic header within the first 1024 bytes (per PDF spec)."""
    return b"%PDF-" in data[:1024]


async def safe_fetch_pdf(
    url: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = DEFAULT_TIMEOUT,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    resolver=socket.getaddrinfo,
    transport: httpx.AsyncBaseTransport | None = None,
) -> DownloadedPDF:
    """Download a public PDF with per-hop SSRF validation and streaming size enforcement."""
    current_url, _ = validate_public_url(url, resolver=resolver)

    client_kwargs: dict = {
        "follow_redirects": False,
        "timeout": httpx.Timeout(timeout),
        "headers": {
            "User-Agent": USER_AGENT,
            "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.5",
        },
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    async with httpx.AsyncClient(**client_kwargs) as client:
        for _ in range(max_redirects + 1):
            _, hop_ips = validate_public_url(current_url, resolver=resolver)
            pinned_url, pin_headers, pin_ext = _pin_request(current_url, hop_ips)
            async with client.stream("GET", pinned_url, headers=pin_headers, extensions=pin_ext) as resp:
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("location")
                    if not location:
                        raise PDFDownloadError(f"HTTP {resp.status_code} redirect without Location header.")
                    current_url = urljoin(current_url, location)
                    continue

                if resp.status_code != 200:
                    raise PDFDownloadError(f"HTTP {resp.status_code} when fetching '{current_url}'.")

                content_length = resp.headers.get("content-length")
                if content_length:
                    try:
                        if int(content_length) > max_bytes:
                            raise PDFDownloadError(
                                f"PDF exceeds max allowed size ({int(content_length)} > {max_bytes} bytes)."
                            )
                    except ValueError:
                        pass

                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes(chunk_size=65536):
                    total += len(chunk)
                    if total > max_bytes:
                        raise PDFDownloadError(f"PDF stream exceeded max allowed size ({max_bytes} bytes).")
                    chunks.append(chunk)

                content = b"".join(chunks)
                if not content:
                    raise PDFDownloadError("Downloaded response body is empty.")

                if not _is_pdf_bytes(content):
                    ct = resp.headers.get("content-type", "unknown")
                    raise PDFDownloadError(
                        f"Downloaded resource is not a valid PDF (missing %PDF- header; content-type='{ct}')."
                    )

                return DownloadedPDF(
                    requested_url=url,
                    final_url=current_url,
                    status_code=resp.status_code,
                    content_type=resp.headers.get("content-type", "application/pdf"),
                    content=content,
                )

    raise PDFDownloadError(f"Exceeded maximum redirects ({max_redirects}) while fetching '{url}'.")

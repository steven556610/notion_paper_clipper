from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import requests

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "0.0.0.0"}


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_public_http_url(url: str) -> str:
    """Ensure a URL uses http(s) and resolves only to public, non-local IP addresses (SSRF defense)."""
    if not url or not isinstance(url, str):
        raise ValueError("URL must be a non-empty string")
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme!r}")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host in BLOCKED_HOSTNAMES or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError(f"Blocked local/internal host: {host!r}")

    # Direct IP literal check
    try:
        ipaddress.ip_address(host)
        if _is_forbidden_ip(host):
            raise ValueError(f"Blocked non-public IP address: {host}")
        return cleaned
    except ValueError as exc:
        if "Blocked non-public IP" in str(exc):
            raise

    # DNS resolution check (reject if ANY resolved record points to private/loopback/link-local space)
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Failed to resolve host {host!r}: {exc}") from exc

    if not infos:
        raise ValueError(f"Host {host!r} resolved to no addresses")

    for info in infos:
        addr = info[4][0]
        if _is_forbidden_ip(addr):
            raise ValueError(f"Host {host!r} resolved to forbidden non-public IP: {addr}")

    return cleaned


def safe_fetch_public_bytes(
    url: str,
    *,
    max_bytes: int = 25 * 1024 * 1024,
    timeout: int = 30,
    accept: str = "application/pdf,*/*",
    max_redirects: int = 5,
    require_pdf_header: bool = True,
) -> bytes:
    """Fetch remote bytes while validating initial URL and every redirect hop against SSRF."""
    current_url = validate_public_http_url(url)

    for _ in range(max_redirects + 1):
        resp = requests.get(
            current_url,
            headers={"User-Agent": USER_AGENT, "Accept": accept},
            timeout=timeout,
            stream=True,
            allow_redirects=False,
        )
        if resp.status_code in {301, 302, 303, 307, 308}:
            location = resp.headers.get("Location")
            resp.close()
            if not location:
                return b""
            next_url = urljoin(current_url, location)
            current_url = validate_public_http_url(next_url)
            continue

        if resp.status_code != 200:
            resp.close()
            return b""

        buf = bytearray()
        try:
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                if require_pdf_header and not buf and not chunk.startswith(b"%PDF"):
                    return b""
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    return b""
        finally:
            resp.close()
        return bytes(buf)

    return b""

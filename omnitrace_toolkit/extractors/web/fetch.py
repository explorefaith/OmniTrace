"""Explicit, consent-based public web fetching with timeouts, rate limits and size caps."""

from __future__ import annotations

import ipaddress
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from omnitrace_toolkit.core.utils import utc_now_iso

ALLOWED_CONTENT_TYPES = {
    "text/html",
    "application/xhtml+xml",
    "application/xml",
    "text/xml",
    "application/json",
    "text/plain",
    "application/rss+xml",
    "application/atom+xml",
    "application/ld+json",
}

_RATE_LOCK = threading.Lock()
_LAST_REQUEST = 0.0


class FetchError(RuntimeError):
    """Raised when a URL cannot be fetched safely or fails."""


@dataclass
class FetchedResource:
    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    charset: str | None
    content: bytes
    elapsed_ms: float
    truncated: bool = False
    headers: dict[str, str] = field(default_factory=dict)
    redirect_chain: list[str] = field(default_factory=list)
    fetched_at: str = field(default_factory=utc_now_iso)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "requested_url": self.requested_url,
            "final_url": self.final_url,
            "status_code": self.status_code,
            "content_type": self.content_type,
            "charset": self.charset,
            "bytes_received": len(self.content),
            "truncated": self.truncated,
            "elapsed_ms": round(self.elapsed_ms, 2),
            "headers": dict(self.headers),
            "redirect_chain": list(self.redirect_chain),
            "fetched_at": self.fetched_at,
            "warnings": list(self.warnings),
            "note": "Response was fetched only because the user explicitly requested this URL. No credentials or cookies were sent.",
        }


def validate_public_url(url: str, *, allow_private: bool = False) -> str:
    """Validate scheme and host. Reject embedded credentials and non-HTTP(S)."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise FetchError("URL is empty.")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise FetchError("Only public http:// and https:// URLs are supported.")
    if parsed.username or parsed.password:
        raise FetchError("URLs containing embedded credentials are rejected to avoid leaking secrets.")
    if not parsed.hostname:
        raise FetchError("URL has no hostname.")
    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError as exc:
        raise FetchError(f"Invalid port in URL: {exc}") from exc
    if not allow_private:
        try:
            infos = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise FetchError(f"Could not resolve host {parsed.hostname!r}: {exc}") from exc
        for info in infos:
            address = info[4][0]
            try:
                ip = ipaddress.ip_address(address)
            except ValueError:
                continue
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
                raise FetchError(
                    f"Host {parsed.hostname!r} resolves to non-public address {address}; set web.allow_private_addresses=true only for trusted local targets."
                )
    return cleaned


def _respect_rate_limit(requests_per_minute: float) -> None:
    global _LAST_REQUEST
    if requests_per_minute <= 0:
        return
    interval = 60.0 / requests_per_minute
    with _RATE_LOCK:
        now = time.monotonic()
        wait = interval - (now - _LAST_REQUEST)
        if wait > 0:
            time.sleep(min(wait, 30.0))
        _LAST_REQUEST = time.monotonic()


def _safe_headers(response: Any) -> dict[str, str]:
    """Keep non-sensitive response headers; drop cookies/auth-related ones."""
    keep = {
        "content-type",
        "content-length",
        "content-language",
        "last-modified",
        "date",
        "server",
        "cache-control",
        "etag",
        "location",
    }
    out: dict[str, str] = {}
    for key, value in response.headers.items():
        if key.lower() in keep:
            out[key] = value
    return out


def fetch_url(url: str, options: dict[str, Any] | None = None) -> FetchedResource:
    """Fetch an explicitly selected public URL using GET without credentials.

    Features: configurable timeout, response size cap, redirect limit, content
    type validation, polite rate limiting, no cookies/auth headers, TLS
    verification through requests' default CA bundle.
    """
    options = options or {}
    try:
        import requests  # type: ignore
    except ImportError as exc:
        raise FetchError("The 'requests' package is required for URL fetching.") from exc

    timeout = float(options.get("web_timeout_seconds", 15) or 15)
    max_bytes = int(float(options.get("web_max_response_mb", 5) or 5) * 1024 * 1024)
    max_redirects = int(options.get("web_max_redirects", 5) or 5)
    rpm = float(options.get("web_requests_per_minute", 30) or 30)
    allow_private = bool(options.get("web_allow_private_addresses", False))
    user_agent = str(options.get("web_user_agent") or "OmniTrace/1.0 (+local forensic metadata toolkit)")

    cleaned = validate_public_url(url, allow_private=allow_private)
    _respect_rate_limit(rpm)
    started = time.perf_counter()
    session = requests.Session()
    session.trust_env = False  # do not pick up ambient proxy/auth configuration unexpectedly
    session.max_redirects = max_redirects
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,text/plain;q=0.7,*/*;q=0.1",
        "Accept-Encoding": "gzip, deflate",
    }
    try:
        response = session.get(cleaned, headers=headers, timeout=timeout, stream=True, allow_redirects=True)
    except requests.TooManyRedirects as exc:
        raise FetchError(f"Exceeded maximum redirects ({max_redirects}).") from exc
    except requests.Timeout as exc:
        raise FetchError(f"Request timed out after {timeout:g}s.") from exc
    except requests.RequestException as exc:
        raise FetchError(f"Network error: {type(exc).__name__}: {exc}") from exc

    try:
        final_url = str(response.url)
        if urlparse(final_url).scheme.lower() not in {"http", "https"}:
            raise FetchError("Redirected to a non-HTTP(S) URL; request aborted.")
        if response.status_code in {401, 403}:
            raise FetchError(
                f"HTTP {response.status_code}: access denied. OmniTrace does not bypass login requirements, paywalls or access controls."
            )
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "")
            raise FetchError(f"HTTP 429: rate limited by the remote server{(' (Retry-After: ' + retry_after + ')') if retry_after else ''}.")
        if response.status_code >= 400:
            raise FetchError(f"HTTP {response.status_code} {response.reason or ''}".strip())
        content_type_header = response.headers.get("Content-Type", "")
        content_type = content_type_header.split(";", 1)[0].strip().lower() or "application/octet-stream"
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise FetchError(f"Unsupported content type: {content_type!r}. Only public text/HTML/XML/JSON pages are accepted.")
        declared_length = response.headers.get("Content-Length")
        if declared_length:
            try:
                if int(declared_length) > max_bytes:
                    raise FetchError(f"Response Content-Length ({int(declared_length)} bytes) exceeds limit ({max_bytes} bytes).")
            except ValueError:
                pass
        chunks: list[bytes] = []
        total = 0
        truncated = False
        for chunk in response.iter_content(chunk_size=65536):
            if not chunk:
                continue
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
        content = b"".join(chunks)
        charset = None
        if "charset=" in content_type_header.lower():
            charset = content_type_header.lower().split("charset=", 1)[1].split(";", 1)[0].strip().strip('"\'')
        redirect_chain = [item.url for item in response.history] + [final_url]
        elapsed = (time.perf_counter() - started) * 1000
        warnings: list[str] = []
        if truncated:
            warnings.append(f"Response exceeded {max_bytes} bytes and was truncated.")
        if len(response.history) > 0:
            warnings.append(f"Request followed {len(response.history)} redirect(s); final URL: {final_url}")
        if allow_private:
            parsed_final = urlparse(final_url)
            try:
                infos = socket.getaddrinfo(parsed_final.hostname, parsed_final.port or (443 if parsed_final.scheme == "https" else 80), type=socket.SOCK_STREAM)
                addresses = {info[4][0] for info in infos}
                private = False
                for address in addresses:
                    try:
                        ip = ipaddress.ip_address(address)
                        if ip.is_private or ip.is_loopback or ip.is_link_local:
                            private = True
                    except ValueError:
                        continue
                if private:
                    warnings.append("Target resolved to a private/loopback address; allowed by web.allow_private_addresses configuration.")
            except OSError:
                pass
        return FetchedResource(
            requested_url=cleaned,
            final_url=final_url,
            status_code=int(response.status_code),
            content_type=content_type,
            charset=charset,
            content=content,
            elapsed_ms=elapsed,
            truncated=truncated,
            headers=_safe_headers(response),
            redirect_chain=redirect_chain,
            warnings=warnings,
        )
    finally:
        response.close()
        session.close()


def decode_html_bytes(raw: bytes, declared_charset: str | None = None) -> tuple[str, str, bool]:
    """Decode HTML/XML/JSON bytes using BOM, HTTP charset, meta charset, then sniffing."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace"), "utf-8-sig", False
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace"), "utf-16", False
    candidates: list[str] = []
    if declared_charset:
        candidates.append(declared_charset)
    head = raw[:8192].decode("ascii", errors="ignore")
    meta_match = re.search(r"""charset\s*=\s*["']?\s*([A-Za-z0-9._-]+)""", head, re.IGNORECASE)
    if meta_match:
        candidates.append(meta_match.group(1))
    candidates.extend(["utf-8", "cp1252", "latin-1"])
    seen: set[str] = set()
    for encoding in candidates:
        key = encoding.lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            text = raw.decode(encoding)
            lossy = key not in {"utf-8", "utf-8-sig", "utf-16", "iso-8859-1", "latin-1"}
            # For utf-8 decoding succeeded, there was no loss.
            return text, encoding, lossy and False
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8", True

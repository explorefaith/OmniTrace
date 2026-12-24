"""Public HTML link and image URL extraction."""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

UNSAFE_SCHEMES = {"javascript", "vbscript", "data"}


def classify_url(href: str, resolved: str | None, base_url: str | None) -> tuple[str, str | None]:
    """Return (link_type, scheme) without fetching anything."""
    parsed = urlparse(href.strip())
    scheme = (parsed.scheme or "").lower()
    if scheme in UNSAFE_SCHEMES:
        return "unsafe_scheme", scheme
    if scheme in {"mailto", "tel", "sms"}:
        return "contact", scheme
    if scheme in {"http", "https"}:
        if base_url:
            base_host = (urlparse(base_url).netloc or "").lower()
            target_host = (urlparse(resolved or href).netloc or "").lower()
            if base_host and target_host and base_host == target_host:
                return "external", scheme
        return "external", scheme
    if scheme == "file":
        return "local_file", scheme
    if href.strip().startswith("#"):
        return "fragment", None
    if scheme:
        return "other_scheme", scheme
    return "relative", None


def extract_links(soup: BeautifulSoup, base_url: str | None = None, *, max_links: int = 2000) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    base_host = (urlparse(base_url).netloc or "").lower() if base_url else ""
    for anchor in soup.find_all(["a", "area"], href=True):
        href_raw = str(anchor.get("href") or "").strip()
        if not href_raw:
            continue
        resolved = urljoin(base_url, href_raw) if base_url else href_raw
        link_type, scheme = classify_url(href_raw, resolved, base_url)
        if link_type == "external" and base_host and resolved:
            target_host = (urlparse(resolved).netloc or "").lower()
            if target_host == base_host:
                link_type = "internal"
        text = " ".join(anchor.get_text(" ", strip=True).split())[:400]
        rel_raw = anchor.get("rel") or []
        rel = rel_raw if isinstance(rel_raw, list) else str(rel_raw).split()
        key = (resolved, text)
        if key in seen:
            continue
        seen.add(key)
        links.append(
            {
                "url": resolved,
                "href": href_raw,
                "text": text,
                "title": str(anchor.get("title") or "").strip() or None,
                "type": link_type,
                "scheme": scheme,
                "rel": [str(r) for r in rel],
                "target": anchor.get("target"),
                "hreflang": anchor.get("hreflang"),
                "download": anchor.get("download") is not None,
                "tag": anchor.name,
            }
        )
        if len(links) >= max_links:
            break
    return links


def extract_images(soup: BeautifulSoup, base_url: str | None = None, *, max_images: int = 1000) -> list[dict[str, Any]]:
    images: list[dict[str, Any]] = []
    seen: set[str] = set()
    for img in soup.find_all("img"):
        src = str(img.get("src") or img.get("data-src") or "").strip()
        if not src:
            continue
        resolved = urljoin(base_url, src) if base_url else src
        if resolved in seen:
            continue
        seen.add(resolved)
        images.append(
            {
                "url": resolved,
                "src": src,
                "alt": str(img.get("alt") or "").strip() or None,
                "title": str(img.get("title") or "").strip() or None,
                "width": img.get("width"),
                "height": img.get("height"),
                "loading": img.get("loading"),
                "is_data_uri": src.lower().startswith("data:"),
            }
        )
        if len(images) >= max_images:
            break
    return images

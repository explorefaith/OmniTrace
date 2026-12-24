"""HTML head metadata, Open Graph, Twitter Cards and canonical-link extraction."""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from omnitrace_toolkit.core.utils import timestamp_to_iso


def _meta_map(soup: BeautifulSoup) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    by_name: dict[str, str] = {}
    by_property: dict[str, str] = {}
    by_http_equiv: dict[str, str] = {}
    for tag in soup.find_all("meta"):
        content = tag.get("content")
        if content is None:
            continue
        value = str(content).strip()
        if not value:
            continue
        name = tag.get("name")
        prop = tag.get("property")
        http_equiv = tag.get("http-equiv")
        if name:
            by_name.setdefault(str(name).strip().lower(), value)
        if prop:
            by_property.setdefault(str(prop).strip().lower(), value)
        if http_equiv:
            by_http_equiv.setdefault(str(http_equiv).strip().lower(), value)
    return by_name, by_property, by_http_equiv


def _base_url(soup: BeautifulSoup, base_url: str | None) -> str | None:
    base_tag = soup.find("base", href=True)
    if base_tag is not None:
        href = str(base_tag.get("href") or "").strip()
        if href:
            if base_url:
                return urljoin(base_url, href)
            return href
    return base_url


def extract_page_metadata(soup: BeautifulSoup, base_url: str | None = None) -> dict[str, Any]:
    """Extract head metadata from a parsed page."""
    by_name, by_property, by_http_equiv = _meta_map(soup)
    effective_base = _base_url(soup, base_url)

    title = ""
    if soup.title and soup.title.string:
        title = " ".join(soup.title.string.split())
    elif soup.title:
        title = " ".join(soup.title.get_text(" ", strip=True).split())

    html_tag = soup.find("html")
    language = None
    if html_tag is not None:
        language = html_tag.get("lang") or html_tag.get("xml:lang")
        language = str(language).strip() if language else None

    charset = None
    for tag in soup.find_all("meta"):
        if tag.get("charset"):
            charset = str(tag.get("charset")).strip()
            break
        if str(tag.get("http-equiv") or "").lower() == "content-type":
            content = str(tag.get("content") or "")
            if "charset=" in content.lower():
                charset = content.lower().split("charset=", 1)[1].split(";", 1)[0].strip()
                break

    canonical = None
    canonical_tag = soup.find("link", rel=lambda value: value and "canonical" in ([value] if isinstance(value, str) else value))
    if canonical_tag is not None and canonical_tag.get("href"):
        href = str(canonical_tag.get("href")).strip()
        canonical = urljoin(effective_base, href) if effective_base else href

    favicon = None
    for link in soup.find_all("link", href=True):
        rel = link.get("rel") or []
        rel_text = " ".join(rel).lower() if isinstance(rel, list) else str(rel).lower()
        if "icon" in rel_text:
            href = str(link.get("href")).strip()
            favicon = urljoin(effective_base, href) if effective_base else href
            break

    open_graph = {key[3:]: value for key, value in by_property.items() if key.startswith("og:")}
    twitter = {key[len("twitter:"):]: value for key, value in by_name.items() if key.startswith("twitter:")}
    # Some sites use property="twitter:..." or name="og:...".
    for key, value in by_property.items():
        if key.startswith("twitter:"):
            twitter.setdefault(key[len("twitter:"):], value)
    for key, value in by_name.items():
        if key.startswith("og:"):
            open_graph.setdefault(key[3:], value)

    description = by_name.get("description") or open_graph.get("description") or twitter.get("description")
    author = by_name.get("author") or by_property.get("article:author") or by_name.get("article:author")
    keywords_raw = by_name.get("keywords") or ""
    keywords = [part.strip() for part in keywords_raw.replace(";", ",").split(",") if part.strip()]
    published = timestamp_to_iso(
        by_property.get("article:published_time")
        or by_name.get("date")
        or by_name.get("pubdate")
        or by_name.get("publish-date")
        or by_property.get("og:published_time")
    )
    modified = timestamp_to_iso(
        by_property.get("article:modified_time")
        or by_property.get("og:updated_time")
        or by_name.get("last-modified")
    )

    # Standard meta refresh redirect declaration (not followed).
    refresh = None
    if "refresh" in by_http_equiv:
        refresh = by_http_equiv["refresh"]

    other = {
        key: value
        for key, value in by_name.items()
        if key not in {"description", "author", "keywords", "viewport", "robots", "generator"} and not key.startswith("twitter:")
    }
    return {
        "title": title or None,
        "description": description,
        "author": author,
        "keywords": keywords,
        "language": language,
        "charset": charset,
        "canonical_url": canonical,
        "favicon": favicon,
        "viewport": by_name.get("viewport"),
        "robots": by_name.get("robots"),
        "generator": by_name.get("generator"),
        "application_name": by_name.get("application-name"),
        "theme_color": by_name.get("theme-color"),
        "open_graph": open_graph,
        "twitter_card": twitter,
        "other_meta": other,
        "meta_refresh": refresh,
        "published_time": published,
        "modified_time": modified,
        "base_url": effective_base,
        "timestamps": {"created": published, "modified": modified},
    }


def normalized_metadata(meta: dict[str, Any]) -> dict[str, Any]:
    """Select report-ready fields from the full head metadata."""
    out: dict[str, Any] = {}
    for key in ("title", "description", "author", "language", "canonical_url", "generator"):
        value = meta.get(key)
        if value:
            out[key] = value
    if meta.get("keywords"):
        out["keywords"] = meta["keywords"]
    og = meta.get("open_graph") or {}
    tw = meta.get("twitter_card") or {}
    for key, source in (
        ("og_title", og.get("title")),
        ("og_description", og.get("description")),
        ("og_image", og.get("image")),
        ("og_type", og.get("type")),
        ("og_site_name", og.get("site_name")),
        ("og_url", og.get("url")),
        ("twitter_card", tw.get("card") or tw.get("card_type")),
        ("twitter_title", tw.get("title")),
        ("twitter_image", tw.get("image") or tw.get("image:src")),
    ):
        if source:
            out[key] = source
    if meta.get("published_time"):
        out["created"] = meta["published_time"]
    if meta.get("modified_time"):
        out["modified"] = meta["modified_time"]
    return out

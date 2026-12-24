"""HTML page intelligence: metadata, visible text, headings, links, images, tables, forms, JSON-LD."""

from __future__ import annotations

import json
from typing import Any

from bs4 import BeautifulSoup

from omnitrace_toolkit.core.utils import extract_entities, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.web.fetch import decode_html_bytes
from omnitrace_toolkit.extractors.web.links import extract_images, extract_links
from omnitrace_toolkit.extractors.web.metadata import extract_page_metadata, normalized_metadata
from omnitrace_toolkit.extractors.web.tables import extract_tables

REMOVE_FOR_TEXT = ("script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "embed")


def _visible_text(soup: BeautifulSoup) -> str:
    clone = BeautifulSoup(str(soup), "html.parser")
    for tag in clone.find_all(REMOVE_FOR_TEXT):
        tag.decompose()
    for tag in clone.find_all(attrs={"hidden": True}):
        tag.decompose()
    for tag in clone.find_all(style=lambda value: value and "display:none" in value.replace(" ", "").lower()):
        tag.decompose()
    body = clone.body or clone
    text = body.get_text("\n", strip=True)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _headings(soup: BeautifulSoup) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        text = " ".join(tag.get_text(" ", strip=True).split())
        if text:
            out.append({"level": int(tag.name[1]), "text": text[:500], "id": tag.get("id")})
        if len(out) >= 500:
            break
    return out


def _scripts_and_styles(soup: BeautifulSoup) -> dict[str, Any]:
    scripts: list[dict[str, Any]] = []
    inline_scripts = 0
    for script in soup.find_all("script"):
        src = script.get("src")
        script_type = script.get("type")
        if src:
            scripts.append({"src": str(src), "type": str(script_type or ""), "async": script.has_attr("async"), "defer": script.has_attr("defer")})
        else:
            inline_scripts += 1
    stylesheets: list[dict[str, Any]] = []
    for link in soup.find_all("link", href=True):
        rel = link.get("rel") or []
        rel_text = " ".join(rel).lower() if isinstance(rel, list) else str(rel).lower()
        if "stylesheet" in rel_text:
            stylesheets.append({"href": str(link.get("href")), "media": link.get("media")})
    inline_styles = len(soup.find_all("style"))
    return {
        "external_scripts": scripts[:500],
        "external_script_count": len(scripts),
        "inline_script_count": inline_scripts,
        "stylesheets": stylesheets[:500],
        "inline_style_count": inline_styles,
        "note": "Script and stylesheet URLs are listed only; OmniTrace does not fetch or execute them.",
    }


def _forms(soup: BeautifulSoup, base_url: str | None = None) -> list[dict[str, Any]]:
    from urllib.parse import urljoin

    forms: list[dict[str, Any]] = []
    for form in soup.find_all("form")[:100]:
        action = form.get("action")
        resolved_action = urljoin(base_url, action) if base_url and action else action
        inputs: list[dict[str, Any]] = []
        for field in form.find_all(["input", "select", "textarea", "button"]):
            entry = {
                "tag": field.name,
                "type": str(field.get("type") or ("textarea" if field.name == "textarea" else "select" if field.name == "select" else "submit")).lower(),
                "name": field.get("name"),
                "id": field.get("id"),
                "required": field.has_attr("required"),
                "autocomplete": field.get("autocomplete"),
                "disabled": field.has_attr("disabled"),
                # Values are deliberately not captured: they may contain secrets.
            }
            inputs.append(entry)
        forms.append(
            {
                "action": resolved_action,
                "method": str(form.get("method") or "get").lower(),
                "name": form.get("name"),
                "id": form.get("id"),
                "enctype": form.get("enctype"),
                "fields": inputs,
                "field_count": len(inputs),
                "has_password_field": any(f.get("type") == "password" for f in inputs),
                "note": "Form field values are not captured.",
            }
        )
    return forms


def _json_ld(soup: BeautifulSoup) -> tuple[list[Any], list[str]]:
    blocks: list[Any] = []
    warnings: list[str] = []
    for script in soup.find_all("script", attrs={"type": lambda value: value and "ld+json" in str(value).lower()}):
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
            blocks.append(parsed)
        except json.JSONDecodeError as exc:
            warnings.append(f"JSON-LD block could not be parsed: {exc.msg}")
    return blocks, warnings


class WebPageExtractor(BaseExtractor):
    name = "web"
    display_name = "Web Page Intelligence"
    category = "web"
    provenance = "embedded"
    description = "HTML metadata, Open Graph, Twitter cards, visible text, headings, links, images, tables, forms and JSON-LD."
    steps = ("web", "html", "metadata", "text", "links", "tables", "images")

    def availability(self) -> tuple[bool, str]:
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="external" if context.option("source_url") else "embedded")
        max_bytes = int(float(context.option("web_local_max_mb", 20) or 20) * 1024 * 1024)
        raw = context.path.read_bytes()
        if len(raw) > max_bytes:
            raw = raw[:max_bytes]
            result.warn(f"HTML file exceeds {max_bytes} bytes; analysis used a truncated prefix.")
        source_url = context.option("source_url") or None
        fetch_info = context.option("fetch_info") or None
        declared_charset = context.option("response_charset") or None
        html_text, encoding, lossy = decode_html_bytes(raw, declared_charset)
        if lossy:
            result.warn(f"HTML encoding was uncertain; decoded with replacement characters using {encoding}.")
        try:
            soup = BeautifulSoup(html_text, "html.parser")
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"HTML could not be parsed: {type(exc).__name__}: {exc}") from exc

        base_url = source_url or context.option("base_url") or None
        page_meta = extract_page_metadata(soup, base_url)
        meta = normalized_metadata(page_meta)
        links = extract_links(soup, page_meta.get("base_url") or base_url, max_links=int(context.option("max_links", 2000) or 2000))
        images = extract_images(soup, page_meta.get("base_url") or base_url)
        tables = extract_tables(soup, max_rows=context.max_table_rows, max_tables=int(context.option("web_max_tables", 100) or 100))
        headings = _headings(soup)
        visible = _visible_text(soup)
        full_text = truncate_text(visible, context.max_text_chars)
        truncated = len(visible) > context.max_text_chars
        json_ld, json_ld_warnings = _json_ld(soup)
        for warning in json_ld_warnings:
            result.warn(warning)
        scripts_styles = _scripts_and_styles(soup)
        forms = _forms(soup, page_meta.get("base_url") or base_url)
        entities = extract_entities(full_text)

        # Resolve relative links/images when the document declares a base URL.
        base_href = page_meta.get("base_url")
        if base_href and not base_url:
            from urllib.parse import urljoin

            for link in links:
                if link.get("type") == "relative":
                    link["url"] = urljoin(base_href, link["href"])
            for image in images:
                if image.get("url", "").startswith((".", "/")) or "://" not in image.get("url", ""):
                    image["url"] = urljoin(base_href, image["url"])

        link_type_counts: dict[str, int] = {}
        for link in links:
            link_type_counts[link["type"]] = link_type_counts.get(link["type"], 0) + 1

        data: dict[str, Any] = {
            "encoding": encoding,
            "source_url": source_url,
            "fetch": fetch_info,
            "page_metadata": page_meta,
            "normalized_metadata": meta,
            "headings": headings,
            "links": links,
            "link_type_counts": link_type_counts,
            "images": images,
            "tables": tables,
            "forms": forms,
            "scripts_and_styles": scripts_styles,
            "json_ld": json_ld,
            "visible_text": full_text,
            "text_truncated": truncated,
            "entities": entities,
            "counts": {
                "links": len(links),
                "images": len(images),
                "tables": len(tables),
                "headings": len(headings),
                "forms": len(forms),
                "json_ld_blocks": len(json_ld),
                "paragraphs": len(soup.find_all("p")),
                "external_scripts": scripts_styles["external_script_count"],
            },
            "timestamps": page_meta.get("timestamps", {}),
            "base_tag": base_href if soup.find("base", href=True) else None,
            "meta_refresh": page_meta.get("meta_refresh"),
            "note": "Only the explicitly requested/local document was read. Scripts were not executed and external assets were not fetched.",
        }
        if data["meta_refresh"]:
            result.warn(f"Page declares a meta refresh: {data['meta_refresh']}")
        if any(link["type"] == "unsafe_scheme" for link in links):
            result.warn("Page contains javascript:/data: links; they are listed but never executed or opened.")
        if page_meta.get("open_graph") and not meta.get("title"):
            # OG title is metadata but not page title; keep in og_title only.
            pass
        result.data = data
        result.text = full_text
        result.tables = tables
        result.links = links
        result.metadata = meta
        if not full_text.strip() and not meta:
            result.warn("HTML document contains no visible text or head metadata.")
        return result

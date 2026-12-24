"""Defensive XML inspection (DTD/ENTITY refused, no external entity resolution)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from omnitrace_toolkit.core.utils import extract_entities, timestamp_to_iso, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult

URL_RE = re.compile(r"\bhttps?://[^\s<>\"'\)\]]+", re.IGNORECASE)
UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
XML_META_TAGS = {
    "title": "title",
    "author": "author",
    "creator": "author",
    "description": "description",
    "subject": "description",
    "created": "created",
    "createddate": "created",
    "creationdate": "created",
    "date": "created",
    "modified": "modified",
    "modifieddate": "modified",
    "modificationdate": "modified",
    "updated": "modified",
    "language": "language",
    "publisher": "publisher",
    "identifier": "identifier",
    "rights": "rights",
    "copyright": "copyright",
    "keywords": "keywords",
}


def _local(tag: str) -> str:
    if isinstance(tag, str) and "}" in tag:
        return tag.rsplit("}", 1)[1]
    return str(tag)


def _parse_secure(raw: bytes) -> Any:
    if UNSAFE_XML_RE.search(raw[:200_000]):
        raise RuntimeError("XML contains a DOCTYPE or ENTITY declaration; refused to prevent XXE/entity-expansion attacks.")
    try:
        from defusedxml import ElementTree as DefusedET  # type: ignore

        return DefusedET.fromstring(raw)
    except ImportError:
        return ET.fromstring(raw)
    except Exception as exc:  # noqa: BLE001
        if exc.__class__.__name__ in {"DTDForbidden", "EntitiesForbidden", "ExternalReferenceForbidden"}:
            raise RuntimeError(f"XML rejected by security policy: {exc}") from exc
        raise


def _namespaces(raw: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        import io

        for _event, (prefix, uri) in ET.iterparse(io.BytesIO(raw), events=("start-ns",)):
            if prefix and uri:
                out.setdefault(prefix, uri)
    except Exception:  # noqa: BLE001
        pass
    return out


def _summary_tree(element: Any, depth: int, max_depth: int, budget: list[int], max_children: int = 30) -> dict[str, Any]:
    if budget[0] <= 0:
        return {"tag": _local(element.tag), "truncated": True}
    budget[0] -= 1
    children = list(element)
    node: dict[str, Any] = {
        "tag": _local(element.tag),
        "attributes": {str(k): str(v)[:300] for k, v in list(element.attrib.items())[:30]},
        "child_count": len(children),
    }
    text = (element.text or "").strip()
    if text:
        node["text_preview"] = text[:300]
    if depth < max_depth and children:
        node["children"] = [_summary_tree(child, depth + 1, max_depth, budget, max_children) for child in children[:max_children]]
        if len(children) > max_children:
            node["children_truncated"] = len(children) - max_children
    elif children:
        node["depth_limit"] = True
    return node


def _walk_elements(root: Any) -> tuple[list[Any], int, int]:
    elements: list[Any] = []
    max_depth = 0
    stack: list[tuple[Any, int]] = [(root, 1)]
    while stack:
        element, depth = stack.pop()
        elements.append(element)
        max_depth = max(max_depth, depth)
        for child in reversed(list(element)):
            stack.append((child, depth + 1))
    return elements, len(elements), max_depth


def _feed_summary(root: Any) -> dict[str, Any] | None:
    root_local = _local(root.tag).lower()
    if root_local not in {"rss", "feed", "rdf"}:
        return None
    items: list[dict[str, Any]] = []
    item_tag = "item" if root_local in {"rss", "rdf"} else "entry"
    for element in root.iter():
        if _local(element.tag).lower() != item_tag:
            continue
        entry: dict[str, Any] = {}
        for child in list(element):
            local = _local(child.tag).lower()
            if local == "title" and child.text:
                entry["title"] = child.text.strip()
            elif local == "link":
                entry["link"] = (child.text or "").strip() or child.attrib.get("href")
            elif local in {"pubdate", "published", "updated", "date"} and child.text:
                entry["published"] = child.text.strip()
            elif local in {"description", "summary"} and child.text:
                entry["summary"] = child.text.strip()[:500]
            elif local == "guid" and child.text:
                entry["id"] = child.text.strip()
        if entry:
            items.append(entry)
        if len(items) >= 200:
            break
    return {"feed_type": root_local, "item_count": len(items), "items": items}


class XmlExtractor(BaseExtractor):
    name = "xml"
    display_name = "XML Data Explorer"
    category = "database"
    provenance = "embedded"
    description = "Secure XML structure, namespaces, tag/attribute census, metadata fields, feeds and links."
    steps = ("xml", "database", "metadata", "schema", "text", "links")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        max_mb = float(context.option("xml_max_mb", 50) or 50)
        raw = context.path.read_bytes()
        if len(raw) > max_mb * 1024 * 1024:
            raise RuntimeError(f"XML file exceeds configured analysis limit ({max_mb:g} MiB).")
        root = _parse_secure(raw)
        namespaces = _namespaces(raw)
        elements, element_count, max_depth = _walk_elements(root)
        tag_counts: dict[str, int] = {}
        attr_counts: dict[str, int] = {}
        text_parts: list[str] = []
        links: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        text_nodes = 0
        total_text_chars = 0
        for element in elements:
            tag = _local(element.tag)
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
            for key, value in element.attrib.items():
                attr_name = _local(key)
                attr_counts[attr_name] = attr_counts.get(attr_name, 0) + 1
                if attr_name.lower() in {"href", "src", "url", "link", "action"} and value and value.strip():
                    url = value.strip()
                    if url not in seen_urls and len(links) < int(context.option("max_links", 2000) or 2000):
                        seen_urls.add(url)
                        links.append({"url": url, "text": "", "type": "xml_attribute", "element": tag, "attribute": attr_name})
            text = (element.text or "").strip()
            if text:
                text_nodes += 1
                total_text_chars += len(text)
                if len(text_parts) < 5000:
                    text_parts.append(text)
                for url in URL_RE.findall(text):
                    url = url.rstrip(".,;:")
                    if url not in seen_urls and len(links) < int(context.option("max_links", 2000) or 2000):
                        seen_urls.add(url)
                        links.append({"url": url, "text": "", "type": "xml_text", "element": tag})
        full_text = truncate_text("\n".join(text_parts), min(context.max_text_chars, 300_000))

        metadata: dict[str, Any] = {}
        root_local = _local(root.tag).lower()
        # Common metadata fields directly under the document root.
        for child in list(root)[:200]:
            local = _local(child.tag).lower()
            if local in XML_META_TAGS and child.text and child.text.strip():
                out_key = XML_META_TAGS[local]
                value: Any = child.text.strip()
                if out_key in {"created", "modified"}:
                    normalized = timestamp_to_iso(value)
                    if normalized:
                        metadata.setdefault(out_key, normalized)
                elif out_key == "keywords":
                    metadata.setdefault(out_key, [k.strip() for k in value.split(",") if k.strip()])
                else:
                    metadata.setdefault(out_key, value[:2000])
        if root_local == "svg" and "title" not in metadata:
            for child in list(root):
                if _local(child.tag).lower() == "title" and child.text:
                    metadata["title"] = child.text.strip()
                    break

        budget = [3000]
        structure = _summary_tree(root, 0, 5, budget)
        feed = _feed_summary(root)
        entities = extract_entities(full_text)
        # Include entities found in text in link list.
        for url in entities.get("urls", []):
            if url not in seen_urls and len(links) < int(context.option("max_links", 2000) or 2000):
                seen_urls.add(url)
                links.append({"url": url, "text": "", "type": "xml_entity"})

        data: dict[str, Any] = {
            "encoding_declaration": "utf-8" if raw.startswith(b"\xef\xbb\xbf") else "detected by XML parser",
            "root_tag": _local(root.tag),
            "root_namespace_tag": root.tag,
            "root_attributes": {str(k): str(v) for k, v in root.attrib.items()},
            "namespaces": namespaces,
            "element_count": element_count,
            "max_depth": max_depth,
            "unique_tag_count": len(tag_counts),
            "tag_counts": dict(sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:200]),
            "attribute_counts": dict(sorted(attr_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:200]),
            "text_node_count": text_nodes,
            "total_text_chars": total_text_chars,
            "text_preview": full_text,
            "structure": structure,
            "structure_truncated": budget[0] <= 0,
            "metadata": metadata,
            "feed": feed,
            "entities": entities,
            "timestamps": {"created": metadata.get("created"), "modified": metadata.get("modified")},
            "security_note": "DTD and ENTITY declarations are refused; external entities are never resolved.",
        }
        result.data = data
        result.text = full_text
        result.links = links
        result.metadata = metadata
        if budget[0] <= 0:
            result.warn("XML structure tree reached its node budget and was truncated.")
        return result

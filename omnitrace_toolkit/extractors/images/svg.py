"""Safe static SVG inspection (XML parsing only; scripts/styles are never executed)."""

from __future__ import annotations

from typing import Any

from omnitrace_toolkit.core.utils import extract_entities, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


class SvgExtractor(BaseExtractor):
    name = "svg"
    display_name = "SVG Vector Inspection"
    category = "image"
    provenance = "embedded"
    description = "Static SVG dimensions, viewBox, titles, text content, links and element inventory."
    steps = ("properties", "image_properties", "svg", "text", "links")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        raw = context.path.read_bytes()
        if len(raw) > 32 * 1024 * 1024:
            raise RuntimeError("SVG exceeds 32 MiB static inspection limit.")
        try:
            from defusedxml import ElementTree as ET  # type: ignore

            root = ET.fromstring(raw)
        except ImportError:
            import xml.etree.ElementTree as ET

            root = ET.fromstring(raw)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"SVG is not well-formed XML: {type(exc).__name__}: {exc}") from exc

        counts: dict[str, int] = {}
        texts: list[str] = []
        links: list[dict[str, Any]] = []
        titles: list[str] = []
        descriptions: list[str] = []
        scripts = 0
        external_refs: list[str] = []
        for element in root.iter():
            local = _local(element.tag)
            counts[local] = counts.get(local, 0) + 1
            if local == "script":
                scripts += 1
            elif local == "title" and (element.text or "").strip():
                titles.append(element.text.strip())
            elif local == "desc" and (element.text or "").strip():
                descriptions.append(element.text.strip())
            elif local in {"text", "tspan"} and (element.text or "").strip():
                texts.append(element.text.strip())
            # Collect href/xlink:href references.
            for key, value in element.attrib.items():
                if _local(key) == "href" and value:
                    links.append({"url": value, "text": "", "type": f"svg_{local}_href"})
                    if value.lower().startswith(("http://", "https://", "//")):
                        external_refs.append(value)
            style = element.attrib.get("style") or ""
            if "url(" in style and ("http://" in style or "https://" in style):
                external_refs.append(style[:300])
        text = truncate_text("\n".join(texts), context.max_text_chars)
        view_box = root.attrib.get("viewBox") or root.attrib.get("viewbox")
        width = root.attrib.get("width")
        height = root.attrib.get("height")
        result.data = {
            "format": "SVG",
            "width": width,
            "height": height,
            "viewBox": view_box,
            "titles": titles,
            "descriptions": descriptions,
            "text": text,
            "element_counts": dict(sorted(counts.items())),
            "element_total": sum(counts.values()),
            "script_elements": scripts,
            "links": links,
            "external_references": sorted(set(external_refs)),
            "entities": extract_entities(text),
            "note": "Static inspection only: embedded scripts and styles were not executed.",
        }
        if scripts:
            result.warn(f"SVG contains {scripts} <script> element(s); OmniTrace did not execute them.")
        if external_refs:
            result.warn("SVG references external resources; they were not fetched.")
        result.text = text
        result.links = links
        if titles:
            result.metadata = {"title": titles[0]}
        if descriptions:
            result.metadata["description"] = descriptions[0]
        return result

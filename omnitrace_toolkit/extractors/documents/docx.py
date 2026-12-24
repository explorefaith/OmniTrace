"""DOCX document intelligence using python-docx."""

from __future__ import annotations

import hashlib
import io
import zipfile
from typing import Any

from omnitrace_toolkit.core.utils import extract_entities, json_safe, timestamp_to_iso, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _require_docx():
    try:
        import docx  # type: ignore

        return docx
    except ImportError as exc:
        raise DependencyUnavailable("python-docx", "DOCX extraction") from exc


def _part_xml(part: Any) -> Any:
    import xml.etree.ElementTree as ET

    try:
        return ET.fromstring(part.blob)
    except Exception:  # noqa: BLE001
        return None


def _app_properties(doc: Any) -> dict[str, Any]:
    """Read docProps/app.xml (page/word statistics and application metadata)."""
    out: dict[str, Any] = {}
    try:
        for part in doc.part.package.parts:
            name = str(part.partname)
            if name.lower() == "/docprops/app.xml":
                root = _part_xml(part)
                if root is None:
                    break
                for child in root:
                    tag = child.tag.rsplit("}", 1)[-1]
                    text = (child.text or "").strip()
                    if not text:
                        continue
                    if tag in {"Pages", "Words", "Characters", "CharactersWithSpaces", "Lines", "Paragraphs", "TotalTime"}:
                        try:
                            out[tag.lower() if tag != "TotalTime" else "total_time_minutes"] = int(float(text))
                        except ValueError:
                            out[tag.lower()] = text
                    elif tag in {"Application", "AppVersion", "Company", "Manager", "Template", "DocSecurity", "ScaleCrop", "LinksUpToDate", "SharedDoc", "HyperlinksChanged"}:
                        out[tag.lower() if tag != "AppVersion" else "app_version"] = text
                break
    except Exception:  # noqa: BLE001
        pass
    return out


def _custom_properties(doc: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        for part in doc.part.package.parts:
            if str(part.partname).lower() == "/docprops/custom.xml":
                root = _part_xml(part)
                if root is None:
                    break
                for prop in root:
                    name = prop.attrib.get("name")
                    if not name:
                        continue
                    value: Any = None
                    for child in prop:
                        tag = child.tag.rsplit("}", 1)[-1]
                        value = (child.text or "").strip()
                        if tag in {"i4", "i8", "int", "uint"}:
                            try:
                                value = int(value)
                            except ValueError:
                                pass
                        elif tag in {"r8", "decimal"}:
                            try:
                                value = float(value)
                            except ValueError:
                                pass
                        elif tag == "bool":
                            value = str(value).lower() in {"true", "1"}
                        break
                    if value is not None:
                        out[name] = value
                break
    except Exception:  # noqa: BLE001
        pass
    return out


def _heading_level(paragraph: Any) -> int | None:
    style_name = ""
    try:
        style_name = paragraph.style.name if paragraph.style is not None else ""
    except Exception:  # noqa: BLE001
        style_name = ""
    lower = (style_name or "").lower()
    if lower == "title":
        return 0
    if lower.startswith("heading"):
        digits = "".join(ch for ch in lower if ch.isdigit())
        return int(digits) if digits else 1
    if lower.startswith("subtitle"):
        return 2
    # Check outline level in paragraph properties.
    try:
        ppr = paragraph._p.pPr
        if ppr is not None:
            outline = ppr.find(f"{{{W_NS}}}outlineLvl")
            if outline is not None:
                value = outline.get(f"{{{W_NS}}}val")
                if value is not None:
                    return int(value) + 1
    except Exception:  # noqa: BLE001
        pass
    return None


def _extract_hyperlinks(doc: Any, max_links: int) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    rels = {}
    for rel_id, rel in doc.part.rels.items():
        if "hyperlink" in rel.reltype:
            rels[rel_id] = rel
    seen: set[tuple[str, str]] = set()
    # Walk paragraphs via XML to capture hyperlinks mixed with normal runs.
    for p_index, paragraph in enumerate(doc.paragraphs):
        for hyperlink in paragraph._p.findall(f".//{{{W_NS}}}hyperlink"):
            rel_id = hyperlink.get(f"{{{R_NS}}}id")
            anchor = hyperlink.get(f"{{{W_NS}}}anchor")
            text = "".join(node.text or "" for node in hyperlink.iter(f"{{{W_NS}}}t")).strip()
            url = ""
            if rel_id and rel_id in rels:
                rel = rels[rel_id]
                url = rel.target_ref
            elif anchor:
                url = f"#{anchor}"
            if not url:
                continue
            key = (url, text)
            if key in seen:
                continue
            seen.add(key)
            links.append(
                {
                    "url": url,
                    "text": text,
                    "paragraph_index": p_index + 1,
                    "type": "external" if url.lower().startswith(("http://", "https://", "mailto:")) else "internal",
                }
            )
            if len(links) >= max_links:
                return links
    # Include external relationships not present inline (e.g. headers/footers).
    for rel_id, rel in rels.items():
        if len(links) >= max_links:
            break
        target = rel.target_ref
        if not target or not rel.is_external:
            continue
        if any(item["url"] == target for item in links):
            continue
        links.append({"url": target, "text": "", "paragraph_index": None, "type": "external", "relationship_id": rel_id})
    return links


def _extract_attachments(doc: Any) -> list[dict[str, Any]]:
    attachments: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rel_id, rel in doc.part.rels.items():
        if rel.is_external:
            continue
        reltype = rel.reltype.lower()
        if not any(token in reltype for token in ("/oleobject", "/package", "/embedding")):
            continue
        try:
            part = rel.target_part
            name = str(part.partname)
            if name in seen:
                continue
            seen.add(name)
            blob = part.blob
            attachments.append(
                {
                    "part_name": name,
                    "content_type": part.content_type,
                    "size_bytes": len(blob),
                    "sha256": hashlib.sha256(blob).hexdigest(),
                    "relationship_type": rel.reltype.rsplit("/", 1)[-1],
                }
            )
        except Exception as exc:  # noqa: BLE001
            attachments.append({"relationship_id": rel_id, "error": f"{type(exc).__name__}: {exc}"})
    # Some embeddings are not exposed via document part rels; inspect package parts.
    try:
        for part in doc.part.package.parts:
            ctype = (part.content_type or "").lower()
            if "oleobject" in ctype or "vbaproject" in ctype or "vba" in ctype:
                name = str(part.partname)
                if name in seen:
                    continue
                seen.add(name)
                blob = part.blob
                attachments.append(
                    {
                        "part_name": name,
                        "content_type": part.content_type,
                        "size_bytes": len(blob),
                        "sha256": hashlib.sha256(blob).hexdigest(),
                        "relationship_type": "package-part",
                    }
                )
    except Exception:  # noqa: BLE001
        pass
    return attachments


def _extract_tables(doc: Any, max_rows: int, max_tables: int = 100) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    for index, table in enumerate(doc.tables[:max_tables]):
        rows: list[list[str]] = []
        total_rows = len(table.rows)
        for row in table.rows[:max_rows]:
            cells: list[str] = []
            for cell in row.cells:
                cells.append(" ".join(cell.text.split()))
            rows.append(cells)
        tables.append(
            {
                "index": index + 1,
                "row_count": total_rows,
                "column_count": max((len(r) for r in rows), default=0),
                "headers": rows[0] if rows else [],
                "rows": rows,
                "truncated": total_rows > max_rows,
            }
        )
    return tables


class DocxExtractor(BaseExtractor):
    name = "docx"
    display_name = "Word Document Intelligence"
    category = "document"
    provenance = "embedded"
    description = "Word metadata, paragraphs, headings, tables, hyperlinks and embedded objects."
    steps = ("docx", "document", "text", "metadata", "links", "tables", "attachments")
    required_modules = ("docx",)

    def availability(self) -> tuple[bool, str]:
        try:
            _require_docx()
            return True, "ready"
        except DependencyUnavailable as exc:
            return False, str(exc)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        docx = _require_docx()
        result = self._result(provenance="embedded")
        try:
            document = docx.Document(str(context.path))
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Unable to open DOCX: {type(exc).__name__}: {exc}") from exc

        props = document.core_properties
        created = timestamp_to_iso(getattr(props, "created", None))
        modified = timestamp_to_iso(getattr(props, "modified", None))
        last_printed = timestamp_to_iso(getattr(props, "last_printed", None))

        def prop(name: str) -> Any:
            value = getattr(props, name, None)
            if value is None:
                return None
            text = str(value).strip()
            return text or None

        metadata: dict[str, Any] = {}
        for attr, key in (
            ("title", "title"),
            ("author", "author"),
            ("subject", "subject"),
            ("comments", "comments"),
            ("category", "category"),
            ("keywords", "keywords"),
            ("last_modified_by", "last_modified_by"),
            ("content_status", "content_status"),
            ("identifier", "identifier"),
            ("language", "language"),
            ("version", "version"),
        ):
            value = prop(attr)
            if value:
                metadata[key] = value
        if created:
            metadata["created"] = created
        if modified:
            metadata["modified"] = modified
        if last_printed:
            metadata["last_printed"] = last_printed
        revision = getattr(props, "revision", None)
        if revision is not None:
            try:
                metadata["revision"] = int(revision)
            except (TypeError, ValueError):
                metadata["revision"] = str(revision)

        app_props = _app_properties(document)
        custom_props = _custom_properties(document)

        paragraphs: list[dict[str, Any]] = []
        headings: list[dict[str, Any]] = []
        text_parts: list[str] = []
        total_paragraphs = len(document.paragraphs)
        for index, paragraph in enumerate(document.paragraphs):
            text = paragraph.text or ""
            if text.strip():
                level = _heading_level(paragraph)
                try:
                    style_name = paragraph.style.name if paragraph.style is not None else ""
                except Exception:  # noqa: BLE001
                    style_name = ""
                if index < 4000:
                    paragraphs.append(
                        {
                            "index": index + 1,
                            "style": style_name or "",
                            "text": text,
                            "is_heading": level is not None,
                        }
                    )
                if level is not None:
                    headings.append({"paragraph_index": index + 1, "level": level, "text": text.strip(), "style": style_name})
                text_parts.append(text)

        # Include table text in the full-text representation.
        tables = _extract_tables(document, context.max_table_rows)
        table_text_parts: list[str] = []
        for table in tables:
            for row in table["rows"]:
                table_text_parts.append(" | ".join(row))

        # Headers and footers.
        headers_footers: list[dict[str, Any]] = []
        try:
            for section_index, section in enumerate(document.sections):
                for kind, parts in (("header", section.header.paragraphs), ("footer", section.footer.paragraphs)):
                    for part in parts:
                        value = (part.text or "").strip()
                        if value:
                            headers_footers.append({"section": section_index + 1, "kind": kind, "text": value})
        except Exception:  # noqa: BLE001
            pass

        links = _extract_hyperlinks(document, int(context.option("max_links", 2000) or 2000))
        attachments = _extract_attachments(document)

        section_info: list[dict[str, Any]] = []
        for section in document.sections[:50]:
            section_info.append(
                {
                    "page_width_inches": round(section.page_width.inches, 2) if section.page_width else None,
                    "page_height_inches": round(section.page_height.inches, 2) if section.page_height else None,
                    "orientation": str(section.orientation).split(".")[-1].split(" ")[0] if section.orientation is not None else None,
                    "start_type": str(section.start_type).split(".")[-1].split(" ")[0] if section.start_type is not None else None,
                }
            )

        full_text = "\n".join(text_parts)
        if table_text_parts:
            full_text += "\n\n" + "\n".join(table_text_parts)
        if headers_footers:
            hf = "\n".join(f"{item['kind']} (section {item['section']}): {item['text']}" for item in headers_footers)
            full_text += "\n\n" + hf
        full_text = truncate_text(full_text, context.max_text_chars)

        # Images / media inventory.
        image_parts: list[dict[str, Any]] = []
        try:
            for rel in document.part.rels.values():
                if rel.is_external:
                    continue
                reltype = rel.reltype.lower()
                if "/image" in reltype:
                    try:
                        part = rel.target_part
                        image_parts.append({"part_name": str(part.partname), "content_type": part.content_type, "size_bytes": len(part.blob)})
                    except Exception:  # noqa: BLE001
                        continue
        except Exception:  # noqa: BLE001
            pass

        data: dict[str, Any] = {
            "metadata": metadata,
            "app_properties": app_props,
            "custom_properties": custom_props,
            "paragraph_count_total": total_paragraphs,
            "paragraph_count_nonempty": sum(1 for p in paragraphs if p["text"].strip()),
            "headings": headings,
            "paragraphs": paragraphs,
            "tables": tables,
            "links": links,
            "attachments": attachments,
            "embedded_images": image_parts,
            "headers_footers": headers_footers,
            "sections": section_info,
            "entities": extract_entities(full_text),
            "timestamps": {"created": created, "modified": modified, "last_printed": last_printed},
            "text_truncated": len("\n".join(text_parts)) > context.max_text_chars,
        }
        result.data = data
        result.text = full_text
        result.tables = tables
        result.links = links
        result.metadata = metadata
        if not full_text.strip():
            result.warn("DOCX contains no extractable paragraph or table text.")
        return result

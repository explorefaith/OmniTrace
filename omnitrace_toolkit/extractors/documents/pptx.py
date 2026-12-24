"""PPTX presentation intelligence using python-pptx."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from typing import Any, Iterator

from omnitrace_toolkit.core.utils import extract_entities, timestamp_to_iso, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult


def _require_pptx():
    try:
        import pptx  # type: ignore

        return pptx
    except ImportError as exc:
        raise DependencyUnavailable("python-pptx", "PPTX extraction") from exc


def _app_props(prs: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        for part in prs.part.package.parts:
            if str(part.partname).lower() == "/docprops/app.xml":
                root = ET.fromstring(part.blob)
                for child in root:
                    tag = child.tag.rsplit("}", 1)[-1]
                    text = (child.text or "").strip()
                    if not text:
                        continue
                    if tag in {"Slides", "Notes", "HiddenSlides", "MMClips", "Words", "Paragraphs", "TotalTime"}:
                        try:
                            out[tag.lower() if tag != "TotalTime" else "total_time_minutes"] = int(float(text))
                        except ValueError:
                            out[tag.lower()] = text
                    elif tag in {"Application", "AppVersion", "Company", "PresentationFormat"}:
                        out[tag.lower() if tag != "AppVersion" else "app_version"] = text
                break
    except Exception:  # noqa: BLE001
        pass
    return out


def _iter_shapes(shapes: Any) -> Iterator[Any]:
    """Yield leaf shapes, descending into group shapes."""
    for shape in shapes:
        try:
            if getattr(shape, "shape_type", None) is not None and "GROUP" in str(shape.shape_type):
                yield from _iter_shapes(shape.shapes)
                continue
        except Exception:  # noqa: BLE001
            pass
        yield shape


def _shape_text(shape: Any) -> str:
    try:
        if getattr(shape, "has_text_frame", False):
            return shape.text_frame.text or ""
    except Exception:  # noqa: BLE001
        pass
    return ""


def _shape_links(shape: Any, slide_number: int) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    # Click action on the shape.
    try:
        action = shape.click_action
        if action is not None and action.hyperlink is not None and action.hyperlink.address:
            links.append({"url": action.hyperlink.address, "text": _shape_text(shape).strip()[:200], "slide": slide_number, "source": "shape"})
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(shape, "has_text_frame", False):
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    address = None
                    try:
                        address = run.hyperlink.address
                    except Exception:  # noqa: BLE001
                        pass
                    if address:
                        links.append({"url": address, "text": (run.text or "").strip(), "slide": slide_number, "source": "text_run"})
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(shape, "has_table", False):
            for row in shape.table.rows:
                for cell in row.cells:
                    for paragraph in cell.text_frame.paragraphs:
                        for run in paragraph.runs:
                            try:
                                if run.hyperlink.address:
                                    links.append({"url": run.hyperlink.address, "text": (run.text or "").strip(), "slide": slide_number, "source": "table_cell"})
                            except Exception:  # noqa: BLE001
                                pass
    except Exception:  # noqa: BLE001
        pass
    return links


class PptxExtractor(BaseExtractor):
    name = "pptx"
    display_name = "PowerPoint Intelligence"
    category = "document"
    provenance = "embedded"
    description = "Slide metadata, slide text, titles, speaker notes, tables, links and embedded media."
    steps = ("pptx", "document", "text", "metadata", "links", "tables", "attachments")
    required_modules = ("pptx",)

    def availability(self) -> tuple[bool, str]:
        try:
            _require_pptx()
            return True, "ready"
        except DependencyUnavailable as exc:
            return False, str(exc)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        pptx = _require_pptx()
        result = self._result(provenance="embedded")
        try:
            prs = pptx.Presentation(str(context.path))
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Unable to open PPTX: {type(exc).__name__}: {exc}") from exc

        props = prs.core_properties
        created = timestamp_to_iso(getattr(props, "created", None))
        modified = timestamp_to_iso(getattr(props, "modified", None))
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
            value = getattr(props, attr, None)
            if value is not None and str(value).strip():
                metadata[key] = str(value).strip()
        if created:
            metadata["created"] = created
        if modified:
            metadata["modified"] = modified
        revision = getattr(props, "revision", None)
        if revision is not None:
            try:
                metadata["revision"] = int(revision)
            except (TypeError, ValueError):
                metadata["revision"] = str(revision)

        max_slides = int(context.option("pptx_max_slides", 1000) or 1000)
        total_slides = len(prs.slides)
        slides: list[dict[str, Any]] = []
        headings: list[dict[str, Any]] = []
        links: list[dict[str, Any]] = []
        tables: list[dict[str, Any]] = []
        text_chunks: list[str] = []
        total_chars = 0
        max_text = context.max_text_chars
        truncated = False
        pictures = 0
        charts = 0

        for index, slide in enumerate(list(prs.slides)[:max_slides]):
            slide_number = index + 1
            title = ""
            try:
                if slide.shapes.title is not None:
                    title = (slide.shapes.title.text or "").strip()
            except Exception:  # noqa: BLE001
                title = ""
            if title:
                headings.append({"slide": slide_number, "level": 1, "text": title, "kind": "slide_title"})
            slide_texts: list[str] = []
            slide_links: list[dict[str, Any]] = []
            for shape in _iter_shapes(slide.shapes):
                text = _shape_text(shape)
                if text.strip():
                    slide_texts.append(text.strip())
                slide_links.extend(_shape_links(shape, slide_number))
                try:
                    if getattr(shape, "shape_type", None) is not None and "PICTURE" in str(shape.shape_type):
                        pictures += 1
                except Exception:  # noqa: BLE001
                    pass
                try:
                    if getattr(shape, "has_chart", False):
                        charts += 1
                except Exception:  # noqa: BLE001
                    pass
                try:
                    if getattr(shape, "has_table", False):
                        table_obj = shape.table
                        rows: list[list[str]] = []
                        total_rows = len(table_obj.rows)
                        for row in list(table_obj.rows)[: context.max_table_rows]:
                            rows.append([" ".join(cell.text.split()) for cell in row.cells])
                        tables.append(
                            {
                                "slide": slide_number,
                                "shape_name": getattr(shape, "name", ""),
                                "row_count": total_rows,
                                "column_count": max((len(r) for r in rows), default=0),
                                "headers": rows[0] if rows else [],
                                "rows": rows,
                                "truncated": total_rows > context.max_table_rows,
                            }
                        )
                except Exception:  # noqa: BLE001
                    pass

            notes = ""
            try:
                if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
                    notes = (slide.notes_slide.notes_text_frame.text or "").strip()
            except Exception:  # noqa: BLE001
                notes = ""

            try:
                layout_name = slide.slide_layout.name
            except Exception:  # noqa: BLE001
                layout_name = ""

            slide_text = "\n".join(slide_texts)
            if notes:
                slide_text += f"\n\n[Speaker notes]\n{notes}"
            if slide_text.strip():
                block = f"--- Slide {slide_number} ---\n{slide_text.strip()}"
                remaining = max_text - total_chars
                if remaining > 0:
                    added = block[:remaining]
                    text_chunks.append(added)
                    total_chars += len(added)
                    if len(block) > remaining:
                        truncated = True
                else:
                    truncated = True

            for link in slide_links:
                if len(links) >= int(context.option("max_links", 2000) or 2000):
                    break
                if link not in links:
                    links.append(link)

            slides.append(
                {
                    "slide": slide_number,
                    "title": title,
                    "layout": layout_name,
                    "text": slide_text.strip()[:20000],
                    "notes": notes,
                    "shape_count": len(slide.shapes),
                    "text_char_count": len(slide_text),
                    "has_notes": bool(notes),
                }
            )

        if total_slides > max_slides:
            result.warn(f"Presentation has {total_slides} slides; only the first {max_slides} were analysed.")
        if truncated:
            result.warn(f"Presentation text exceeded {max_text} characters and was truncated.")

        attachments: list[dict[str, Any]] = []
        media_parts: list[dict[str, Any]] = []
        try:
            seen: set[str] = set()
            for rel in prs.part.rels.values():
                if rel.is_external:
                    continue
                part = rel.target_part
                name = str(part.partname)
                if name in seen:
                    continue
                seen.add(name)
                ctype = (part.content_type or "").lower()
                if "embedded" in ctype or "oleobject" in ctype or "package" in ctype or "vbaproject" in ctype:
                    blob = part.blob
                    attachments.append(
                        {
                            "part_name": name,
                            "content_type": part.content_type,
                            "size_bytes": len(blob),
                            "sha256": hashlib.sha256(blob).hexdigest(),
                        }
                    )
            for part in prs.part.package.parts:
                ctype = (part.content_type or "").lower()
                if ctype.startswith(("image/", "audio/", "video/")):
                    media_parts.append(
                        {
                            "part_name": str(part.partname),
                            "content_type": part.content_type,
                            "size_bytes": len(part.blob) if part.blob is not None else 0,
                        }
                    )
        except Exception:  # noqa: BLE001
            pass

        full_text = "\n\n".join(text_chunks)
        entities = extract_entities(full_text)
        data: dict[str, Any] = {
            "metadata": metadata,
            "app_properties": _app_props(prs),
            "slide_count": total_slides,
            "slides_analysed": min(total_slides, max_slides),
            "slides": slides,
            "headings": headings,
            "tables": tables,
            "links": links,
            "attachments": attachments,
            "media_parts": media_parts,
            "picture_count": pictures,
            "chart_count": charts,
            "entities": entities,
            "timestamps": {"created": created, "modified": modified},
            "text_truncated": truncated,
        }
        result.data = data
        result.text = full_text
        result.tables = tables
        result.links = links
        result.metadata = metadata
        if not full_text.strip():
            result.warn("Presentation contains no extractable slide or notes text.")
        return result

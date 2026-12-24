"""PDF document intelligence using PyMuPDF (text, structure, links, tables, attachments, OCR)."""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import extract_entities, human_size, json_safe, safe_filename, timestamp_to_iso, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult

_PDF_DATE_RE = re.compile(
    r"^(?:D:)?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(Z|[+-]\d{2}'?\d{0,2}'?)?$"
)


def pdf_date_to_iso(value: Any) -> str | None:
    """Convert PDF date strings (``D:YYYYMMDDHHmmSS+HH'mm'``) to ISO-8601."""
    if not value:
        return None
    text = str(value).strip().strip("()")
    if not text:
        return None
    match = _PDF_DATE_RE.match(text)
    if not match:
        # Some producers emit human-readable dates; try generic parsing.
        return timestamp_to_iso(text)
    year, month, day, hour, minute, second, tz_raw = match.groups()
    try:
        tz = dt.timezone.utc
        if tz_raw and tz_raw != "Z":
            sign = 1 if tz_raw[0] == "+" else -1
            digits = re.sub(r"\D", "", tz_raw[1:])
            hours = int(digits[:2] or 0)
            minutes = int(digits[2:4] or 0) if len(digits) >= 4 else 0
            tz = dt.timezone(sign * dt.timedelta(hours=hours, minutes=minutes))
        parsed = dt.datetime(
            int(year),
            int(month or 1),
            int(day or 1),
            int(hour or 0),
            int(minute or 0),
            int(second or 0),
            tzinfo=tz,
        )
        return parsed.isoformat()
    except ValueError:
        return None


def _require_pymupdf():
    try:
        import pymupdf  # type: ignore

        return pymupdf
    except ImportError:
        try:
            import fitz as pymupdf  # type: ignore

            return pymupdf
        except ImportError as exc:
            raise DependencyUnavailable("PyMuPDF (pymupdf)", "PDF extraction") from exc


def _clean_metadata_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _extract_headings(page: Any, page_number: int, body_size: float) -> list[dict[str, Any]]:
    headings: list[dict[str, Any]] = []
    try:
        payload = page.get_text("dict")
    except Exception:  # noqa: BLE001
        return headings
    for block in payload.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue
            text = "".join(span.get("text", "") for span in spans).strip()
            if not text or len(text) < 2 or len(text) > 300:
                continue
            max_size = max(float(span.get("size", 0) or 0) for span in spans)
            flags = 0
            for span in spans:
                flags |= int(span.get("flags", 0) or 0)
            is_bold = bool(flags & 16)
            if body_size > 0 and max_size >= body_size * 1.18:
                headings.append(
                    {
                        "page": page_number,
                        "text": text,
                        "font_size": round(max_size, 2),
                        "bold": is_bold,
                    }
                )
            elif is_bold and len(text) <= 120 and (body_size <= 0 or max_size >= body_size * 0.95):
                headings.append({"page": page_number, "text": text, "font_size": round(max_size, 2), "bold": True})
    return headings


def _body_font_size(doc: Any, max_pages: int = 5) -> float:
    sizes: dict[float, int] = {}
    try:
        for index in range(min(doc.page_count, max_pages)):
            payload = doc[index].get_text("dict")
            for block in payload.get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        text = span.get("text", "").strip()
                        if not text:
                            continue
                        size = round(float(span.get("size", 0) or 0), 1)
                        if size > 0:
                            sizes[size] = sizes.get(size, 0) + len(text)
    except Exception:  # noqa: BLE001
        return 0.0
    if not sizes:
        return 0.0
    return max(sizes.items(), key=lambda pair: pair[1])[0]


def _assign_heading_levels(headings: list[dict[str, Any]]) -> None:
    sizes = sorted({h["font_size"] for h in headings}, reverse=True)
    for heading in headings:
        try:
            heading["level"] = sizes.index(heading["font_size"]) + 1
        except ValueError:
            heading["level"] = len(sizes) + 1


def _table_payload(table: Any, page_number: int, max_rows: int) -> dict[str, Any]:
    rows_raw = table.extract() or []
    rows: list[list[str]] = []
    for row in rows_raw:
        rows.append([("" if cell is None else str(cell).strip()) for cell in row])
        if len(rows) >= max_rows:
            break
    headers = rows[0] if rows else []
    return {
        "page": page_number,
        "row_count": len(rows),
        "column_count": max((len(r) for r in rows), default=0),
        "headers": headers,
        "rows": rows,
        "bbox": json_safe(list(getattr(table, "bbox", ()) or ())),
        "truncated": len(rows_raw) > max_rows,
    }


def extract_pdf_attachments(path: str | Path, output_dir: str | Path, *, max_bytes: int = 100 * 1024 * 1024) -> list[dict[str, Any]]:
    """Safely materialise embedded PDF attachments into ``output_dir``.

    Names are sanitised to single path components; existing files are never
    overwritten. Attachment bytes are never executed.
    """
    pymupdf = _require_pymupdf()
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(str(path))
    extracted: list[dict[str, Any]] = []
    try:
        for name in doc.embfile_names():
            info = doc.embfile_info(name)
            data = doc.embfile_get(name)
            if len(data) > max_bytes:
                extracted.append({"name": name, "error": f"Attachment exceeds {human_size(max_bytes)} limit", "size_bytes": len(data), "written": False})
                continue
            original = str(info.get("filename") or name)
            base = safe_filename(Path(original).name, "attachment.bin")
            target = root / base
            counter = 1
            while target.exists():
                target = root / f"{Path(base).stem}_{counter}{Path(base).suffix}"
                counter += 1
            target.write_bytes(data)
            extracted.append(
                {
                    "name": name,
                    "filename": original,
                    "written": True,
                    "output_path": str(target),
                    "size_bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
    finally:
        doc.close()
    return extracted


class PdfExtractor(BaseExtractor):
    name = "pdf"
    display_name = "PDF Document Intelligence"
    category = "document"
    provenance = "embedded"
    description = "PDF metadata, extracted text, headings, links, tables, attachments and scanned-page OCR."
    steps = ("pdf", "document", "text", "metadata", "links", "tables", "attachments")
    required_modules = ("pymupdf",)

    def availability(self) -> tuple[bool, str]:
        try:
            _require_pymupdf()
            return True, "ready"
        except DependencyUnavailable as exc:
            return False, str(exc)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        pymupdf = _require_pymupdf()
        result = self._result(provenance="embedded")
        password = context.option("pdf_password") or None
        try:
            doc = pymupdf.open(str(context.path))
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Unable to open PDF: {type(exc).__name__}: {exc}") from exc

        try:
            encrypted = bool(doc.needs_pass)
            if encrypted:
                if not password:
                    result.status = "partial"
                    result.warn("PDF is encrypted and requires a password. Decryption was not attempted; text extraction skipped.")
                    result.data = {"metadata": {}, "page_count": 0, "encrypted": True, "unlocked": False}
                    return result
                if not doc.authenticate(password):
                    result.status = "partial"
                    result.warn("PDF password was rejected; text extraction skipped. The supplied password was not stored or logged.")
                    result.data = {"metadata": {}, "page_count": 0, "encrypted": True, "unlocked": False}
                    return result

            raw_meta = doc.metadata or {}
            metadata: dict[str, Any] = {}
            for key, out_key in (
                ("title", "title"),
                ("author", "author"),
                ("subject", "subject"),
                ("keywords", "keywords"),
                ("creator", "creator"),
                ("producer", "producer"),
                ("trapped", "trapped"),
            ):
                value = _clean_metadata_value(raw_meta.get(key))
                if value and not (key == "trapped" and value.lower() in {"unknown", "false"} and not raw_meta.get(key)):
                    metadata[out_key] = value
            created = pdf_date_to_iso(raw_meta.get("creationDate"))
            modified = pdf_date_to_iso(raw_meta.get("modDate"))
            if created:
                metadata["created"] = created
            if modified:
                metadata["modified"] = modified
            keywords = metadata.get("keywords")
            keyword_list: list[str] = []
            if isinstance(keywords, str):
                keyword_list = [part.strip() for part in re.split(r"[,;]", keywords) if part.strip()]
                if keyword_list:
                    metadata["keywords"] = keyword_list
            page_count = int(doc.page_count)
            pdf_version = None
            try:
                pdf_version = f"{doc.metadata.get('format', '')}".strip() or None
            except Exception:  # noqa: BLE001
                pass

            # Document outline / bookmarks.
            toc: list[dict[str, Any]] = []
            try:
                for entry in doc.get_toc(simple=True)[:500]:
                    if len(entry) >= 3:
                        toc.append({"level": entry[0], "title": str(entry[1]), "page": entry[2]})
            except Exception:  # noqa: BLE001
                pass

            # Embedded attachments (metadata + digest only; never execute).
            attachments: list[dict[str, Any]] = []
            try:
                for name in doc.embfile_names():
                    try:
                        info = doc.embfile_info(name)
                        data = doc.embfile_get(name)
                        attachments.append(
                            {
                                "name": name,
                                "filename": info.get("filename"),
                                "description": info.get("desc") or info.get("description"),
                                "size_bytes": len(data),
                                "sha256": hashlib.sha256(data).hexdigest(),
                                "extractable": True,
                            }
                        )
                    except Exception as exc:  # noqa: BLE001
                        attachments.append({"name": name, "error": f"{type(exc).__name__}: {exc}"})
            except Exception:  # noqa: BLE001
                pass

            body_size = _body_font_size(doc)
            max_pages = int(context.option("pdf_max_pages", 2000) or 2000)
            pages_to_read = min(page_count, max_pages)
            if page_count > pages_to_read:
                result.warn(f"PDF has {page_count} pages; only the first {pages_to_read} were analysed (pdf_max_pages limit).")

            page_summaries: list[dict[str, Any]] = []
            page_texts: list[str] = []
            links: list[dict[str, Any]] = []
            tables: list[dict[str, Any]] = []
            headings: list[dict[str, Any]] = []
            total_chars = 0
            text_truncated = False
            max_text = context.max_text_chars
            image_counts: dict[int, int] = {}
            empty_pages: list[int] = []
            total_annotations = 0
            ocr_pages: list[dict[str, Any]] = []
            ocr_text_parts: list[str] = []
            ocr_warning_emitted = False
            max_ocr_pages = int(context.option("pdf_ocr_max_pages", 8) or 8)
            max_tables = int(context.option("pdf_max_tables", 100) or 100)
            table_truncated_emitted = False

            for index in range(pages_to_read):
                page = doc.load_page(index)
                page_number = index + 1
                page_text = page.get_text("text", sort=True) or ""
                page_text_stripped = page_text.strip()
                images = []
                try:
                    images = page.get_images(full=False) or []
                except Exception:  # noqa: BLE001
                    pass
                image_counts[page_number] = len(images)
                annotations = []
                try:
                    annotations = list(page.annots() or [])
                except Exception:  # noqa: BLE001
                    annotations = []
                total_annotations += len(annotations)
                page_summary: dict[str, Any] = {
                    "page": page_number,
                    "width_pt": round(float(page.rect.width), 2),
                    "height_pt": round(float(page.rect.height), 2),
                    "rotation": int(page.rotation or 0),
                    "char_count": len(page_text_stripped),
                    "image_count": len(images),
                    "annotation_count": len(annotations),
                    "has_text": bool(page_text_stripped),
                }
                if not page_text_stripped:
                    empty_pages.append(page_number)

                # Append text up to the configured character budget.
                if page_text_stripped and not text_truncated:
                    remaining = max_text - total_chars
                    if remaining <= 0:
                        text_truncated = True
                    else:
                        chunk = page_text_stripped[:remaining]
                        page_texts.append(f"--- Page {page_number} ---\n{chunk}")
                        total_chars += len(chunk)
                        if len(page_text_stripped) > remaining:
                            text_truncated = True
                if not text_truncated and page_text_stripped and len(page_texts) <= 400:
                    page_summary["text"] = page_text_stripped[:8000]

                # Headings.
                for heading in _extract_headings(page, page_number, body_size):
                    if len(headings) < 400:
                        headings.append(heading)

                # Links and annotations.
                try:
                    for link in page.get_links() or []:
                        if len(links) >= int(context.option("max_links", 2000) or 2000):
                            break
                        kind = link.get("kind")
                        uri = link.get("uri")
                        item: dict[str, Any] = {
                            "page": page_number,
                            "kind": "uri" if uri else ("internal" if link.get("page", -1) >= 0 else ("file" if link.get("file") else "other")),
                        }
                        if uri:
                            item["url"] = str(uri)
                            item["text"] = ""
                        elif link.get("file"):
                            item["file"] = str(link.get("file"))
                        if link.get("page", -1) is not None and link.get("page", -1) >= 0:
                            item["target_page"] = int(link["page"]) + 1
                        if link.get("from") is not None:
                            try:
                                rect = link["from"]
                                item["bbox"] = [round(float(rect.x0), 2), round(float(rect.y0), 2), round(float(rect.x1), 2), round(float(rect.y1), 2)]
                            except Exception:  # noqa: BLE001
                                pass
                        if kind is not None:
                            item["link_kind"] = int(kind)
                        links.append(item)
                except Exception as exc:  # noqa: BLE001
                    result.warn(f"Could not extract links on page {page_number}: {type(exc).__name__}: {exc}")

                # Tables.
                if len(tables) < max_tables and not table_truncated_emitted:
                    try:
                        finder = page.find_tables()
                        for table_obj in getattr(finder, "tables", []) or []:
                            if len(tables) >= max_tables:
                                table_truncated_emitted = True
                                result.warn(f"Table extraction capped at {max_tables} tables.")
                                break
                            tables.append(_table_payload(table_obj, page_number, context.max_table_rows))
                    except Exception:  # noqa: BLE001 - table detection unsupported for some PDFs
                        pass

                # OCR image-only pages (scanned documents).
                should_ocr = (
                    context.ocr_enabled
                    and not page_text_stripped
                    and bool(images)
                    and len(ocr_pages) < max_ocr_pages
                )
                if context.ocr_enabled and not page_text_stripped and bool(images) and len(ocr_pages) >= max_ocr_pages:
                    result.warn(f"OCR skipped for page {page_number}: pdf_ocr_max_pages limit ({max_ocr_pages}) reached.")
                if should_ocr:
                    try:
                        from PIL import Image as PILImage
                        from omnitrace_toolkit.extractors.images.ocr import ocr_image

                        pixmap = page.get_pixmap(dpi=int(context.option("pdf_ocr_dpi", 200) or 200), alpha=False)
                        pil_image = PILImage.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                        ocr_result = ocr_image(pil_image, context.options)
                        ocr_text = (ocr_result.get("text") or "").strip()
                        ocr_pages.append(
                            {
                                "page": page_number,
                                "text": ocr_text,
                                "word_count": ocr_result.get("word_count", 0),
                                "mean_confidence": ocr_result.get("mean_confidence", 0.0),
                                "entities": ocr_result.get("entities", {}),
                            }
                        )
                        if ocr_text:
                            ocr_text_parts.append(f"--- Page {page_number} (OCR) ---\n{ocr_text}")
                        else:
                            result.warn(f"OCR found no readable text on scanned page {page_number}.")
                    except Exception as exc:  # noqa: BLE001
                        if not ocr_warning_emitted:
                            result.warn(f"OCR unavailable for scanned pages: {type(exc).__name__}: {exc}")
                            ocr_warning_emitted = True
                page_summaries.append(page_summary)

            _assign_heading_levels(headings)
            all_text = "\n\n".join(page_texts)
            if ocr_text_parts:
                all_text = (all_text + "\n\n" if all_text else "") + "\n\n".join(ocr_text_parts)
            if text_truncated:
                result.warn(f"Extracted PDF text exceeded {max_text} characters and was truncated.")

            ocr_info: dict[str, Any] = {
                "performed": bool(ocr_pages),
                "pages_processed": len(ocr_pages),
                "empty_image_pages": empty_pages,
                "pages": ocr_pages,
                "text": "\n\n".join(ocr_text_parts),
            }
            if not ocr_pages:
                if not context.ocr_enabled:
                    ocr_info["reason"] = "OCR disabled by configuration/workflow."
                elif not empty_pages:
                    ocr_info["reason"] = "All pages contained extractable text; scanned-page OCR was not required."
                elif len(empty_pages) > max_ocr_pages:
                    ocr_info["reason"] = f"Only the first {max_ocr_pages} image-only pages were OCR-processed."
                elif ocr_warning_emitted:
                    ocr_info["reason"] = "OCR engine unavailable."
                else:
                    ocr_info["reason"] = "No image-only pages required OCR."

            data: dict[str, Any] = {
                "metadata": metadata,
                "page_count": page_count,
                "pages_analysed": pages_to_read,
                "pdf_version": pdf_version,
                "encrypted": encrypted,
                "unlocked": not encrypted or bool(password),
                "permissions": _permission_flags(getattr(doc, "permissions", None)),
                "headings": headings,
                "outline": toc,
                "links": links,
                "tables": tables,
                "attachments": attachments,
                "images_total": sum(image_counts.values()),
                "annotations_total": total_annotations,
                "pages": page_summaries,
                "ocr": ocr_info,
                "entities": extract_entities(all_text),
                "timestamps": {"created": created, "modified": modified},
                "text_truncated": text_truncated,
                "producer_application": metadata.get("producer"),
            }
            if pdf_version:
                data["format"] = pdf_version

            result.data = data
            result.text = all_text
            result.tables = tables
            result.links = links

            norm_metadata: dict[str, Any] = {}
            for key in (
                "title",
                "author",
                "subject",
                "keywords",
                "creator",
                "producer",
                "created",
                "modified",
            ):
                if metadata.get(key) not in (None, "", []):
                    norm_metadata[key] = metadata[key]
            norm_metadata["page_count"] = page_count
            result.metadata = norm_metadata
            result.provenance = "embedded"
            if ocr_pages:
                # OCR is a secondary provenance; document metadata remains embedded.
                result.data["ocr_provenance"] = "ocr"
            return result
        finally:
            doc.close()


def _permission_flags(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    try:
        numeric = int(value)
    except (TypeError, ValueError):
        return None
    return {
        "raw": numeric,
        "print": bool(numeric & 0x4),
        "modify": bool(numeric & 0x8),
        "copy": bool(numeric & 0x10),
        "annotate": bool(numeric & 0x20),
        "note": "Permission flags are advisory PDF declarations and may not be enforced by all readers.",
    }

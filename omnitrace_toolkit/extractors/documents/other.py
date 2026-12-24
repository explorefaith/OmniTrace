"""Additional document formats: ODT, ODP, EPUB and optional legacy DOC/PPT."""

from __future__ import annotations

import posixpath
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from omnitrace_toolkit.core.utils import extract_entities, timestamp_to_iso, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult

NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
    "meta": "urn:oasis:names:tc:opendocument:xmlns:meta:1.0",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xlink": "http://www.w3.org/1999/xlink",
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "xhtml": "http://www.w3.org/1999/xhtml",
}


def _q(prefix: str, local: str) -> str:
    return f"{{{NS[prefix]}}}{local}"


def _odf_text(element: Any) -> str:
    """Extract visible text from an ODF paragraph/heading node."""
    parts: list[str] = []

    def walk(node: Any) -> None:
        if node.text:
            parts.append(node.text)
        for child in node:
            tag = child.tag
            if tag == _q("text", "s"):
                count = child.get(_q("text", "c")) or "1"
                try:
                    parts.append(" " * min(int(count), 200))
                except ValueError:
                    parts.append(" ")
            elif tag == _q("text", "tab"):
                parts.append("\t")
            elif tag == _q("text", "line-break"):
                parts.append("\n")
            elif tag in {_q("office", "annotation"), _q("office", "annotation-end")}:
                pass
            else:
                walk(child)
            if child.tail:
                parts.append(child.tail)

    walk(element)
    return "".join(parts).strip()


def _odf_links(element: Any) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    for anchor in element.iter(_q("text", "a")):
        href = anchor.get(_q("xlink", "href"))
        if href:
            links.append({"url": href, "text": _odf_text(anchor)[:300], "type": "odf_link"})
    return links


def _odf_table(table: Any, max_rows: int) -> dict[str, Any]:
    rows: list[list[str]] = []
    total_rows_attr = table.get(_q("table", "number-rows-repeated"))
    body_rows = list(table.findall(_q("table", "table-row"))) + list(table.findall(_q("table", "table-header-rows") + "/" + _q("table", "table-row")))
    total_rows = 0
    for row in table.iter(_q("table", "table-row")):
        repeat_raw = row.get(_q("table", "number-rows-repeated")) or "1"
        try:
            repeat = max(1, min(int(repeat_raw), 10000))
        except ValueError:
            repeat = 1
        total_rows += repeat
        if len(rows) >= max_rows:
            continue
        cells: list[str] = []
        for cell in row:
            if cell.tag not in {_q("table", "table-cell"), _q("table", "covered-table-cell")}:
                continue
            cell_repeat_raw = cell.get(_q("table", "number-columns-repeated")) or "1"
            try:
                cell_repeat = max(1, min(int(cell_repeat_raw), 200))
            except ValueError:
                cell_repeat = 1
            paragraphs = []
            for child in cell:
                if child.tag in {_q("text", "p"), _q("text", "h")}:
                    paragraphs.append(_odf_text(child))
            value = "\n".join(p for p in paragraphs if p)
            for _ in range(min(cell_repeat, max(0, 200 - len(cells)))):
                cells.append(value)
        for _ in range(min(repeat, max(0, max_rows - len(rows)))):
            rows.append(list(cells))
    return {
        "name": table.get(_q("table", "name")) or "",
        "row_count": total_rows,
        "column_count": max((len(r) for r in rows), default=0),
        "headers": rows[0] if rows else [],
        "rows": rows,
        "truncated": total_rows > max_rows,
        "declared_row_repeat": total_rows_attr,
    }


def _read_xml(archive: zipfile.ZipFile, name: str) -> Any | None:
    try:
        data = archive.read(name)
    except KeyError:
        return None
    if len(data) > 64 * 1024 * 1024:
        raise RuntimeError(f"XML member {name} exceeds safe 64 MiB limit")
    # ODF/EPUB XML has no DTD; parse with stdlib ElementTree.
    return ET.fromstring(data)


def _odf_metadata(root: Any) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    if root is None:
        return metadata
    mapping = [
        ("title", ("dc", "title")),
        ("subject", ("dc", "subject")),
        ("description", ("dc", "description")),
        ("creator", ("dc", "creator")),
        ("initial_creator", ("meta", "initial-creator")),
        ("keywords", ("meta", "keyword")),
        ("language", ("dc", "language")),
        ("generator", ("meta", "generator")),
        ("editing_cycles", ("meta", "editing-cycles")),
        ("editing_duration", ("meta", "editing-duration")),
        ("document_statistic", ("meta", "document-statistic")),
    ]
    for out_key, (prefix, local) in mapping:
        node = root.find(f".//{_q(prefix, local)}")
        if node is not None:
            if out_key == "document_statistic":
                metadata[out_key] = {k.rsplit("}", 1)[-1]: v for k, v in node.attrib.items()}
            elif node.text and node.text.strip():
                metadata[out_key] = node.text.strip()
    for out_key, (prefix, local) in (("created", ("meta", "creation-date")), ("modified", ("dc", "date"))):
        node = root.find(f".//{_q(prefix, local)}")
        if node is not None and node.text:
            normalized = timestamp_to_iso(node.text)
            if normalized:
                metadata[out_key] = normalized
    # Normalize common naming.
    if "creator" in metadata:
        metadata["author"] = metadata["creator"]
    if "initial_creator" in metadata:
        metadata.setdefault("author", metadata["initial_creator"])
    if "initial_creator" in metadata and "author" not in metadata:
        metadata["author"] = metadata["initial_creator"]
    keywords = metadata.get("keywords")
    if isinstance(keywords, str):
        metadata["keywords"] = [k.strip() for k in keywords.split(",") if k.strip()]
    return metadata


class OdfDocumentExtractor(BaseExtractor):
    name = "odf_document"
    display_name = "OpenDocument / EPUB Text"
    category = "document"
    provenance = "embedded"
    description = "OpenDocument text/presentation and EPUB metadata, text, headings, tables and links."
    steps = ("odt", "odp", "epub", "document", "text", "metadata", "links", "tables")
    required_modules = ("PIL",)  # stdlib zip/XML only; PIL is a core dependency already

    def availability(self) -> tuple[bool, str]:
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        kind = context.file_type.kind
        if kind == "epub":
            return self._extract_epub(context)
        return self._extract_odf(context, kind)

    def _extract_odf(self, context: ExtractionContext, kind: str) -> ModuleResult:
        result = self._result(provenance="embedded")
        with zipfile.ZipFile(context.path) as archive:
            names = archive.namelist()
            content = _read_xml(archive, "content.xml")
            metadata_root = _read_xml(archive, "meta.xml")
            if content is None:
                raise RuntimeError("OpenDocument archive has no content.xml")
            metadata = _odf_metadata(metadata_root) if metadata_root is not None else {}
            body = content.find(f".//{_q('office', 'body')}")
            if body is None:
                raise RuntimeError("OpenDocument content.xml has no office:body")
            headings: list[dict[str, Any]] = []
            tables: list[dict[str, Any]] = []
            links: list[dict[str, Any]] = []
            text_parts: list[str] = []
            slide_info: list[dict[str, Any]] = []

            if kind == "odp":
                pages = list(body.iter(_q("draw", "page")))
                for slide_index, page in enumerate(pages):
                    slide_lines: list[str] = []
                    for node in page.iter():
                        if node.tag == _q("text", "h"):
                            value = _odf_text(node)
                            if value:
                                level_raw = node.get(_q("text", "outline-level")) or "1"
                                try:
                                    level = int(level_raw)
                                except ValueError:
                                    level = 1
                                headings.append({"slide": slide_index + 1, "level": level, "text": value})
                                slide_lines.append(value)
                        elif node.tag == _q("text", "p"):
                            # Skip paragraphs that are nested inside a heading (handled above).
                            value = _odf_text(node)
                            if value:
                                slide_lines.append(value)
                    slide_text = "\n".join(slide_lines)
                    if slide_text.strip():
                        text_parts.append(f"--- Slide {slide_index + 1} ---\n{slide_text}")
                    slide_info.append({"slide": slide_index + 1, "name": page.get(_q("draw", "name")) or "", "char_count": len(slide_text)})
                text_blocks = slide_info  # only for structure
                page_count = len(pages)
                del text_blocks
            else:
                text_container = body.find(_q("office", "text"))
                if text_container is None:
                    text_container = body
                # Walk in document order, handling paragraphs/headings/tables.
                def walk(container: Any) -> None:
                    for child in list(container):
                        if child.tag == _q("text", "h"):
                            value = _odf_text(child)
                            if value:
                                try:
                                    level = int(child.get(_q("text", "outline-level")) or "1")
                                except ValueError:
                                    level = 1
                                headings.append({"level": level, "text": value})
                                text_parts.append(value)
                        elif child.tag == _q("text", "p"):
                            value = _odf_text(child)
                            if value:
                                text_parts.append(value)
                        elif child.tag == _q("table", "table"):
                            tables.append(_odf_table(child, context.max_table_rows))
                        elif child.tag == _q("text", "list"):
                            for item in child.findall(_q("text", "list-item")):
                                walk(item)
                        elif child.tag in {_q("text", "section"), _q("text", "list-item"), _q("text", "index-body")}:
                            walk(child)
                        elif child.tag == _q("table", "table-of-content"):
                            walk(child)

                walk(text_container)
                page_count = None
            for anchor_element in body.iter(_q("text", "a")):
                href = anchor_element.get(_q("xlink", "href"))
                if href:
                    links.append({"url": href, "text": _odf_text(anchor_element)[:300], "type": "odf_link"})
            images = [name for name in names if name.lower().startswith(("pictures/", "media/"))]
            objects = [name for name in names if "object" in name.lower() or "ole" in name.lower()]
            media = [{"name": n, "size_bytes": archive.getinfo(n).file_size} for n in images[:200]]

        full_text = truncate_text("\n\n".join(text_parts), context.max_text_chars)
        result.data = {
            "format": kind,
            "page_count": page_count,
            "slides": slide_info if kind == "odp" else None,
            "headings": headings,
            "tables": tables,
            "links": links,
            "media": media,
            "embedded_objects": objects[:200],
            "embeddings_count": len(objects),
            "metadata": metadata,
            "entities": extract_entities(full_text),
            "timestamps": {"created": metadata.get("created"), "modified": metadata.get("modified")},
            "text_truncated": len("\n\n".join(text_parts)) > context.max_text_chars,
            "note": "OpenDocument archives are parsed as XML; macros are never executed.",
        }
        result.text = full_text
        result.tables = tables
        result.links = links
        result.metadata = metadata
        if not full_text.strip():
            result.warn("Document contains no extractable text.")
        return result

    def _extract_epub(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        from bs4 import BeautifulSoup

        with zipfile.ZipFile(context.path) as archive:
            container = _read_xml(archive, "META-INF/container.xml")
            opf_path = None
            if container is not None:
                rootfile = container.find(f".//{_q('container', 'rootfile')}")
                if rootfile is not None:
                    opf_path = rootfile.get("full-path")
            if not opf_path:
                opf_candidates = [n for n in archive.namelist() if n.lower().endswith(".opf")]
                opf_path = opf_candidates[0] if opf_candidates else None
            if not opf_path:
                raise RuntimeError("EPUB archive has no OPF package document")
            opf_dir = posixpath.dirname(opf_path)
            opf = _read_xml(archive, opf_path)
            if opf is None:
                raise RuntimeError("EPUB OPF package could not be read")
            metadata: dict[str, Any] = {}
            meta_node = opf.find(_q("opf", "metadata"))
            if meta_node is not None:
                for child in meta_node:
                    local = child.tag.rsplit("}", 1)[-1].lower()
                    text_value = (child.text or "").strip()
                    if not text_value:
                        continue
                    if local == "title":
                        metadata.setdefault("title", text_value)
                    elif local in {"creator", "author"}:
                        authors = metadata.setdefault("authors", [])
                        if text_value not in authors:
                            authors.append(text_value)
                    elif local == "language":
                        metadata.setdefault("language", text_value)
                    elif local == "publisher":
                        metadata.setdefault("publisher", text_value)
                    elif local == "description":
                        metadata.setdefault("description", text_value)
                    elif local == "subject":
                        subjects = metadata.setdefault("keywords", [])
                        if text_value not in subjects:
                            subjects.append(text_value)
                    elif local == "identifier":
                        metadata.setdefault("identifier", text_value)
                    elif local == "date":
                        normalized = timestamp_to_iso(text_value)
                        if normalized:
                            metadata.setdefault("date", normalized)
                    elif local == "modified":
                        normalized = timestamp_to_iso(text_value)
                        if normalized:
                            metadata["modified"] = normalized
                    elif local == "meta" and (child.get("property") or "").lower() == "dcterms:modified":
                        normalized = timestamp_to_iso(child.text)
                        if normalized:
                            metadata["modified"] = normalized
            if metadata.get("authors"):
                metadata["author"] = ", ".join(metadata["authors"])
            created = metadata.get("date")
            if created:
                metadata["created"] = created

            manifest: dict[str, dict[str, str]] = {}
            for item in opf.iter(_q("opf", "item")):
                item_id = item.get("id")
                href = item.get("href")
                if item_id and href:
                    manifest[item_id] = {
                        "href": href,
                        "media_type": item.get("media-type") or "",
                        "properties": item.get("properties") or "",
                    }
            spine_ids = [ref.get("idref") for ref in opf.iter(_q("opf", "itemref")) if ref.get("idref")]
            documents: list[dict[str, Any]] = []
            text_parts: list[str] = []
            headings: list[dict[str, Any]] = []
            links: list[dict[str, Any]] = []
            total_chars = 0
            truncated = False
            for idref in spine_ids[:500]:
                entry = manifest.get(idref)
                if not entry:
                    continue
                zip_path = posixpath.normpath(posixpath.join(opf_dir, unquote(entry["href"])))
                try:
                    raw = archive.read(zip_path)
                except KeyError:
                    result.warn(f"EPUB spine item missing from archive: {zip_path}")
                    continue
                soup = BeautifulSoup(raw, "html.parser")
                title = soup.title.get_text(" ", strip=True) if soup.title else ""
                body = soup.body or soup
                doc_text = body.get_text("\n", strip=True)
                doc_headings = []
                for h in body.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
                    value = h.get_text(" ", strip=True)
                    if value:
                        level = int(h.name[1])
                        headings.append({"document": zip_path, "level": level, "text": value})
                        doc_headings.append({"level": level, "text": value})
                for anchor in body.find_all("a", href=True):
                    href = anchor["href"].strip()
                    if href:
                        links.append({"url": href, "text": anchor.get_text(" ", strip=True)[:300], "document": zip_path})
                remaining = context.max_text_chars - total_chars
                if remaining > 0 and doc_text.strip():
                    chunk = doc_text[:remaining]
                    text_parts.append(f"--- {zip_path} ---\n{chunk}")
                    total_chars += len(chunk)
                    if len(doc_text) > remaining:
                        truncated = True
                elif doc_text.strip():
                    truncated = True
                documents.append({"path": zip_path, "media_type": entry["media_type"], "title": title, "heading_count": len(doc_headings), "char_count": len(doc_text)})

        full_text = "\n\n".join(text_parts)
        result.data = {
            "format": "epub",
            "documents": documents,
            "document_count": len(documents),
            "headings": headings,
            "links": links[: int(context.option("max_links", 2000) or 2000)],
            "metadata": metadata,
            "entities": extract_entities(full_text),
            "timestamps": {"created": metadata.get("created"), "modified": metadata.get("modified")},
            "text_truncated": truncated,
        }
        result.text = full_text
        result.links = result.data["links"]
        result.metadata = metadata
        if not full_text.strip():
            result.warn("EPUB contains no extractable text.")
        return result


class DocLegacyExtractor(BaseExtractor):
    name = "doc_legacy"
    display_name = "Legacy Word (.doc)"
    category = "document"
    provenance = "embedded"
    description = "Extracts plain text from legacy OLE .doc files via the optional antiword binary."
    steps = ("doc", "document", "text")
    required_binaries = ("antiword",)

    def availability(self) -> tuple[bool, str]:
        if shutil.which("antiword") is None:
            return False, "Legacy .doc extraction requires the optional 'antiword' executable on PATH."
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        completed = subprocess.run(["antiword", str(context.path)], capture_output=True, timeout=60, check=False)
        if completed.returncode != 0:
            raise RuntimeError((completed.stderr or b"").decode("utf-8", errors="replace").strip()[:500] or "antiword failed")
        text = completed.stdout.decode("utf-8", errors="replace")
        text = truncate_text(text, context.max_text_chars)
        result.data = {"format": "doc", "method": "antiword", "entities": extract_entities(text), "text_truncated": len(text) >= context.max_text_chars}
        result.text = text
        result.warn("Legacy .doc binary metadata (author, timestamps) is not parsed; install ExifTool or convert to DOCX for full metadata.")
        return result


class PptLegacyExtractor(BaseExtractor):
    name = "ppt_legacy"
    display_name = "Legacy PowerPoint (.ppt)"
    category = "document"
    provenance = "embedded"
    description = "Extracts slide text from legacy OLE .ppt files via the optional catppt binary."
    steps = ("ppt", "document", "text")
    required_binaries = ("catppt",)

    def availability(self) -> tuple[bool, str]:
        if shutil.which("catppt") is None:
            return False, "Legacy .ppt extraction requires the optional 'catppt' executable on PATH."
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        completed = subprocess.run(["catppt", str(context.path)], capture_output=True, timeout=60, check=False)
        if completed.returncode != 0:
            raise RuntimeError((completed.stderr or b"").decode("utf-8", errors="replace").strip()[:500] or "catppt failed")
        text = truncate_text(completed.stdout.decode("utf-8", errors="replace"), context.max_text_chars)
        result.data = {"format": "ppt", "method": "catppt", "entities": extract_entities(text)}
        result.text = text
        result.warn("Legacy .ppt binary metadata is not parsed; convert to PPTX for full fidelity.")
        return result

"""Unified metadata assembly, provenance tracking and missing-field analysis."""

from __future__ import annotations

from typing import Any

from omnitrace_toolkit.core.constants import (
    COMMON_EXPECTED_FIELDS,
    IMAGE_EXPECTED_FIELDS,
    REPORT_MISSING_FIELD_HINTS,
)
from omnitrace_toolkit.core.models import ArtifactInfo, ExtractorReport, FileTypeInfo
from omnitrace_toolkit.core.utils import json_safe

# Lower rank wins when two extractors supply the same key.
PROVENANCE_PRIORITY = {
    "embedded": 0,
    "filesystem": 1,
    "external": 2,
    "ocr": 3,
    "computed": 4,
    "inferred": 5,
    "unknown": 6,
}

CATEGORY_EXPECTED_FIELDS: dict[str, tuple[str, ...]] = {
    "image": ("camera_make", "camera_model", "gps_latitude", "gps_longitude", "created", "modified", "author"),
    "document": ("title", "author", "created", "modified"),
    "spreadsheet": ("title", "author", "created", "modified"),
    "audio": ("title", "artist", "created"),
    "video": ("title", "created"),
    "archive": (),
    "web": ("title", "description"),
    "database": (),
    "unknown": (),
}

TEXT_PREFERENCE = (
    "web",
    "pdf",
    "docx",
    "pptx",
    "odt",
    "txt",
    "markdown",
    "csv",
    "tsv",
    "json",
    "xml",
)


def _is_present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return bool(value)
    return True


class MetadataManager:
    """Combines extractor outputs into the unified result payload."""

    def build(
        self,
        reports: list[ExtractorReport],
        artifact: ArtifactInfo,
        file_type: FileTypeInfo,
        timestamps: dict[str, Any],
        *,
        ocr_enabled: bool = True,
    ) -> dict[str, Any]:
        metadata: dict[str, Any] = {}
        field_provenance: dict[str, str] = {}
        sections: dict[str, dict[str, Any]] = {}
        tables: list[dict[str, Any]] = []
        links: list[dict[str, Any]] = []
        warnings: list[str] = []
        errors: list[str] = []
        ocr: dict[str, Any] = {}
        gps: dict[str, Any] | None = None
        text_candidates: list[tuple[int, str]] = []

        for report in reports:
            # Sections retain full structured data under the extractor name.
            if report.data:
                if report.name in sections:
                    existing = sections[report.name]
                    if isinstance(existing, dict):
                        existing.update(report.data)
                else:
                    sections[report.name] = json_safe(report.data)

            # Merge normalized metadata, respecting provenance precedence.
            for key, value in report.metadata.items():
                if not _is_present(value):
                    continue
                new_rank = PROVENANCE_PRIORITY.get(report.provenance, 6)
                old_rank = PROVENANCE_PRIORITY.get(field_provenance.get(key, "unknown"), 6)
                if key not in metadata or new_rank < old_rank:
                    metadata[key] = json_safe(value)
                    field_provenance[key] = report.provenance

            for table in report.tables:
                if isinstance(table, dict):
                    item = dict(table)
                    item.setdefault("source", report.name)
                    tables.append(json_safe(item))
            for link in report.links:
                if isinstance(link, dict):
                    item = dict(link)
                    item.setdefault("source", report.name)
                    links.append(json_safe(item))

            for warning in report.warnings:
                message = f"[{report.name}] {warning}"
                if message not in warnings:
                    warnings.append(message)
            if report.status == "unavailable":
                for error in report.errors:
                    message = f"[{report.name}] unavailable: {error}"
                    if message not in warnings:
                        warnings.append(message)
            elif report.status == "error":
                for error in report.errors:
                    message = f"[{report.name}] {error}"
                    if message not in errors:
                        errors.append(message)
            elif report.status == "partial":
                for error in report.errors:
                    message = f"[{report.name}] {error}"
                    if message not in warnings:
                        warnings.append(message)

            if report.name == "ocr" and report.data:
                ocr = dict(report.data)
            elif isinstance(report.data.get("ocr"), dict) and report.data["ocr"]:
                # PDF OCR results are nested inside the PDF section.
                ocr = dict(report.data["ocr"])
            if report.name == "gps" and report.data.get("found"):
                gps = json_safe(report.data)

            if report.text and report.text.strip():
                try:
                    rank = TEXT_PREFERENCE.index(report.name)
                except ValueError:
                    rank = len(TEXT_PREFERENCE) + (0 if report.name == "ocr" else 1)
                text_candidates.append((rank, report.text))

        # Primary text: prefer document/web text over OCR-only text.
        text_candidates.sort(key=lambda pair: pair[0])
        primary_text = text_candidates[0][1] if text_candidates else ""
        if gps and gps.get("found") and not ocr_enabled:
            pass

        missing = self._missing_fields(metadata, file_type, reports, ocr_enabled, ocr)

        # De-duplicate links by URL when possible, preserving order.
        seen_links: set[str] = set()
        unique_links: list[dict[str, Any]] = []
        for link in links:
            url = str(link.get("url") or link.get("href") or "")
            key = url or repr(link)
            if key in seen_links:
                continue
            seen_links.add(key)
            unique_links.append(link)

        return {
            "metadata": metadata,
            "field_provenance": field_provenance,
            "sections": sections,
            "tables": tables,
            "links": unique_links,
            "warnings": warnings,
            "errors": errors,
            "ocr": ocr,
            "gps": gps,
            "text": primary_text,
            "missing_fields": missing,
        }

    @staticmethod
    def _missing_fields(
        metadata: dict[str, Any],
        file_type: FileTypeInfo,
        reports: list[ExtractorReport],
        ocr_enabled: bool,
        ocr: dict[str, Any],
    ) -> list[str]:
        expected: list[str] = list(COMMON_EXPECTED_FIELDS)
        expected.extend(CATEGORY_EXPECTED_FIELDS.get(file_type.category, ()))
        if file_type.category == "image":
            expected.extend(f for f in IMAGE_EXPECTED_FIELDS if f != "ocr_text")
        # Preserve order, drop duplicates.
        ordered: list[str] = []
        for field in expected:
            if field not in ordered:
                ordered.append(field)
        missing = [field for field in ordered if not _is_present(metadata.get(field))]
        # OCR absence is only "missing" when OCR actually ran and succeeded.
        if file_type.category == "image" and ocr_enabled and not _is_present(ocr.get("text")):
            ocr_report = next((r for r in reports if r.name == "ocr"), None)
            if (
                ocr_report is not None
                and ocr_report.status in {"ok", "partial"}
                and ocr_report.data.get("enabled", True)
                and not _is_present(ocr.get("text"))
            ):
                missing.append("ocr_text")
        return missing

    @staticmethod
    def hints_for_missing(missing: list[str]) -> dict[str, str]:
        return {field: REPORT_MISSING_FIELD_HINTS.get(field, f"No '{field}' value was found.") for field in missing}

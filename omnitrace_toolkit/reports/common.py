"""Shared helpers for report renderers."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Iterable

from omnitrace_toolkit.core.constants import APP_NAME, CREATOR, GITHUB_URL, INSTAGRAM_URL, TAGLINE, VERSION
from omnitrace_toolkit.core.models import ExtractionResult
from omnitrace_toolkit.core.utils import human_size, json_safe, safe_filename, utc_now_iso

REPORT_TITLE = f"{APP_NAME} Extraction Report"


def as_result_list(results: ExtractionResult | Iterable[ExtractionResult]) -> list[ExtractionResult]:
    if isinstance(results, ExtractionResult):
        return [results]
    return [r for r in results if isinstance(r, ExtractionResult)]


def report_timestamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def result_slug(result: ExtractionResult) -> str:
    path_text = str(result.artifact.path or "")
    if path_text.startswith(("http://", "https://")):
        stem = result.artifact.name or "web_page"
    else:
        path = Path(path_text)
        # Include the extension (with dots as underscores) so sample_data.csv/.json/.xml never collide.
        stem = path.name if path.name else (result.artifact.name or "artifact")
    return safe_filename(stem.replace(".", "_"), "artifact")[:70]


def unique_output_path(output_dir: Path, stem: str, extension: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    candidate = output_dir / f"{stem}.{extension}"
    counter = 2
    while candidate.exists():
        candidate = output_dir / f"{stem}_{counter}.{extension}"
        counter += 1
    return candidate


def report_metadata() -> dict[str, Any]:
    return {
        "report_title": REPORT_TITLE,
        "generator": APP_NAME,
        "generator_version": VERSION,
        "tagline": TAGLINE,
        "creator": CREATOR,
        "github": GITHUB_URL,
        "instagram": INSTAGRAM_URL,
        "generated_at": utc_now_iso(),
    }


def display_value(value: Any, *, max_len: int = 2000) -> str:
    """Render a metadata value for text/HTML/CSV reports."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value if len(value) <= max_len else value[:max_len] + f"... [truncated {len(value) - max_len} chars]"
    try:
        rendered = json.dumps(json_safe(value), ensure_ascii=False, sort_keys=False)
    except Exception:  # noqa: BLE001
        rendered = str(value)
    return rendered if len(rendered) <= max_len else rendered[:max_len] + f"... [truncated {len(rendered) - max_len} chars]"


def pretty_json(value: Any, *, indent: int = 2, max_chars: int | None = None) -> str:
    rendered = json.dumps(json_safe(value), indent=indent, ensure_ascii=False)
    if max_chars and len(rendered) > max_chars:
        return rendered[:max_chars] + f"\n... [truncated {len(rendered) - max_chars} chars; use the JSON report for full data]"
    return rendered


def extractor_summary(result: ExtractionResult) -> list[dict[str, Any]]:
    return [
        {
            "name": report.name,
            "status": report.status,
            "provenance": report.provenance,
            "duration_ms": report.duration_ms,
            "warnings": len(report.warnings),
            "errors": len(report.errors),
            "description": report.description,
            "engine": report.engine,
        }
        for report in result.extractors
    ]


def primary_summary(result: ExtractionResult) -> dict[str, Any]:
    meta = result.metadata or {}
    gps = result.gps or {}
    ocr = result.ocr or {}
    fs = (result.timestamps or {}).get("filesystem", {}) if isinstance(result.timestamps, dict) else {}
    embedded = (result.timestamps or {}).get("embedded", []) if isinstance(result.timestamps, dict) else []
    created_embedded = next((e.get("timestamp") for e in embedded if isinstance(e, dict) and e.get("label") == "Embedded creation timestamp"), None)
    if not created_embedded:
        created_embedded = next(
            (e.get("timestamp") for e in embedded if isinstance(e, dict) and ("creation" in str(e.get("label", "")).lower() or "original" in str(e.get("label", "")).lower())),
            None,
        )
    title = meta.get("title") or meta.get("og_title") or ""
    author = meta.get("author") or ""
    return {
        "source_path": result.artifact.path,
        "file_name": result.artifact.name,
        "detected_type": result.file_type.kind,
        "category": result.file_type.category,
        "description": result.file_type.description,
        "mime_type": result.file_type.mime_type,
        "extension": result.artifact.extension,
        "extension_matches": result.artifact.extension_matches,
        "size_bytes": result.artifact.size_bytes,
        "size_human": human_size(result.artifact.size_bytes),
        "modified_fs": (fs.get("modified") or {}).get("iso") if isinstance(fs, dict) else None,
        "created_embedded": created_embedded,
        "modified_embedded": meta.get("modified"),
        "title": title,
        "author": author,
        "camera_make": meta.get("camera_make", ""),
        "camera_model": meta.get("camera_model", ""),
        "gps_latitude": gps.get("latitude") if gps.get("found") else "",
        "gps_longitude": gps.get("longitude") if gps.get("found") else "",
        "gps_altitude_m": gps.get("altitude_m") if gps.get("found") else "",
        "map_url": (gps.get("map_links") or {}).get("openstreetmap", "") if gps.get("found") else "",
        "sha256": (result.hashes or {}).get("sha256", ""),
        "sha1": (result.hashes or {}).get("sha1", ""),
        "md5": (result.hashes or {}).get("md5", ""),
        "page_count": meta.get("page_count", ""),
        "sheet_count": meta.get("sheet_count", ""),
        "duration_seconds": meta.get("duration_seconds", (result.sections.get("audio_metadata", {}) or {}).get("duration_seconds", (result.sections.get("video_metadata", {}) or {}).get("duration_seconds", ""))),
        "width": meta.get("width", ""),
        "height": meta.get("height", ""),
        "ocr_text": (ocr.get("text") if isinstance(ocr, dict) else "") or "",
        "ocr_confidence": (ocr.get("mean_confidence") if isinstance(ocr, dict) else "") or "",
        "text_chars": len(result.text or ""),
        "warnings_count": len(result.warnings),
        "errors_count": len(result.errors),
        "missing_fields_count": len(result.missing_fields),
        "extracted_at": result.extracted_at,
        "duration_ms": result.duration_ms,
        "omnitrace_version": result.omnitrace_version,
        "workflow": result.workflow or "",
    }


def result_engine_summary(result: ExtractionResult) -> dict[str, Any]:
    engine = dict(result.engine or {})
    engine.pop("options", None)  # avoid dumping large runtime option payloads into text summaries
    return engine

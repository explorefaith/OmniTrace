"""CSV report renderer (one row per analysed file)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.models import ExtractionResult
from omnitrace_toolkit.core.utils import json_safe
from omnitrace_toolkit.reports.common import as_result_list, display_value, primary_summary, report_timestamp, result_slug, unique_output_path

CSV_COLUMNS = [
    "source_path",
    "file_name",
    "detected_type",
    "category",
    "description",
    "mime_type",
    "extension",
    "extension_matches",
    "size_bytes",
    "size_human",
    "modified_fs",
    "created_embedded",
    "modified_embedded",
    "title",
    "author",
    "camera_make",
    "camera_model",
    "gps_latitude",
    "gps_longitude",
    "gps_altitude_m",
    "map_url",
    "sha256",
    "sha1",
    "md5",
    "page_count",
    "sheet_count",
    "duration_seconds",
    "width",
    "height",
    "ocr_text",
    "ocr_confidence",
    "text_chars",
    "warnings_count",
    "errors_count",
    "missing_fields_count",
    "warnings",
    "errors",
    "missing_fields",
    "extracted_at",
    "duration_ms",
    "omnitrace_version",
    "workflow",
    "extractors_run",
    "metadata_json",
    "field_provenance_json",
    "gps_json",
]


def build_csv_row(result: ExtractionResult) -> dict[str, Any]:
    summary = primary_summary(result)
    row: dict[str, Any] = {column: summary.get(column, "") for column in CSV_COLUMNS}
    row["warnings"] = " | ".join(result.warnings)
    row["errors"] = " | ".join(result.errors)
    row["missing_fields"] = " | ".join(result.missing_fields)
    row["extractors_run"] = " | ".join(f"{r.name}:{r.status}" for r in result.extractors)
    row["metadata_json"] = json.dumps(json_safe(result.metadata), ensure_ascii=False, sort_keys=True)
    row["field_provenance_json"] = json.dumps(json_safe(result.field_provenance), ensure_ascii=False, sort_keys=True)
    row["gps_json"] = json.dumps(json_safe(result.gps or {}), ensure_ascii=False, sort_keys=True)
    # Flatten non-scalar summary fields to strings.
    for key, value in list(row.items()):
        if isinstance(value, (dict, list)):
            row[key] = display_value(value, max_len=100_000)
        elif value is None:
            row[key] = ""
    return row


def write_csv_report(results: ExtractionResult | list[ExtractionResult], output_dir: str | Path) -> Path:
    items = as_result_list(results)
    root = Path(output_dir).expanduser()
    if len(items) == 1:
        stem = f"omnitrace_{result_slug(items[0])}_{report_timestamp()}"
    else:
        stem = f"omnitrace_batch_{len(items)}_files_{report_timestamp()}"
    path = unique_output_path(root, stem, "csv")
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for result in items:
            writer.writerow(build_csv_row(result))
    return path

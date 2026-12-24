"""JSON report renderer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.models import ExtractionResult
from omnitrace_toolkit.core.utils import json_safe, safe_filename
from omnitrace_toolkit.reports.common import as_result_list, report_metadata, report_timestamp, result_slug, unique_output_path


def build_json_report(result: ExtractionResult, *, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "report": metadata or report_metadata(),
        "result": result.to_dict(),
    }


def render_json(result: ExtractionResult) -> str:
    payload = build_json_report(result)
    return json.dumps(json_safe(payload), indent=2, ensure_ascii=False) + "\n"


def write_json_reports(results: ExtractionResult | list[ExtractionResult], output_dir: str | Path) -> list[Path]:
    items = as_result_list(results)
    root = Path(output_dir).expanduser()
    stamp = report_timestamp()
    paths: list[Path] = []
    for result in items:
        path = unique_output_path(root, f"omnitrace_{result_slug(result)}_{stamp}", "json")
        path.write_text(render_json(result), encoding="utf-8")
        paths.append(path)
    return paths


def write_batch_summary_json(summary: Any, output_dir: str | Path) -> Path:
    """Write a batch summary (without embedding every full result twice)."""
    root = Path(output_dir).expanduser()
    payload = summary.to_dict() if hasattr(summary, "to_dict") else json_safe(summary)
    if isinstance(payload, dict):
        for item in payload.get("items", []):
            if isinstance(item, dict) and isinstance(item.get("result"), dict):
                # Keep summary lightweight; full per-file reports are separate files.
                item["result"] = {
                    "detected_type": item["result"].get("file_type", {}).get("kind"),
                    "category": item["result"].get("file_type", {}).get("category"),
                    "warnings": item["result"].get("warnings", []),
                    "errors": item["result"].get("errors", []),
                }
    path = unique_output_path(root, f"omnitrace_batch_summary_{report_timestamp()}", "json")
    path.write_text(json.dumps({"report": report_metadata(), "batch": payload}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path

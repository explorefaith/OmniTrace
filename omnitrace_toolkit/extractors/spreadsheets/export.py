"""CSV / structured-JSON conversion for extracted spreadsheet sheets."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.models import ExtractionResult
from omnitrace_toolkit.core.utils import json_safe, safe_filename


def _unique_path(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}.{suffix}"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{stem}_{counter}.{suffix}"
        counter += 1
    return candidate


def extract_sheet_payloads(result: ExtractionResult) -> list[dict[str, Any]]:
    """Return normalised sheet payloads from xlsx/ods/xls/csv extraction results."""
    sections = result.sections or {}
    payloads: list[dict[str, Any]] = []
    for section_name in ("xlsx", "ods", "xls"):
        section = sections.get(section_name)
        if not isinstance(section, dict):
            continue
        for sheet in section.get("sheets") or []:
            headers = list(sheet.get("headers") or [])
            rows = list(sheet.get("rows") or [])
            if headers and rows and isinstance(rows[0], list) and rows[0] == headers:
                data_rows = rows[1:]
            else:
                data_rows = rows
            payloads.append({"name": str(sheet.get("name") or "sheet"), "headers": headers, "rows": data_rows, "source": section_name})
        break
    if not payloads:
        section = sections.get("csv")
        if isinstance(section, dict):
            payloads.append(
                {
                    "name": Path(result.artifact.name).stem or "csv",
                    "headers": list(section.get("headers") or []),
                    "rows": list(section.get("rows") or []),
                    "source": "csv",
                }
            )
    return payloads


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(json_safe(value), ensure_ascii=False)
    return str(value)


def export_sheets(
    result: ExtractionResult,
    output_dir: str | Path,
    formats: tuple[str, ...] | list[str] = ("csv", "json"),
) -> list[Path]:
    """Write each sheet to CSV and/or structured JSON. Existing files are never overwritten."""
    payloads = extract_sheet_payloads(result)
    if not payloads:
        raise ValueError("No spreadsheet sheet data was found in this extraction result.")
    requested = [str(fmt).strip().lower() for fmt in formats]
    invalid = [fmt for fmt in requested if fmt not in {"csv", "json"}]
    if invalid or not requested:
        raise ValueError("Export formats must be 'csv' and/or 'json'.")
    root = Path(output_dir).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for payload in payloads:
        base = safe_filename(f"{Path(result.artifact.name).stem}_{payload['name']}", "sheet")[:80]
        if "csv" in requested:
            target = _unique_path(root, base, "csv")
            with target.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                if payload["headers"]:
                    writer.writerow([_csv_cell(cell) for cell in payload["headers"]])
                for row in payload["rows"]:
                    cells = row if isinstance(row, list) else [row]
                    writer.writerow([_csv_cell(cell) for cell in cells])
            written.append(target)
        if "json" in requested:
            target = _unique_path(root, base, "json")
            structured = {
                "source_file": result.artifact.name,
                "source_format": payload["source"],
                "sheet": payload["name"],
                "headers": json_safe(payload["headers"]),
                "row_count": len(payload["rows"]),
                "rows": json_safe(payload["rows"]),
            }
            target.write_text(json.dumps(structured, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            written.append(target)
    return written

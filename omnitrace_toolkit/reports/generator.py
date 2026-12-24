"""Report generation facade used by the CLI, workflows and batch processing."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from omnitrace_toolkit.core.models import ExtractionResult
from omnitrace_toolkit.reports.common import as_result_list
from omnitrace_toolkit.reports.csv_report import write_csv_report
from omnitrace_toolkit.reports.html_report import write_html_reports
from omnitrace_toolkit.reports.json_report import write_batch_summary_json, write_json_reports
from omnitrace_toolkit.reports.text_report import write_text_reports

SUPPORTED_FORMATS = ("json", "csv", "txt", "html")


def generate_reports(
    results: ExtractionResult | Iterable[ExtractionResult],
    output_dir: str | Path,
    formats: Iterable[str] = ("json",),
) -> list[Path]:
    """Write one or more reports into ``output_dir`` and return created paths.

    JSON/TXT/HTML are produced once per analysed file. CSV is produced once as
    a table with one row per file. Existing files are never overwritten; a
    numeric suffix is appended instead.
    """
    items = as_result_list(results)
    if not items:
        raise ValueError("No extraction results supplied for report generation.")
    requested: list[str] = []
    for fmt in formats:
        clean = str(fmt).strip().lower()
        if clean not in SUPPORTED_FORMATS:
            raise ValueError(f"Unsupported report format: {fmt!r}. Supported: {', '.join(SUPPORTED_FORMATS)}")
        if clean not in requested:
            requested.append(clean)
    if not requested:
        raise ValueError("At least one report format is required.")
    root = Path(output_dir).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for fmt in requested:
        if fmt == "json":
            paths.extend(write_json_reports(items, root))
        elif fmt == "csv":
            paths.append(write_csv_report(items, root))
        elif fmt == "txt":
            paths.extend(write_text_reports(items, root))
        elif fmt == "html":
            paths.extend(write_html_reports(items, root))
    return paths


def generate_batch_outputs(summary, output_dir: str | Path, formats: Iterable[str] = ("json",)) -> list[Path]:
    """Write per-file reports plus a lightweight batch summary JSON."""
    root = Path(output_dir).expanduser()
    results = [item.result for item in summary.items if item.result is not None]
    paths: list[Path] = []
    if results:
        paths.extend(generate_reports(results, root, formats))
    paths.append(write_batch_summary_json(summary, root))
    return paths

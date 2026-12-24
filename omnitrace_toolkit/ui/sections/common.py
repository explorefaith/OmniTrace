"""Shared helpers for interactive section screens."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table

from omnitrace_toolkit.core.constants import CATEGORIES
from omnitrace_toolkit.core.file_detector import detect_file
from omnitrace_toolkit.core.models import ExtractionResult
from omnitrace_toolkit.core.utils import json_safe, safe_filename
from omnitrace_toolkit.core.workflow import Workflow, WorkflowError, parse_steps
from omnitrace_toolkit.reports.generator import SUPPORTED_FORMATS, generate_reports
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import (
    error,
    info,
    make_table,
    muted,
    print_header,
    print_result_summary,
    result_actions,
    run_with_progress,
    success,
    warning,
)


def clean_path(raw: str) -> Path:
    text = str(raw or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        text = text[1:-1]
    return Path(text).expanduser()


def section_menu(ctx: AppContext, items: list[tuple[str, str]], *, back_label: str = "Back") -> str:
    rows = [[str(index), label, description] for index, (label, description) in enumerate(items, start=1)]
    rows.append(["0", back_label, "Return to the previous menu"])
    ctx.console.print(make_table(ctx, None, ["#", "Action", "Description"], rows))
    choices = [str(i) for i in range(0, len(items) + 1)]
    return Prompt.ask("[primary]Select option[/primary]", choices=choices, default="0", console=ctx.console)


def ask_file(ctx: AppContext, message: str = "File path") -> Path | None:
    raw = Prompt.ask(f"[primary]{message}[/primary]", console=ctx.console).strip()
    if not raw:
        return None
    path = clean_path(raw)
    if not path.exists():
        error(ctx, f"File not found: {path}")
        return None
    if not path.is_file():
        error(ctx, f"Not a regular file: {path}")
        return None
    return path


def ask_directory(ctx: AppContext, message: str = "Directory path", *, must_exist: bool = True, default: str | None = None) -> Path | None:
    raw = Prompt.ask(f"[primary]{message}[/primary]", default=default or "", console=ctx.console).strip()
    if not raw:
        return None
    path = clean_path(raw)
    if must_exist and not path.is_dir():
        error(ctx, f"Directory not found: {path}")
        return None
    if path.exists() and not path.is_dir():
        error(ctx, f"Not a directory: {path}")
        return None
    return path


def ask_formats(ctx: AppContext, default: str = "json") -> list[str] | None:
    raw = Prompt.ask(
        "Report format(s): [json / csv / txt / html / all]",
        default=default,
        console=ctx.console,
    ).strip().lower()
    tokens = [token.strip() for token in raw.replace(" ", ",").split(",") if token.strip()]
    if not tokens or "all" in tokens:
        return list(SUPPORTED_FORMATS)
    invalid = [token for token in tokens if token not in SUPPORTED_FORMATS]
    if invalid:
        error(ctx, f"Unsupported report format(s): {', '.join(invalid)}. Choose from {', '.join(SUPPORTED_FORMATS)}.")
        return None
    return tokens


def require_category(ctx: AppContext, path: Path, categories: set[str], section_name: str) -> bool:
    try:
        info = detect_file(path)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Could not inspect {path.name}: {exc}")
        return False
    if info.category not in categories:
        error(
            ctx,
            f"{path.name} is detected as {info.description} ({info.category}), not {section_name}. "
            "Use the matching section or the Universal Extractor.",
        )
        return False
    return True


def run_analysis_interactive(
    ctx: AppContext,
    path: Path,
    *,
    workflow: Any | None = None,
    options: dict[str, Any] | None = None,
    extra_extractors: list[str] | None = None,
    title: str | None = None,
    show_summary: bool = True,
    offer_actions: bool = True,
) -> ExtractionResult | None:
    """Analyse one file with a progress display and error panel."""
    try:
        result = run_with_progress(
            ctx,
            lambda callback: ctx.engine.analyze(
                path,
                options=options,
                workflow=workflow,
                extra_extractors=extra_extractors,
                progress=callback,
            ),
            f"Analysing {path.name}",
        )
    except KeyboardInterrupt:
        warning(ctx, "Analysis cancelled.")
        return None
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Analysis failed: {type(exc).__name__}: {exc}")
        return None
    if show_summary:
        ctx.console.print()
        print_result_summary(ctx, result, title=title)
    if offer_actions:
        result_actions(ctx, result)
    return result


def run_custom_steps(ctx: AppContext, path: Path, categories: list[str] | None = None) -> ExtractionResult | None:
    """Prompt for a custom step pipeline and run it as an ad-hoc workflow."""
    info(ctx, "Enter steps separated by commas or '->'. Examples:")
    muted(ctx, "  exif, gps, ocr, timestamp, hash, report")
    muted(ctx, "  document, text, links, tables, hash, json_report")
    muted(ctx, "  properties, exif, gps, timestamp, hash")
    raw = Prompt.ask("[primary]Workflow steps[/primary] (or * for everything)", default="*", console=ctx.console).strip()
    steps = parse_steps(raw)
    if not steps:
        warning(ctx, "No steps entered.")
        return None
    workflow = Workflow(
        name="custom_inline",
        title="Custom inline workflow",
        description="Ad-hoc workflow entered in the interactive session.",
        steps=steps,
        categories=categories or ["*"],
        output_format="json",
        builtin=False,
    )
    return run_analysis_interactive(ctx, path, workflow=workflow)


def generate_report_after(ctx: AppContext, result: ExtractionResult, default_format: str | None = None) -> list[Path]:
    default = default_format or str(ctx.config.get("reporting.default_format", "json"))
    formats = ask_formats(ctx, default=default)
    if not formats:
        return []
    default_dir = str(ctx.config.get("reporting.default_output_dir", "reports_output"))
    output_raw = Prompt.ask("[primary]Output directory[/primary]", default=default_dir, console=ctx.console).strip() or default_dir
    try:
        paths = generate_reports(result, clean_path(output_raw), formats)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Report generation failed: {type(exc).__name__}: {exc}")
        return []
    success(ctx, f"Wrote {len(paths)} report file(s):")
    for report_path in paths:
        ctx.console.print(f"  [accent]{report_path}[/accent]")
    return paths


def load_result_from_json_report(path: Path) -> ExtractionResult:
    """Load an ExtractionResult from an OmniTrace JSON report or raw result JSON."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "result" in payload and isinstance(payload["result"], dict):
        data = payload["result"]
    elif isinstance(payload, dict) and "artifact" in payload and "file_type" in payload:
        data = payload
    else:
        raise ValueError("JSON file is not an OmniTrace extraction report (missing 'result'/'artifact'/'file_type').")
    return ExtractionResult.model_validate(data)


def summarize_provenance_counts(result: ExtractionResult) -> dict[str, int]:
    counts: dict[str, int] = {}
    for provenance in result.field_provenance.values():
        counts[provenance] = counts.get(provenance, 0) + 1
    return counts


def run_batch_interactive(ctx: AppContext) -> None:
    """Interactive batch processing flow shared by Batch and Forensics sections."""
    from omnitrace_toolkit.tools.batch_processor import BatchProcessor

    print_header(ctx, "Batch Processing", "Process files and directories through the central extraction engine with error isolation.", breadcrumb="OmniTrace > Batch Processing")
    raw = Prompt.ask("[primary]Input paths[/primary] (comma-separated files/directories)", console=ctx.console).strip()
    if not raw:
        return
    inputs = [clean_path(part) for part in raw.replace(";", ",").split(",") if part.strip()]
    missing = [str(p) for p in inputs if not p.exists()]
    if missing:
        error(ctx, "Path(s) not found: " + ", ".join(missing))
        return
    recursive = Confirm.ask("Scan directories recursively?", default=bool(ctx.config.get("batch.recursive", True)), console=ctx.console)
    expand = Confirm.ask("Expand ZIP/TAR/RAR archives safely and analyse members?", default=False, console=ctx.console)
    workers_raw = Prompt.ask("Worker threads", default=str(ctx.config.get("batch.max_workers", 1)), console=ctx.console).strip()
    try:
        workers = max(1, min(16, int(workers_raw)))
    except ValueError:
        workers = 1
    workflow_raw = Prompt.ask("Workflow [default / * / workflow name]", default="default", console=ctx.console).strip()
    workflow = None if workflow_raw.lower() in {"", "default", "*"} else workflow_raw
    if workflow is not None and not ctx.workflows.exists(workflow):
        error(ctx, f"Unknown workflow: {workflow}")
        return
    ocr_enabled = Confirm.ask("Enable OCR where applicable?", default=bool(ctx.config.get("extraction.ocr_enabled", True)), console=ctx.console)
    options = {"ocr_enabled": ocr_enabled}

    from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

    theme = ctx.theme
    processor = BatchProcessor(ctx.config, ctx.engine)
    with Progress(
        SpinnerColumn(style=theme.style("primary")),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(complete_style=theme.style("primary"), finished_style=theme.style("success"), style=theme.style("border")),
        TextColumn("{task.completed}/{task.total}"),
        TimeElapsedColumn(),
        console=ctx.console,
    ) as progress:
        task = progress.add_task("Preparing batch", total=1)

        def callback(event: str, current: int, total: int, detail: str = "") -> None:
            if event == "batch_start":
                progress.update(task, total=max(total, 1), completed=0, description="Processing batch")
            elif event == "item_done":
                progress.update(task, total=max(total, 1), completed=current, description=f"Done {current}/{total}")
            elif event == "batch_done":
                progress.update(task, completed=total, description="Batch complete")

        summary = processor.process(
            inputs,
            options=options,
            recursive=recursive,
            expand_archives=expand,
            max_workers=workers,
            workflow=workflow,
            progress=callback,
        )
    ctx.console.print()
    from omnitrace_toolkit.ui.display import print_batch_summary

    print_batch_summary(ctx, summary)
    if summary.succeeded and Confirm.ask("Write batch reports?", default=True, console=ctx.console):
        formats = ask_formats(ctx, default=str(ctx.config.get("reporting.default_format", "json")))
        if formats:
            default_dir = str(ctx.config.get("reporting.default_output_dir", "reports_output"))
            out_raw = Prompt.ask("[primary]Output directory[/primary]", default=default_dir, console=ctx.console).strip() or default_dir
            try:
                from omnitrace_toolkit.reports.generator import generate_batch_outputs

                paths = generate_batch_outputs(summary, clean_path(out_raw), formats)
                success(ctx, f"Wrote {len(paths)} report file(s):")
                for report_path in paths:
                    ctx.console.print(f"  [accent]{report_path}[/accent]")
            except Exception as exc:  # noqa: BLE001
                error(ctx, f"Batch report generation failed: {type(exc).__name__}: {exc}")
    ok_items = [item for item in summary.items if item.result is not None]
    if ok_items and Confirm.ask("Inspect a processed result?", default=False, console=ctx.console):
        index = IntPrompt.ask(f"Result number (1-{len(ok_items)})", default=1, console=ctx.console)
        if 1 <= index <= len(ok_items):
            print_result_summary(ctx, ok_items[index - 1].result)
            result_actions(ctx, ok_items[index - 1].result)

"""Report Generator section."""

from __future__ import annotations

from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.reports.generator import generate_batch_outputs, generate_reports
from omnitrace_toolkit.tools.batch_processor import BatchProcessor
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, print_batch_summary, print_header, print_result_summary, success, warning
from omnitrace_toolkit.ui.sections.common import ask_directory, ask_file, ask_formats, clean_path, load_result_from_json_report, run_analysis_interactive, section_menu


def from_file_flow(ctx: AppContext) -> None:
    path = ask_file(ctx, "File to analyse and report")
    if not path:
        return
    formats = ask_formats(ctx, default=str(ctx.config.get("reporting.default_format", "json")))
    if not formats:
        return
    default_dir = str(ctx.config.get("reporting.default_output_dir", "reports_output"))
    output = ask_directory(ctx, "Report output directory", must_exist=False, default=default_dir)
    if output is None:
        return
    result = run_analysis_interactive(ctx, path, show_summary=False, offer_actions=False)
    if result is None:
        return
    try:
        paths = generate_reports(result, output, formats)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Report generation failed: {type(exc).__name__}: {exc}")
        return
    print_result_summary(ctx, result)
    success(ctx, f"Wrote {len(paths)} report file(s):")
    for report_path in paths:
        ctx.console.print(f"  [accent]{report_path}[/accent]")


def from_directory_flow(ctx: AppContext) -> None:
    directory = ask_directory(ctx, "Directory to analyse")
    if not directory:
        return
    recursive = Confirm.ask("Scan recursively?", default=True, console=ctx.console)
    formats = ask_formats(ctx, default=str(ctx.config.get("reporting.default_format", "json")))
    if not formats:
        return
    default_dir = str(ctx.config.get("reporting.default_output_dir", "reports_output"))
    output = ask_directory(ctx, "Report output directory", must_exist=False, default=default_dir)
    if output is None:
        return
    from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

    theme = ctx.theme
    processor = BatchProcessor(ctx.config, ctx.engine)
    with Progress(SpinnerColumn(style=theme.style("primary")), TextColumn("[progress.description]{task.description}"), BarColumn(complete_style=theme.style("primary"), style=theme.style("border")), TextColumn("{task.completed}/{task.total}"), TimeElapsedColumn(), console=ctx.console) as progress:
        task = progress.add_task("Preparing report batch", total=1)

        def callback(event: str, current: int, total: int, detail: str = "") -> None:
            if event == "batch_start":
                progress.update(task, total=max(total, 1), completed=0, description="Analysing files")
            elif event == "item_done":
                progress.update(task, total=max(total, 1), completed=current, description=f"Done {current}/{total}")

        summary = processor.process([directory], recursive=recursive, progress=callback)
        progress.update(task, completed=max(1, progress.tasks[task].total or 1), description="Analysis complete")
    ctx.console.print()
    print_batch_summary(ctx, summary)
    if not summary.succeeded:
        warning(ctx, "No files succeeded; no reports were generated.")
        return
    try:
        paths = generate_batch_outputs(summary, output, formats)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Report generation failed: {type(exc).__name__}: {exc}")
        return
    success(ctx, f"Wrote {len(paths)} report file(s):")
    for report_path in paths:
        ctx.console.print(f"  [accent]{report_path}[/accent]")


def from_json_flow(ctx: AppContext) -> None:
    path = ask_file(ctx, "Existing OmniTrace JSON report")
    if not path:
        return
    try:
        result = load_result_from_json_report(path)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Could not load result JSON: {type(exc).__name__}: {exc}")
        return
    formats = ask_formats(ctx, default="html")
    if not formats:
        return
    default_dir = str(ctx.config.get("reporting.default_output_dir", "reports_output"))
    output = ask_directory(ctx, "Report output directory", must_exist=False, default=default_dir)
    if output is None:
        return
    try:
        paths = generate_reports(result, output, formats)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Report generation failed: {type(exc).__name__}: {exc}")
        return
    success(ctx, f"Wrote {len(paths)} report file(s) from {path.name}:")
    for report_path in paths:
        ctx.console.print(f"  [accent]{report_path}[/accent]")


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Report Generator",
        "Professional JSON, CSV, TXT and self-contained HTML reports with provenance and missing-field notes.",
        breadcrumb="OmniTrace > Report Generator",
    )
    info(ctx, "Reports include file facts, detected type, metadata with provenance, GPS, OCR, timestamps, hashes, engine details, warnings and missing fields.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Report from a file", "Analyse one file and write reports in chosen formats"),
                ("Reports from a directory", "Batch-analyse all files and write per-file reports plus a batch summary"),
                ("Re-render from existing JSON report", "Convert a saved OmniTrace JSON result to HTML/CSV/TXT/JSON"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            from_file_flow(ctx)
        elif choice == "2":
            from_directory_flow(ctx)
        elif choice == "3":
            from_json_flow(ctx)

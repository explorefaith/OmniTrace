"""Typer command-line interface for OmniTrace."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import List, Optional

import typer
from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.core.config_manager import ConfigManager
from omnitrace_toolkit.core.constants import APP_NAME, CREATOR, GITHUB_URL, INSTAGRAM_URL, TAGLINE, VERSION
from omnitrace_toolkit.core.file_detector import detect_file
from omnitrace_toolkit.core.logger import setup_logging
from omnitrace_toolkit.core.theme_manager import ThemeManager
from omnitrace_toolkit.core.workflow import Workflow, WorkflowError, WorkflowRunner, parse_steps
from omnitrace_toolkit.extractors.archives.common import safe_extract
from omnitrace_toolkit.reports.common import pretty_json
from omnitrace_toolkit.reports.generator import SUPPORTED_FORMATS, generate_batch_outputs, generate_reports
from omnitrace_toolkit.tools.batch_processor import BatchProcessor, collect_files
from omnitrace_toolkit.tools.duplicate_detector import find_duplicates
from omnitrace_toolkit.tools.file_hash import compute_hashes, normalize_algorithms, verify_hash
from omnitrace_toolkit.tools.location_parser import parse_location
from omnitrace_toolkit.tools.metadata_comparator import compare_results
from omnitrace_toolkit.ui.app import launch_interactive
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import (
    error,
    info,
    kv_table,
    make_table,
    muted,
    print_about,
    print_batch_summary,
    print_header,
    print_result_summary,
    run_with_progress,
    success,
    warning,
)
from omnitrace_toolkit.ui.sections.common import clean_path, load_result_from_json_report

app = typer.Typer(
    name="omnitrace",
    help=f"{APP_NAME} — {TAGLINE}\n\nUniversal Data Extraction & Digital Forensics Toolkit.",
    no_args_is_help=False,
    add_completion=False,
    context_settings={"help_option_names": ["-h", "--help"]},
    epilog=f"Creator: {CREATOR} | {GITHUB_URL} | {INSTAGRAM_URL}",
)
workflow_app = typer.Typer(help="Manage and run reusable workflows.", no_args_is_help=True)
plugin_app = typer.Typer(help="Manage local extractor plugins.", no_args_is_help=True)
app.add_typer(workflow_app, name="workflow")
app.add_typer(plugin_app, name="plugins")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _get_ctx(tctx: typer.Context) -> AppContext:
    state = tctx.ensure_object(dict)
    app_ctx = state.get("app_ctx")
    if app_ctx is None:
        # Allow commands to be invoked directly in tests without the callback.
        config = ConfigManager()
        app_ctx = AppContext.create(config=config)
        state["app_ctx"] = app_ctx
    return app_ctx


def _parse_formats(raw: Optional[str], default: str = "json") -> list[str]:
    if raw is None or not str(raw).strip():
        formats = [default]
    else:
        tokens = [token.strip().lower() for token in str(raw).replace(" ", ",").split(",") if token.strip()]
        formats = list(SUPPORTED_FORMATS) if "all" in tokens else tokens
    invalid = [fmt for fmt in formats if fmt not in SUPPORTED_FORMATS]
    if invalid:
        raise ValueError(f"Unsupported report format(s): {', '.join(invalid)}. Supported: {', '.join(SUPPORTED_FORMATS)} or all.")
    if not formats:
        raise ValueError("At least one report format is required.")
    return formats


def _validate_category(ctx: AppContext, path: Path, categories: set[str], label: str) -> None:
    detected = detect_file(path)
    if detected.category not in categories:
        ctx.error_panel(
            "File type mismatch",
            f"{path.name} is detected as {detected.description} ({detected.category}), not {label}. "
            "Use 'scan' for automatic routing or the matching command.",
        )
        raise typer.Exit(code=2)


def _emit_result(ctx: AppContext, result, *, print_json: bool, format_raw: Optional[str], output: Optional[Path], default_format: str, show_summary: bool = True) -> None:
    if print_json:
        sys.stdout.write(json.dumps(result.to_dict(), indent=2, ensure_ascii=False) + "\n")
    elif show_summary:
        print_result_summary(ctx, result)
    if format_raw is not None or output is not None:
        formats = _parse_formats(format_raw, default=default_format)
        out_dir = output.expanduser() if output else clean_path(str(ctx.config.get("reporting.default_output_dir", "reports_output")))
        paths = generate_reports(result, out_dir, formats)
        if print_json:
            for report_path in paths:
                sys.stderr.write(f"report: {report_path}\n")
        else:
            success(ctx, f"Wrote {len(paths)} report file(s):")
            for report_path in paths:
                ctx.console.print(f"  [accent]{report_path}[/accent]")


def _run_single(
    ctx: AppContext,
    path: Path,
    *,
    default_workflow: Optional[str] = None,
    workflow_name: Optional[str] = None,
    steps: Optional[str] = None,
    options: Optional[dict] = None,
    format_raw: Optional[str] = None,
    output: Optional[Path] = None,
    print_json: bool = False,
    show_summary: bool = True,
    extra_extractors: Optional[list[str]] = None,
) -> None:
    if steps and workflow_name:
        ctx.error_panel("Invalid options", "Use either --workflow or --extractors, not both.")
        raise typer.Exit(code=2)
    workflow_arg = None
    selected_workflow = workflow_name or default_workflow
    if steps:
        parsed_steps = parse_steps(steps)
        if not parsed_steps:
            ctx.error_panel("Invalid workflow", "--extractors did not contain any step names.")
            raise typer.Exit(code=2)
        workflow_arg = Workflow(
            name="custom_cli",
            title="Custom CLI workflow",
            description="Ad-hoc workflow supplied on the command line.",
            steps=parsed_steps,
            categories=["*"],
            output_format="json",
            builtin=False,
        )
    elif selected_workflow:
        workflow_arg = selected_workflow
    try:
        if print_json:
            result = ctx.engine.analyze(path, options=options, workflow=workflow_arg, extra_extractors=extra_extractors)
        else:
            result = run_with_progress(
                ctx,
                lambda callback: ctx.engine.analyze(path, options=options, workflow=workflow_arg, extra_extractors=extra_extractors, progress=callback),
                f"Analysing {path.name}",
            )
        _emit_result(ctx, result, print_json=print_json, format_raw=format_raw, output=output, default_format=str(ctx.config.get("reporting.default_format", "json")), show_summary=show_summary)
    except WorkflowError as exc:
        if print_json:
            sys.stderr.write(f"error: {exc}\n")
        else:
            ctx.error_panel("Workflow error", str(exc))
        raise typer.Exit(code=1)
    except Exception as exc:  # noqa: BLE001
        if print_json:
            sys.stderr.write(f"error: {type(exc).__name__}: {exc}\n")
        else:
            ctx.error_panel("Analysis failed", f"{type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)


# ---------------------------------------------------------------------------
# Root callback
# ---------------------------------------------------------------------------
@app.callback(invoke_without_command=True)
def root(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", "-V", help="Show version and branding, then exit."),
    theme: Optional[str] = typer.Option(None, "--theme", "-t", help="Theme for this run (classic, dark, monochrome, high_contrast)."),
    no_color: bool = typer.Option(False, "--no-color", help="Disable all color output (global option; place before the command)."),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose engine logging."),
) -> None:
    """OmniTrace — Explore. Extract. Understand."""
    if version:
        typer.echo(f"{APP_NAME} {VERSION} — {TAGLINE}\nCreator: {CREATOR} | {GITHUB_URL} | {INSTAGRAM_URL}")
        raise typer.Exit()
    config = ConfigManager()
    theme_manager = ThemeManager(config)
    if theme and theme not in theme_manager.names():
        raise typer.BadParameter(f"Unknown theme '{theme}'. Available: {', '.join(theme_manager.names())}")
    app_ctx = AppContext.create(config=config, no_color=no_color, theme_name=theme, verbose=verbose)
    log_file = str(config.get("logging.file", "") or "").strip() or None
    setup_logging(
        level="INFO" if verbose else str(config.get("logging.level", "WARNING")),
        log_file=log_file,
        console=verbose,
        max_bytes=int(config.get("logging.max_bytes", 1_048_576) or 1_048_576),
        backup_count=int(config.get("logging.backup_count", 2) or 2),
    )
    ctx.obj = {"app_ctx": app_ctx}
    if ctx.invoked_subcommand is None:
        code = launch_interactive(app_ctx)
        raise typer.Exit(code=code)


@app.command("interactive")
def interactive_cmd(ctx: typer.Context) -> None:
    """Open the interactive terminal interface."""
    raise typer.Exit(code=launch_interactive(_get_ctx(ctx)))


# ---------------------------------------------------------------------------
# Extraction commands
# ---------------------------------------------------------------------------
@app.command("scan")
def scan_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True, help="File to analyse (any supported type)."),
    format: Optional[str] = typer.Option(None, "--format", "-f", help="Write reports: json,csv,txt,html or all."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Report output directory."),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name."),
    extractors: Optional[str] = typer.Option(None, "--extractors", "-e", help="Custom step pipeline (comma/-> separated), e.g. 'exif,gps,ocr,hash'."),
    no_ocr: bool = typer.Option(False, "--no-ocr", help="Disable OCR."),
    no_hash: bool = typer.Option(False, "--no-hash", help="Skip integrity hashing."),
    no_timestamps: bool = typer.Option(False, "--no-timestamps", help="Skip timestamp analysis."),
    print_json: bool = typer.Option(False, "--print-json", help="Print the extraction result as JSON to stdout."),
) -> None:
    """Auto-detect any file type and run the extraction engine."""
    app_ctx = _get_ctx(ctx)
    _run_single(
        app_ctx, path, workflow_name=workflow, steps=extractors,
        options={"ocr_enabled": not no_ocr, "skip_hash": no_hash, "skip_timestamps": no_timestamps},
        format_raw=format, output=output, print_json=print_json,
    )


def _category_command(
    ctx: typer.Context,
    path: Path,
    *,
    label: str,
    categories: set[str],
    default_workflow: str,
    workflow: Optional[str],
    format: Optional[str],
    output: Optional[Path],
    no_ocr: bool,
    print_json: bool,
    extra_options: Optional[dict] = None,
    extra_extractors: Optional[list[str]] = None,
) -> None:
    app_ctx = _get_ctx(ctx)
    _validate_category(app_ctx, path, categories, label)
    options = {"ocr_enabled": not no_ocr}
    options.update(extra_options or {})
    _run_single(
        app_ctx, path, default_workflow=default_workflow, workflow_name=workflow, options=options,
        format_raw=format, output=output, print_json=print_json, extra_extractors=extra_extractors,
    )


@app.command("image")
def image_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    format: Optional[str] = typer.Option(None, "--format", "-f", help="Write reports: json,csv,txt,html or all."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Report output directory."),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name (default: image_full)."),
    no_ocr: bool = typer.Option(False, "--no-ocr", help="Skip OCR."),
    print_json: bool = typer.Option(False, "--print-json", help="Print result JSON to stdout."),
) -> None:
    """Image Intelligence: EXIF, GPS, XMP, IPTC, properties, OCR, hashes and timestamps."""
    _category_command(ctx, path, label="an image", categories={"image"}, default_workflow="image_full", workflow=workflow, format=format, output=output, no_ocr=no_ocr, print_json=print_json)


@app.command("metadata")
def metadata_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    format: Optional[str] = typer.Option(None, "--format", "-f", help="Write reports: json,csv,txt,html or all."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Report output directory."),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name (default: forensic_triage)."),
    ocr: bool = typer.Option(False, "--ocr", help="Enable OCR where applicable."),
    print_json: bool = typer.Option(False, "--print-json", help="Print result JSON to stdout."),
) -> None:
    """Fast metadata extraction for any file type (OCR disabled by default)."""
    app_ctx = _get_ctx(ctx)
    _run_single(app_ctx, path, default_workflow="forensic_triage", workflow_name=workflow, options={"ocr_enabled": ocr}, format_raw=format, output=output, print_json=print_json)


@app.command("document")
def document_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    format: Optional[str] = typer.Option(None, "--format", "-f"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name (default: document_full)."),
    no_ocr: bool = typer.Option(False, "--no-ocr", help="Skip OCR on scanned PDF pages."),
    print_json: bool = typer.Option(False, "--print-json"),
) -> None:
    """Document Intelligence: PDF, DOCX, PPTX, TXT/Markdown, ODT/ODP, EPUB."""
    _category_command(ctx, path, label="a document", categories={"document"}, default_workflow="document_full", workflow=workflow, format=format, output=output, no_ocr=no_ocr, print_json=print_json)


@app.command("spreadsheet")
def spreadsheet_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    format: Optional[str] = typer.Option(None, "--format", "-f"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name (default: spreadsheet_full)."),
    export: Optional[Path] = typer.Option(None, "--export", help="Convert every sheet to CSV and structured JSON in this directory."),
    print_json: bool = typer.Option(False, "--print-json"),
) -> None:
    """Spreadsheet Intelligence: XLSX/XLSM, XLS, ODS, CSV and TSV (with optional CSV/JSON sheet export)."""
    if export is None:
        _category_command(ctx, path, label="a spreadsheet", categories={"spreadsheet"}, default_workflow="spreadsheet_full", workflow=workflow, format=format, output=output, no_ocr=True, print_json=print_json)
        return
    app_ctx = _get_ctx(ctx)
    _validate_category(app_ctx, path, {"spreadsheet"}, "a spreadsheet")
    try:
        result = run_with_progress(app_ctx, lambda callback: app_ctx.engine.analyze(path, options={"ocr_enabled": False}, workflow=workflow or "spreadsheet_full", progress=callback), f"Analysing {path.name}")
        from omnitrace_toolkit.extractors.spreadsheets.export import export_sheets

        exported = export_sheets(result, export, ("csv", "json"))
    except Exception as exc:  # noqa: BLE001
        app_ctx.error_panel("Spreadsheet export failed", f"{type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)
    print_result_summary(app_ctx, result)
    success(app_ctx, f"Exported {len(exported)} sheet file(s):")
    for export_path in exported:
        app_ctx.console.print(f"  [accent]{export_path}[/accent]")


@app.command("audio")
def audio_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    format: Optional[str] = typer.Option(None, "--format", "-f"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name (default: audio_full)."),
    transcribe: bool = typer.Option(False, "--transcribe", help="Run optional local speech transcription."),
    model: Optional[str] = typer.Option(None, "--model", help="Whisper model name for transcription."),
    language: Optional[str] = typer.Option(None, "--language", help="Language code for transcription."),
    print_json: bool = typer.Option(False, "--print-json"),
) -> None:
    """Audio analysis: metadata, codec, tags, optional transcription and hashes."""
    app_ctx = _get_ctx(ctx)
    _validate_category(app_ctx, path, {"audio"}, "audio")
    extra_options: dict = {}
    extra_extractors: Optional[list[str]] = None
    default_workflow = "audio_full"
    if transcribe:
        default_workflow = "audio_transcribe"
        extra_options["transcribe_enabled"] = True
        if model:
            extra_options["transcription_model"] = model
        if language:
            extra_options["transcription_language"] = language
    _run_single(app_ctx, path, default_workflow=default_workflow, workflow_name=workflow, options=extra_options, format_raw=format, output=output, print_json=print_json, extra_extractors=extra_extractors)


@app.command("video")
def video_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    format: Optional[str] = typer.Option(None, "--format", "-f"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name (default: video_full)."),
    frames: bool = typer.Option(False, "--frames", help="Extract still frames during analysis."),
    frames_dir: Optional[Path] = typer.Option(None, "--frames-dir", help="Directory for extracted frames."),
    frame_count: Optional[int] = typer.Option(None, "--frame-count", min=1, max=100, help="Number of evenly spaced frames."),
    print_json: bool = typer.Option(False, "--print-json"),
) -> None:
    """Video analysis: streams, tags, subtitles, timestamps, hashes and optional frames."""
    app_ctx = _get_ctx(ctx)
    _validate_category(app_ctx, path, {"video"}, "video")
    extra_options: dict = {}
    default_workflow = "video_full"
    if frames:
        default_workflow = "video_frames"
        extra_options["extract_frames"] = True
        target_dir = frames_dir.expanduser() if frames_dir else path.parent / f"{path.stem}_frames"
        extra_options["frames_output_dir"] = str(target_dir)
        if frame_count is not None:
            extra_options["frame_count"] = frame_count
    _run_single(app_ctx, path, default_workflow=default_workflow, workflow_name=workflow, options=extra_options, format_raw=format, output=output, print_json=print_json)


@app.command("archive")
def archive_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    format: Optional[str] = typer.Option(None, "--format", "-f"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name (default: archive_audit)."),
    print_json: bool = typer.Option(False, "--print-json"),
) -> None:
    """Archive Explorer: read-only ZIP/TAR/RAR/compressed-stream inspection."""
    _category_command(ctx, path, label="an archive", categories={"archive"}, default_workflow="archive_audit", workflow=workflow, format=format, output=output, no_ocr=True, print_json=print_json)


@app.command("extract-archive")
def extract_archive_cmd(
    ctx: typer.Context,
    archive: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True, help="ZIP, TAR or RAR archive."),
    output: Path = typer.Option(..., "--output", "-o", help="New or empty extraction directory."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm extraction non-interactively."),
) -> None:
    """Safely extract a ZIP/TAR/RAR archive with traversal, link, encryption and bomb protection."""
    app_ctx = _get_ctx(ctx)
    _validate_category(app_ctx, archive, {"archive"}, "an archive")
    detected = detect_file(archive)
    if detected.kind not in {"zip", "tar", "rar"}:
        app_ctx.error_panel("Unsupported archive", f"Safe extraction supports ZIP, TAR and RAR; detected {detected.kind!r}.")
        raise typer.Exit(code=2)
    if not yes:
        if sys.stdin.isatty():
            warning(app_ctx, "Archive extraction writes untrusted files to disk. Path traversal, links, encrypted members and bomb limits are enforced; extracted content is never executed.")
            if not Confirm.ask(f"Extract {archive.name} into {output}?", default=False, console=app_ctx.console):
                muted(app_ctx, "Cancelled; nothing was extracted.")
                raise typer.Exit(code=0)
        else:
            app_ctx.error_panel("Confirmation required", "Non-interactive archive extraction requires --yes.")
            raise typer.Exit(code=2)
    try:
        result = safe_extract(archive, detected.kind, output, app_ctx.engine._build_options({}))
    except Exception as exc:  # noqa: BLE001
        app_ctx.error_panel("Safe extraction failed", f"{type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)
    success(app_ctx, f"Extracted {result['extracted_count']} file(s); skipped {result['skipped_count']} item(s). Output: {result['output_dir']}")
    if result["extracted"]:
        rows = [[item["path"], item["output_path"], str(item["size_bytes"])] for item in result["extracted"][:100]]
        app_ctx.console.print(make_table(app_ctx, "Extracted Files", ["Member", "Output path", "Bytes"], rows))
    if result["skipped"]:
        rows = [[item["path"], item["reason"]] for item in result["skipped"][:100]]
        app_ctx.console.print(make_table(app_ctx, "Skipped Members", ["Member", "Reason"], rows))
    muted(app_ctx, "Extracted files are untrusted data and were not executed.")


@app.command("database")
def database_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    format: Optional[str] = typer.Option(None, "--format", "-f"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name (default: database_full)."),
    print_json: bool = typer.Option(False, "--print-json"),
) -> None:
    """Database Explorer: SQLite, JSON/JSONL and secure XML inspection."""
    _category_command(ctx, path, label="a database/structured-data file", categories={"database"}, default_workflow="database_full", workflow=workflow, format=format, output=output, no_ocr=True, print_json=print_json)


@app.command("web")
def web_cmd(
    ctx: typer.Context,
    url: str = typer.Argument(..., help="Public http(s) URL to fetch explicitly."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm network authorization non-interactively."),
    format: Optional[str] = typer.Option(None, "--format", "-f"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name (default: chosen from response content type)."),
    allow_private: bool = typer.Option(False, "--allow-private", help="Allow private/loopback targets for trusted local testing only."),
    print_json: bool = typer.Option(False, "--print-json"),
) -> None:
    """Explicitly fetch a public URL (no credentials/cookies) and analyse it locally."""
    app_ctx = _get_ctx(ctx)
    url_options = {"web_allow_private_addresses": True} if allow_private else None
    if not url.lower().startswith(("http://", "https://")):
        app_ctx.error_panel("Invalid URL", "Only public http:// and https:// URLs are supported.")
        raise typer.Exit(code=2)
    if not yes:
        if sys.stdin.isatty():
            app_ctx.console.print("[warning]Network access:[/warning] OmniTrace will send one GET request with no credentials or cookies. It never bypasses logins, paywalls or access controls.")
            if not Confirm.ask("Do you authorize fetching this URL?", default=False, console=app_ctx.console):
                muted(app_ctx, "Cancelled; no network request was made.")
                raise typer.Exit(code=0)
        else:
            app_ctx.error_panel("Authorization required", "External fetching in non-interactive mode requires --yes.")
            raise typer.Exit(code=2)
    try:
        if print_json:
            result = app_ctx.engine.analyze_url(url, options=url_options, workflow=workflow)
        else:
            result = run_with_progress(app_ctx, lambda callback: app_ctx.engine.analyze_url(url, options=url_options, workflow=workflow, progress=callback), f"Fetching {url}")
        _emit_result(app_ctx, result, print_json=print_json, format_raw=format, output=output, default_format=str(app_ctx.config.get("reporting.default_format", "json")))
    except Exception as exc:  # noqa: BLE001
        if print_json:
            sys.stderr.write(f"error: {type(exc).__name__}: {exc}\n")
        else:
            app_ctx.error_panel("Web analysis failed", f"{type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)


@app.command("frames")
def frames_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    output: Path = typer.Option(..., "--output", "-o", help="Output directory for JPEG frames."),
    times: Optional[str] = typer.Option(None, "--times", help="Comma-separated media timestamps in seconds."),
    count: Optional[int] = typer.Option(None, "--count", min=1, max=100, help="Number of evenly spaced frames."),
    quality: int = typer.Option(2, "--quality", min=1, max=31, help="FFmpeg JPEG quality (1 best, 31 worst)."),
    max_width: Optional[int] = typer.Option(None, "--max-width", min=16, help="Optional maximum frame width."),
) -> None:
    """Extract still JPEG frames from a video at chosen or evenly spaced media times."""
    app_ctx = _get_ctx(ctx)
    _validate_category(app_ctx, path, {"video"}, "video")
    from omnitrace_toolkit.extractors.video.frames import extract_frames

    time_list = None
    if times:
        time_list = [part.strip() for part in times.split(",") if part.strip()]
    options = app_ctx.engine._build_options({"output_dir": str(output)})
    try:
        frames = run_with_progress(app_ctx, lambda callback: _frames_action(callback, path, output, time_list, count, quality, max_width, options), "Extracting frames")
    except Exception as exc:  # noqa: BLE001
        app_ctx.error_panel("Frame extraction failed", f"{type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)
    rows = [[str(f.get("index")), f"{f.get('timestamp_seconds')} s", "written" if f.get("written") else "failed", f.get("path") or f.get("error", ""), str(f.get("size_bytes", ""))] for f in frames]
    app_ctx.console.print(make_table(app_ctx, "Extracted Frames", ["#", "Media time", "Status", "Path / error", "Bytes"], rows))
    written = sum(1 for f in frames if f.get("written"))
    if written:
        success(app_ctx, f"Wrote {written} frame(s) to {output.expanduser().resolve()}. Timestamps are media-relative, not wall-clock.")
    else:
        app_ctx.error_panel("No frames written", "FFmpeg did not produce any frames.")
        raise typer.Exit(code=1)


def _frames_action(callback, path, output, time_list, count, quality, max_width, options):
    from omnitrace_toolkit.extractors.video.frames import extract_frames

    callback("extractor", "(1/1) FFmpeg frame extraction")
    frames = extract_frames(path, output, times=time_list, count=count, options=options, quality=quality, max_width=max_width)
    callback("done", "Frames extracted")
    return frames


# ---------------------------------------------------------------------------
# Batch
# ---------------------------------------------------------------------------
@app.command("batch")
def batch_cmd(
    ctx: typer.Context,
    paths: List[Path] = typer.Argument(..., exists=True, readable=True, help="Files and/or directories to process."),
    format: Optional[str] = typer.Option(None, "--format", "-f", help="Report formats: json,csv,txt,html,all (default json)."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Report output directory."),
    no_reports: bool = typer.Option(False, "--no-reports", help="Skip report generation."),
    recursive: bool = typer.Option(True, "--recursive/--no-recursive", help="Recurse into directories."),
    workers: Optional[int] = typer.Option(None, "--workers", "-j", min=1, max=16, help="Worker threads."),
    expand_archives: bool = typer.Option(False, "--expand-archives", help="Safely expand ZIP/TAR/RAR archives and analyse members."),
    include_hidden: bool = typer.Option(False, "--include-hidden", help="Include dotfiles and hidden directories."),
    ext: Optional[str] = typer.Option(None, "--ext", help="Only include extensions, comma-separated (e.g. jpg,png,pdf)."),
    exclude: Optional[str] = typer.Option(None, "--exclude", help="Exclude glob patterns, comma-separated."),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow name to apply to every file."),
    no_ocr: bool = typer.Option(False, "--no-ocr", help="Disable OCR for all files."),
) -> None:
    """Process many files and directories with type routing and error isolation."""
    app_ctx = _get_ctx(ctx)
    from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

    theme = app_ctx.theme
    options = {"ocr_enabled": not no_ocr}
    extensions = [part.strip() for part in ext.split(",")] if ext else None
    excludes = [part.strip() for part in exclude.split(",")] if exclude else None
    processor = BatchProcessor(app_ctx.config, app_ctx.engine)
    with Progress(SpinnerColumn(style=theme.style("primary")), TextColumn("[progress.description]{task.description}"), BarColumn(complete_style=theme.style("primary"), finished_style=theme.style("success"), style=theme.style("border")), TextColumn("{task.completed}/{task.total}"), TimeElapsedColumn(), console=app_ctx.console) as progress:
        task = progress.add_task("Preparing batch", total=1)

        def callback(event: str, current: int, total: int, detail: str = "") -> None:
            if event == "batch_start":
                progress.update(task, total=max(total, 1), completed=0, description="Analysing files")
            elif event == "item_done":
                progress.update(task, total=max(total, 1), completed=current, description=f"Done {current}/{total}")
            elif event == "batch_done":
                progress.update(task, completed=max(total, 1), description="Batch complete")

        summary = processor.process(
            paths, options=options, recursive=recursive, include_hidden=include_hidden,
            expand_archives=expand_archives, max_workers=workers, extensions=extensions,
            exclude_globs=excludes, workflow=workflow, progress=callback,
        )
    app_ctx.console.print()
    print_batch_summary(app_ctx, summary)
    if not no_reports and summary.succeeded:
        try:
            formats = _parse_formats(format, default=str(app_ctx.config.get("reporting.default_format", "json")))
            out_dir = output.expanduser() if output else clean_path(str(app_ctx.config.get("reporting.default_output_dir", "reports_output")))
            paths_out = generate_batch_outputs(summary, out_dir, formats)
            success(app_ctx, f"Wrote {len(paths_out)} report file(s):")
            for report_path in paths_out:
                app_ctx.console.print(f"  [accent]{report_path}[/accent]")
        except Exception as exc:  # noqa: BLE001
            app_ctx.error_panel("Report generation failed", f"{type(exc).__name__}: {exc}")
            raise typer.Exit(code=1)
    if summary.total > 0 and summary.succeeded == 0:
        raise typer.Exit(code=1)


# ---------------------------------------------------------------------------
# Hashing / comparison
# ---------------------------------------------------------------------------
@app.command("hash")
def hash_cmd(
    ctx: typer.Context,
    paths: List[Path] = typer.Argument(..., exists=True, readable=True, help="File(s) or directory(ies) to hash."),
    algorithms: Optional[str] = typer.Option(None, "--algorithms", "-a", help="Comma-separated algorithms (default from config)."),
    verify: Optional[str] = typer.Option(None, "--verify", help="Expected hex digest to verify (single file only)."),
    algorithm: Optional[str] = typer.Option(None, "--algorithm", help="Algorithm for --verify (inferred from digest length if omitted)."),
    recursive: bool = typer.Option(True, "--recursive/--no-recursive"),
    ext: Optional[str] = typer.Option(None, "--ext", help="Only hash files with these extensions (comma-separated)."),
    print_json: bool = typer.Option(False, "--print-json", help="Print machine-readable JSON."),
) -> None:
    """Compute streaming hashes or verify a file's integrity."""
    app_ctx = _get_ctx(ctx)
    if verify is not None:
        if len(paths) != 1 or not paths[0].is_file():
            app_ctx.error_panel("Invalid --verify usage", "--verify requires exactly one file path.")
            raise typer.Exit(code=2)
        try:
            result = verify_hash(paths[0], verify, algorithm=algorithm or None)
        except Exception as exc:  # noqa: BLE001
            app_ctx.error_panel("Verification failed", f"{type(exc).__name__}: {exc}")
            raise typer.Exit(code=1)
        if print_json:
            sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        else:
            rows = [("File", str(paths[0].resolve())), ("Algorithm", result.get("algorithm") or "unknown"), ("Status", result.get("status")), ("Expected", result.get("expected", "")), ("Computed", result.get("computed", "")), ("Verified", "YES" if result.get("verified") else "NO")]
            if result.get("error"):
                rows.append(("Detail", result["error"]))
            app_ctx.console.print(kv_table(app_ctx, rows, title="Integrity Verification"))
            if result.get("verified"):
                success(app_ctx, "Digest matches the expected value.")
            else:
                error(app_ctx, "Digest does NOT match (or the expected value was invalid).")
            muted(app_ctx, result.get("note", ""))
        raise typer.Exit(code=0 if result.get("verified") else 1)
    files, errors = collect_files(paths, recursive=recursive, extensions=[p.strip() for p in ext.split(",")] if ext else None)
    for message in errors:
        warning(app_ctx, message)
    if not files:
        app_ctx.error_panel("No files", "No files were found to hash.")
        raise typer.Exit(code=1)
    try:
        selected = normalize_algorithms([a.strip() for a in algorithms.split(",")] if algorithms else None)
    except ValueError as exc:
        app_ctx.error_panel("Invalid algorithms", str(exc))
        raise typer.Exit(code=2)
    rows = []
    payload: dict[str, dict] = {}
    for path in files:
        try:
            results = compute_hashes(path, selected)
        except Exception as exc:  # noqa: BLE001
            warning(app_ctx, f"{path}: {type(exc).__name__}: {exc}")
            continue
        rows.append([str(path), str(path.stat().st_size)] + [results[a].digest for a in selected])
        payload[str(path.resolve())] = {"size_bytes": path.stat().st_size, **{a: results[a].digest for a in selected}}
    if print_json:
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    else:
        for row in rows:
            path_str, size_str, *digests = row
            app_ctx.console.print(f"[primary]{path_str}[/primary]  ({size_str} bytes)", soft_wrap=True)
            for algo, digest in zip(selected, digests):
                app_ctx.console.print(f"  {algo.upper():<8} {digest}", soft_wrap=True)
        success(app_ctx, f"Hashed {len(rows)} file(s) using {', '.join(selected)}. Files were opened read-only.")
    if not rows:
        raise typer.Exit(code=1)


def _print_comparison(app_ctx: AppContext, comparison: dict) -> None:
    from rich.panel import Panel

    byte_status = {True: "YES — shared hash matches", False: "NO — shared hashes differ", None: "unknown (no shared hash algorithm)"}.get(comparison["byte_identical"], "unknown")
    app_ctx.console.print(
        Panel(
            f"Left:  {comparison['files']['left']}\nRight: {comparison['files']['right']}\n\n"
            f"Differences: [primary]{comparison['difference_count']}[/primary]   Byte-identical: [primary]{byte_status}[/primary]\n"
            f"Metadata fields: {comparison['metadata']['left_field_count']} vs {comparison['metadata']['right_field_count']} "
            f"({len(comparison['metadata']['changed_fields'])} changed)\n"
            f"Text similarity: {comparison['text']['similarity_ratio']:.2%}   OCR similarity: {comparison['ocr_text']['similarity_ratio']:.2%}",
            title="Metadata Comparison",
            border_style=app_ctx.theme.style("primary"),
            box=app_ctx.box,
        )
    )
    if comparison["metadata"]["changed_fields"]:
        rows = [[item["field"], item["left"], item["right"], f"{item.get('left_provenance') or ''} / {item.get('right_provenance') or ''}"] for item in comparison["metadata"]["changed_fields"]]
        app_ctx.console.print(make_table(app_ctx, "Changed Metadata Fields", ["Field", "Left", "Right", "Provenance L/R"], rows))
    if comparison["metadata"]["only_in_left"] or comparison["metadata"]["only_in_right"]:
        rows = [[field, "yes" if field in comparison["metadata"]["only_in_left"] else "", "yes" if field in comparison["metadata"]["only_in_right"] else ""] for field in sorted(set(comparison["metadata"]["only_in_left"]) | set(comparison["metadata"]["only_in_right"]))]
        app_ctx.console.print(make_table(app_ctx, "Fields Present in Only One File", ["Field", "Only left", "Only right"], rows))
    if not comparison["gps"]["equal"]:
        rows = [[field, str(vals["left"]), str(vals["right"])] for field, vals in comparison["gps"]["differences"].items()]
        app_ctx.console.print(make_table(app_ctx, "GPS Differences", ["Field", "Left", "Right"], rows))
    if not comparison["timestamps"]["equal"]:
        rows = [[key, str(vals["left"]), str(vals["right"])] for key, vals in comparison["timestamps"]["changes"].items()]
        app_ctx.console.print(make_table(app_ctx, "Timestamp Differences", ["Aspect", "Left", "Right"], rows))
    changed_sections = [name for name, info_item in comparison["sections"].items() if not info_item["identical"]]
    if changed_sections:
        rows = [[name, "yes" if comparison["sections"][name]["left_present"] else "no", "yes" if comparison["sections"][name]["right_present"] else "no"] for name in changed_sections]
        app_ctx.console.print(make_table(app_ctx, "Structured Sections That Differ", ["Section", "Left present", "Right present"], rows))
    if comparison["difference_count"] == 0:
        success(app_ctx, "No metadata, GPS, timestamp, section or text differences were found.")


@app.command("compare")
def compare_cmd(
    ctx: typer.Context,
    file1: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    file2: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    ocr: bool = typer.Option(False, "--ocr", help="Run OCR on both files where applicable."),
    output_json: Optional[Path] = typer.Option(None, "--output-json", help="Write full comparison + both results as JSON."),
) -> None:
    """Compare two files field-by-field: metadata, GPS, timestamps, hashes, sections, text, OCR."""
    app_ctx = _get_ctx(ctx)
    options = {"ocr_enabled": ocr}
    try:
        left = run_with_progress(app_ctx, lambda callback: app_ctx.engine.analyze(file1, options=options, progress=callback), f"Analysing {file1.name}")
        right = run_with_progress(app_ctx, lambda callback: app_ctx.engine.analyze(file2, options=options, progress=callback), f"Analysing {file2.name}")
    except Exception as exc:  # noqa: BLE001
        app_ctx.error_panel("Comparison failed", f"{type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)
    comparison = compare_results(left, right)
    app_ctx.console.print()
    _print_comparison(app_ctx, comparison)
    if output_json is not None:
        try:
            from omnitrace_toolkit.reports.common import report_metadata

            payload = {"report": {**report_metadata(), "report_title": "OmniTrace Metadata Comparison"}, "comparison": comparison, "left_result": left.to_dict(), "right_result": right.to_dict()}
            target = output_json.expanduser()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            success(app_ctx, f"Comparison JSON written to {target.resolve()}")
        except OSError as exc:
            app_ctx.error_panel("Write failed", str(exc))
            raise typer.Exit(code=1)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------
@app.command("report")
def report_cmd(
    ctx: typer.Context,
    inputs: List[Path] = typer.Argument(..., exists=True, readable=True, help="Files, directories, or existing OmniTrace JSON reports."),
    format: Optional[str] = typer.Option(None, "--format", "-f", help="Report formats: json,csv,txt,html,all."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Report output directory."),
    workflow: Optional[str] = typer.Option(None, "--workflow", "-w", help="Workflow for files that need extraction."),
    no_ocr: bool = typer.Option(False, "--no-ocr", help="Disable OCR while analysing inputs."),
    recursive: bool = typer.Option(True, "--recursive/--no-recursive", help="Recurse into input directories."),
) -> None:
    """Generate JSON/CSV/TXT/HTML reports from files, directories or existing OmniTrace JSON results."""
    app_ctx = _get_ctx(ctx)
    try:
        formats = _parse_formats(format, default=str(app_ctx.config.get("reporting.default_format", "json")))
    except ValueError as exc:
        app_ctx.error_panel("Invalid format", str(exc))
        raise typer.Exit(code=2)
    out_dir = output.expanduser() if output else clean_path(str(app_ctx.config.get("reporting.default_output_dir", "reports_output")))
    loaded_results = []
    other_inputs: list[Path] = []
    for path in inputs:
        if path.is_file() and path.suffix.lower() == ".json":
            try:
                loaded_results.append(load_result_from_json_report(path))
                info(app_ctx, f"Loaded existing OmniTrace result: {path}")
                continue
            except Exception:  # noqa: BLE001 - ordinary JSON data file, analyse it instead
                pass
        other_inputs.append(path)
    new_results = []
    summary = None
    if other_inputs:
        options = {"ocr_enabled": not no_ocr}
        processor = BatchProcessor(app_ctx.config, app_ctx.engine)
        from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

        theme = app_ctx.theme
        with Progress(SpinnerColumn(style=theme.style("primary")), TextColumn("[progress.description]{task.description}"), BarColumn(complete_style=theme.style("primary"), style=theme.style("border")), TextColumn("{task.completed}/{task.total}"), TimeElapsedColumn(), console=app_ctx.console) as progress:
            task = progress.add_task("Analysing inputs", total=1)

            def callback(event: str, current: int, total: int, detail: str = "") -> None:
                if event == "batch_start":
                    progress.update(task, total=max(total, 1), completed=0, description="Analysing files")
                elif event == "item_done":
                    progress.update(task, total=max(total, 1), completed=current, description=f"Done {current}/{total}")

            summary = processor.process(other_inputs, options=options, recursive=recursive, workflow=workflow, progress=callback)
            progress.update(task, completed=max(1, progress.tasks[task].total or 1), description="Analysis complete")
        app_ctx.console.print()
        print_batch_summary(app_ctx, summary)
        new_results = [item.result for item in summary.items if item.result is not None]
    all_results = loaded_results + new_results
    if not all_results:
        app_ctx.error_panel("No results", "No files could be analysed or loaded for report generation.")
        raise typer.Exit(code=1)
    try:
        paths = generate_reports(all_results, out_dir, formats)
    except Exception as exc:  # noqa: BLE001
        app_ctx.error_panel("Report generation failed", f"{type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)
    success(app_ctx, f"Wrote {len(paths)} report file(s):")
    for report_path in paths:
        app_ctx.console.print(f"  [accent]{report_path}[/accent]")
    if summary is not None and summary.failed:
        raise typer.Exit(code=1)


# ---------------------------------------------------------------------------
# Themes
# ---------------------------------------------------------------------------
@app.command("themes")
def themes_cmd(
    ctx: typer.Context,
    set_theme: Optional[str] = typer.Option(None, "--set", help="Switch active theme and persist the choice."),
    preview: Optional[str] = typer.Option(None, "--preview", help="Preview a theme without switching."),
) -> None:
    """List, preview or select terminal themes."""
    app_ctx = _get_ctx(ctx)
    from omnitrace_toolkit.ui.sections.themes import _preview

    if set_theme:
        if set_theme not in app_ctx.theme_manager.names():
            app_ctx.error_panel("Unknown theme", f"Available themes: {', '.join(app_ctx.theme_manager.names())}")
            raise typer.Exit(code=2)
        theme = app_ctx.refresh_theme(set_theme)
        success(app_ctx, f"Active theme set to {theme.display_name} ({theme.name}) and saved.")
        _preview(app_ctx)
        return
    if preview:
        if preview not in app_ctx.theme_manager.names():
            app_ctx.error_panel("Unknown theme", f"Available themes: {', '.join(app_ctx.theme_manager.names())}")
            raise typer.Exit(code=2)
        previous = app_ctx.theme_manager.active_name
        app_ctx.theme_manager.set_active(preview, persist=False)
        app_ctx.theme_manager.no_color = app_ctx.no_color
        from omnitrace_toolkit.ui.context import build_console

        app_ctx.console = build_console(app_ctx.theme_manager, app_ctx.no_color)
        try:
            _preview(app_ctx)
        finally:
            app_ctx.theme_manager.set_active(previous, persist=False)
            app_ctx.theme_manager.no_color = app_ctx.no_color
            app_ctx.console = build_console(app_ctx.theme_manager, app_ctx.no_color)
        return
    active = app_ctx.theme_manager.active_name
    rows = []
    for theme in app_ctx.theme_manager.list_themes():
        palette = " ".join(f"[on {theme.hex(role)}]  [/]" for role in ("primary", "accent", "success", "warning", "error")) if not app_ctx.no_color else "no-color"
        rows.append([("* " if theme.name == active else "  ") + theme.name, theme.display_name, theme.source, palette, theme.description])
    app_ctx.console.print(make_table(app_ctx, "OmniTrace Themes", ["Name", "Display name", "Source", "Palette", "Description"], rows))
    muted(app_ctx, f"Active theme: {active}. Use --set NAME to switch or --preview NAME to preview.")


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------
@workflow_app.command("list")
def workflow_list_cmd(ctx: typer.Context) -> None:
    """List built-in and custom workflows."""
    app_ctx = _get_ctx(ctx)
    rows = [[w["name"], w["title"], ", ".join(w["categories"]), " -> ".join(w["steps"]), w["output_format"], "built-in" if w["builtin"] else "custom"] for w in app_ctx.workflows.list_workflows()]
    app_ctx.console.print(make_table(app_ctx, "Workflows", ["Name", "Title", "Categories", "Steps", "Report", "Type"], rows))


@workflow_app.command("show")
def workflow_show_cmd(ctx: typer.Context, name: str = typer.Argument(...)) -> None:
    """Show one workflow definition."""
    app_ctx = _get_ctx(ctx)
    try:
        workflow = app_ctx.workflows.get(name)
    except WorkflowError as exc:
        app_ctx.error_panel("Workflow error", str(exc))
        raise typer.Exit(code=1)
    rows = [("Name", workflow.name), ("Title", workflow.title), ("Description", workflow.description), ("Steps", " -> ".join(workflow.steps)), ("Categories", ", ".join(workflow.categories)), ("Default report", workflow.output_format), ("Type", "built-in" if workflow.builtin else "custom"), ("Created", workflow.created_at or "n/a")]
    app_ctx.console.print(kv_table(app_ctx, rows, title=f"Workflow — {workflow.name}"))


@workflow_app.command("run")
def workflow_run_cmd(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="Workflow name."),
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Report output directory."),
    format: Optional[str] = typer.Option(None, "--format", "-f", help="Report formats: json,csv,txt,html,all."),
    no_ocr: bool = typer.Option(False, "--no-ocr", help="Disable OCR."),
    print_json: bool = typer.Option(False, "--print-json", help="Print extraction result JSON to stdout."),
) -> None:
    """Run a workflow against one file and write its reports."""
    app_ctx = _get_ctx(ctx)
    try:
        workflow = app_ctx.workflows.get(name)
    except WorkflowError as exc:
        app_ctx.error_panel("Workflow error", str(exc))
        raise typer.Exit(code=1)
    formats = _parse_formats(format, default=workflow.output_format)
    out_dir = output.expanduser() if output else clean_path(str(app_ctx.config.get("reporting.default_output_dir", "reports_output")))
    runner = WorkflowRunner(app_ctx.config, app_ctx.engine)
    options = {"ocr_enabled": not no_ocr}
    try:
        if print_json:
            run = runner.run(name, path, options=options, output_dir=out_dir, report_formats=formats, progress=None)
        else:
            run = run_with_progress(app_ctx, lambda callback: runner.run(name, path, options=options, output_dir=out_dir, report_formats=formats, progress=callback), f"Workflow: {name}")
    except Exception as exc:  # noqa: BLE001
        if print_json:
            sys.stderr.write(f"error: {type(exc).__name__}: {exc}\n")
        else:
            app_ctx.error_panel("Workflow failed", f"{type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)
    if print_json:
        sys.stdout.write(json.dumps(run.result.to_dict() if run.result else {"run": run.to_dict()}, indent=2, ensure_ascii=False) + "\n")
        for report_path in run.report_paths:
            sys.stderr.write(f"report: {report_path}\n")
    else:
        rows = [[step.step, step.status, step.detail] for step in run.steps_completed]
        app_ctx.console.print(make_table(app_ctx, f"Workflow Steps — {run.name}", ["Step", "Status", "Detail"], rows))
        if run.report_paths:
            success(app_ctx, f"Reports written:")
            for report_path in run.report_paths:
                app_ctx.console.print(f"  [accent]{report_path}[/accent]")
        for message in run.warnings:
            warning(app_ctx, message)
        if run.result is not None:
            app_ctx.console.print()
            print_result_summary(app_ctx, run.result)
    if not run.success:
        raise typer.Exit(code=1)


@workflow_app.command("create")
def workflow_create_cmd(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="Workflow name (lowercase, digits, _ or -)."),
    steps: str = typer.Option(..., "--steps", "-s", help="Steps separated by commas or '->', e.g. 'exif -> gps -> ocr -> timestamp -> hash -> json_report'."),
    title: Optional[str] = typer.Option(None, "--title"),
    categories: str = typer.Option("*", "--categories", "-c", help="Comma-separated categories or * for any."),
    output_format: str = typer.Option("json", "--format", "-f", help="Default report format."),
    description: str = typer.Option("", "--description", "-d"),
) -> None:
    """Create or update a custom reusable workflow."""
    app_ctx = _get_ctx(ctx)
    try:
        workflow = app_ctx.workflows.create(name, steps, title=title, description=description, categories=[c.strip() for c in categories.split(",") if c.strip()] or ["*"], output_format=output_format)
    except WorkflowError as exc:
        app_ctx.error_panel("Workflow error", str(exc))
        raise typer.Exit(code=1)
    success(app_ctx, f"Workflow '{workflow.name}' saved: {' -> '.join(workflow.steps)}")
    muted(app_ctx, f"Stored in {app_ctx.workflows.user_path}")


@workflow_app.command("delete")
def workflow_delete_cmd(ctx: typer.Context, name: str = typer.Argument(...), yes: bool = typer.Option(False, "--yes", "-y")) -> None:
    """Delete a custom workflow."""
    app_ctx = _get_ctx(ctx)
    if not app_ctx.workflows.exists(name):
        app_ctx.error_panel("Workflow error", f"Unknown workflow: {name}")
        raise typer.Exit(code=1)
    workflow = app_ctx.workflows.get(name)
    if workflow.builtin:
        app_ctx.error_panel("Workflow error", "Built-in workflows cannot be deleted.")
        raise typer.Exit(code=1)
    if not yes and not typer.confirm(f"Delete custom workflow '{name}'?"):
        raise typer.Exit(code=0)
    if app_ctx.workflows.delete(name):
        success(app_ctx, f"Deleted workflow '{name}'.")
    else:
        raise typer.Exit(code=1)


# ---------------------------------------------------------------------------
# Plugins
# ---------------------------------------------------------------------------
@plugin_app.command("list")
def plugin_list_cmd(ctx: typer.Context) -> None:
    """List discovered plugins and their status."""
    app_ctx = _get_ctx(ctx)
    plugins = app_ctx.plugin_manager.list_plugins()
    if not plugins:
        info(app_ctx, "No plugins discovered.")
    else:
        rows = [[p["name"], p.get("version") or "", "yes" if p.get("enabled") else "no", "yes" if p.get("loaded") else "no", ", ".join(p.get("extractors") or []) or "-", p.get("error") or ""] for p in plugins]
        app_ctx.console.print(make_table(app_ctx, "Plugins", ["Plugin", "Version", "Enabled", "Loaded", "Extractors", "Error"], rows))
        for plugin in plugins:
            muted(app_ctx, f"{plugin['name']}: {plugin.get('path') or ''}")
    muted(app_ctx, "Plugin directories: " + ", ".join(str(d) for d in app_ctx.plugin_manager.directories))


@plugin_app.command("reload")
def plugin_reload_cmd(ctx: typer.Context) -> None:
    """Reload plugins from disk."""
    app_ctx = _get_ctx(ctx)
    infos = app_ctx.plugin_manager.reload()
    success(app_ctx, f"Reloaded plugins: {len(infos)} discovered, {sum(1 for p in infos if p.loaded)} loaded.")


@plugin_app.command("enable")
def plugin_enable_cmd(ctx: typer.Context, name: str = typer.Argument(...)) -> None:
    """Enable a plugin and persist the setting."""
    app_ctx = _get_ctx(ctx)
    if app_ctx.plugin_manager.set_enabled(name, True):
        success(app_ctx, f"Plugin '{name}' enabled and reloaded.")
    else:
        app_ctx.error_panel("Plugin error", f"Unknown plugin: {name}")
        raise typer.Exit(code=1)


@plugin_app.command("disable")
def plugin_disable_cmd(ctx: typer.Context, name: str = typer.Argument(...)) -> None:
    """Disable a plugin and persist the setting."""
    app_ctx = _get_ctx(ctx)
    if app_ctx.plugin_manager.set_enabled(name, False):
        success(app_ctx, f"Plugin '{name}' disabled and reloaded.")
    else:
        app_ctx.error_panel("Plugin error", f"Unknown plugin: {name}")
        raise typer.Exit(code=1)


@plugin_app.command("template")
def plugin_template_cmd(ctx: typer.Context, name: str = typer.Argument("custom_plugin.py")) -> None:
    """Write a documented extractor plugin template into the plugins directory."""
    app_ctx = _get_ctx(ctx)
    try:
        path = app_ctx.plugin_manager.write_template(name)
    except Exception as exc:  # noqa: BLE001
        app_ctx.error_panel("Plugin template failed", f"{type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)
    success(app_ctx, f"Plugin template written to {path}. Only run plugins you trust.")


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------
@app.command("doctor")
def doctor_cmd(ctx: typer.Context) -> None:
    """Check extractor module and external tool availability."""
    app_ctx = _get_ctx(ctx)
    from omnitrace_toolkit.ui.sections.settings import dependency_check

    print_header(app_ctx, "Dependency Check", "Availability of Python modules and external tools.")
    dependency_check(app_ctx)


@app.command("about")
def about_cmd(ctx: typer.Context) -> None:
    """Show version, creator, license and acknowledgements."""
    print_about(_get_ctx(ctx))


@app.command("duplicates")
def duplicates_cmd(
    ctx: typer.Context,
    paths: List[Path] = typer.Argument(..., exists=True, readable=True),
    similar: bool = typer.Option(True, "--similar/--no-similar", help="Include perceptual dHash image comparison."),
    threshold: int = typer.Option(8, "--threshold", min=0, max=64, help="Perceptual Hamming threshold."),
    recursive: bool = typer.Option(True, "--recursive/--no-recursive"),
    print_json: bool = typer.Option(False, "--print-json"),
) -> None:
    """Find exact duplicates (SHA-256) and perceptually similar images."""
    app_ctx = _get_ctx(ctx)
    if print_json:
        result = find_duplicates(paths, recursive=recursive, include_images=similar, perceptual_threshold=threshold)
        sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        return
    from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

    theme = app_ctx.theme
    with Progress(SpinnerColumn(style=theme.style("primary")), TextColumn("[progress.description]{task.description}"), BarColumn(complete_style=theme.style("primary"), style=theme.style("border")), TextColumn("{task.completed}/{task.total}"), console=app_ctx.console) as progress:
        task = progress.add_task("Scanning for duplicates", total=1)

        def callback(current: int, total: int, path: str) -> None:
            progress.update(task, total=max(total, 1), completed=current, description=f"Hashing {Path(path).name}")

        result = find_duplicates(paths, recursive=recursive, include_images=similar, perceptual_threshold=threshold, progress=callback)
        progress.update(task, completed=max(1, progress.tasks[task].total or 1), description="Duplicate scan complete")
    info(app_ctx, f"Scanned {result['scanned_files']} file(s); exact duplicate groups: {result['exact_duplicate_groups']}; potential wasted space: {result['wasted_human']}")
    if result["exact_groups"]:
        rows = [[str(i), g["sha256"][:16] + "…", g["size_human"], str(g["file_count"]), g["wasted_human"], "\n".join(g["files"])] for i, g in enumerate(result["exact_groups"], start=1)]
        app_ctx.console.print(make_table(app_ctx, "Exact Duplicate Groups (SHA-256)", ["#", "SHA-256", "Size each", "Copies", "Wasted", "Files"], rows))
    else:
        muted(app_ctx, "No byte-identical duplicate groups were found.")
    if result["similar_image_groups"]:
        rows = [[str(i), str(g["file_count"]), str(g["max_pairwise_distance"]), "\n".join(g["files"])] for i, g in enumerate(result["similar_image_groups"], start=1)]
        app_ctx.console.print(make_table(app_ctx, "Perceptually Similar Image Groups (dHash)", ["#", "Images", "Max distance", "Files"], rows))
    for message in result.get("errors") or []:
        warning(app_ctx, message)


@app.command("coords")
def coords_cmd(ctx: typer.Context, value: str = typer.Argument(..., help="Coordinates: decimal, DMS, geo: URI or map URL.")) -> None:
    """Parse coordinates and generate DMS plus map links."""
    app_ctx = _get_ctx(ctx)
    try:
        parsed = parse_location(value)
    except Exception as exc:  # noqa: BLE001
        app_ctx.error_panel("Coordinate parsing failed", str(exc))
        raise typer.Exit(code=2)
    from rich.text import Text

    rows = [("Latitude", f"{parsed['latitude']}  ({parsed['latitude_dms']})"), ("Longitude", f"{parsed['longitude']}  ({parsed['longitude_dms']})"), ("Decimal", parsed["decimal"])]
    for name, url in parsed["map_links"].items():
        rows.append((f"Map ({name})", Text(url, style=app_ctx.theme.style("accent"))))
    app_ctx.console.print(kv_table(app_ctx, rows, title="Parsed Coordinates"))


if __name__ == "__main__":
    app()

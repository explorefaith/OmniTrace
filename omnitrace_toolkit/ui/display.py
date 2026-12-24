"""Rich-powered presentation helpers: logo, headers, tables, result views and actions."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from rich.console import Group
from rich.markup import escape
from rich.padding import Padding
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.prompt import Confirm, Prompt
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from omnitrace_toolkit.core.constants import ASCII_LOGO, COMPACT_LOGO, TAGLINE, VERSION
from omnitrace_toolkit.core.models import BatchSummary, ExtractionResult
from omnitrace_toolkit.core.utils import human_size
from omnitrace_toolkit.reports.common import display_value, pretty_json, report_metadata
from omnitrace_toolkit.reports.generator import SUPPORTED_FORMATS, generate_reports
from omnitrace_toolkit.ui.context import AppContext

PROVENANCE_STYLES = {
    "embedded": "embedded",
    "computed": "computed",
    "ocr": "ocr",
    "filesystem": "filesystem",
    "external": "external",
    "inferred": "inferred",
    "unknown": "muted",
}


def print_logo(ctx: AppContext, *, animate: bool | None = None, compact: bool = False) -> None:
    """Print the branded ASCII logo, optionally with a brief line-by-line animation."""
    theme = ctx.theme
    logo = COMPACT_LOGO if compact else ASCII_LOGO
    lines = logo.splitlines()
    should_animate = animate if animate is not None else bool(ctx.config.get("general.interactive_logo", True) and ctx.console.is_terminal)
    style = theme.style("logo", theme.components.get("logo", "bold"))
    if should_animate:
        for line in lines:
            ctx.console.print(Text(line, style=style), justify="center")
            time.sleep(0.018)
    else:
        ctx.console.print(Text(logo, style=style), justify="center")
    ctx.console.print(Text(TAGLINE, style=theme.style("accent", "italic")), justify="center")
    ctx.console.print()


def print_header(ctx: AppContext, title: str, subtitle: str | None = None, breadcrumb: str | None = None) -> None:
    theme = ctx.theme
    if breadcrumb:
        ctx.console.print(f"[muted]{breadcrumb}[/muted]")
    body = Text(title, style=theme.style("primary", theme.components.get("header", "bold")))
    if subtitle:
        body.append("\n")
        body.append(subtitle, style=theme.style("muted"))
    ctx.console.print(Panel(body, border_style=theme.style("border"), box=ctx.box, padding=(0, 2)))


def print_section(ctx: AppContext, title: str) -> None:
    ctx.console.rule(f"[primary]{title}[/primary]", style=ctx.theme.style("border", ctx.theme.components.get("section_rule", "dim")))


def success(ctx: AppContext, message: str) -> None:
    ctx.console.print(f"[success]OK[/success]  {message}")


def warning(ctx: AppContext, message: str) -> None:
    ctx.console.print(f"[warning]WARN[/warning]  {message}")


def error(ctx: AppContext, message: str) -> None:
    ctx.console.print(f"[error]ERROR[/error]  {message}")


def info(ctx: AppContext, message: str) -> None:
    ctx.console.print(f"[accent]INFO[/accent]  {message}")


def muted(ctx: AppContext, message: str) -> None:
    ctx.console.print(f"[muted]{message}[/muted]")


def make_table(
    ctx: AppContext,
    title: str | None,
    columns: list[str] | tuple[str, ...],
    rows: Iterable[Iterable[Any]],
    *,
    show_header: bool = True,
    expand: bool = False,
    header_style: str | None = None,
) -> Table:
    theme = ctx.theme
    table = Table(
        title=title,
        box=ctx.box,
        show_header=show_header,
        header_style=header_style or theme.style("primary", theme.components.get("table_header", "bold")),
        border_style=theme.style("border"),
        title_style=theme.style("primary", "bold"),
        expand=expand,
        pad_edge=False,
        show_lines=False,
        row_styles=[""],
    )
    for column in columns:
        table.add_column(str(column))
    for row in rows:
        table.add_row(*[("" if cell is None else cell if not isinstance(cell, str) else cell) for cell in row])
    return table


def kv_table(ctx: AppContext, rows: list[tuple[str, Any]], *, key_width: int | None = None, title: str | None = None) -> Table:
    theme = ctx.theme
    table = Table(title=title, box=ctx.box, show_header=False, border_style=theme.style("border"), title_style=theme.style("primary", "bold"), pad_edge=False)
    table.add_column("Field", style=theme.style("muted"), no_wrap=False, max_width=key_width or 34)
    table.add_column("Value", overflow="fold")
    for key, value in rows:
        cell = value if hasattr(value, "__rich_console__") or hasattr(value, "__rich__") else Text(display_value(value, max_len=4000))
        table.add_row(Text(str(key)), cell)
    return table


def provenance_text(provenance: str) -> str:
    key = str(provenance or "unknown").lower()
    style = PROVENANCE_STYLES.get(key, "muted")
    return f"[{style}]{key}[/{style}]"


def print_gps(ctx: AppContext, result: ExtractionResult) -> None:
    gps = result.gps or {}
    if not gps.get("found"):
        ctx.console.print(Panel("No embedded GPS coordinates were found. No location was inferred or invented.", title="GPS Location", border_style=ctx.theme.style("border"), box=ctx.box))
        return
    rows = [
        ("Latitude", f"{gps.get('latitude')} ({gps.get('latitude_ref') or 'N/S unknown'})"),
        ("Longitude", f"{gps.get('longitude')} ({gps.get('longitude_ref') or 'E/W unknown'})"),
        ("Decimal", gps.get("decimal") or f"{gps.get('latitude')}, {gps.get('longitude')}"),
    ]
    if gps.get("altitude_m") is not None:
        rows.append(("Altitude", f"{gps.get('altitude_m')} m ({gps.get('altitude_ref') or 'reference unknown'})"))
    if gps.get("timestamp_utc"):
        rows.append(("GPS time (UTC)", gps.get("timestamp_utc")))
    rows.append(("Source", gps.get("source") or "unknown"))
    for name, url in (gps.get("map_links") or {}).items():
        rows.append((f"Map ({name})", Text(str(url), style=ctx.theme.style("accent"))))
    ctx.console.print(kv_table(ctx, rows, title="GPS Location"))
    muted(ctx, "Coordinates are embedded metadata and were not independently verified. Map links are not opened automatically.")


def print_extractors(ctx: AppContext, result: ExtractionResult) -> None:
    rows = []
    for report in result.extractors:
        status_style = {"ok": "success", "partial": "warning", "error": "error", "unavailable": "warning", "skipped": "muted"}.get(report.status, "muted")
        rows.append(
            [
                report.name,
                f"[{status_style}]{report.status}[/{status_style}]",
                provenance_text(report.provenance),
                f"{report.duration_ms:.1f} ms",
                str(len(report.warnings)),
                escape(report.description or ""),
            ]
        )
    ctx.console.print(make_table(ctx, "Extraction Engines", ["Extractor", "Status", "Provenance", "Time", "Warn", "Description"], rows))


def print_timestamps(ctx: AppContext, result: ExtractionResult, *, max_events: int = 12) -> None:
    ts = result.timestamps or {}
    if not ts:
        ctx.console.print(Panel("Timestamp analysis was skipped or unavailable.", title="Timestamps", border_style=ctx.theme.style("border"), box=ctx.box))
        return
    timeline = ts.get("timeline") or []
    rows = []
    for event in timeline[:max_events]:
        rows.append(
            [
                escape(str(event.get("timestamp", ""))),
                provenance_text(event.get("provenance", "unknown")),
                escape(str(event.get("label", ""))),
                escape(str(event.get("source", ""))),
            ]
        )
    if rows:
        ctx.console.print(make_table(ctx, "Timestamps (chronological)", ["Timestamp", "Provenance", "Meaning", "Source"], rows))
    if len(timeline) > max_events:
        muted(ctx, f"... {len(timeline) - max_events} more timestamp event(s) in the report.")
    for note in (ts.get("notes") or [])[:2]:
        muted(ctx, note)
    for warning_message in ts.get("warnings") or []:
        warning(ctx, warning_message)


def print_metadata(ctx: AppContext, result: ExtractionResult, *, max_rows: int | None = None) -> None:
    if not result.metadata:
        ctx.console.print(Panel("No normalized metadata fields were extracted.", title="Extracted Metadata", border_style=ctx.theme.style("border"), box=ctx.box))
        return
    keys = sorted(result.metadata)
    if max_rows is not None and len(keys) > max_rows:
        shown_keys = keys[:max_rows]
    else:
        shown_keys = keys
    rows = []
    for key in shown_keys:
        rows.append([escape(key), escape(display_value(result.metadata[key], max_len=500)), provenance_text(result.field_provenance.get(key, "unknown"))])
    ctx.console.print(make_table(ctx, "Extracted Metadata", ["Field", "Value", "Provenance"], rows))
    if len(shown_keys) < len(keys):
        muted(ctx, f"... {len(keys) - len(shown_keys)} more metadata field(s); view the full report or inspect sections.")


def print_ocr(ctx: AppContext, result: ExtractionResult, *, preview_chars: int = 1200) -> None:
    ocr = result.ocr or {}
    if not ocr:
        return
    text = ocr.get("text") or ""
    if not text:
        if ocr.get("reason"):
            muted(ctx, f"OCR: {ocr.get('reason')}")
        return
    preview = text if len(text) <= preview_chars else text[:preview_chars] + f"\n... [{len(text) - preview_chars} more chars]"
    body = Text(preview, style=ctx.theme.style("text"))
    entities = ocr.get("entities") or {}
    parts: list[Any] = [body]
    entity_rows = []
    for label, key in (("Emails", "emails"), ("Phone numbers", "phone_numbers"), ("URLs", "urls")):
        if entities.get(key):
            entity_rows.append(f"{label}: {', '.join(str(v) for v in entities[key][:10])}")
    if entity_rows:
        parts.append(Text(""))
        parts.append(Text("Entities: " + " | ".join(entity_rows), style=ctx.theme.style("accent")))
    header = f"engine={ocr.get('engine', 'unknown')}  confidence={ocr.get('mean_confidence', 'n/a')}%  words={ocr.get('word_count', 'n/a')}"
    ctx.console.print(Panel(Group(*parts), title=f"OCR / Visible Text  ({header})", border_style=ctx.theme.style("ocr"), box=ctx.box, padding=(1, 2)))


def print_missing_and_warnings(ctx: AppContext, result: ExtractionResult) -> None:
    if result.missing_fields:
        ctx.console.print(
            Panel(
                Text("Absent expected fields (never fabricated): " + ", ".join(result.missing_fields), style=ctx.theme.style("warning")),
                title="Missing Metadata Fields",
                border_style=ctx.theme.style("warning"),
                box=ctx.box,
            )
        )
    if result.warnings or result.errors:
        parts: list[Any] = []
        for warning_message in result.warnings:
            parts.append(Text(f"WARN  {warning_message}", style=ctx.theme.style("warning")))
        for error_message in result.errors:
            parts.append(Text(f"ERROR {error_message}", style=ctx.theme.style("error")))
        ctx.console.print(Panel(Group(*parts), title="Warnings & Errors", border_style=ctx.theme.style("border"), box=ctx.box))


def print_result_summary(ctx: AppContext, result: ExtractionResult, *, title: str | None = None, include_text_preview: bool = True) -> None:
    """Print a complete, provenance-aware overview of an extraction result."""
    theme = ctx.theme
    meta = result.metadata or {}
    gps = result.gps or {}
    header_rows = [
        ("File", result.artifact.name),
        ("Path", result.artifact.path),
        ("Detected type", f"{result.file_type.description} ({result.file_type.kind} / {result.file_type.category})"),
        ("Size", f"{human_size(result.artifact.size_bytes)} ({result.artifact.size_bytes} bytes)"),
        ("Extension check", {True: "matches signature", False: "MISMATCH — possible extension spoofing", None: "not determined"}.get(result.artifact.extension_matches, "not determined")),
        ("Extracted", f"{result.extracted_at} ({result.duration_ms:.1f} ms)"),
    ]
    if result.workflow:
        header_rows.append(("Workflow", f"{result.workflow} ({' -> '.join(result.workflow_steps)})"))
    header_rows.append(("Extractors", ", ".join(f"{r.name}:{r.status}" for r in result.extractors) or "none"))
    ctx.console.print(kv_table(ctx, header_rows, title=title or f"Extraction Result — {result.artifact.name}"))

    # Hashes panel.
    if result.hashes:
        hash_rows = [(algorithm.upper(), digest) for algorithm, digest in result.hashes.items()]
        ctx.console.print(kv_table(ctx, hash_rows, title="Integrity Hashes"))

    print_gps(ctx, result)
    print_metadata(ctx, result, max_rows=40)
    print_ocr(ctx, result)

    if include_text_preview:
        ocr_text = (result.ocr or {}).get("text") if isinstance(result.ocr, dict) else ""
        if result.text and result.text != ocr_text:
            preview = result.text[:1200]
            suffix = f"\n... [{len(result.text) - len(preview)} more chars]" if len(result.text) > len(preview) else ""
            ctx.console.print(Panel(Text(preview + suffix, style=theme.style("text")), title="Extracted Text Preview", border_style=theme.style("border"), box=ctx.box, padding=(1, 2)))
        if result.tables:
            table_rows = []
            for table in result.tables[:12]:
                table_rows.append(
                    [
                        escape(str(table.get("sheet") or table.get("name") or table.get("caption") or f"table {table.get('index', '?')}")),
                        str(table.get("row_count", "?")),
                        str(table.get("column_count", "?")),
                        escape(str(table.get("source", ""))),
                    ]
                )
            ctx.console.print(make_table(ctx, "Tables", ["Name", "Rows", "Cols", "Source"], table_rows))
        if result.links:
            rows = []
            for link in result.links[:10]:
                rows.append([escape(str(link.get("url") or link.get("href") or "")), escape(str(link.get("text") or "")), escape(str(link.get("type") or link.get("source") or ""))])
            ctx.console.print(make_table(ctx, f"Links (showing {min(10, len(result.links))} of {len(result.links)})", ["URL", "Text", "Type"], rows))

    print_extractors(ctx, result)
    print_timestamps(ctx, result)
    print_missing_and_warnings(ctx, result)


def print_batch_summary(ctx: AppContext, summary: BatchSummary) -> None:
    rows = []
    for item in summary.items:
        style = "success" if item.status == "ok" else "error" if item.status == "error" else "muted"
        rows.append(
            [
                escape(item.path),
                f"[{style}]{item.status}[/{style}]",
                item.file_type or "",
                human_size(item.size_bytes) if item.size_bytes is not None else "",
                f"{item.duration_ms:.1f} ms",
                escape(item.error or f"{item.warnings} warning(s)"),
            ]
        )
    ctx.console.print(make_table(ctx, "Batch Results", ["Path", "Status", "Type", "Size", "Time", "Notes"], rows))
    ctx.console.print(
        Panel(
            f"Total: {summary.total}   Succeeded: [success]{summary.succeeded}[/success]   "
            f"Failed: [error]{summary.failed}[/error]   Skipped: [muted]{summary.skipped}[/muted]   "
            f"Warnings: [warning]{summary.total_warnings}[/warning]\nDuration: {summary.duration_ms / 1000:.2f} s",
            title="Batch Summary",
            border_style=ctx.theme.style("primary"),
            box=ctx.box,
        )
    )
    for message in summary.errors[:20]:
        warning(ctx, message)
    if len(summary.errors) > 20:
        muted(ctx, f"... {len(summary.errors) - 20} more batch-level message(s).")


def run_with_progress(ctx: AppContext, action: Callable[[Callable[[str, str], None]], Any], description: str) -> Any:
    """Run ``action(progress_callback)`` with an indeterminate-style staged progress bar."""
    theme = ctx.theme
    with Progress(
        SpinnerColumn(style=theme.style("primary")),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(complete_style=theme.style("primary"), finished_style=theme.style("success"), style=theme.style("border")),
        TextColumn("{task.percentage:>3.0f}%"),
        TimeElapsedColumn(),
        console=ctx.console,
        transient=False,
    ) as progress:
        task = progress.add_task(description, total=100)
        last_percent = 0

        def callback(event: str, detail: str = "") -> None:
            nonlocal last_percent
            percent = last_percent
            desc = description
            if event == "detect":
                percent = 6
                desc = "Detecting file type"
            elif event == "route":
                percent = 12
                desc = f"Routing: {detail[:70]}"
            elif event == "extractor":
                match = re.search(r"\((\d+)/(\d+)\)\s*(.*)", detail)
                if match:
                    current, total = int(match.group(1)), max(1, int(match.group(2)))
                    percent = 12 + int(74 * (current - 1) / total)
                    desc = f"Running {match.group(3)}"
                else:
                    desc = detail[:80]
            elif event == "extractor_done":
                percent = max(last_percent, 86)
                desc = f"Completed {detail}"
            elif event == "hash":
                percent = 90
                desc = "Computing integrity hashes"
            elif event == "timestamps":
                percent = 95
                desc = "Analysing timestamps"
            elif event == "fetch":
                percent = 4
                desc = "Fetching public URL"
            elif event == "done":
                percent = 100
                desc = "Complete"
            percent = max(last_percent, min(100, percent))
            last_percent = percent
            progress.update(task, completed=percent, description=desc[:100])

        try:
            result = action(callback)
            progress.update(task, completed=100, description="Complete")
            return result
        except Exception:
            progress.update(task, description="Failed")
            raise


def select_and_show_section(ctx: AppContext, result: ExtractionResult) -> None:
    names = list(result.sections.keys())
    if not names:
        warning(ctx, "No structured sections are available for this result.")
        return
    choices = names + ["Back"]
    choice = Prompt.ask("Select structured section", choices=choices, default="Back", console=ctx.console)
    if choice == "Back":
        return
    data = result.sections.get(choice, {})
    print_section(ctx, f"Section: {choice}")
    if ctx.no_color:
        ctx.console.print(pretty_json(data, max_chars=200_000))
    else:
        ctx.console.print(Syntax(pretty_json(data, max_chars=200_000), "json", theme="ansi_dark", word_wrap=True, line_numbers=False))


def save_reports_interactive(ctx: AppContext, result: ExtractionResult) -> list[Path]:
    fmt_choice = Prompt.ask(
        "Report format(s): [json / csv / txt / html / all]",
        default=str(ctx.config.get("reporting.default_format", "json")),
        console=ctx.console,
    )
    tokens = [token.strip().lower() for token in fmt_choice.replace(" ", ",").split(",") if token.strip()]
    if not tokens or "all" in tokens:
        formats = list(SUPPORTED_FORMATS)
    else:
        formats = tokens
    invalid = [f for f in formats if f not in SUPPORTED_FORMATS]
    if invalid:
        error(ctx, f"Unsupported report format(s): {', '.join(invalid)}")
        return []
    default_dir = str(ctx.config.get("reporting.default_output_dir", "reports_output"))
    output = Prompt.ask("Output directory", default=default_dir, console=ctx.console).strip() or default_dir
    try:
        paths = generate_reports(result, Path(output).expanduser(), formats)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Report generation failed: {type(exc).__name__}: {exc}")
        return []
    success(ctx, f"Wrote {len(paths)} report file(s):")
    for path in paths:
        ctx.console.print(f"  [accent]{path}[/accent]")
    return paths


def export_text_interactive(ctx: AppContext, result: ExtractionResult) -> None:
    ocr_text = (result.ocr or {}).get("text", "") if isinstance(result.ocr, dict) else ""
    text = result.text or ocr_text
    if not text.strip():
        warning(ctx, "This result has no extracted text to export.")
        return
    default = f"{Path(result.artifact.name).stem or 'artifact'}_extracted.txt"
    target_raw = Prompt.ask("Write extracted text to", default=default, console=ctx.console).strip()
    if not target_raw:
        return
    target = Path(target_raw).expanduser()
    if target.exists() and not Confirm.ask(f"{target} exists. Overwrite?", default=False, console=ctx.console):
        return
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    except OSError as exc:
        error(ctx, f"Could not write text file: {exc}")
        return
    success(ctx, f"Extracted text written to {target.resolve()} ({len(text)} chars)")


def result_actions(ctx: AppContext, result: ExtractionResult) -> None:
    """Interactive post-extraction action menu."""
    while True:
        print_section(ctx, "Result Actions")
        ctx.console.print("[primary]1[/primary] Save reports (JSON / CSV / TXT / HTML)")
        ctx.console.print("[primary]2[/primary] Inspect structured section")
        ctx.console.print("[primary]3[/primary] Export extracted text")
        ctx.console.print("[primary]4[/primary] Show full summary again")
        ctx.console.print("[primary]5[/primary] Show map links / GPS details")
        ctx.console.print("[primary]0[/primary] Back")
        choice = Prompt.ask("Action", choices=["1", "2", "3", "4", "5", "0"], default="0", console=ctx.console)
        if choice == "0":
            return
        if choice == "1":
            save_reports_interactive(ctx, result)
        elif choice == "2":
            select_and_show_section(ctx, result)
        elif choice == "3":
            export_text_interactive(ctx, result)
        elif choice == "4":
            print_result_summary(ctx, result)
        elif choice == "5":
            print_gps(ctx, result)


def print_about(ctx: AppContext) -> None:
    from omnitrace_toolkit.core.constants import CREATOR, GITHUB_URL, INSTAGRAM_URL, LICENSE_NAME, SUBTITLE

    theme = ctx.theme
    print_logo(ctx, animate=False, compact=True)
    ctx.console.print(
        Panel(
            Text(
                f"{SUBTITLE}\n\nVersion: {VERSION}\nCreator: {CREATOR}\n\nGitHub: {GITHUB_URL.replace('https://', '')}\nInstagram: {INSTAGRAM_URL.replace('https://', '')}\n\n{TAGLINE}\n\nLicense: {LICENSE_NAME}\nDocumentation: docs/README.md and README.md\n\nAcknowledgements: Pillow, PyMuPDF, python-docx, python-pptx, openpyxl, BeautifulSoup,\nFFmpeg/FFprobe, Tesseract OCR, Mutagen, Rich, Typer and Pydantic.",
                style=theme.style("text"),
            ),
            title="[primary]About OmniTrace[/primary]",
            border_style=theme.style("primary"),
            box=ctx.box,
            padding=(1, 2),
        )
    )
    muted(ctx, "OmniTrace operates locally. Files are never uploaded automatically; metadata is never transmitted without explicit user action.")

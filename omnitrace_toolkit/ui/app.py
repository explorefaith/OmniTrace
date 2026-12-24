"""Interactive terminal application for OmniTrace."""

from __future__ import annotations

import importlib
from typing import Callable

from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text

from omnitrace_toolkit.core.constants import APP_NAME, TAGLINE, VERSION
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import make_table, print_header, print_logo, warning

# (module, title, description) in the order required by the main navigation.
SECTIONS: list[tuple[str, str, str]] = [
    ("dashboard", "Dashboard", "System status, installed capabilities and quick actions"),
    ("universal", "Universal Extractor", "Auto-detect any file and route it through the extraction engine"),
    ("images", "Image Intelligence", "EXIF, GPS, XMP, IPTC, OCR, properties, hashes and timestamps"),
    ("documents", "Document Intelligence", "PDF, DOCX, PPTX, TXT, ODT/EPUB and Spreadsheet Intelligence"),
    ("media", "Audio & Video Analysis", "Media metadata, subtitles, transcription and frame extraction"),
    ("archives", "Archive Explorer", "ZIP/TAR/RAR listing, folder trees, safety analysis and safe extraction"),
    ("web", "Web Data Extractor", "HTML metadata, Open Graph, text, links, images, tables and JSON-LD"),
    ("databases", "Database Explorer", "SQLite schema/data, JSON structure and secure XML inspection"),
    ("forensics", "Digital Forensics", "Signatures, hashes, duplicates, timestamps, provenance and coordinates"),
    ("batch", "Batch Processing", "Process files, directories and archives with error isolation"),
    ("compare", "Metadata Comparison", "Field-by-field comparison of two files"),
    ("hashes", "Hash & Integrity Tools", "Streaming hashing and integrity verification"),
    ("workflows", "Workflow Manager", "List, run, create and manage reusable extraction workflows"),
    ("reports", "Report Generator", "JSON, CSV, TXT and HTML reports from files or directories"),
    ("plugins", "Plugin Manager", "Discover, reload, enable and scaffold local extractor plugins"),
    ("themes", "Theme & Appearance", "Switch, preview and customize terminal themes"),
    ("settings", "Settings", "View and change configuration; dependency checks"),
    ("about", "About OmniTrace", "Version, creator, license and acknowledgements"),
]


def _load_handler(module_name: str) -> Callable[[AppContext], None] | None:
    try:
        module = importlib.import_module(f"omnitrace_toolkit.ui.sections.{module_name}")
        handler = getattr(module, "run", None)
        return handler if callable(handler) else None
    except Exception as exc:  # noqa: BLE001
        return None


def print_main_menu(ctx: AppContext) -> None:
    rows = [[str(index), title, description] for index, (_module, title, description) in enumerate(SECTIONS, start=1)]
    rows.append(["0", "Exit", "Leave OmniTrace"])
    ctx.console.print(
        make_table(
            ctx,
            f"Main Menu — {APP_NAME} {VERSION}",
            ["#", "Section", "What it does"],
            rows,
        )
    )
    ctx.console.print(f"[muted]{TAGLINE}   |   Local-first processing. Original files are never modified.[/muted]")


def launch_interactive(ctx: AppContext) -> int:
    """Run the interactive menu loop. Returns a process exit code."""
    try:
        print_logo(ctx, animate=True)
        ctx.console.print(
            Panel(
                Text(
                    f"Welcome to {APP_NAME} {VERSION}.\n"
                    "A modular, local-first toolkit for extraction, metadata intelligence and digital forensics.\n"
                    "Use the numbered menu below. Enter 0 to exit at any time.",
                    style=ctx.theme.style("text"),
                ),
                title=f"[primary]{APP_NAME}[/primary]",
                subtitle=f"[muted]{TAGLINE}[/muted]",
                border_style=ctx.theme.style("primary"),
                box=ctx.box,
                padding=(1, 2),
            )
        )
        ctx.console.print()
        while True:
            try:
                print_main_menu(ctx)
                choice = Prompt.ask("[primary]Select section[/primary]", choices=[str(i) for i in range(0, len(SECTIONS) + 1)], default="0", console=ctx.console)
            except (KeyboardInterrupt, EOFError):
                ctx.console.print()
                ctx.console.print(f"[primary]Goodbye — {APP_NAME} {TAGLINE}[/primary]")
                return 0
            if choice == "0":
                ctx.console.print()
                ctx.console.print(f"[primary]Goodbye — {APP_NAME} {TAGLINE}[/primary]")
                return 0
            index = int(choice) - 1
            if index < 0 or index >= len(SECTIONS):
                continue
            module_name, title, _description = SECTIONS[index]
            handler = _load_handler(module_name)
            if handler is None:
                warning(ctx, f"The '{title}' module could not be loaded. Check the installation and logs.")
                ctx.pause()
                continue
            try:
                handler(ctx)
            except KeyboardInterrupt:
                ctx.console.print()
                warning(ctx, "Interrupted — returning to the main menu.")
            except EOFError:
                ctx.console.print()
                ctx.console.print(f"[primary]Goodbye — {APP_NAME} {TAGLINE}[/primary]")
                return 0
            except Exception as exc:  # noqa: BLE001 - interactive safety net
                ctx.console.print()
                ctx.error_panel("Unexpected error", f"{type(exc).__name__}: {exc}")
                ctx.pause()
            ctx.console.print()
    except (KeyboardInterrupt, EOFError):
        ctx.console.print()
        ctx.console.print(f"[primary]Goodbye — {APP_NAME} {TAGLINE}[/primary]")
        return 0

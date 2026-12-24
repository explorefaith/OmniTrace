"""Dashboard section."""

from __future__ import annotations

from rich.panel import Panel
from rich.table import Table

from omnitrace_toolkit.core.constants import APP_NAME, CREATOR, TAGLINE, VERSION
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import make_table, muted, print_about, print_header
from omnitrace_toolkit.ui.sections.common import ask_file, run_analysis_interactive, section_menu


def system_status_rows(ctx: AppContext) -> list[list[str]]:
    from omnitrace_toolkit.extractors.audio.transcription import transcription_status
    from omnitrace_toolkit.extractors.images.ocr import ocr_availability
    from omnitrace_toolkit.extractors.media_common import media_binary_status

    catalog = ctx.engine.dispatcher.catalog()
    available = sum(1 for item in catalog if item.get("available"))
    plugins = ctx.plugin_manager.list_plugins()
    loaded_plugins = sum(1 for p in plugins if p.get("loaded"))
    media = media_binary_status(ctx.engine._build_options({}))
    ocr_ok, ocr_reason = ocr_availability(ctx.engine._build_options({}))
    trans_ok, trans_reason = transcription_status()
    return [
        ["Version", f"{APP_NAME} {VERSION} — {TAGLINE}"],
        ["Theme", f"{ctx.theme.display_name} ({ctx.theme.name}){' [no-color]' if ctx.no_color else ''}"],
        ["Extractor modules", f"{available}/{len(catalog)} ready"],
        ["Workflows", f"{len(ctx.workflows.names())} available ({len([w for w in ctx.workflows.list_workflows() if not w['builtin']])} custom)"],
        ["Plugins", f"{len(plugins)} discovered, {loaded_plugins} loaded"],
        ["OCR", "ready" if ocr_ok else f"unavailable — {ocr_reason}"],
        ["FFmpeg / FFprobe", "ready" if media.get("available") else "unavailable — install FFmpeg"],
        ["Transcription", "ready" if trans_ok else "optional engine not installed"],
        ["Privacy", "Local-first: no automatic uploads, no metadata transmission"],
    ]


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Dashboard",
        "System status, installed capabilities and quick actions.",
        breadcrumb="OmniTrace > Dashboard",
    )
    from omnitrace_toolkit.ui.display import kv_table

    ctx.console.print(kv_table(ctx, [(row[0], row[1]) for row in system_status_rows(ctx)], title="OmniTrace Status"))
    ctx.console.print(
        Panel(
            f"[primary]{CREATOR}[/primary]  |  Explore. Extract. Understand.\n"
            "Select a module from the main menu to begin, or use a quick action below.",
            border_style=ctx.theme.style("border"),
            box=ctx.box,
        )
    )
    while True:
        choice = section_menu(
            ctx,
            [
                ("Quick scan a file", "Auto-detect the format and run the full extraction engine"),
                ("View dependency status", "Detailed availability of extractor modules and external tools"),
                ("About OmniTrace", "Version, creator, license and acknowledgements"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            path = ask_file(ctx, "File to scan")
            if path:
                run_analysis_interactive(ctx, path)
        elif choice == "2":
            catalog = ctx.engine.dispatcher.catalog()
            rows = [
                [item.get("name", ""), item.get("category", ""), "ready" if item.get("available") else "unavailable", item.get("availability", "")]
                for item in catalog
            ]
            ctx.console.print(make_table(ctx, "Extractor Modules", ["Name", "Category", "Status", "Availability"], rows))
            muted(ctx, "Optional features are clearly marked unavailable when their dependency is missing.")
        elif choice == "3":
            print_about(ctx)
            ctx.pause()

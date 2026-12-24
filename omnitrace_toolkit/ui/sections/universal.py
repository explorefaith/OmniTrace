"""Universal Extractor section."""

from __future__ import annotations

from rich.prompt import Prompt

from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, muted, print_header, warning
from omnitrace_toolkit.ui.sections.common import (
    ask_file,
    run_analysis_interactive,
    run_custom_steps,
    section_menu,
)


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Universal Extractor",
        "Detect any supported file type, route it to the right engines and unify the results.",
        breadcrumb="OmniTrace > Universal Extractor",
    )
    info(ctx, "The dispatcher identifies the format from magic bytes, not just the extension.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Auto-detect & analyse", "Run all applicable extractors, hashes and timestamp analysis"),
                ("Run a workflow", "Choose a built-in or custom reusable workflow"),
                ("Custom step pipeline", "Compose steps such as exif, gps, ocr, timestamp, hash, report"),
                ("Analyse a public URL", "Explicitly fetch an authorized public page and analyse it locally"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            path = ask_file(ctx, "File to analyse")
            if path:
                run_analysis_interactive(ctx, path)
        elif choice == "2":
            workflows = ctx.workflows.list_workflows()
            names = [w["name"] for w in workflows]
            for w in workflows:
                ctx.console.print(f"  [primary]{w['name']:<20}[/primary] {w['title']} — {w['description']}")
            selected = Prompt.ask("[primary]Workflow[/primary]", choices=names + ["Back"], default="Back", console=ctx.console)
            if selected == "Back":
                continue
            path = ask_file(ctx, "File to analyse")
            if path:
                try:
                    run_analysis_interactive(ctx, path, workflow=selected)
                except Exception as exc:  # noqa: BLE001
                    error(ctx, f"Workflow failed: {type(exc).__name__}: {exc}")
        elif choice == "3":
            path = ask_file(ctx, "File to analyse")
            if path:
                run_custom_steps(ctx, path)
        elif choice == "4":
            from omnitrace_toolkit.ui.sections.web import run_url_flow

            run_url_flow(ctx)

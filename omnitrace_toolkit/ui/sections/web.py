"""Web Data Extractor section."""

from __future__ import annotations

from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.core.file_detector import detect_file
from omnitrace_toolkit.extractors.web.fetch import FetchError
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, muted, print_header, print_result_summary, result_actions, run_with_progress, warning
from omnitrace_toolkit.ui.sections.common import ask_file, require_category, run_analysis_interactive, run_custom_steps, section_menu

WEB_CATEGORIES = {"web"}


def run_url_flow(ctx: AppContext) -> None:
    ctx.console.print(
        "[warning]External network access:[/warning] OmniTrace will make one GET request with no credentials or cookies. "
        "It will not bypass logins, paywalls, robots rules or access controls."
    )
    url = Prompt.ask("[primary]Public http(s) URL[/primary]", console=ctx.console).strip()
    if not url:
        return
    if not url.lower().startswith(("http://", "https://")):
        error(ctx, "Only public http:// and https:// URLs are supported.")
        return
    if not Confirm.ask("Do you authorize fetching this URL now?", default=False, console=ctx.console):
        muted(ctx, "Fetch cancelled. No network request was made.")
        return
    try:
        result = run_with_progress(
            ctx,
            lambda callback: ctx.engine.analyze_url(url, progress=callback),
            f"Fetching {url}",
        )
    except FetchError as exc:
        error(ctx, f"Fetch failed: {exc}")
        return
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Web analysis failed: {type(exc).__name__}: {exc}")
        return
    ctx.console.print()
    print_result_summary(ctx, result)
    result_actions(ctx, result)


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Web Data Extractor",
        "HTML metadata, Open Graph, Twitter cards, visible text, links, images, tables, forms and JSON-LD.",
        breadcrumb="OmniTrace > Web Data Extractor",
    )
    info(ctx, "Local HTML files never touch the network. URL fetching is opt-in and rate-limited.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Analyse local HTML file", "Parse a saved .html/.htm page without network access"),
                ("Fetch & analyse public URL", "Explicitly authorized public GET with timeout, size and content-type limits"),
                ("Custom step pipeline", "Choose web steps such as metadata, text, links, tables, images"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            path = ask_file(ctx, "HTML file")
            if path and require_category(ctx, path, WEB_CATEGORIES, "a web page"):
                run_analysis_interactive(ctx, path, workflow="web_intel")
        elif choice == "2":
            run_url_flow(ctx)
        elif choice == "3":
            path = ask_file(ctx, "HTML file")
            if path and require_category(ctx, path, WEB_CATEGORIES, "a web page"):
                run_custom_steps(ctx, path, categories=["web"])

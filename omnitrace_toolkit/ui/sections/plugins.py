"""Plugin Manager section."""

from __future__ import annotations

from pathlib import Path

from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, make_table, muted, print_header, success, warning
from omnitrace_toolkit.ui.sections.common import section_menu


def list_plugins(ctx: AppContext) -> None:
    plugins = ctx.plugin_manager.list_plugins()
    if not plugins:
        info(ctx, "No plugins are currently discovered.")
    else:
        rows = []
        for plugin in plugins:
            rows.append(
                [
                    plugin["name"],
                    plugin.get("version") or "",
                    "yes" if plugin.get("enabled") else "no",
                    "yes" if plugin.get("loaded") else "no",
                    ", ".join(plugin.get("extractors") or []) or "-",
                    plugin.get("error") or "",
                ]
            )
        ctx.console.print(make_table(ctx, "Discovered Plugins", ["Plugin", "Version", "Enabled", "Loaded", "Extractors", "Error"], rows))
        for plugin in plugins:
            muted(ctx, f"{plugin['name']}: {plugin.get('path') or ''}")
    muted(ctx, "Plugin directories:")
    for directory in ctx.plugin_manager.directories:
        ctx.console.print(f"  [accent]{directory}[/accent]")


def toggle_plugin(ctx: AppContext) -> None:
    plugins = ctx.plugin_manager.list_plugins()
    if not plugins:
        info(ctx, "No plugins are available to enable or disable.")
        return
    names = [p["name"] for p in plugins]
    selected = Prompt.ask("[primary]Plugin[/primary]", choices=names + ["Back"], default="Back", console=ctx.console)
    if selected == "Back":
        return
    plugin = next((p for p in plugins if p["name"] == selected), None)
    if plugin is None:
        return
    target_enabled = not bool(plugin.get("enabled"))
    action = "Enable" if target_enabled else "Disable"
    if Confirm.ask(f"{action} plugin '{selected}'?", default=True, console=ctx.console):
        if ctx.plugin_manager.set_enabled(selected, target_enabled):
            success(ctx, f"Plugin '{selected}' {'enabled' if target_enabled else 'disabled'} and reloaded.")
        else:
            error(ctx, f"Could not update plugin '{selected}'.")


def create_template(ctx: AppContext) -> None:
    filename = Prompt.ask("Template filename in plugins directory", default="custom_plugin.py", console=ctx.console).strip()
    if not filename:
        return
    try:
        path = ctx.plugin_manager.write_template(filename)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Could not write plugin template: {type(exc).__name__}: {exc}")
        return
    success(ctx, f"Created plugin starter at {path}")
    warning(ctx, "Plugins are normal Python code. Only install or run plugins you trust, then reload plugins from this menu.")


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Plugin Manager",
        "Discover, inspect and manage local extractor plugins.",
        breadcrumb="OmniTrace > Plugin Manager",
    )
    info(ctx, "A plugin module exposes get_extractors() returning BaseExtractor subclasses/instances. Plugins run locally as Python code.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("List plugins", "Show discovered plugins, status, extractors and errors"),
                ("Reload plugins", "Re-scan plugin directories"),
                ("Enable / disable plugin", "Toggle a plugin and persist the choice in user settings"),
                ("Create plugin template", "Write a documented extractor starter file"),
                ("Show plugin directories", "Where OmniTrace looks for plugins"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            list_plugins(ctx)
        elif choice == "2":
            infos = ctx.plugin_manager.reload()
            loaded = sum(1 for item in infos if item.loaded)
            success(ctx, f"Reloaded plugins: {len(infos)} discovered, {loaded} loaded.")
        elif choice == "3":
            toggle_plugin(ctx)
        elif choice == "4":
            create_template(ctx)
        elif choice == "5":
            for directory in ctx.plugin_manager.directories:
                ctx.console.print(f"  [accent]{directory}[/accent]  ({'exists' if directory.exists() else 'not created yet'})")

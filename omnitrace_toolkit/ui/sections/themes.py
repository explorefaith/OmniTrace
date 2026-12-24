"""Theme & Appearance section."""

from __future__ import annotations

from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text

from omnitrace_toolkit.core.theme_manager import COLOR_ROLES, ALLOWED_BOXES, ThemeError, safe_theme_name
from omnitrace_toolkit.ui.context import AppContext, build_console
from omnitrace_toolkit.ui.display import error, info, make_table, muted, print_header, print_section, success, warning
from omnitrace_toolkit.ui.sections.common import section_menu


def _preview(ctx: AppContext) -> None:
    theme = ctx.theme
    print_section(ctx, f"Theme Preview — {theme.display_name}")
    ctx.console.print(
        Panel(
            Text(
                "Explore. Extract. Understand.\n"
                "This panel shows body text, borders and panel styling.\n"
                "Primary headings, secondary labels and muted notes are rendered with this theme.",
                style=theme.style("text"),
            ),
            title="[primary]Panel title[/primary]",
            border_style=theme.style("primary"),
            box=ctx.box,
            padding=(1, 2),
        )
    )
    success(ctx, "Success message sample")
    warning(ctx, "Warning message sample")
    error(ctx, "Error message sample")
    info(ctx, "Informational message sample")
    ctx.console.print(
        make_table(
            ctx,
            "Sample Table",
            ["Role", "Color", "Meaning"],
            [
                ["primary", theme.hex("primary"), "Headings and emphasis"],
                ["accent", theme.hex("accent"), "Links and highlights"],
                ["success", theme.hex("success"), "Completed operations"],
                ["warning", theme.hex("warning"), "Cautions and missing fields"],
                ["error", theme.hex("error"), "Failures"],
            ],
        )
    )


def _palette_markup(theme) -> str:
    if theme.no_color:
        return "monochrome (no color)"
    return " ".join(f"[on {theme.hex(role)}]  [/]" for role in ("primary", "accent", "success", "warning", "error"))


def list_themes(ctx: AppContext) -> None:
    rows = []
    active = ctx.theme_manager.active_name
    for theme in ctx.theme_manager.list_themes():
        rows.append(
            [
                ("* " if theme.name == active else "  ") + theme.name,
                theme.display_name,
                theme.source,
                _palette_markup(theme),
                theme.description,
            ]
        )
    ctx.console.print(make_table(ctx, "Available Themes", ["Name", "Display name", "Source", "Palette", "Description"], rows))
    muted(ctx, f"Active theme: {active}. Themes are loaded from themes/*.toml and {ctx.theme_manager.user_dir}.")


def switch_theme(ctx: AppContext) -> None:
    names = ctx.theme_manager.names()
    selected = Prompt.ask("[primary]Theme[/primary]", choices=names + ["Back"], default="Back", console=ctx.console)
    if selected == "Back":
        return
    try:
        theme = ctx.refresh_theme(selected)
    except ThemeError as exc:
        error(ctx, str(exc))
        return
    success(ctx, f"Theme switched to {theme.display_name} ({theme.name}) and saved to user settings.")
    _preview(ctx)


def preview_theme(ctx: AppContext) -> None:
    names = ctx.theme_manager.names()
    selected = Prompt.ask("[primary]Theme to preview[/primary]", choices=names + ["Back"], default="Back", console=ctx.console)
    if selected == "Back":
        return
    previous = ctx.theme_manager.active_name
    ctx.theme_manager.set_active(selected, persist=False)
    ctx.theme_manager.no_color = ctx.no_color
    ctx.console = build_console(ctx.theme_manager, ctx.no_color)
    try:
        _preview(ctx)
    finally:
        ctx.theme_manager.set_active(previous, persist=False)
        ctx.theme_manager.no_color = ctx.no_color
        ctx.console = build_console(ctx.theme_manager, ctx.no_color)
    muted(ctx, f"Preview ended; active theme remains {ctx.theme_manager.active_name}.")


def customize_theme(ctx: AppContext) -> None:
    info(ctx, "Create or replace a custom theme in the user theme directory. Press Enter to keep an existing color.")
    name_raw = Prompt.ask("[primary]Custom theme name[/primary] (lowercase, digits, _ or -)", default="my_theme", console=ctx.console).strip()
    try:
        name = safe_theme_name(name_raw)
    except ThemeError as exc:
        error(ctx, str(exc))
        return
    display_name = Prompt.ask("Display name", default=name.replace("_", " ").title(), console=ctx.console).strip() or name.title()
    base = Prompt.ask("Base theme", choices=ctx.theme_manager.names(), default=ctx.theme_manager.active_name, console=ctx.console)
    base_theme = ctx.theme_manager.get(base)
    colors: dict[str, str] = {}
    for role in COLOR_ROLES:
        value = Prompt.ask(f"  {role} [muted](current {base_theme.hex(role)})[/muted]", default=base_theme.hex(role), console=ctx.console).strip()
        if value and value.lower() != base_theme.hex(role):
            colors[role] = value
    box = Prompt.ask("Panel border style", choices=list(ALLOWED_BOXES), default=base_theme.components.get("panel_box", "rounded"), console=ctx.console)
    header_style = Prompt.ask("Header style", default=base_theme.components.get("header", "bold"), console=ctx.console).strip() or "bold"
    try:
        theme = ctx.theme_manager.create_custom_theme(
            name,
            display_name,
            colors,
            base=base,
            components={"panel_box": box, "header": header_style},
        )
    except ThemeError as exc:
        error(ctx, f"Theme validation failed: {exc}")
        return
    success(ctx, f"Custom theme '{theme.name}' saved to {ctx.theme_manager.user_dir}.")
    if Confirm.ask(f"Activate '{theme.name}' now?", default=True, console=ctx.console):
        ctx.refresh_theme(theme.name)
        _preview(ctx)


def toggle_no_color(ctx: AppContext) -> None:
    ctx.no_color = not ctx.no_color
    ctx.theme_manager.no_color = ctx.no_color
    ctx.refresh_theme()
    state = "ON (no color)" if ctx.no_color else "OFF (colors enabled)"
    success(ctx, f"Session color mode: {state}.")
    muted(ctx, "For a permanent/CLI setting, use the --no-color option or set appearance.no_color in user settings.")


def delete_theme(ctx: AppContext) -> None:
    custom = [theme.name for theme in ctx.theme_manager.list_themes() if theme.source == "user"]
    if not custom:
        info(ctx, "There are no user-created themes to delete.")
        return
    selected = Prompt.ask("[primary]Custom theme to delete[/primary]", choices=custom + ["Back"], default="Back", console=ctx.console)
    if selected == "Back":
        return
    if Confirm.ask(f"Delete user theme '{selected}'?", default=False, console=ctx.console):
        was_active = ctx.theme_manager.active_name == selected
        if ctx.theme_manager.delete_user_theme(selected):
            success(ctx, f"Deleted custom theme '{selected}'.")
            if was_active:
                ctx.refresh_theme("classic")
                info(ctx, "Active theme reset to classic.")
        else:
            warning(ctx, f"Custom theme '{selected}' was not found.")


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Theme & Appearance",
        "Classic, Dark, Monochrome and High Contrast themes with user customization.",
        breadcrumb="OmniTrace > Theme & Appearance",
    )
    info(ctx, "Colors are stored in TOML. Use --no-color for terminals without color support.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("List themes", "Show available built-in and user themes with palette swatches"),
                ("Switch theme", "Change the active theme and save the preference"),
                ("Preview theme", "Temporarily render samples in a theme without switching"),
                ("Customize / create theme", "Set colors, panel border and header style; saved as user TOML"),
                ("Toggle no-color mode", "Disable all color output for this session"),
                ("Delete custom theme", "Remove a user-created theme"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            list_themes(ctx)
        elif choice == "2":
            switch_theme(ctx)
        elif choice == "3":
            preview_theme(ctx)
        elif choice == "4":
            customize_theme(ctx)
        elif choice == "5":
            toggle_no_color(ctx)
        elif choice == "6":
            delete_theme(ctx)

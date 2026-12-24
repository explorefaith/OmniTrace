"""Settings section."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.core.config_manager import APP_ROOT, user_config_dir
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, kv_table, make_table, muted, print_header, success, warning
from omnitrace_toolkit.ui.sections.common import section_menu

# local helper import is done inside functions to keep startup light.


def view_settings(ctx: AppContext) -> None:
    data = ctx.config.data
    rows = []
    for section, values in data.items():
        if isinstance(values, dict):
            for key, value in values.items():
                rows.append([section, key, json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else str(value)])
        else:
            rows.append(["(root)", section, str(values)])
    ctx.console.print(make_table(ctx, "Current Configuration", ["Section", "Key", "Value"], rows))
    muted(ctx, f"Defaults: {APP_ROOT / 'config' / 'settings.toml'}")
    muted(ctx, f"User overrides: {ctx.config.user_path}")
    if ctx.config.runtime_overrides():
        muted(ctx, f"Runtime CLI overrides: {ctx.config.runtime_overrides()}")


def _parse_setting_value(raw: str, current) -> object:
    text = raw.strip()
    if isinstance(current, bool):
        return text.lower() in {"1", "true", "yes", "on", "enable", "enabled"}
    if isinstance(current, int) and not isinstance(current, bool):
        return int(text)
    if isinstance(current, float):
        return float(text)
    if isinstance(current, list):
        if not text:
            return []
        parts = [part.strip() for part in text.split(",") if part.strip()]
        if current:
            sample = current[0]
            try:
                if isinstance(sample, bool):
                    return [p.lower() in {"1", "true", "yes", "on"} for p in parts]
                if isinstance(sample, int):
                    return [int(p) for p in parts]
                if isinstance(sample, float):
                    return [float(p) for p in parts]
            except ValueError:
                pass
        return parts
    if isinstance(current, dict) or current is None:
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return raw


def change_setting(ctx: AppContext) -> None:
    sentinel = object()
    key = Prompt.ask("[primary]Setting key[/primary] (dotted, e.g. extraction.ocr_enabled)", console=ctx.console).strip()
    if not key:
        return
    current = ctx.config.get(key, sentinel)
    exists = current is not sentinel
    if not exists:
        warning(ctx, f"Unknown setting key: {key}. It can still be saved, but OmniTrace may ignore it.")
        if not Confirm.ask("Save this new key anyway?", default=False, console=ctx.console):
            return
        current = None
    if isinstance(current, bool):
        new_raw = Prompt.ask(f"New value for [primary]{key}[/primary]", choices=["true", "false"], default="true" if current else "false", console=ctx.console)
    else:
        default_text = json.dumps(current, ensure_ascii=False) if isinstance(current, (list, dict)) else ("" if current is None else str(current))
        new_raw = Prompt.ask(f"New value for [primary]{key}[/primary] (current: {default_text or 'empty'})", default=default_text, console=ctx.console)
    try:
        value = _parse_setting_value(new_raw, current)
    except (ValueError, TypeError) as exc:
        error(ctx, f"Invalid value for {key}: {exc}")
        return
    try:
        ctx.config.set(key, value, persist=True)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Could not save setting: {exc}")
        return
    # Apply side effects for settings that affect the running session.
    if key == "appearance.theme":
        try:
            ctx.refresh_theme(str(value))
        except Exception as exc:  # noqa: BLE001
            warning(ctx, f"Theme setting saved, but could not switch theme: {exc}")
    elif key == "appearance.no_color":
        ctx.no_color = bool(value)
        ctx.theme_manager.no_color = ctx.no_color
        ctx.refresh_theme()
    elif key.startswith("plugins."):
        ctx.plugin_manager.reload()
    success(ctx, f"Saved {key} = {value!r} to {ctx.config.user_path}")


def dependency_check(ctx: AppContext) -> None:
    catalog = ctx.engine.dispatcher.catalog()
    rows = [
        [item.get("name", ""), item.get("category", ""), "ready" if item.get("available") else "UNAVAILABLE", item.get("availability", "")]
        for item in catalog
    ]
    ctx.console.print(make_table(ctx, "Extractor Modules", ["Module", "Category", "Status", "Detail"], rows))
    tools = [
        ("ffmpeg", ["ffmpeg", "-version"]),
        ("ffprobe", ["ffprobe", "-version"]),
        ("tesseract", ["tesseract", "--version"]),
        ("exiftool", ["exiftool", "-ver"]),
        ("unrar", ["unrar"]),
        ("antiword", ["antiword"]),
        ("catppt", ["catppt"]),
        ("7z / 7zz", None),
    ]
    tool_rows = []
    for name, command in tools:
        if name == "7z / 7zz":
            path = shutil.which("7z") or shutil.which("7zz")
            tool_rows.append([name, "available" if path else "not installed (optional)", path or ""])
            continue
        path = shutil.which(name)
        version = ""
        if path and command:
            try:
                completed = subprocess.run([path, *command[1:]], capture_output=True, text=True, timeout=5, check=False)
                first = (completed.stdout or completed.stderr).splitlines()
                version = first[0][:80] if first else ""
            except Exception:  # noqa: BLE001
                version = ""
        tool_rows.append([name, "available" if path else "not installed" + (" (optional)" if name in {"exiftool", "unrar", "antiword", "catppt"} else ""), (path + (" — " + version if version else "")) if path else ""])
    ctx.console.print(make_table(ctx, "External Tools", ["Tool", "Status", "Path / version"], tool_rows))
    muted(ctx, "Missing optional modules/tools only disable their specific features; every other engine continues to work.")


def reset_settings(ctx: AppContext) -> None:
    if not ctx.config.user_path.exists():
        info(ctx, "No user settings file exists; defaults are already active.")
        return
    if not Confirm.ask(f"Reset user settings at {ctx.config.user_path} to packaged defaults?", default=False, console=ctx.console):
        return
    try:
        ctx.config.reset_user_settings()
        ctx.no_color = bool(ctx.config.get("appearance.no_color", False))
        ctx.refresh_theme()
        ctx.plugin_manager.reload()
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Could not reset user settings: {exc}")
        return
    success(ctx, "User settings removed. Packaged defaults are active.")


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Settings",
        "Inspect and change OmniTrace configuration. User overrides are stored as TOML.",
        breadcrumb="OmniTrace > Settings",
    )
    info(ctx, "Settings are layered: packaged defaults -> user settings -> runtime CLI overrides.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("View current settings", "Show effective configuration values"),
                ("Change a setting", "Edit a dotted key and persist it to user settings"),
                ("Dependency check", "Show extractor module and external tool availability"),
                ("Show configuration paths", "Locations of defaults, user overrides, themes and workflows"),
                ("Reset user settings", "Remove user overrides and return to packaged defaults"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            view_settings(ctx)
        elif choice == "2":
            change_setting(ctx)
        elif choice == "3":
            dependency_check(ctx)
        elif choice == "4":
            rows = [
                ("Packaged defaults", str(APP_ROOT / "config" / "settings.toml")),
                ("User settings", str(ctx.config.user_path)),
                ("User config directory", str(user_config_dir())),
                ("Built-in themes", str(APP_ROOT / "themes")),
                ("User themes", str(ctx.theme_manager.user_dir)),
                ("User workflows", str(ctx.workflows.user_path)),
                ("Plugins (project)", str(APP_ROOT / "plugins")),
                ("Plugins (user)", str(user_config_dir() / "plugins")),
            ]
            ctx.console.print(kv_table(ctx, rows, title="Configuration Paths"))
        elif choice == "5":
            reset_settings(ctx)

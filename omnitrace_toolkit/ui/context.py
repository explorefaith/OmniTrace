"""Shared runtime context for the interactive UI and CLI commands."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rich import box as rich_box
from rich.console import Console
from rich.prompt import Prompt
from rich.theme import Theme as RichTheme

from omnitrace_toolkit.core.config_manager import ConfigManager
from omnitrace_toolkit.core.engine import OmniTraceEngine
from omnitrace_toolkit.core.plugin_manager import PluginManager
from omnitrace_toolkit.core.theme_manager import Theme, ThemeManager
from omnitrace_toolkit.core.workflow import WorkflowManager

BOX_MAP = {
    "rounded": rich_box.ROUNDED,
    "square": rich_box.SQUARE,
    "heavy": rich_box.HEAVY,
    "double": rich_box.DOUBLE,
    "minimal": rich_box.MINIMAL,
    "ascii": rich_box.ASCII,
    "none": rich_box.SIMPLE,
}


def build_console(theme_manager: ThemeManager, no_color: bool, *, width: int | None = None) -> Console:
    theme = theme_manager.active()
    rich_theme = RichTheme(theme.as_rich_styles())
    return Console(
        theme=rich_theme,
        color_system=None if no_color else "auto",
        no_color=no_color,
        highlight=False,
        emoji=False,
        soft_wrap=False,
        width=width,
    )


@dataclass
class AppContext:
    config: ConfigManager
    theme_manager: ThemeManager
    console: Console
    plugin_manager: PluginManager
    engine: OmniTraceEngine
    workflows: WorkflowManager
    no_color: bool = False
    verbose: bool = False
    runtime_theme_override: str | None = None
    _extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        *,
        config: ConfigManager | None = None,
        no_color: bool = False,
        theme_name: str | None = None,
        verbose: bool = False,
        width: int | None = None,
    ) -> "AppContext":
        overrides: dict[str, Any] = {}
        if theme_name:
            overrides["appearance"] = {"theme": theme_name}
        if config is None:
            config = ConfigManager(overrides=overrides or None)
        elif theme_name:
            # Runtime theme selection without persisting.
            config.set("appearance.theme", theme_name, persist=False)
        effective_no_color = bool(no_color or config.get("appearance.no_color", False))
        theme_manager = ThemeManager(config, no_color=effective_no_color)
        console = build_console(theme_manager, effective_no_color, width=width)
        plugin_manager = PluginManager(config)
        engine = OmniTraceEngine(config=config, plugin_manager=plugin_manager)
        workflows = WorkflowManager(config)
        return cls(
            config=config,
            theme_manager=theme_manager,
            console=console,
            plugin_manager=plugin_manager,
            engine=engine,
            workflows=workflows,
            no_color=effective_no_color,
            verbose=verbose,
            runtime_theme_override=theme_name,
        )

    @property
    def theme(self) -> Theme:
        return self.theme_manager.active()

    @property
    def box(self):
        return BOX_MAP.get(self.theme.components.get("panel_box", "rounded"), rich_box.ROUNDED)

    def refresh_theme(self, name: str | None = None) -> Theme:
        """Switch active theme and rebuild the Rich console/theme."""
        if name:
            # An explicit interactive choice supersedes a runtime --theme override.
            self.runtime_theme_override = None
            self.theme_manager.set_active(name, persist=True)
        self.theme_manager.reload()
        if self.runtime_theme_override:
            # Runtime CLI override wins until the process exits.
            self.config.set("appearance.theme", self.runtime_theme_override, persist=False)
        self.theme_manager.no_color = self.no_color
        self.console = build_console(self.theme_manager, self.no_color)
        return self.theme

    def pause(self, message: str = "Press Enter to continue") -> None:
        try:
            Prompt.ask(f"[muted]{message}[/muted]", default="", show_default=False, console=self.console)
        except (EOFError, KeyboardInterrupt):
            pass

    def error_panel(self, title: str, message: str) -> None:
        from rich.panel import Panel

        self.console.print(
            Panel(
                message,
                title=f"[error]{title}[/error]",
                border_style=self.theme.style("error"),
                box=self.box,
                padding=(1, 2),
            )
        )

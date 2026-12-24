"""Theme loading, validation, customization and Rich style helpers."""

from __future__ import annotations

import copy
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.config_manager import BUILTIN_THEMES_DIR, ConfigManager, dump_toml, user_config_dir

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT_COLORS = {
    "primary": "#3b82f6",
    "secondary": "#64748b",
    "accent": "#0ea5e9",
    "success": "#16a34a",
    "warning": "#d97706",
    "error": "#dc2626",
    "muted": "#64748b",
    "text": "#e2e8f0",
    "surface": "#1e293b",
    "border": "#475569",
}
DEFAULT_COMPONENTS = {
    "header": "bold",
    "logo": "bold",
    "panel_box": "rounded",
    "table_header": "bold",
    "progress": "bar",
    "section_rule": "dim",
}
ALLOWED_BOXES = {"rounded", "square", "heavy", "double", "minimal", "ascii", "none"}
COLOR_ROLES = tuple(DEFAULT_COLORS)
STYLE_MODIFIERS = {"bold", "dim", "italic", "underline", "reverse", "blink", "strike", "not dim", "not bold"}


class ThemeError(ValueError):
    """Raised for malformed or unsafe theme definitions."""


def validate_hex(value: str) -> str:
    if not isinstance(value, str) or not HEX_RE.match(value.strip()):
        raise ThemeError(f"Color must be a #RRGGBB hex value, got: {value!r}")
    return value.strip().lower()


@dataclass
class Theme:
    name: str
    display_name: str
    description: str = ""
    colors: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_COLORS))
    components: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_COMPONENTS))
    no_color: bool = False
    source: str = "builtin"

    @classmethod
    def from_dict(cls, data: dict[str, Any], source: str = "builtin") -> "Theme":
        name = str(data.get("name", "")).strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
            raise ThemeError(f"Invalid theme name: {name!r}")
        colors = dict(DEFAULT_COLORS)
        for role, value in (data.get("colors") or {}).items():
            if role in colors:
                colors[role] = validate_hex(value)
        components = dict(DEFAULT_COMPONENTS)
        components.update({k: str(v) for k, v in (data.get("components") or {}).items()})
        if components.get("panel_box") not in ALLOWED_BOXES:
            raise ThemeError(f"Unsupported panel_box: {components.get('panel_box')!r}")
        return cls(
            name=name,
            display_name=str(data.get("display_name") or name.title()),
            description=str(data.get("description") or ""),
            colors=colors,
            components=components,
            source=source,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "colors": dict(self.colors),
            "components": dict(self.components),
        }

    def hex(self, role: str) -> str:
        return self.colors.get(role, DEFAULT_COLORS.get(role, "#ffffff"))

    def style(self, role: str, extra: str = "") -> str:
        """Return a Rich style string for a semantic role."""
        modifiers: list[str] = []
        for token in f"{self.components.get('header', '') if role == 'header' else ''} {extra}".split():
            if token in STYLE_MODIFIERS and token not in modifiers:
                modifiers.append(token)
        if self.no_color:
            return " ".join(modifiers)
        return " ".join([*modifiers, self.hex(role)]).strip()

    def as_rich_styles(self) -> dict[str, str]:
        styles = {role: self.style(role) for role in COLOR_ROLES}
        styles.update(
            {
                "title": self.style("primary", "bold"),
                "subtitle": self.style("secondary"),
                "header": self.style("primary", self.components.get("header", "bold")),
                "success": self.style("success", "bold"),
                "warning": self.style("warning", "bold"),
                "error": self.style("error", "bold"),
                "muted": self.style("muted", "dim"),
            }
        )
        return {k: v for k, v in styles.items() if v}

    def palette_markup(self) -> str:
        return "  ".join(f"[{self.style(role)}]{role}[/]" for role in COLOR_ROLES if role != "surface")


class ThemeManager:
    """Loads built-in and user themes and persists appearance preferences."""

    def __init__(self, config: ConfigManager | None = None, no_color: bool | None = None) -> None:
        self.config = config or ConfigManager()
        self.builtin_dir = BUILTIN_THEMES_DIR
        self.user_dir = user_config_dir() / "themes"
        self._themes: dict[str, Theme] = {}
        self._no_color = bool(no_color if no_color is not None else self.config.get("appearance.no_color", False))
        self.reload()

    def reload(self) -> None:
        themes: dict[str, Theme] = {}
        for directory, source in ((self.builtin_dir, "builtin"), (self.user_dir, "user")):
            if not directory.exists():
                continue
            for path in sorted(directory.glob("*.toml")):
                try:
                    with path.open("rb") as handle:
                        data = tomllib.load(handle)
                    data.setdefault("name", path.stem)
                    theme = Theme.from_dict(data, source=source)
                except (OSError, tomllib.TOMLDecodeError, ThemeError):
                    continue
                # User themes override built-ins of the same name.
                themes[theme.name] = theme
        if not themes:
            themes["classic"] = Theme(name="classic", display_name="Classic", colors=dict(DEFAULT_COLORS))
        self._themes = themes

    @property
    def no_color(self) -> bool:
        return self._no_color

    @no_color.setter
    def no_color(self, value: bool) -> None:
        self._no_color = bool(value)

    @property
    def active_name(self) -> str:
        requested = str(self.config.get("appearance.theme", "classic"))
        return requested if requested in self._themes else "classic"

    def names(self) -> list[str]:
        return list(self._themes.keys())

    def list_themes(self) -> list[Theme]:
        out: list[Theme] = []
        for name in self._themes:
            theme = copy.copy(self._themes[name])
            theme.no_color = self._no_color
            out.append(theme)
        return out

    def get(self, name: str | None = None) -> Theme:
        key = (name or self.active_name).lower()
        theme = copy.copy(self._themes.get(key) or self._themes["classic"])
        theme.no_color = self._no_color
        return theme

    def active(self) -> Theme:
        return self.get(self.active_name)

    def set_active(self, name: str, *, persist: bool = True) -> Theme:
        if name not in self._themes:
            raise ThemeError(f"Unknown theme: {name!r}. Available: {', '.join(self.names())}")
        self.config.set("appearance.theme", name, persist=persist)
        return self.get(name)

    def save_theme(self, theme: Theme) -> Path:
        self.user_dir.mkdir(parents=True, exist_ok=True)
        validated = Theme.from_dict(theme.to_dict(), source="user")
        path = self.user_dir / f"{validated.name}.toml"
        path.write_text(dump_toml(validated.to_dict()), encoding="utf-8")
        self.reload()
        return path

    def delete_user_theme(self, name: str) -> bool:
        path = self.user_dir / f"{safe_theme_name(name)}.toml"
        if path.exists():
            path.unlink()
            self.reload()
            return True
        return False

    def create_custom_theme(
        self,
        name: str,
        display_name: str,
        colors: dict[str, str],
        base: str = "classic",
        components: dict[str, str] | None = None,
    ) -> Theme:
        clean_name = name.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", clean_name):
            raise ThemeError("Theme name may contain lowercase letters, digits, '-' and '_' only.")
        source = self.get(base).to_dict()
        merged_colors = dict(source["colors"])
        for role, value in colors.items():
            if role not in DEFAULT_COLORS:
                raise ThemeError(f"Unknown color role: {role}")
            merged_colors[role] = validate_hex(value)
        merged_components = dict(source["components"])
        if components:
            merged_components.update(components)
        theme = Theme.from_dict(
            {
                "name": clean_name,
                "display_name": display_name or clean_name.title(),
                "description": "User-customized theme.",
                "colors": merged_colors,
                "components": merged_components,
            },
            source="user",
        )
        self.save_theme(theme)
        return theme


def safe_theme_name(name: str) -> str:
    key = name.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", key):
        raise ThemeError(f"Invalid theme name: {name!r}")
    return key

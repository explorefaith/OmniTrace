"""TOML configuration loading, deep merging and user override persistence."""

from __future__ import annotations

import copy
import os
import threading
import tomllib
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SETTINGS_PATH = APP_ROOT / "config" / "settings.toml"
BUILTIN_THEMES_DIR = APP_ROOT / "themes"

_MISSING = object()


def user_config_dir() -> Path:
    """Return the per-user OmniTrace configuration directory."""
    override = os.environ.get("OMNITRACE_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "omnitrace"


def user_settings_path() -> Path:
    return user_config_dir() / "settings.toml"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {_toml_value(v)}" for k, v in value.items()) + " }"
    raise TypeError(f"Unsupported TOML value type: {type(value).__name__}")


def dump_toml(data: dict[str, Any], prefix: str = "") -> str:
    """Serialise a nested mapping to TOML (tables + scalar/list values)."""
    lines: list[str] = []
    scalars: list[tuple[str, Any]] = []
    tables: list[tuple[str, dict[str, Any]]] = []
    for key, value in data.items():
        if isinstance(value, dict):
            tables.append((key, value))
        else:
            scalars.append((key, value))
    for key, value in scalars:
        lines.append(f"{key} = {_toml_value(value)}")
    for key, table in tables:
        full = f"{prefix}.{key}" if prefix else key
        if lines:
            lines.append("")
        lines.append(f"[{full}]")
        lines.append(dump_toml(table, prefix=full))
    return "\n".join(line for line in lines if line is not None).rstrip() + "\n"


class ConfigManager:
    """Thread-safe access to layered OmniTrace configuration.

    Layer order (lowest to highest): packaged defaults, local config override,
    user settings, explicit runtime overrides.
    """

    def __init__(
        self,
        default_path: Path | str | None = None,
        user_path: Path | str | None = None,
        overrides: dict[str, Any] | None = None,
        read_user: bool = True,
    ) -> None:
        self.default_path = Path(default_path) if default_path else DEFAULT_SETTINGS_PATH
        self.user_path = Path(user_path) if user_path else user_settings_path()
        self._lock = threading.RLock()
        self._overrides = copy.deepcopy(overrides or {})
        self._read_user = read_user
        self._config: dict[str, Any] = {}
        self._defaults: dict[str, Any] = {}
        self.reload()

    @staticmethod
    def _read_toml(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        with path.open("rb") as handle:
            return tomllib.load(handle)

    def reload(self) -> dict[str, Any]:
        with self._lock:
            self._defaults = self._read_toml(self.default_path)
            merged = copy.deepcopy(self._defaults)
            if self._read_user and self.user_path.exists():
                try:
                    merged = _deep_merge(merged, self._read_toml(self.user_path))
                except (tomllib.TOMLDecodeError, OSError) as exc:
                    raise ValueError(f"Invalid user configuration at {self.user_path}: {exc}") from exc
            merged = _deep_merge(merged, self._overrides)
            self._config = merged
            return copy.deepcopy(self._config)

    @property
    def data(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._config)

    def get(self, dotted_key: str, default: Any = None) -> Any:
        with self._lock:
            node: Any = self._config
            for part in dotted_key.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return copy.deepcopy(node)

    def get_section(self, section: str) -> dict[str, Any]:
        value = self.get(section, {})
        return value if isinstance(value, dict) else {}

    def set(self, dotted_key: str, value: Any, *, persist: bool = False) -> None:
        """Set a runtime value and optionally persist it to user settings."""
        with self._lock:
            self._set_in(self._config, dotted_key, value)
            if persist:
                user = {}
                if self.user_path.exists():
                    try:
                        user = self._read_toml(self.user_path)
                    except (tomllib.TOMLDecodeError, OSError):
                        user = {}
                self._set_in(user, dotted_key, value)
                self.user_path.parent.mkdir(parents=True, exist_ok=True)
                temp = self.user_path.with_suffix(".toml.tmp")
                temp.write_text(dump_toml(user), encoding="utf-8")
                temp.replace(self.user_path)
                # Recompute from defaults + persisted user + explicit overrides.
                merged = copy.deepcopy(self._defaults)
                merged = _deep_merge(merged, user)
                merged = _deep_merge(merged, self._overrides)
                self._config = merged

    @staticmethod
    def _set_in(mapping: dict[str, Any], dotted_key: str, value: Any) -> None:
        parts = dotted_key.split(".")
        node = mapping
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = value

    def reset_user_settings(self) -> None:
        """Remove user overrides and reload defaults."""
        with self._lock:
            if self.user_path.exists():
                self.user_path.unlink()
            self.reload()

    def runtime_overrides(self) -> dict[str, Any]:
        return copy.deepcopy(self._overrides)


# Backwards-friendly alias used by some modules.
Settings = ConfigManager

"""Local plugin discovery and validation for OmniTrace extractors."""

from __future__ import annotations

import importlib.util
import inspect
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.config_manager import APP_ROOT, ConfigManager, user_config_dir
from omnitrace_toolkit.core.constants import CATEGORIES
from omnitrace_toolkit.extractors.base import BaseExtractor

PLUGIN_TEMPLATE = '''"""Example OmniTrace extractor plugin.

Copy this file to plugins/my_plugin.py, rename the class and implement extract().
Only install plugins you trust: plugins are normal Python code.
"""

from __future__ import annotations

from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult


class ExampleExtractor(BaseExtractor):
    name = "example"
    display_name = "Example Extractor"
    version = "1.0.0"
    category = "document"          # image/document/spreadsheet/audio/video/archive/web/database/any
    provenance = "external"        # embedded/filesystem/computed/ocr/external/inferred
    description = "Short description of what this extractor does."
    steps = ("example",)           # workflow step names that enable this extractor
    kinds = ()                     # optional detected kinds, e.g. ("pdf", "docx")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result()
        # Use context.path (read-only), context.file_type and context.options.
        # Never fabricate findings; set result.status = "skipped" when N/A.
        result.data = {"message": "Replace with real extraction logic."}
        result.status = "skipped"
        return result


def get_extractors():
    return [ExampleExtractor]
'''


@dataclass
class PluginInfo:
    name: str
    version: str = "0.0.0"
    description: str = ""
    author: str = ""
    path: str = ""
    enabled: bool = True
    loaded: bool = False
    error: str | None = None
    extractors: list[str] = field(default_factory=list)
    builtin: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "author": self.author,
            "path": self.path,
            "enabled": self.enabled,
            "loaded": self.loaded,
            "error": self.error,
            "extractors": list(self.extractors),
            "builtin": self.builtin,
        }


class PluginManager:
    """Discovers plugins from ``plugins/`` and the per-user config directory.

    Plugins are loaded only from explicit local directories and only when
    enabled. A plugin module must expose ``get_extractors()`` returning
    ``BaseExtractor`` subclasses/instances (and optionally a ``PLUGIN`` dict).
    """

    def __init__(
        self,
        config: ConfigManager | None = None,
        directories: list[str | Path] | None = None,
        *,
        auto_load: bool = True,
    ) -> None:
        self.config = config or ConfigManager()
        if directories is None:
            raw_dirs = self.config.get("plugins.directories", ["plugins"]) or ["plugins"]
            self.directories: list[Path] = []
            for entry in raw_dirs:
                path = Path(entry)
                if not path.is_absolute():
                    path = APP_ROOT / path
                self.directories.append(path)
            self.directories.append(user_config_dir() / "plugins")
        else:
            self.directories = [Path(d).expanduser() for d in directories]
        self._plugins: dict[str, PluginInfo] = {}
        self._extractors: list[BaseExtractor] = []
        self._by_module: dict[str, str] = {}
        self._loaded = False
        if auto_load:
            self.load_all()

    @property
    def plugin_dir_enabled(self) -> bool:
        return bool(self.config.get("plugins.enabled", True))

    def _disabled(self) -> set[str]:
        return {str(x) for x in (self.config.get("plugins.disabled", []) or [])}

    def _module_name(self, path: Path, index: int) -> str:
        safe = "".join(ch if ch.isalnum() else "_" for ch in path.stem)
        return f"omnitrace_plugin_{index}_{safe}"

    def discover_paths(self) -> list[Path]:
        paths: list[Path] = []
        seen: set[Path] = set()
        for directory in self.directories:
            if not directory.exists() or not directory.is_dir():
                continue
            for path in sorted(directory.glob("*.py")):
                if path.name.startswith("_"):
                    continue
                resolved = path.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    paths.append(path)
        return paths

    def load_all(self, *, reload: bool = False) -> list[PluginInfo]:
        if self._loaded and not reload:
            return list(self._plugins.values())
        if reload:
            for module_name in list(self._by_module.values()):
                sys.modules.pop(module_name, None)
        self._plugins.clear()
        self._extractors.clear()
        self._by_module.clear()
        self._loaded = True

        if not self.plugin_dir_enabled:
            return []

        disabled = self._disabled()
        for index, path in enumerate(self.discover_paths()):
            info = self._load_one(path, index)
            if info.name in disabled:
                info.enabled = False
                info.loaded = False
                info.extractors = []
                info._instances = []  # type: ignore[attr-defined]
                self._plugins[info.name] = info
                continue
            self._plugins[info.name] = info
        self._extractors = [ext for info in self._plugins.values() if info.loaded for ext in info._instances]  # type: ignore[attr-defined]
        return list(self._plugins.values())

    def _load_one(self, path: Path, index: int) -> PluginInfo:
        module_name = self._module_name(path, index)
        info = PluginInfo(name=path.stem, path=str(path))
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                raise ImportError("Could not create module spec")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            self._by_module[module_name] = module_name
        except Exception as exc:  # noqa: BLE001 - isolated plugin failure
            sys.modules.pop(module_name, None)
            info.loaded = False
            info.error = f"{type(exc).__name__}: {exc}"
            return info

        meta = getattr(module, "PLUGIN", {}) or {}
        if isinstance(meta, dict):
            info.name = str(meta.get("name") or info.name)
            info.version = str(meta.get("version") or info.version)
            info.description = str(meta.get("description") or "")
            info.author = str(meta.get("author") or "")

        raw_extractors: list[Any] = []
        if hasattr(module, "get_extractors") and callable(module.get_extractors):
            try:
                raw_extractors = list(module.get_extractors() or [])
            except Exception as exc:  # noqa: BLE001
                info.error = f"get_extractors() failed: {type(exc).__name__}: {exc}"
                return info
        elif hasattr(module, "EXTRACTORS"):
            raw_extractors = list(getattr(module, "EXTRACTORS") or [])
        else:
            info.error = "Plugin has no get_extractors() function or EXTRACTORS list."
            return info

        instances: list[BaseExtractor] = []
        for candidate in raw_extractors:
            try:
                instance = candidate() if inspect.isclass(candidate) else candidate
            except Exception as exc:  # noqa: BLE001
                info.error = f"Extractor construction failed: {type(exc).__name__}: {exc}"
                continue
            if not isinstance(instance, BaseExtractor):
                info.error = "Plugin entry is not a BaseExtractor subclass or instance."
                continue
            if instance.category not in CATEGORIES and instance.category != "any":
                info.error = f"Invalid plugin category: {instance.category!r}"
                continue
            if not isinstance(instance.name, str) or not instance.name.strip():
                info.error = "Plugin extractor is missing a name."
                continue
            instance.engine = "plugin"  # type: ignore[attr-defined]
            instance.description = info.description or instance.description
            instances.append(instance)
        if not instances and not info.error:
            info.error = "Plugin returned no valid extractors."
            return info
        info.extractors = [inst.name for inst in instances]
        info._instances = instances  # type: ignore[attr-defined]
        info.loaded = bool(instances) and not info.error
        return info

    def list_plugins(self) -> list[dict[str, Any]]:
        if not self._loaded:
            self.load_all()
        out = []
        for info in self._plugins.values():
            payload = info.to_dict()
            payload["availability"] = {
                name: {"available": ok, "reason": reason}
                for name, (ok, reason) in (
                    (ext.name, ext.availability())
                    for ext in getattr(info, "_instances", [])
                )
            }
            out.append(payload)
        return out

    def get(self, name: str) -> dict[str, Any] | None:
        self.load_all()
        info = self._plugins.get(name)
        return info.to_dict() if info else None

    def extractors_for(self, category: str, kind: str) -> list[BaseExtractor]:
        self.load_all()
        out: list[BaseExtractor] = []
        for info in self._plugins.values():
            if not info.loaded or not info.enabled:
                continue
            for ext in getattr(info, "_instances", []):
                ext_category = getattr(ext, "category", "any")
                if ext_category not in {category, "any"}:
                    continue
                kinds = tuple(getattr(ext, "kinds", ()) or ())
                if kinds and kind not in kinds:
                    continue
                out.append(ext)
        return out

    def set_enabled(self, name: str, enabled: bool) -> bool:
        plugin = self._plugins.get(name)
        if plugin is None:
            return False
        disabled = self._disabled()
        if enabled:
            disabled.discard(name)
        else:
            disabled.add(name)
        self.config.set("plugins.disabled", sorted(disabled), persist=True)
        self.load_all(reload=True)
        return True

    def reload(self) -> list[PluginInfo]:
        return self.load_all(reload=True)

    def write_template(self, name: str = "custom_plugin.py", *, overwrite: bool = False) -> Path:
        """Write a documented plugin starter file into the local plugins dir."""
        clean = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in name)
        if not clean.endswith(".py"):
            clean += ".py"
        directory = self.directories[0]
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / clean
        if target.exists() and not overwrite:
            raise FileExistsError(f"Plugin template already exists: {target}")
        target.write_text(PLUGIN_TEMPLATE, encoding="utf-8")
        return target

"""Extractor plugin contract and shared helpers."""

from __future__ import annotations

import abc
import importlib.util
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.models import ExtractorReport, FileTypeInfo
from omnitrace_toolkit.core.utils import json_safe, truncate_text


@dataclass
class ExtractionContext:
    """Everything an extractor needs without reaching into global state."""

    path: Path
    file_type: FileTypeInfo
    options: dict[str, Any] = field(default_factory=dict)
    output_dir: Path | None = None
    prior: dict[str, "ModuleResult"] = field(default_factory=dict)
    result_dir: Path | None = None

    def option(self, key: str, default: Any = None) -> Any:
        return self.options.get(key, default)

    def prior_data(self, name: str, default: Any = None) -> Any:
        result = self.prior.get(name)
        return result.data if result is not None else default

    @property
    def max_text_chars(self) -> int:
        return int(self.option("max_text_chars", 500_000) or 500_000)

    @property
    def max_table_rows(self) -> int:
        return int(self.option("max_table_rows", 500) or 500)

    @property
    def ocr_enabled(self) -> bool:
        return bool(self.option("ocr_enabled", True))


@dataclass
class ModuleResult:
    """Internal extractor result prior to conversion to ``ExtractorReport``."""

    name: str
    data: dict[str, Any] = field(default_factory=dict)
    text: str = ""
    tables: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    provenance: str = "embedded"
    status: str = "ok"
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    version: str = "1.0.0"
    description: str = ""
    engine: str = "builtin"
    duration_ms: float = 0.0

    def warn(self, message: str) -> None:
        if message and message not in self.warnings:
            self.warnings.append(message)

    def fail(self, message: str) -> None:
        if message and message not in self.errors:
            self.errors.append(message)

    def finalize(self, duration_ms: float) -> ExtractorReport:
        status = self.status
        if self.errors and status == "ok":
            status = "error" if not self.data and not self.text and not self.metadata else "partial"
        elif self.warnings and status == "ok":
            status = "partial"
        return ExtractorReport(
            name=self.name,
            version=self.version,
            status=status,  # type: ignore[arg-type]
            provenance=self.provenance,  # type: ignore[arg-type]
            duration_ms=round(duration_ms, 3),
            data=json_safe(self.data),
            text=truncate_text(self.text or "", 2_000_000),
            tables=json_safe(self.tables),
            links=json_safe(self.links),
            metadata=json_safe(self.metadata),
            warnings=list(self.warnings),
            errors=list(self.errors),
            engine=self.engine,
            description=self.description,
        )


class DependencyUnavailable(RuntimeError):
    """Raised when an optional Python module or binary is missing."""

    def __init__(self, dependency: str, feature: str = "") -> None:
        self.dependency = dependency
        self.feature = feature
        suffix = f" for {feature}" if feature else ""
        super().__init__(
            f"Optional dependency '{dependency}' is required{suffix} but is not installed or not on PATH."
        )


class BaseExtractor(abc.ABC):
    """Base class for every built-in and third-party extractor."""

    name: str = "base"
    display_name: str = "Base Extractor"
    version: str = "1.0.0"
    category: str = "unknown"
    provenance: str = "embedded"
    description: str = ""
    steps: tuple[str, ...] = ()
    required_modules: tuple[str, ...] = ()
    required_binaries: tuple[str, ...] = ()

    # -- availability -------------------------------------------------
    def availability(self) -> tuple[bool, str]:
        """Return (available, reason) without raising."""
        missing_modules = [
            module for module in self.required_modules if importlib.util.find_spec(module) is None
        ]
        if missing_modules:
            return False, f"Missing Python package(s): {', '.join(missing_modules)}"
        missing_bins = [binary for binary in self.required_binaries if shutil.which(binary) is None]
        if missing_bins:
            return False, f"Missing executable(s) on PATH: {', '.join(missing_bins)}"
        return True, "ready"

    # -- execution ----------------------------------------------------
    def run(self, context: ExtractionContext) -> ModuleResult:
        """Run the extractor with timing, availability checks and error isolation."""
        available, reason = self.availability()
        if not available:
            return ModuleResult(
                name=self.name,
                provenance=self.provenance,  # type: ignore[arg-type]
                status="unavailable",
                errors=[reason],
                version=self.version,
                description=self.description,
            )
        started = time.perf_counter()
        try:
            result = self.extract(context)
            if not isinstance(result, ModuleResult):
                raise TypeError(f"{self.name}.extract() must return ModuleResult")
        except DependencyUnavailable as exc:
            result = ModuleResult(
                name=self.name,
                provenance=self.provenance,  # type: ignore[arg-type]
                status="unavailable",
                errors=[str(exc)],
                version=self.version,
                description=self.description,
            )
        except Exception as exc:  # noqa: BLE001 - isolation is intentional
            result = ModuleResult(
                name=self.name,
                provenance=self.provenance,  # type: ignore[arg-type]
                status="error",
                errors=[f"{type(exc).__name__}: {exc}"],
                version=self.version,
                description=self.description,
            )
        result.name = self.name
        result.version = self.version
        result.description = self.description or result.description
        result.duration_ms = (time.perf_counter() - started) * 1000
        return result

    @abc.abstractmethod
    def extract(self, context: ExtractionContext) -> ModuleResult:
        """Perform extraction. Raise on fatal failure."""
        raise NotImplementedError

    # -- convenience --------------------------------------------------
    def _result(self, **kwargs: Any) -> ModuleResult:
        return ModuleResult(
            name=self.name,
            provenance=kwargs.pop("provenance", self.provenance),
            version=self.version,
            description=self.description,
            **kwargs,
        )

    def info(self) -> dict[str, Any]:
        available, reason = self.availability()
        return {
            "name": self.name,
            "display_name": self.display_name,
            "version": self.version,
            "category": self.category,
            "provenance": self.provenance,
            "description": self.description,
            "steps": list(self.steps),
            "available": available,
            "availability": reason,
            "required_modules": list(self.required_modules),
            "required_binaries": list(self.required_binaries),
        }


def step_matches(selected_steps: list[str] | tuple[str, ...] | None, steps: tuple[str, ...]) -> bool:
    """True when an extractor should run given a workflow step filter.

    ``None`` or an empty list means "run everything". A ``*`` entry on either
    side is a wildcard (used by full workflows and always-on plugins).
    """
    if not selected_steps:
        return True
    normalized = {str(s).strip().lower() for s in selected_steps}
    if "*" in normalized:
        return True
    if not steps:
        return True
    extractor_steps = {str(step).lower() for step in steps}
    if "*" in extractor_steps:
        return True
    return bool(extractor_steps & normalized)

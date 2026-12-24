"""Public Python API for the OmniTrace Toolkit package.

These convenience functions wrap the central engine so the library can be used
without touching the CLI or interactive UI:

    import omnitrace_toolkit as ot

    result = ot.analyze("photo.jpg")
    print(result.metadata["camera_model"])
    ot.generate_report(result, "reports", ("json", "html"))

All operations are local and read-only unless an explicit output path is given.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Sequence

from omnitrace_toolkit.core.config_manager import ConfigManager
from omnitrace_toolkit.core.engine import OmniTraceEngine
from omnitrace_toolkit.core.file_detector import detect_file as _detect_file
from omnitrace_toolkit.core.models import BatchSummary, ExtractionResult, FileTypeInfo, WorkflowRun
from omnitrace_toolkit.core.theme_manager import ThemeManager
from omnitrace_toolkit.core.workflow import WorkflowManager, WorkflowRunner
from omnitrace_toolkit.extractors.archives.common import safe_extract
from omnitrace_toolkit.reports.generator import generate_reports
from omnitrace_toolkit.tools.batch_processor import BatchProcessor
from omnitrace_toolkit.tools.duplicate_detector import find_duplicates as _find_duplicates
from omnitrace_toolkit.tools.file_hash import compute_hash_dict, normalize_algorithms, verify_hash
from omnitrace_toolkit.tools.location_parser import parse_location
from omnitrace_toolkit.tools.metadata_comparator import compare_results
from omnitrace_toolkit.tools.timestamp_analyzer import analyze_timestamps

__all__ = [
    "OmniTrace",
    "analyze",
    "scan",
    "extract_metadata",
    "detect_file_type",
    "hash_file",
    "verify_file",
    "compare_files",
    "generate_report",
    "batch_analyze",
    "run_workflow",
    "analyze_url",
    "extract_archive",
    "find_duplicates",
    "analyze_timestamps",
    "parse_location",
    "list_workflows",
    "list_themes",
]


def analyze(
    path: str | Path,
    *,
    workflow: str | None = None,
    options: dict[str, Any] | None = None,
    extra_extractors: list[str] | None = None,
    config: ConfigManager | None = None,
    progress: Any | None = None,
) -> ExtractionResult:
    """Analyse one local file and return a unified :class:`ExtractionResult`.

    Args:
        path: File to analyse. It is opened read-only and never modified.
        workflow: Optional built-in or custom workflow name.
        options: Runtime option overrides (e.g. ``{"ocr_enabled": False}``).
        extra_extractors: Optional extractor/step names to request explicitly.
        config: Optional :class:`ConfigManager` for layered configuration.
        progress: Optional callback ``(event, detail)`` for UI integrations.

    Example:
        >>> result = analyze("photo.jpg", options={"ocr_enabled": False})
        >>> result.metadata["camera_model"]
    """
    return OmniTraceEngine(config or ConfigManager()).analyze(
        path,
        workflow=workflow,
        options=options,
        extra_extractors=extra_extractors,
        progress=progress,
    )


#: ``scan`` is an alias for :func:`analyze` for users coming from the CLI.
scan = analyze


def extract_metadata(
    path: str | Path,
    *,
    ocr: bool = False,
    workflow: str | None = None,
    options: dict[str, Any] | None = None,
    config: ConfigManager | None = None,
) -> dict[str, Any]:
    """Return only the normalized metadata dictionary for a file.

    Uses the cross-format ``forensic_triage`` workflow by default (embedded
    metadata, hashes and timestamps; OCR disabled unless ``ocr=True``).
    """
    merged: dict[str, Any] = {"ocr_enabled": ocr}
    merged.update(options or {})
    result = analyze(path, workflow=workflow or "forensic_triage", options=merged, config=config)
    return dict(result.metadata)


def detect_file_type(path: str | Path) -> FileTypeInfo:
    """Detect a file's real type from magic bytes/container structure."""
    return _detect_file(path)


def hash_file(
    path: str | Path,
    algorithms: Sequence[str] | None = None,
    *,
    config: ConfigManager | None = None,
) -> dict[str, str]:
    """Compute streaming integrity hashes and return ``{algorithm: digest}``."""
    if algorithms is None:
        cfg = config or ConfigManager()
        algorithms = cfg.get("extraction.hash_algorithms", ["sha256", "sha1", "md5"])
    return compute_hash_dict(path, normalize_algorithms(algorithms))


def verify_file(path: str | Path, expected: str, *, algorithm: str | None = None) -> dict[str, Any]:
    """Verify a file's digest in constant time against an expected hex digest."""
    return verify_hash(path, expected, algorithm=algorithm)


def compare_files(
    path_a: str | Path,
    path_b: str | Path,
    *,
    options: dict[str, Any] | None = None,
    config: ConfigManager | None = None,
    include_results: bool = False,
) -> dict[str, Any]:
    """Compare two files field-by-field (metadata, GPS, timestamps, hashes, text, OCR).

    Set ``include_results=True`` to include the complete left/right extraction
    results in the returned dictionary.
    """
    engine = OmniTraceEngine(config or ConfigManager())
    left = engine.analyze(path_a, options=options)
    right = engine.analyze(path_b, options=options)
    comparison = compare_results(left, right)
    if include_results:
        comparison["left_result"] = left.to_dict()
        comparison["right_result"] = right.to_dict()
    return comparison


def _normalize_formats(formats: str | Iterable[str]) -> list[str]:
    if isinstance(formats, str):
        tokens = [part.strip().lower() for part in formats.replace(" ", ",").split(",") if part.strip()]
    else:
        tokens = [str(part).strip().lower() for part in formats if str(part).strip()]
    if "all" in tokens:
        tokens = ["json", "csv", "txt", "html"]
    return tokens or ["json"]


def generate_report(
    results: ExtractionResult | Iterable[ExtractionResult],
    output_dir: str | Path = "reports_output",
    formats: str | Iterable[str] = ("json",),
) -> list[Path]:
    """Write JSON/CSV/TXT/HTML reports for one or more results.

    Existing files are never overwritten; a numeric suffix is appended instead.
    """
    return generate_reports(results, Path(output_dir).expanduser(), _normalize_formats(formats))


def batch_analyze(
    inputs: str | Path | Iterable[str | Path],
    *,
    options: dict[str, Any] | None = None,
    recursive: bool = True,
    include_hidden: bool = False,
    expand_archives: bool = False,
    max_workers: int = 1,
    extensions: Iterable[str] | None = None,
    exclude_globs: Iterable[str] | None = None,
    workflow: str | None = None,
    extra_extractors: list[str] | None = None,
    config: ConfigManager | None = None,
    progress: Any | None = None,
) -> BatchSummary:
    """Analyse files/directories with type routing and per-file error isolation."""
    if isinstance(inputs, (str, Path)):
        paths: list[str | Path] = [inputs]
    else:
        paths = list(inputs)
    return BatchProcessor(config or ConfigManager()).process(
        paths,
        options=options,
        recursive=recursive,
        include_hidden=include_hidden,
        expand_archives=expand_archives,
        max_workers=max_workers,
        extensions=extensions,
        exclude_globs=exclude_globs,
        workflow=workflow,
        extra_extractors=extra_extractors,
        progress=progress,
    )


def run_workflow(
    name: str,
    path: str | Path,
    *,
    output_dir: str | Path = "reports_output",
    formats: str | Iterable[str] | None = None,
    options: dict[str, Any] | None = None,
    config: ConfigManager | None = None,
    generate_report: bool = True,
    progress: Any | None = None,
) -> WorkflowRun:
    """Run a built-in or custom workflow against one file and write reports."""
    cfg = config or ConfigManager()
    report_formats = _normalize_formats(formats) if formats is not None else None
    return WorkflowRunner(cfg).run(
        name,
        path,
        options=options,
        output_dir=output_dir,
        report_formats=report_formats,
        generate_report=generate_report,
        progress=progress,
    )


def analyze_url(
    url: str,
    *,
    options: dict[str, Any] | None = None,
    workflow: str | None = None,
    config: ConfigManager | None = None,
    progress: Any | None = None,
) -> ExtractionResult:
    """Explicitly fetch an authorized public URL and analyse the response locally."""
    return OmniTraceEngine(config or ConfigManager()).analyze_url(
        url, options=options, workflow=workflow, progress=progress
    )


def extract_archive(
    archive: str | Path,
    output_dir: str | Path,
    *,
    options: dict[str, Any] | None = None,
    config: ConfigManager | None = None,
) -> dict[str, Any]:
    """Safely extract a ZIP/TAR/RAR archive into a new/empty directory."""
    cfg = config or ConfigManager()
    detected = _detect_file(archive)
    if detected.kind not in {"zip", "tar", "rar"}:
        raise ValueError(f"Safe extraction supports ZIP, TAR and RAR; detected {detected.kind!r}.")
    engine = OmniTraceEngine(cfg)
    return safe_extract(archive, detected.kind, output_dir, engine._build_options(options))


def find_duplicates(
    inputs: str | Path | Iterable[str | Path],
    **kwargs: Any,
) -> dict[str, Any]:
    """Find exact duplicates (SHA-256) and perceptually similar images (dHash)."""
    if isinstance(inputs, (str, Path)):
        paths: list[str | Path] = [inputs]
    else:
        paths = list(inputs)
    return _find_duplicates(paths, **kwargs)


def list_workflows(config: ConfigManager | None = None) -> list[dict[str, Any]]:
    """Return built-in and custom workflow definitions."""
    return WorkflowManager(config or ConfigManager()).list_workflows()


def list_themes(config: ConfigManager | None = None) -> list[dict[str, Any]]:
    """Return available built-in and user themes."""
    manager = ThemeManager(config or ConfigManager())
    return [theme.to_dict() for theme in manager.list_themes()]


class OmniTrace:
    """Reusable engine facade for library users.

    Example:
        >>> from omnitrace_toolkit import OmniTrace
        >>> ot = OmniTrace()
        >>> result = ot.analyze("document.pdf", options={"ocr_enabled": False})
        >>> files = ot.generate_report(result, "reports", "json,html")
    """

    def __init__(self, config: ConfigManager | None = None) -> None:
        self.config = config or ConfigManager()
        self.engine = OmniTraceEngine(self.config)

    def analyze(self, path: str | Path, **kwargs: Any) -> ExtractionResult:
        return self.engine.analyze(path, **kwargs)

    def extract_metadata(self, path: str | Path, **kwargs: Any) -> dict[str, Any]:
        return extract_metadata(path, config=self.config, **kwargs)

    def analyze_url(self, url: str, **kwargs: Any) -> ExtractionResult:
        return self.engine.analyze_url(url, **kwargs)

    def batch(self, inputs: str | Path | Iterable[str | Path], **kwargs: Any) -> BatchSummary:
        return batch_analyze(inputs, config=self.config, **kwargs)

    def hash(self, path: str | Path, algorithms: Sequence[str] | None = None) -> dict[str, str]:
        return hash_file(path, algorithms, config=self.config)

    def verify(self, path: str | Path, expected: str, *, algorithm: str | None = None) -> dict[str, Any]:
        return verify_file(path, expected, algorithm=algorithm)

    def compare(self, path_a: str | Path, path_b: str | Path, **kwargs: Any) -> dict[str, Any]:
        return compare_files(path_a, path_b, config=self.config, **kwargs)

    def generate_report(
        self,
        results: ExtractionResult | Iterable[ExtractionResult],
        output_dir: str | Path = "reports_output",
        formats: str | Iterable[str] = ("json",),
    ) -> list[Path]:
        return generate_report(results, output_dir, formats)

    def workflow(self, name: str, path: str | Path, **kwargs: Any) -> WorkflowRun:
        return run_workflow(name, path, config=self.config, **kwargs)

    def extract_archive(self, archive: str | Path, output_dir: str | Path, **kwargs: Any) -> dict[str, Any]:
        return extract_archive(archive, output_dir, config=self.config, **kwargs)

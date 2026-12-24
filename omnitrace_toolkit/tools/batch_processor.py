"""Batch processing with type routing, archive expansion, progress and error isolation."""

from __future__ import annotations

import fnmatch
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Iterable

from omnitrace_toolkit.core.config_manager import ConfigManager
from omnitrace_toolkit.core.engine import OmniTraceEngine
from omnitrace_toolkit.core.file_detector import detect_file
from omnitrace_toolkit.core.models import BatchItem, BatchSummary
from omnitrace_toolkit.core.utils import local_now_iso, utc_now_iso
from omnitrace_toolkit.extractors.archives.common import safe_extract

ProgressCallback = Callable[[str, int, int, str], None] | None
EXTRACTABLE_ARCHIVE_KINDS = {"zip", "tar", "rar"}


def collect_files(
    inputs: Iterable[str | Path],
    *,
    recursive: bool = True,
    include_hidden: bool = False,
    follow_symlinks: bool = False,
    extensions: Iterable[str] | None = None,
    exclude_globs: Iterable[str] | None = None,
) -> tuple[list[Path], list[str]]:
    """Expand files/directories into a sorted, deduplicated file list."""
    normalized_ext = None
    if extensions:
        normalized_ext = {("." + str(e).strip().lower().lstrip(".")) for e in extensions if str(e).strip()}
    excludes = [str(g) for g in (exclude_globs or []) if str(g).strip()]
    files: list[Path] = []
    errors: list[str] = []
    seen: set[Path] = set()

    def excluded(path: Path, root: Path | None = None) -> bool:
        if not excludes:
            return False
        text = str(path)
        rel = str(path.relative_to(root)) if root and path.is_relative_to(root) else path.name
        return any(fnmatch.fnmatch(text, pattern) or fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(path.name, pattern) for pattern in excludes)

    def add(path: Path) -> None:
        try:
            if path.is_symlink() and not follow_symlinks:
                # A symlink to a regular file is accepted only when explicitly requested;
                # otherwise skip to avoid unexpected traversal.
                if not path.exists():
                    errors.append(f"Broken symlink skipped: {path}")
                return
            if not path.is_file():
                return
            resolved = path.resolve()
        except OSError as exc:
            errors.append(f"Cannot access {path}: {exc}")
            return
        if resolved in seen:
            return
        if normalized_ext is not None and path.suffix.lower() not in normalized_ext:
            # Compound archive suffixes such as .tar.gz are checked via the final suffix.
            return
        seen.add(resolved)
        files.append(path)

    for raw in inputs:
        path = Path(raw).expanduser()
        if not path.exists():
            errors.append(f"Path not found: {raw}")
            continue
        if path.is_file():
            if not excluded(path):
                add(path)
            continue
        if path.is_dir():
            if path.is_symlink() and not follow_symlinks:
                errors.append(f"Symlinked directory skipped: {raw}")
                continue
            if recursive:
                for current_root, dirnames, filenames in os.walk(path, followlinks=follow_symlinks):
                    current = Path(current_root)
                    if not include_hidden:
                        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                    dirnames.sort()
                    for filename in sorted(filenames):
                        if not include_hidden and filename.startswith("."):
                            continue
                        candidate = current / filename
                        if not excluded(candidate, path):
                            add(candidate)
            else:
                for candidate in sorted(path.iterdir()):
                    if not include_hidden and candidate.name.startswith("."):
                        continue
                    if candidate.is_file() and not excluded(candidate, path):
                        add(candidate)
            continue
        errors.append(f"Unsupported input (not a file or directory): {raw}")
    return sorted(files, key=lambda p: str(p).lower()), errors


class BatchProcessor:
    """Processes many files through the central engine without letting one failure stop the batch."""

    def __init__(self, config: ConfigManager | None = None, engine: OmniTraceEngine | None = None) -> None:
        self.config = config or ConfigManager()
        self.engine = engine or OmniTraceEngine(self.config)

    def process(
        self,
        inputs: Iterable[str | Path],
        *,
        options: dict[str, Any] | None = None,
        recursive: bool | None = None,
        include_hidden: bool = False,
        expand_archives: bool | None = None,
        max_workers: int | None = None,
        extensions: Iterable[str] | None = None,
        exclude_globs: Iterable[str] | None = None,
        workflow: Any | None = None,
        extra_extractors: list[str] | None = None,
        progress: ProgressCallback = None,
    ) -> BatchSummary:
        started_at = local_now_iso()
        started = time.perf_counter()
        recursive = bool(self.config.get("batch.recursive", True)) if recursive is None else recursive
        expand_archives = bool(self.config.get("batch.expand_archives", False)) if expand_archives is None else expand_archives
        workers = int(max_workers if max_workers is not None else self.config.get("batch.max_workers", 1) or 1)
        workers = max(1, min(workers, 16))
        files, collect_errors = collect_files(
            inputs,
            recursive=recursive,
            include_hidden=include_hidden,
            extensions=extensions,
            exclude_globs=exclude_globs,
        )

        items: list[BatchItem] = []
        error_messages: list[str] = list(collect_errors)
        temp_context = tempfile.TemporaryDirectory(prefix="omnitrace_batch_") if expand_archives else None
        jobs: list[dict[str, Any]] = []

        # Prepare jobs. Archives are inspected as archives and, when requested,
        # safely expanded into a temporary directory for member analysis.
        for path in files:
            jobs.append({"path": path, "display_path": str(path), "archive": None, "member": None})
            if not expand_archives or temp_context is None:
                continue
            try:
                info = detect_file(path)
            except Exception as exc:  # noqa: BLE001
                error_messages.append(f"{path}: detection failed before archive expansion: {exc}")
                continue
            if info.category != "archive" or info.kind not in EXTRACTABLE_ARCHIVE_KINDS:
                continue
            extract_root = Path(temp_context.name) / f"archive_{len(jobs):05d}"
            try:
                extraction = safe_extract(path, info.kind, extract_root, self.engine._build_options(options))
            except Exception as exc:  # noqa: BLE001
                error_messages.append(f"{path}: archive expansion skipped ({type(exc).__name__}: {exc})")
                continue
            for extracted in extraction.get("extracted", []):
                member_path = Path(extracted["output_path"])
                display = f"{path}::{extracted['path']}"
                jobs.append({"path": member_path, "display_path": display, "archive": str(path), "member": extracted["path"]})
            for skipped in extraction.get("skipped", []):
                error_messages.append(f"{path}: member not expanded ({skipped.get('path')}): {skipped.get('reason')}")

        total = len(jobs)
        if progress:
            progress("batch_start", 0, total, f"{total} file(s) queued")

        def run_job(job: dict[str, Any]) -> BatchItem:
            path: Path = job["path"]
            display_path: str = job["display_path"]
            job_started = time.perf_counter()
            try:
                if not path.exists():
                    raise FileNotFoundError(f"File disappeared before processing: {path}")
                result = self.engine.analyze(
                    path,
                    options=options,
                    workflow=workflow,
                    extra_extractors=extra_extractors,
                )
                if display_path != str(path):
                    result.artifact.path = display_path
                    result.artifact.name = Path(job["member"]).name
                    result.artifact.filesystem = {
                        "source": "archive_member",
                        "archive": job["archive"],
                        "member": job["member"],
                        "note": "Extracted to a temporary directory for analysis; original archive was not modified.",
                    }
                    result.engine["archive_container"] = job["archive"]
                    result.engine["archive_member"] = job["member"]
                if not result.success:
                    # The engine isolated extractor errors; surface the file as a
                    # failed batch item while retaining any partial facts.
                    return BatchItem(
                        path=display_path,
                        status="error",
                        success=False,
                        duration_ms=round((time.perf_counter() - job_started) * 1000, 3),
                        error="; ".join(result.errors) or "Analysis reported errors",
                        warnings=len(result.warnings),
                        file_type=result.file_type.kind,
                        category=result.file_type.category,
                        size_bytes=result.artifact.size_bytes,
                        result=result,
                    )
                return BatchItem(
                    path=display_path,
                    status="ok",
                    success=True,
                    duration_ms=round((time.perf_counter() - job_started) * 1000, 3),
                    warnings=len(result.warnings),
                    file_type=result.file_type.kind,
                    category=result.file_type.category,
                    size_bytes=result.artifact.size_bytes,
                    result=result,
                )
            except Exception as exc:  # noqa: BLE001 - isolation is the point
                message = f"{type(exc).__name__}: {exc}"
                return BatchItem(
                    path=display_path,
                    status="error",
                    success=False,
                    duration_ms=round((time.perf_counter() - job_started) * 1000, 3),
                    error=message,
                )

        completed = 0
        if workers == 1 or total <= 1:
            for job in jobs:
                item = run_job(job)
                items.append(item)
                completed += 1
                if progress:
                    progress("item_done", completed, total, f"{item.path} [{item.status}]")
        else:
            with ThreadPoolExecutor(max_workers=workers) as executor:
                future_map = {executor.submit(run_job, job): job for job in jobs}
                for future in as_completed(future_map):
                    job = future_map[future]
                    try:
                        item = future.result()
                    except Exception as exc:  # noqa: BLE001
                        item = BatchItem(path=job["display_path"], status="error", success=False, error=f"{type(exc).__name__}: {exc}")
                    items.append(item)
                    completed += 1
                    if progress:
                        progress("item_done", completed, total, f"{item.path} [{item.status}]")
            # Restore deterministic input order.
            order = {job["display_path"]: idx for idx, job in enumerate(jobs)}
            items.sort(key=lambda it: order.get(it.path, 10**9))

        if temp_context is not None:
            temp_context.cleanup()

        succeeded = sum(1 for item in items if item.status == "ok" and item.success)
        failed = sum(1 for item in items if item.status == "error")
        skipped = sum(1 for item in items if item.status == "skipped")
        for item in items:
            if item.status == "error" and item.error:
                error_messages.append(f"{item.path}: {item.error}")
        total_warnings = sum(item.warnings for item in items)
        summary = BatchSummary(
            started_at=started_at,
            finished_at=local_now_iso(),
            duration_ms=round((time.perf_counter() - started) * 1000, 3),
            total=total,
            succeeded=succeeded,
            failed=failed,
            skipped=skipped,
            errors=error_messages,
            items=items,
            total_warnings=total_warnings,
        )
        if progress:
            progress("batch_done", total, total, f"{succeeded} succeeded, {failed} failed")
        return summary

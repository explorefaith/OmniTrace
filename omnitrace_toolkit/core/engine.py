"""Central OmniTrace extraction engine: detect -> route -> extract -> unify."""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from omnitrace_toolkit.core.config_manager import ConfigManager
from omnitrace_toolkit.core.constants import VERSION
from omnitrace_toolkit.core.dispatcher import Dispatcher
from omnitrace_toolkit.core.file_detector import detect_file
from omnitrace_toolkit.core.logger import get_logger
from omnitrace_toolkit.core.metadata_manager import MetadataManager
from omnitrace_toolkit.core.models import ArtifactInfo, ExtractionResult, ExtractorReport, FileTypeInfo
from omnitrace_toolkit.core.plugin_manager import PluginManager
from omnitrace_toolkit.core.utils import json_safe, utc_now_iso
from omnitrace_toolkit.extractors.base import ExtractionContext, ModuleResult, step_matches
from omnitrace_toolkit.tools.file_hash import compute_hashes, normalize_algorithms
from omnitrace_toolkit.tools.timestamp_analyzer import analyze_timestamps

ProgressCallback = Callable[[str, str], None] | None

HASH_STEPS = {"hash", "hashes", "file_hash", "integrity"}
TIMESTAMP_STEPS = {"timestamp", "timestamps", "timeline", "time"}
ENGINE_ONLY_STEPS = {"report", "reports", "json_report", "csv_report", "html_report", "text_report", "txt_report", "metadata"}
SECRET_OPTION_KEYS = ("password", "secret", "token", "api_key", "apikey", "authorization", "credential")


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


class OmniTraceEngine:
    """Coordinates detection, extractors, hashing, timestamps and result assembly."""

    def __init__(
        self,
        config: ConfigManager | None = None,
        plugin_manager: PluginManager | None = None,
        dispatcher: Dispatcher | None = None,
    ) -> None:
        self.config = config or ConfigManager()
        self.plugin_manager = plugin_manager or PluginManager(self.config)
        self.dispatcher = dispatcher or Dispatcher(self.config, self.plugin_manager)
        self.metadata_manager = MetadataManager()
        self.logger = get_logger("engine")

    # ------------------------------------------------------------------
    # Options
    # ------------------------------------------------------------------
    def _build_options(self, runtime: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = self.config.data
        ext = cfg.get("extraction", {}) or {}
        ocr = cfg.get("ocr", {}) or {}
        trans = cfg.get("transcription", {}) or {}
        ff = cfg.get("ffmpeg", {}) or {}
        archive = cfg.get("archive", {}) or {}
        web = cfg.get("web", {}) or {}
        batch = cfg.get("batch", {}) or {}
        location = cfg.get("location", {}) or {}
        options: dict[str, Any] = {
            # extraction
            "max_file_size_mb": ext.get("max_file_size_mb", 512),
            "max_text_chars": ext.get("max_text_chars", 500_000),
            "max_table_rows": ext.get("max_table_rows", 500),
            "max_links": ext.get("max_links", 2000),
            "ocr_enabled": ext.get("ocr_enabled", True),
            "ocr_min_confidence": ext.get("ocr_min_confidence", 35),
            "image_ocr_max_dimension": ext.get("image_ocr_max_dimension", 2600),
            "pdf_ocr_max_pages": ext.get("pdf_ocr_max_pages", 8),
            "hash_algorithms": ext.get("hash_algorithms", ["sha256", "sha1", "md5"]),
            # ocr
            "ocr_engine": ocr.get("engine", "auto"),
            "ocr_tesseract_cmd": ocr.get("tesseract_cmd", ""),
            "tesseract_cmd": ocr.get("tesseract_cmd", ""),
            "ocr_language": ocr.get("language", "eng"),
            "ocr_psm": ocr.get("psm", 6),
            "ocr_timeout_seconds": ocr.get("timeout_seconds", 120),
            # transcription
            "transcription_engine": trans.get("engine", "auto"),
            "transcription_model": trans.get("model", "base"),
            "transcription_language": trans.get("language", ""),
            "transcription_timeout_seconds": trans.get("timeout_seconds", 1800),
            "transcribe_enabled": False,
            # ffmpeg
            "ffmpeg_cmd": ff.get("ffmpeg_cmd", ""),
            "ffprobe_cmd": ff.get("ffprobe_cmd", ""),
            "frame_max_count": ff.get("frame_max_count", 12),
            "frame_default_time": ff.get("frame_default_time", 0.0),
            "subtitle_max_cues": ff.get("subtitle_max_cues", 2000),
            "extract_frames": False,
            # archive
            "archive_max_entries": archive.get("max_entries", 10000),
            "archive_max_total_uncompressed_mb": archive.get("max_total_uncompressed_mb", 512),
            "archive_max_compression_ratio": archive.get("max_compression_ratio", 100),
            "archive_max_extract_depth": archive.get("max_extract_depth", 2),
            "archive_allow_symlinks": archive.get("allow_symlinks", False),
            # web
            "web_timeout_seconds": web.get("timeout_seconds", 15),
            "web_max_response_mb": web.get("max_response_mb", 5),
            "web_max_redirects": web.get("max_redirects", 5),
            "web_user_agent": web.get("user_agent", "OmniTrace/1.0 (+local forensic metadata toolkit)"),
            "web_requests_per_minute": web.get("requests_per_minute", 30),
            "web_allow_private_addresses": web.get("allow_private_addresses", False),
            # misc
            "map_provider": location.get("map_provider", "openstreetmap"),
            "expand_archives": batch.get("expand_archives", False),
            "batch_max_workers": batch.get("max_workers", 1),
            "recursive": batch.get("recursive", True),
        }
        # Flatten section-prefixed keys for extractors that expect them.
        for section, values in cfg.items():
            if isinstance(values, dict):
                for key, value in values.items():
                    options.setdefault(f"{section}_{key}", value)
        options.update(runtime or {})
        # Keep aliases in sync after runtime overrides.
        if runtime and "ocr_tesseract_cmd" in runtime and "tesseract_cmd" not in runtime:
            options["tesseract_cmd"] = runtime["ocr_tesseract_cmd"]
        if runtime and "tesseract_cmd" in runtime:
            options["ocr_tesseract_cmd"] = runtime["tesseract_cmd"]
        return options

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------
    def analyze(
        self,
        path: str | Path,
        *,
        options: dict[str, Any] | None = None,
        workflow: Any | None = None,
        progress: ProgressCallback = None,
        extra_extractors: list[str] | None = None,
    ) -> ExtractionResult:
        """Run the full analysis pipeline for one local file."""
        started = time.perf_counter()
        target = Path(path).expanduser()
        if not target.exists():
            raise FileNotFoundError(f"File not found: {target}")
        if not target.is_file():
            raise IsADirectoryError(f"Not a regular file: {target}")
        opts = self._build_options(options)

        size_limit_mb = float(opts.get("max_file_size_mb", 512) or 512)
        file_size = target.stat().st_size
        if size_limit_mb > 0 and file_size > size_limit_mb * 1024 * 1024:
            raise ValueError(
                f"File is {file_size / (1024 * 1024):.1f} MiB, exceeding max_file_size_mb={size_limit_mb:g}."
            )

        # Resolve workflow before detection gives category validation.
        workflow_obj = None
        selected_steps: list[str] | None = None
        extra_steps: set[str] = set()
        if workflow is not None:
            from omnitrace_toolkit.core.workflow import Workflow, WorkflowManager

            if isinstance(workflow, Workflow):
                workflow_obj = workflow
            else:
                workflow_obj = WorkflowManager(self.config).get(str(workflow))
            selected_steps = workflow_obj.normalized_steps()
            if selected_steps and "*" in selected_steps:
                selected_steps = None
            else:
                extra_steps = set(selected_steps or [])
        runtime_extra = {str(e).strip().lower() for e in (extra_extractors or [])}
        if (extra_steps | runtime_extra) & {"transcribe", "transcription", "speech", "audio_transcription"}:
            opts["transcribe_enabled"] = True
        if (extra_steps | runtime_extra) & {"frames", "frame_extraction", "thumbnails"}:
            opts["extract_frames"] = True
        if options:
            # Explicit runtime values win for the feature switches.
            if "transcribe_enabled" in options:
                opts["transcribe_enabled"] = _truthy(options["transcribe_enabled"])
            if "extract_frames" in options:
                opts["extract_frames"] = _truthy(options["extract_frames"])

        if progress:
            progress("detect", str(target))
        file_type = detect_file(target)
        if workflow_obj is not None and workflow_obj.categories and "*" not in workflow_obj.categories:
            if file_type.category not in workflow_obj.categories:
                raise ValueError(
                    f"Workflow '{workflow_obj.name}' targets {', '.join(workflow_obj.categories)}; "
                    f"detected '{file_type.category}' ({file_type.description}) for {target.name}."
                )

        artifact = self._artifact_info(target, file_type)
        decision = self.dispatcher.route(
            file_type,
            runtime_options=opts,
            requested_steps=selected_steps,
            extra_extractors=extra_extractors,
        )
        warnings: list[str] = list(decision.notes)
        errors: list[str] = []

        if not decision.extractors:
            if file_type.category == "unknown":
                warnings.append("Unsupported or unknown file type: only integrity hashes and filesystem timestamps were collected.")
        if progress:
            progress("route", f"{file_type.description} -> {', '.join(decision.names()) or 'no extractors'}")

        # Select extractors by workflow steps.
        active_extractors = [
            extractor
            for extractor in decision.extractors
            if step_matches(selected_steps, extractor.steps)
        ]
        output_dir = opts.get("output_dir")
        context = ExtractionContext(
            path=target.resolve(),
            file_type=file_type,
            options=opts,
            output_dir=Path(output_dir).expanduser() if output_dir else None,
            result_dir=Path(output_dir).expanduser() if output_dir else None,
        )
        module_results: dict[str, ModuleResult] = {}
        reports: list[ExtractorReport] = []
        step_status: dict[str, str] = {}
        step_extractors: dict[str, list[str]] = {}
        total = len(active_extractors)
        for index, extractor in enumerate(active_extractors, start=1):
            if progress:
                progress("extractor", f"({index}/{total}) {extractor.display_name or extractor.name}")
            self.logger.info("running extractor %s on %s", extractor.name, target.name)
            module_result = extractor.run(context)
            module_results[extractor.name] = module_result
            context.prior[extractor.name] = module_result
            report = module_result.finalize(module_result.duration_ms)
            reports.append(report)
            for step in extractor.steps:
                if step == "*":
                    continue
                step_extractors.setdefault(step, [])
                if extractor.name not in step_extractors[step]:
                    step_extractors[step].append(extractor.name)
                if step not in step_status or step_status[step] in {"skipped", "unavailable"}:
                    step_status[step] = report.status
            if progress:
                progress("extractor_done", f"{extractor.name}: {report.status}")

        metadata_bundle = self.metadata_manager.build(
            reports,
            artifact,
            file_type,
            {},
            ocr_enabled=bool(opts.get("ocr_enabled", True)),
        )

        # Hashing stage.
        hashes: dict[str, str] = {}
        skip_hash = _truthy(opts.get("skip_hash", False))
        run_hash = not skip_hash and (selected_steps is None or bool(set(selected_steps) & HASH_STEPS))
        if run_hash:
            if progress:
                progress("hash", "Computing integrity hashes")
            try:
                algorithms = normalize_algorithms(opts.get("hash_algorithms"))
                hash_results = compute_hashes(target, algorithms, chunk_size=int(opts.get("hash_chunk_size", 1_048_576) or 1_048_576))
                hashes = {name: result.digest for name, result in hash_results.items()}
                step_status["hash"] = "ok"
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Hash computation failed: {type(exc).__name__}: {exc}")
                step_status["hash"] = "error"

        # Timestamp analysis stage.
        skip_timestamps = _truthy(opts.get("skip_timestamps", False))
        run_timestamps = not skip_timestamps and (
            selected_steps is None or bool(set(selected_steps) & TIMESTAMP_STEPS)
        )
        timestamps: dict[str, Any] = {}
        if run_timestamps:
            if progress:
                progress("timestamps", "Analysing filesystem and embedded timestamps")
            try:
                timestamps = analyze_timestamps(
                    target,
                    metadata_bundle["metadata"],
                    metadata_bundle["sections"],
                    metadata_bundle["field_provenance"],
                )
                for warning in timestamps.get("warnings", []):
                    if warning not in metadata_bundle["warnings"]:
                        metadata_bundle["warnings"].append(warning)
                step_status["timestamps"] = "ok"
                step_status["timestamp"] = "ok"
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Timestamp analysis failed: {type(exc).__name__}: {exc}")
                step_status["timestamps"] = "error"

        # Report unmatched workflow steps.
        if selected_steps is not None:
            matched = set(step_status)
            for step in selected_steps:
                if step in ENGINE_ONLY_STEPS or step in HASH_STEPS or step in TIMESTAMP_STEPS:
                    continue
                if step not in matched:
                    warnings.append(f"Workflow step '{step}' did not match any routed extractor for this file type.")

        duration_ms = (time.perf_counter() - started) * 1000
        source_url = opts.get("source_url")
        safe_options = {
            key: json_safe(value)
            for key, value in opts.items()
            if not any(secret in key.lower() for secret in SECRET_OPTION_KEYS)
        }
        combined_errors = list(dict.fromkeys(errors + metadata_bundle["errors"]))
        combined_warnings = list(dict.fromkeys(warnings + metadata_bundle["warnings"]))
        result = ExtractionResult(
            artifact=artifact,
            file_type=file_type,
            metadata=metadata_bundle["metadata"],
            field_provenance=metadata_bundle["field_provenance"],
            sections=metadata_bundle["sections"],
            hashes=hashes,
            timestamps=timestamps,
            ocr=metadata_bundle["ocr"],
            text=metadata_bundle["text"],
            tables=metadata_bundle["tables"],
            links=metadata_bundle["links"],
            gps=metadata_bundle["gps"],
            warnings=combined_warnings,
            errors=combined_errors,
            missing_fields=metadata_bundle["missing_fields"],
            extractors=reports,
            extracted_at=utc_now_iso(),
            duration_ms=round(duration_ms, 3),
            success=not combined_errors,
            workflow=workflow_obj.name if workflow_obj is not None else None,
            workflow_steps=list(workflow_obj.steps) if workflow_obj is not None else [],
            engine={
                "name": "OmniTrace",
                "version": VERSION,
                "route_category": decision.category,
                "route_kind": decision.kind,
                "extractors_planned": decision.names(),
                "extractors_run": [r.name for r in reports],
                "extractors_skipped_by_workflow": [
                    e.name for e in decision.extractors if e not in active_extractors
                ],
                "plugin_extractors": decision.plugin_extractors,
                "step_status": step_status,
                "step_extractors": step_extractors,
                "hash_algorithms": list(hashes.keys()),
                "hash_skipped": not run_hash,
                "timestamps_skipped": not run_timestamps,
                "options": safe_options,
                "source_url": source_url,
                "notes": decision.notes,
            },
        )
        if source_url:
            result.artifact.path = str(source_url)
            result.artifact.name = Path(str(source_url).split("?", 1)[0]).name or str(source_url)
            result.artifact.filesystem = {"source": "fetched_url", "fetched_at": utc_now_iso()}
        if progress:
            progress("done", f"Completed in {duration_ms:.0f} ms")
        self.logger.info("analysis complete for %s in %.1f ms", target.name, duration_ms)
        return result

    def analyze_url(
        self,
        url: str,
        *,
        options: dict[str, Any] | None = None,
        workflow: Any | None = None,
        progress: ProgressCallback = None,
    ) -> ExtractionResult:
        """Explicitly fetch a public URL and analyse the response locally.

        Network access happens only when this method (or the CLI/web action) is
        invoked by the user. No credentials, cookies or auth headers are sent.
        """
        from omnitrace_toolkit.extractors.web.fetch import FetchError, fetch_url

        opts = self._build_options(options)
        if progress:
            progress("fetch", f"Requesting {url}")
        fetched = fetch_url(url, opts)
        suffix_map = {
            "text/html": ".html",
            "application/xhtml+xml": ".html",
            "application/json": ".json",
            "application/ld+json": ".json",
            "application/xml": ".xml",
            "text/xml": ".xml",
            "application/rss+xml": ".xml",
            "application/atom+xml": ".xml",
            "text/plain": ".txt",
        }
        suffix = suffix_map.get(fetched.content_type, ".txt")
        url_opts = dict(options or {})
        url_opts.update(
            {
                "source_url": fetched.final_url,
                "fetch_info": fetched.to_dict(),
                "response_charset": fetched.charset,
                "max_file_size_mb": max(float(opts.get("max_file_size_mb", 512) or 512), 64),
            }
        )
        # Choose a workflow matching the fetched content type unless the caller
        # explicitly requested one.
        if workflow is None:
            if fetched.content_type in {"text/html", "application/xhtml+xml"}:
                workflow = "web_intel"
            elif fetched.content_type in {"application/json", "application/ld+json"}:
                workflow = "database_full"
            elif fetched.content_type in {"application/xml", "text/xml", "application/rss+xml", "application/atom+xml"}:
                workflow = "database_full"
            else:
                workflow = "document_full"
        with tempfile.TemporaryDirectory(prefix="omnitrace_fetch_") as tmp:
            temp_path = Path(tmp) / f"fetched{suffix}"
            temp_path.write_bytes(fetched.content)
            result = self.analyze(temp_path, options=url_opts, workflow=workflow, progress=progress)
        result.artifact.path = fetched.final_url
        result.artifact.name = Path(fetched.final_url.split("?", 1)[0]).name or fetched.final_url
        result.artifact.mime_type = fetched.content_type
        result.artifact.filesystem = {
            "source": "fetched_url",
            "status_code": fetched.status_code,
            "content_type": fetched.content_type,
            "bytes_received": len(fetched.content),
            "fetched_at": fetched.fetched_at,
            "elapsed_ms": round(fetched.elapsed_ms, 2),
            "redirect_chain": fetched.redirect_chain,
        }
        result.engine["source_url"] = fetched.final_url
        result.engine["fetch"] = fetched.to_dict()
        for warning in fetched.warnings:
            message = f"[fetch] {warning}"
            if message not in result.warnings:
                result.warnings.append(message)
        return result

    # ------------------------------------------------------------------
    @staticmethod
    def _artifact_info(path: Path, file_type: FileTypeInfo) -> ArtifactInfo:
        stat = path.stat()
        lstat = os.lstat(path)
        import datetime as dt

        def iso(epoch: float) -> str:
            return dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc).astimezone().replace(microsecond=0).isoformat()

        return ArtifactInfo(
            path=str(path.resolve()),
            name=path.name,
            size_bytes=stat.st_size,
            extension=path.suffix.lower(),
            mime_type=file_type.mime_type,
            detected_type=file_type.kind,
            category=file_type.category,
            description=file_type.description,
            signature=file_type.signature,
            signature_hex=file_type.signature_hex,
            extension_matches=file_type.extension_matches,
            expected_extensions=file_type.expected_extensions,
            filesystem={
                "modified": iso(stat.st_mtime),
                "accessed": iso(stat.st_atime),
                "changed": iso(stat.st_ctime),
                "created": iso(getattr(stat, "st_birthtime", None)) if getattr(stat, "st_birthtime", None) else None,
                "mode_octal": oct(stat.st_mode & 0o7777),
                "uid": getattr(stat, "st_uid", None),
                "gid": getattr(stat, "st_gid", None),
                "inode": getattr(stat, "st_ino", None),
                "nlink": getattr(stat, "st_nlink", None),
                "is_symlink": os.path.islink(path),
            },
        )

    # Convenience wrappers used by the CLI and tests.
    def scan(self, path: str | Path, **kwargs: Any) -> ExtractionResult:
        return self.analyze(path, **kwargs)

    def hash_file(self, path: str | Path, algorithms: list[str] | None = None) -> dict[str, str]:
        opts = self._build_options({})
        selected = normalize_algorithms(algorithms or opts.get("hash_algorithms"))
        results = compute_hashes(path, selected)
        return {name: result.digest for name, result in results.items()}

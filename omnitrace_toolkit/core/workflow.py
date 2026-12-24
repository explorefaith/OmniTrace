"""Reusable extraction workflows (built-in pipelines + user-defined TOML)."""

from __future__ import annotations

import copy
import re
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.config_manager import ConfigManager, dump_toml, user_config_dir
from omnitrace_toolkit.core.constants import CATEGORIES
from omnitrace_toolkit.core.models import WorkflowRun, WorkflowStepResult
from omnitrace_toolkit.core.utils import local_now_iso, utc_now_iso

WORKFLOW_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")
STEP_RE = re.compile(r"^[a-z0-9_*][a-z0-9_*-]*$")
REPORT_FORMATS = {"json", "csv", "txt", "html"}
REPORT_STEP_ALIASES = {
    "report": None,
    "json_report": "json",
    "csv_report": "csv",
    "html_report": "html",
    "text_report": "txt",
    "txt_report": "txt",
}
KNOWN_STEPS = {
    "*", "properties", "image_properties", "exif", "xmp", "iptc", "gps", "ocr", "svg",
    "document", "pdf", "docx", "pptx", "txt", "odt", "odp", "epub", "doc", "ppt", "text", "links", "tables", "attachments", "markdown",
    "spreadsheet", "xlsx", "xls", "ods", "csv", "tsv", "sheets", "cells", "formulas",
    "audio", "audio_metadata", "metadata", "transcribe", "transcription", "speech",
    "video", "video_metadata", "subtitles", "subtitle", "frames", "frame_extraction", "thumbnails",
    "archive", "zip", "tar", "rar", "listing", "tree", "stream",
    "web", "html", "images",
    "database", "sqlite", "json", "xml", "schema",
    "timestamp", "timestamps", "timeline", "hash", "hashes", "integrity", "file_hash",
    "report", "json_report", "csv_report", "html_report", "text_report", "txt_report",
}


class WorkflowError(ValueError):
    """Raised for invalid workflow definitions or runs."""


def normalize_step_name(step: str) -> str:
    value = str(step).strip().lower().replace("-", "_").replace(" ", "_")
    value = re.sub(r"_+", "_", value).strip("_")
    return value


def parse_steps(raw: str | list[str] | tuple[str, ...]) -> list[str]:
    """Normalise steps from a string ('a -> b, c') or iterable."""
    if isinstance(raw, str):
        tokens = re.split(r"(?:->|→|,|;|\n|\|)", raw)
    else:
        tokens = list(raw)
    steps: list[str] = []
    for token in tokens:
        name = normalize_step_name(token)
        if name and name not in steps:
            steps.append(name)
    return steps


@dataclass
class Workflow:
    name: str
    title: str
    description: str
    steps: list[str]
    categories: list[str] = field(default_factory=lambda: ["*"])
    output_format: str = "json"
    builtin: bool = False
    created_at: str | None = None

    def normalized_steps(self) -> list[str]:
        return parse_steps(self.steps)

    def normalized_categories(self) -> list[str]:
        return [c.strip().lower() for c in self.categories if c.strip()]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "steps": self.normalized_steps(),
            "categories": self.normalized_categories(),
            "output_format": self.output_format,
            "builtin": self.builtin,
            "created_at": self.created_at,
        }

    def pipeline_text(self) -> str:
        return " -> ".join(self.normalized_steps())


BUILTIN_WORKFLOWS: dict[str, dict[str, Any]] = {
    "image_full": {
        "title": "Image Intelligence (Full)",
        "description": "Properties, EXIF, XMP, IPTC, GPS, OCR, timestamps, hashes and a JSON report.",
        "steps": ["properties", "exif", "xmp", "iptc", "gps", "ocr", "timestamp", "hash", "metadata", "report"],
        "categories": ["image"],
        "output_format": "json",
    },
    "image_metadata": {
        "title": "Image Metadata (No OCR)",
        "description": "Embedded image metadata and GPS without running OCR; useful for fast triage.",
        "steps": ["properties", "exif", "xmp", "iptc", "gps", "timestamp", "hash", "metadata", "report"],
        "categories": ["image"],
        "output_format": "json",
    },
    "image_ocr": {
        "title": "Image OCR Focus",
        "description": "Image properties, visible-text OCR, timestamps, hashes and a JSON report.",
        "steps": ["properties", "ocr", "timestamp", "hash", "metadata", "report"],
        "categories": ["image"],
        "output_format": "json",
    },
    "image_forensic": {
        "title": "Image Forensic Report",
        "description": "Full image intelligence delivered as a self-contained HTML report.",
        "steps": ["properties", "exif", "xmp", "iptc", "gps", "ocr", "timestamp", "hash", "metadata", "html_report"],
        "categories": ["image"],
        "output_format": "html",
    },
    "image_scene": {
        "title": "Image + Optional Scene Description",
        "description": "Image metadata, GPS, OCR and an optional local AI scene description (provenance: inferred).",
        "steps": ["properties", "exif", "xmp", "iptc", "gps", "ocr", "scene", "timestamp", "hash", "metadata", "report"],
        "categories": ["image"],
        "output_format": "json",
    },
    "document_full": {
        "title": "Document Intelligence (Full)",
        "description": "Metadata, text, headings, links, tables, attachments, timestamps and hashes.",
        "steps": ["document", "metadata", "text", "links", "tables", "attachments", "timestamp", "hash", "report"],
        "categories": ["document"],
        "output_format": "json",
    },
    "spreadsheet_full": {
        "title": "Spreadsheet Intelligence (Full)",
        "description": "Sheets, hidden sheets, cells, formulas, tables, timestamps and hashes.",
        "steps": ["spreadsheet", "metadata", "sheets", "cells", "formulas", "tables", "timestamp", "hash", "report"],
        "categories": ["spreadsheet"],
        "output_format": "json",
    },
    "audio_full": {
        "title": "Audio Analysis",
        "description": "Audio metadata, technical properties, timestamps and hashes (no transcription).",
        "steps": ["audio", "metadata", "timestamp", "hash", "report"],
        "categories": ["audio"],
        "output_format": "json",
    },
    "audio_transcribe": {
        "title": "Audio + Speech Transcription",
        "description": "Audio metadata plus optional local Whisper transcription.",
        "steps": ["audio", "metadata", "transcribe", "timestamp", "hash", "report"],
        "categories": ["audio"],
        "output_format": "json",
    },
    "video_full": {
        "title": "Video Analysis",
        "description": "Video/audio streams, tags, subtitles, timestamps and hashes.",
        "steps": ["video", "metadata", "subtitles", "timestamp", "hash", "report"],
        "categories": ["video"],
        "output_format": "json",
    },
    "video_frames": {
        "title": "Video + Frame Extraction",
        "description": "Video analysis plus still frames written to the output directory.",
        "steps": ["video", "metadata", "subtitles", "frames", "timestamp", "hash", "report"],
        "categories": ["video"],
        "output_format": "json",
    },
    "archive_audit": {
        "title": "Archive Audit",
        "description": "Archive listing, folder tree, safety findings, timestamps and hashes (read-only).",
        "steps": ["archive", "metadata", "listing", "tree", "timestamp", "hash", "report"],
        "categories": ["archive"],
        "output_format": "json",
    },
    "web_intel": {
        "title": "Web Page Intelligence",
        "description": "Head/OG metadata, visible text, links, images, tables, forms, timestamps and hashes.",
        "steps": ["web", "metadata", "text", "links", "tables", "images", "timestamp", "hash", "report"],
        "categories": ["web"],
        "output_format": "json",
    },
    "database_full": {
        "title": "Database / Structured Data",
        "description": "Schema, tables, metadata, timestamps and hashes for SQLite/JSON/XML.",
        "steps": ["database", "schema", "metadata", "tables", "timestamp", "hash", "report"],
        "categories": ["database"],
        "output_format": "json",
    },
    "forensic_triage": {
        "title": "Cross-Format Forensic Triage",
        "description": "Embedded metadata, hashes and timestamp analysis for any supported file type (no OCR).",
        "steps": ["properties", "exif", "xmp", "iptc", "gps", "metadata", "timestamp", "hash", "report"],
        "categories": ["*"],
        "output_format": "json",
    },
    "full_intelligence": {
        "title": "Full Intelligence (Everything)",
        "description": "Run every routed extractor, plugin, hash and timestamp stage; report as JSON.",
        "steps": ["*"],
        "categories": ["*"],
        "output_format": "json",
    },
}


def builtin_workflows() -> dict[str, Workflow]:
    out: dict[str, Workflow] = {}
    for name, spec in BUILTIN_WORKFLOWS.items():
        out[name] = Workflow(
            name=name,
            title=spec["title"],
            description=spec["description"],
            steps=list(spec["steps"]),
            categories=list(spec["categories"]),
            output_format=spec.get("output_format", "json"),
            builtin=True,
        )
    return out


class WorkflowManager:
    """Loads built-ins, validates custom definitions and persists them to TOML."""

    def __init__(self, config: ConfigManager | None = None, user_path: Path | str | None = None) -> None:
        self.config = config or ConfigManager()
        self.user_path = Path(user_path) if user_path else user_config_dir() / "workflows.toml"
        self._workflows: dict[str, Workflow] = {}
        self.reload()

    def reload(self) -> None:
        workflows = builtin_workflows()
        if self.user_path.exists():
            try:
                with self.user_path.open("rb") as handle:
                    raw = tomllib.load(handle)
                custom = raw.get("workflows", {}) if isinstance(raw, dict) else {}
                for name, spec in (custom or {}).items():
                    if not isinstance(spec, dict):
                        continue
                    try:
                        workflow = self._from_spec(str(name), spec, builtin=False)
                    except WorkflowError:
                        continue
                    if name not in workflows:  # built-ins cannot be overridden
                        workflows[name] = workflow
            except (tomllib.TOMLDecodeError, OSError):
                pass
        self._workflows = workflows

    def _from_spec(self, name: str, spec: dict[str, Any], *, builtin: bool) -> Workflow:
        if not WORKFLOW_NAME_RE.match(name):
            raise WorkflowError(
                "Workflow name must be 2-48 characters: lowercase letters, digits, '_' or '-'."
            )
        steps = parse_steps(spec.get("steps") or [])
        if not steps:
            raise WorkflowError("A workflow needs at least one step.")
        for step in steps:
            if not STEP_RE.match(step):
                raise WorkflowError(f"Invalid workflow step name: {step!r}")
        categories = [str(c).strip().lower() for c in (spec.get("categories") or ["*"])]
        for category in categories:
            if category != "*" and category not in CATEGORIES:
                raise WorkflowError(f"Invalid workflow category: {category!r}")
        output_format = str(spec.get("output_format") or "json").lower()
        if output_format not in REPORT_FORMATS:
            raise WorkflowError(f"Invalid output format: {output_format!r}. Choose from {', '.join(sorted(REPORT_FORMATS))}.")
        return Workflow(
            name=name,
            title=str(spec.get("title") or name.replace("_", " ").title()),
            description=str(spec.get("description") or ""),
            steps=steps,
            categories=categories or ["*"],
            output_format=output_format,
            builtin=builtin,
            created_at=spec.get("created_at"),
        )

    def list_workflows(self) -> list[dict[str, Any]]:
        ordered = [w for w in self._workflows.values() if w.builtin] + [w for w in self._workflows.values() if not w.builtin]
        return [w.to_dict() for w in ordered]

    def names(self) -> list[str]:
        return list(self._workflows.keys())

    def get(self, name: str) -> Workflow:
        key = str(name).strip().lower()
        if key not in self._workflows:
            raise WorkflowError(f"Unknown workflow: {name!r}. Available: {', '.join(self.names())}")
        return copy.deepcopy(self._workflows[key])

    def exists(self, name: str) -> bool:
        return str(name).strip().lower() in self._workflows

    def _read_user_table(self) -> dict[str, Any]:
        if not self.user_path.exists():
            return {}
        try:
            with self.user_path.open("rb") as handle:
                raw = tomllib.load(handle)
            table = raw.get("workflows", {})
            return table if isinstance(table, dict) else {}
        except (tomllib.TOMLDecodeError, OSError):
            return {}

    def _write_user_table(self, table: dict[str, Any]) -> None:
        self.user_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "workflows": table}
        temp = self.user_path.with_suffix(".toml.tmp")
        temp.write_text(dump_toml(payload), encoding="utf-8")
        temp.replace(self.user_path)

    def save(self, workflow: Workflow) -> Workflow:
        name = normalize_step_name(workflow.name)
        if name in BUILTIN_WORKFLOWS:
            raise WorkflowError(f"Workflow name {name!r} is reserved for a built-in workflow.")
        spec = {
            "title": workflow.title,
            "description": workflow.description,
            "steps": parse_steps(workflow.steps),
            "categories": workflow.categories or ["*"],
            "output_format": workflow.output_format,
            "created_at": workflow.created_at or utc_now_iso(),
        }
        validated = self._from_spec(name, spec, builtin=False)
        table = self._read_user_table()
        table[name] = {
            "title": validated.title,
            "description": validated.description,
            "steps": validated.steps,
            "categories": validated.categories,
            "output_format": validated.output_format,
            "created_at": validated.created_at,
        }
        self._write_user_table(table)
        self.reload()
        return self.get(name)

    def create(
        self,
        name: str,
        steps: str | list[str],
        *,
        title: str | None = None,
        description: str = "",
        categories: list[str] | None = None,
        output_format: str = "json",
    ) -> Workflow:
        workflow = Workflow(
            name=name,
            title=title or name.replace("_", " ").title(),
            description=description,
            steps=parse_steps(steps),
            categories=categories or ["*"],
            output_format=output_format,
            builtin=False,
        )
        return self.save(workflow)

    def delete(self, name: str) -> bool:
        key = normalize_step_name(name)
        if key in BUILTIN_WORKFLOWS:
            raise WorkflowError("Built-in workflows cannot be deleted.")
        table = self._read_user_table()
        if key not in table:
            return False
        del table[key]
        self._write_user_table(table)
        self.reload()
        return True

    def export_workflow(self, name: str) -> dict[str, Any]:
        return self.get(name).to_dict()

    def import_workflow(self, data: dict[str, Any]) -> Workflow:
        if not isinstance(data, dict):
            raise WorkflowError("Workflow definition must be an object.")
        name = str(data.get("name") or "").strip().lower()
        spec = {
            "title": data.get("title"),
            "description": data.get("description", ""),
            "steps": data.get("steps") or [],
            "categories": data.get("categories") or ["*"],
            "output_format": data.get("output_format", "json"),
        }
        workflow = self._from_spec(name, spec, builtin=False)
        return self.save(workflow)


class WorkflowRunner:
    """Executes a workflow against one file and optionally writes reports."""

    def __init__(self, config: ConfigManager | None = None, engine: Any | None = None) -> None:
        self.config = config or ConfigManager()
        self.workflows = WorkflowManager(self.config)
        self._engine = engine

    def _get_engine(self) -> Any:
        if self._engine is None:
            from omnitrace_toolkit.core.engine import OmniTraceEngine

            self._engine = OmniTraceEngine(self.config)
        return self._engine

    @staticmethod
    def report_formats_for(workflow: Workflow, explicit: list[str] | None = None) -> list[str]:
        if explicit:
            formats = [f.strip().lower() for f in explicit if f.strip()]
        else:
            formats = []
            for step in workflow.normalized_steps():
                fmt = REPORT_STEP_ALIASES.get(step)
                if fmt and fmt not in formats:
                    formats.append(fmt)
            if not formats:
                formats = [workflow.output_format]
        invalid = [f for f in formats if f not in REPORT_FORMATS]
        if invalid:
            raise WorkflowError(f"Unsupported report format(s): {', '.join(invalid)}")
        return formats

    def run(
        self,
        name: str,
        path: str | Path,
        *,
        options: dict[str, Any] | None = None,
        output_dir: str | Path | None = None,
        report_formats: list[str] | None = None,
        generate_report: bool = True,
        progress: Any | None = None,
    ) -> WorkflowRun:
        workflow = self.workflows.get(name)
        started_at = utc_now_iso()
        started = time.perf_counter()
        warnings: list[str] = []
        formats = self.report_formats_for(workflow, report_formats)
        run_options = dict(options or {})
        if output_dir is not None:
            run_options["output_dir"] = str(Path(output_dir).expanduser().resolve())
        elif "output_dir" not in run_options:
            default_dir = Path(str(self.config.get("reporting.default_output_dir", "reports_output"))).expanduser()
            if not default_dir.is_absolute():
                default_dir = Path.cwd() / default_dir
            run_options["output_dir"] = str(default_dir)

        engine = self._get_engine()
        result = engine.analyze(path, options=run_options, workflow=workflow, progress=progress)
        report_paths: list[str] = []
        if generate_report:
            from omnitrace_toolkit.reports.generator import generate_reports

            try:
                report_paths = [str(p) for p in generate_reports(result, Path(run_options["output_dir"]), formats)]
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Report generation failed: {type(exc).__name__}: {exc}")

        steps_planned = workflow.normalized_steps()
        completed: list[WorkflowStepResult] = []
        step_status = result.engine.get("step_status", {}) if isinstance(result.engine, dict) else {}
        for step in steps_planned:
            if step == "*":
                status = "ok" if result.extractors or result.hashes or result.timestamps else "skipped"
                detail = f"{len(result.extractors)} extractor(s), {len(result.hashes)} hash(es)"
                completed.append(WorkflowStepResult(step="*", status=status, detail=detail))
            elif step in REPORT_STEP_ALIASES:
                status = "ok" if report_paths else ("skipped" if not generate_report else "error")
                detail = ", ".join(report_paths) if report_paths else ("report generation disabled" if not generate_report else "no report written")
                completed.append(WorkflowStepResult(step=step, status=status, detail=detail))
            elif step in {"timestamp", "timestamps"}:
                status = step_status.get("timestamps", step_status.get("timestamp", "skipped"))
                detail = f"{len(result.timestamps.get('timeline', []))} timeline event(s)" if result.timestamps else ""
                completed.append(WorkflowStepResult(step=step, status=status, detail=detail))
            elif step in {"hash", "hashes", "file_hash", "integrity"}:
                status = step_status.get("hash", "skipped")
                detail = f"algorithms: {', '.join(result.hashes)}" if result.hashes else ""
                completed.append(WorkflowStepResult(step=step, status=status, detail=detail))
            elif step in {"metadata"}:
                completed.append(WorkflowStepResult(step=step, status="ok", detail=f"{len(result.metadata)} metadata field(s)"))
            else:
                status = step_status.get(step, "skipped")
                step_extractors = result.engine.get("step_extractors", {}) if isinstance(result.engine, dict) else {}
                detail = ", ".join(step_extractors.get(step, []))
                completed.append(WorkflowStepResult(step=step, status=status, detail=detail))

        success = bool(result.success) and not any(step.status == "error" and step.step in REPORT_STEP_ALIASES for step in completed)
        finished_at = utc_now_iso()
        return WorkflowRun(
            name=workflow.name,
            file=str(Path(path).expanduser().resolve()),
            steps_planned=steps_planned,
            steps_completed=completed,
            success=success,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=round((time.perf_counter() - started) * 1000, 3),
            result=result,
            report_paths=report_paths,
            warnings=warnings,
        )

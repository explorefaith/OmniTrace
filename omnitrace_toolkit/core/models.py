"""Pydantic data contracts shared by every OmniTrace subsystem."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from omnitrace_toolkit.core.constants import SCHEMA_VERSION, VERSION
from omnitrace_toolkit.core.utils import json_safe

ExtractorStatus = Literal["ok", "partial", "skipped", "unavailable", "error"]
Provenance = Literal[
    "embedded", "filesystem", "computed", "ocr", "external", "inferred", "unknown"
]


class FileTypeInfo(BaseModel):
    """Result of signature + extension analysis."""

    model_config = ConfigDict(extra="allow")

    kind: str = "unknown"
    category: str = "unknown"
    mime_type: str = "application/octet-stream"
    description: str = "Unknown file"
    signature: str | None = None
    signature_hex: str | None = None
    confidence: float = 0.0
    extension_matches: bool | None = None
    expected_extensions: list[str] = Field(default_factory=list)
    detected_by: str = "unknown"
    notes: list[str] = Field(default_factory=list)


class ArtifactInfo(BaseModel):
    """Identity and filesystem facts about the input artifact."""

    model_config = ConfigDict(extra="allow")

    path: str
    name: str
    size_bytes: int
    extension: str = ""
    mime_type: str = "application/octet-stream"
    detected_type: str = "unknown"
    category: str = "unknown"
    description: str = "Unknown file"
    signature: str | None = None
    signature_hex: str | None = None
    extension_matches: bool | None = None
    expected_extensions: list[str] = Field(default_factory=list)
    filesystem: dict[str, Any] = Field(default_factory=dict)


class ExtractorReport(BaseModel):
    """Outcome and telemetry for one extractor invocation."""

    model_config = ConfigDict(extra="allow")

    name: str
    version: str = "1.0.0"
    status: ExtractorStatus = "ok"
    provenance: Provenance = "embedded"
    duration_ms: float = 0.0
    data: dict[str, Any] = Field(default_factory=dict)
    text: str = ""
    tables: list[dict[str, Any]] = Field(default_factory=list)
    links: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    engine: str = "builtin"
    description: str = ""

    @field_validator("data", "metadata", mode="before")
    @classmethod
    def _coerce_mapping(cls, value: Any) -> dict[str, Any]:
        return json_safe(value) if isinstance(value, dict) else {}

    @field_validator("tables", "links", mode="before")
    @classmethod
    def _coerce_list(cls, value: Any) -> list[Any]:
        return json_safe(value) if isinstance(value, list) else []


class ExtractionResult(BaseModel):
    """Unified result produced by the central OmniTrace engine."""

    model_config = ConfigDict(extra="allow")

    schema_version: str = SCHEMA_VERSION
    omnitrace_version: str = VERSION
    artifact: ArtifactInfo
    file_type: FileTypeInfo
    metadata: dict[str, Any] = Field(default_factory=dict)
    field_provenance: dict[str, str] = Field(default_factory=dict)
    sections: dict[str, dict[str, Any]] = Field(default_factory=dict)
    hashes: dict[str, str] = Field(default_factory=dict)
    timestamps: dict[str, Any] = Field(default_factory=dict)
    ocr: dict[str, Any] = Field(default_factory=dict)
    text: str = ""
    tables: list[dict[str, Any]] = Field(default_factory=list)
    links: list[dict[str, Any]] = Field(default_factory=list)
    gps: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    extractors: list[ExtractorReport] = Field(default_factory=list)
    extracted_at: str = ""
    duration_ms: float = 0.0
    success: bool = True
    workflow: str | None = None
    workflow_steps: list[str] = Field(default_factory=list)
    engine: dict[str, Any] = Field(default_factory=dict)

    def provenance_of(self, field: str) -> str:
        return self.field_provenance.get(field, "unknown")

    def section(self, name: str) -> dict[str, Any]:
        return self.sections.get(name, {})

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def total_warnings(self) -> list[str]:
        collected = list(self.warnings)
        for report in self.extractors:
            for warning in report.warnings:
                if warning not in collected:
                    collected.append(warning)
        return collected


class HashResult(BaseModel):
    algorithm: str
    digest: str
    bytes_read: int = 0
    verified: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class WorkflowStepResult(BaseModel):
    step: str
    status: str = "ok"
    duration_ms: float = 0.0
    detail: str = ""
    error: str | None = None


class WorkflowRun(BaseModel):
    name: str
    file: str
    steps_planned: list[str] = Field(default_factory=list)
    steps_completed: list[WorkflowStepResult] = Field(default_factory=list)
    success: bool = True
    started_at: str = ""
    finished_at: str = ""
    duration_ms: float = 0.0
    result: ExtractionResult | None = None
    report_paths: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class BatchItem(BaseModel):
    path: str
    status: Literal["ok", "error", "skipped"] = "ok"
    success: bool = False
    duration_ms: float = 0.0
    error: str | None = None
    warnings: int = 0
    file_type: str | None = None
    category: str | None = None
    size_bytes: int | None = None
    result: ExtractionResult | None = None


class BatchSummary(BaseModel):
    started_at: str = ""
    finished_at: str = ""
    duration_ms: float = 0.0
    total: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    errors: list[str] = Field(default_factory=list)
    items: list[BatchItem] = Field(default_factory=list)
    total_warnings: int = 0

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

"""Plain-text report renderer with branded, readable layout."""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.constants import APP_NAME, CREATOR, GITHUB_URL, INSTAGRAM_URL, TAGLINE, VERSION
from omnitrace_toolkit.core.models import ExtractionResult
from omnitrace_toolkit.core.utils import human_size
from omnitrace_toolkit.reports.common import (
    as_result_list,
    display_value,
    extractor_summary,
    pretty_json,
    report_metadata,
    report_timestamp,
    result_engine_summary,
    result_slug,
    unique_output_path,
)

WIDTH = 86
LINE = "=" * WIDTH
THIN = "-" * WIDTH


def _wrap(text: str, indent: str = "  ", width: int = WIDTH) -> list[str]:
    lines: list[str] = []
    for raw_line in str(text).splitlines() or [""]:
        if not raw_line.strip():
            lines.append("")
            continue
        wrapped = textwrap.wrap(raw_line, width=max(20, width - len(indent)), replace_whitespace=False, drop_whitespace=False) or [""]
        for part in wrapped:
            lines.append(indent + part)
    return lines


def _section(title: str) -> list[str]:
    return ["", f"[ {title.upper()} ]", THIN]


def _kv(label: str, value: Any, indent: str = "  ") -> list[str]:
    label_text = f"{label}:"
    rendered = display_value(value, max_len=4000)
    lines = str(rendered).splitlines() or [""]
    if len(label_text) <= 26:
        first = f"{indent}{label_text:<26} {lines[0]}"
        out = [first]
        out.extend(f"{indent}{'':<26} {line}" for line in lines[1:])
        return out
    out = [f"{indent}{label_text}"]
    out.extend(_wrap(rendered, indent + "  "))
    return out


def render_result_text(result: ExtractionResult) -> str:
    meta = report_metadata()
    lines: list[str] = []
    lines.extend(
        [
            LINE,
            f"{APP_NAME.upper()}  |  {TAGLINE}",
            f"{meta['report_title']}",
            LINE,
            f"Generated: {meta['generated_at']}   Engine: {APP_NAME} {VERSION}",
            f"Creator: {CREATOR}   GitHub: {GITHUB_URL}   Instagram: {INSTAGRAM_URL}",
            "",
        ]
    )

    # File information.
    lines.extend(_section("File Information"))
    lines.extend(_kv("Source path", result.artifact.path))
    lines.extend(_kv("File name", result.artifact.name))
    lines.extend(_kv("Detected type", f"{result.file_type.description} [{result.file_type.kind}] ({result.file_type.category})"))
    lines.extend(_kv("MIME type", result.file_type.mime_type))
    lines.extend(_kv("Size", f"{human_size(result.artifact.size_bytes)} ({result.artifact.size_bytes} bytes)"))
    match_text = {True: "extension matches signature", False: "EXTENSION MISMATCH", None: "not determined"}.get(result.artifact.extension_matches, "not determined")
    lines.extend(_kv("Extension check", f"{result.artifact.extension or '(none)'} — {match_text}"))
    if result.artifact.signature:
        lines.extend(_kv("Signature", f"{result.artifact.signature} (first bytes: {result.artifact.signature_hex or 'n/a'})"))
    lines.extend(_kv("Extraction time", f"{result.extracted_at}  ({result.duration_ms:.1f} ms)"))
    if result.workflow:
        lines.extend(_kv("Workflow", f"{result.workflow} ({' -> '.join(result.workflow_steps)})"))

    # Hashes.
    lines.extend(_section("Integrity Hashes"))
    if result.hashes:
        for algorithm, digest in result.hashes.items():
            lines.append(f"  {algorithm.upper():<8} {digest}")
        lines.append("  Note: digest equality establishes byte identity for that algorithm, not provenance or authenticity.")
    else:
        lines.append("  No hashes were computed for this run.")

    # Metadata with provenance.
    lines.extend(_section("Extracted Metadata"))
    if result.metadata:
        for key in sorted(result.metadata):
            provenance = result.field_provenance.get(key, "unknown")
            lines.extend(_kv(f"{key} [{provenance}]", result.metadata[key]))
    else:
        lines.append("  No normalized metadata fields were extracted.")

    # GPS.
    lines.extend(_section("GPS Location"))
    gps = result.gps or {}
    if gps.get("found"):
        lines.extend(_kv("Latitude", f"{gps.get('latitude')} ({gps.get('latitude_ref') or ''})".strip()))
        lines.extend(_kv("Longitude", f"{gps.get('longitude')} ({gps.get('longitude_ref') or ''})".strip()))
        lines.extend(_kv("Decimal", gps.get("decimal")))
        if gps.get("altitude_m") is not None:
            lines.extend(_kv("Altitude", f"{gps.get('altitude_m')} m ({gps.get('altitude_ref') or 'reference unknown'})"))
        if gps.get("timestamp_utc"):
            lines.extend(_kv("GPS time (UTC)", gps.get("timestamp_utc")))
        lines.extend(_kv("Source", gps.get("source")))
        for name, link in (gps.get("map_links") or {}).items():
            lines.extend(_kv(f"Map ({name})", link))
        lines.append("  Note: GPS values are embedded metadata, not independently verified coordinates.")
    else:
        lines.append("  No embedded GPS coordinates were found. No location was inferred or invented.")

    # OCR.
    lines.extend(_section("OCR / Visible Text"))
    ocr = result.ocr or {}
    if ocr.get("text"):
        lines.extend(_kv("Engine", f"{ocr.get('engine', 'unknown')} {ocr.get('engine_version', '')}".strip()))
        lines.extend(_kv("Mean confidence", f"{ocr.get('mean_confidence', 'n/a')}%"))
        lines.extend(_kv("Word count", ocr.get("word_count", "n/a")))
        entities = ocr.get("entities") or {}
        for key in ("emails", "phone_numbers", "urls"):
            if entities.get(key):
                lines.extend(_kv(key.replace("_", " ").title(), ", ".join(entities[key])))
        lines.append("  Text:")
        lines.extend(_wrap(ocr.get("text", ""), indent="    "))
    elif ocr:
        lines.append(f"  OCR did not produce text ({ocr.get('reason') or 'no visible text detected'}).")
    else:
        lines.append("  OCR was not run or not applicable for this file type.")

    # Document / web text preview.
    if result.text and result.text.strip() and result.text != ocr.get("text"):
        lines.extend(_section("Extracted Text Preview"))
        preview = result.text[:4000]
        lines.extend(_wrap(preview, indent="  "))
        if len(result.text) > len(preview):
            lines.append(f"  ... [{len(result.text) - len(preview)} more characters in the full result]")

    # Tables / links.
    if result.tables:
        lines.extend(_section("Tables"))
        for table in result.tables[:20]:
            name = table.get("sheet") or table.get("name") or table.get("caption") or f"table {table.get('index', '?')}"
            lines.append(f"  Table: {name} — {table.get('row_count', '?')} rows x {table.get('column_count', '?')} columns (source: {table.get('source', 'unknown')})")
            headers = table.get("headers") or []
            if headers:
                lines.extend(_wrap(" | ".join(str(h) for h in headers[:12]), indent="    "))
            for row in (table.get("rows") or [])[:5]:
                lines.extend(_wrap(" | ".join(str(c) for c in row[:12]), indent="    "))
            if len(table.get("rows") or []) > 5:
                lines.append("    ...")
    if result.links:
        lines.extend(_section("Links"))
        for link in result.links[:50]:
            text = link.get("text") or ""
            url = link.get("url") or link.get("href") or ""
            lines.extend(_wrap(f"{url}" + (f"  [{text}]" if text else ""), indent="  "))
        if len(result.links) > 50:
            lines.append(f"  ... {len(result.links) - 50} more links in the JSON report")

    # Timestamps.
    lines.extend(_section("Timestamps"))
    ts = result.timestamps or {}
    fs = ts.get("filesystem") or {}
    if fs:
        lines.append("  Filesystem facts (OS metadata; not proof of original creation):")
        for key in ("modified", "accessed", "changed", "created"):
            entry = fs.get(key)
            if isinstance(entry, dict) and entry.get("iso"):
                lines.extend(_kv(key, f"{entry['iso']} — {entry.get('meaning', '')}"))
    embedded = ts.get("embedded") or []
    if embedded:
        lines.append("  Embedded metadata timestamps:")
        for event in embedded:
            lines.extend(_kv(event.get("label", "timestamp"), f"{event.get('timestamp')} [source: {event.get('source')}]"))
    for note in ts.get("notes") or []:
        lines.extend(_wrap(f"NOTE: {note}", indent="  "))
    for warning in ts.get("warnings") or []:
        lines.extend(_wrap(f"WARNING: {warning}", indent="  "))

    # Extractors.
    lines.extend(_section("Extraction Engines"))
    for item in extractor_summary(result):
        lines.append(
            f"  {item['name']:<18} {item['status'].upper():<12} provenance={item['provenance']:<10} "
            f"{item['duration_ms']:.1f} ms  {item['description'][:60]}"
        )

    # Missing fields.
    lines.extend(_section("Missing Metadata Fields"))
    if result.missing_fields:
        for field in result.missing_fields:
            lines.append(f"  - {field}")
        lines.append("  Missing fields are reported as absent; OmniTrace does not fabricate values.")
    else:
        lines.append("  None of the expected fields are missing.")

    # Warnings / errors.
    lines.extend(_section("Warnings & Errors"))
    if result.warnings:
        for warning in result.warnings:
            lines.extend(_wrap(f"WARNING: {warning}", indent="  "))
    if result.errors:
        for error in result.errors:
            lines.extend(_wrap(f"ERROR: {error}", indent="  "))
    if not result.warnings and not result.errors:
        lines.append("  No warnings or errors were recorded.")

    # Structured sections.
    lines.extend(_section("Structured Sections (JSON excerpt)"))
    if result.sections:
        for name, data in result.sections.items():
            rendered = pretty_json(data, max_chars=3500)
            lines.append(f"  --- section: {name} ---")
            lines.extend(_wrap(rendered, indent="  "))
    else:
        lines.append("  No structured sections were produced.")

    # Engine info.
    lines.extend(_section("Engine Information"))
    engine = result_engine_summary(result)
    for key in ("name", "version", "route_category", "route_kind", "extractors_planned", "extractors_run", "plugin_extractors", "hash_algorithms", "source_url"):
        if key in engine and engine[key] not in (None, "", []):
            lines.extend(_kv(key, engine[key]))
    lines.extend(["", LINE, f"{APP_NAME} {VERSION} — {TAGLINE}", LINE])
    return "\n".join(lines) + "\n"


def write_text_reports(results: ExtractionResult | list[ExtractionResult], output_dir: str | Path) -> list[Path]:
    items = as_result_list(results)
    root = Path(output_dir).expanduser()
    stamp = report_timestamp()
    paths: list[Path] = []
    for result in items:
        path = unique_output_path(root, f"omnitrace_{result_slug(result)}_{stamp}", "txt")
        path.write_text(render_result_text(result), encoding="utf-8")
        paths.append(path)
    return paths

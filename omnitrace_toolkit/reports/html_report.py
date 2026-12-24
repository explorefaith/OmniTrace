"""Self-contained, accessible HTML report renderer."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.constants import APP_NAME, CREATOR, GITHUB_URL, INSTAGRAM_URL, TAGLINE, VERSION
from omnitrace_toolkit.core.models import ExtractionResult
from omnitrace_toolkit.core.utils import human_size, json_safe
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

CSS = """
:root {
  --bg: #0b1120; --panel: #111827; --panel-2: #0f172a; --border: #1f2937;
  --text: #e5e7eb; --muted: #94a3b8; --heading: #f8fafc;
  --primary: #818cf8; --accent: #38bdf8; --success: #34d399; --warning: #fbbf24; --error: #f87171;
  --chip: #1e293b;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body { margin: 0; background: var(--bg); color: var(--text);
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  font-size: 15px; line-height: 1.6; }
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
code, pre, .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace; }
.hero { background: linear-gradient(135deg, #0f172a 0%, #111827 55%, #172554 100%);
  border-bottom: 1px solid var(--border); padding: 34px 22px 28px; }
.hero-inner { max-width: 1180px; margin: 0 auto; }
.brand { display: flex; flex-wrap: wrap; gap: 18px; align-items: flex-start; justify-content: space-between; }
.brand h1 { margin: 0; font-size: 30px; letter-spacing: 0.14em; color: var(--heading); font-weight: 800; }
.brand .tagline { color: var(--accent); margin-top: 4px; font-size: 14px; letter-spacing: 0.04em; }
.brand .meta { color: var(--muted); font-size: 13px; text-align: right; }
.hero h2 { margin: 22px 0 6px; font-size: 19px; color: var(--heading); font-weight: 650; }
.path { color: var(--muted); font-size: 13px; word-break: break-all; }
.badges { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.badge { display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 650;
  background: var(--chip); color: var(--text); border: 1px solid var(--border); }
.badge.type { background: rgba(129,140,248,.16); color: #c7d2fe; border-color: rgba(129,140,248,.35); }
.badge.ok { background: rgba(52,211,153,.14); color: var(--success); border-color: rgba(52,211,153,.3); }
.badge.partial { background: rgba(251,191,36,.14); color: var(--warning); border-color: rgba(251,191,36,.3); }
.badge.warn { background: rgba(251,191,36,.14); color: var(--warning); border-color: rgba(251,191,36,.3); }
.badge.err { background: rgba(248,113,113,.14); color: var(--error); border-color: rgba(248,113,113,.3); }
.badge.skip { background: rgba(148,163,184,.14); color: var(--muted); border-color: rgba(148,163,184,.3); }
.badge.embedded { background: rgba(56,189,248,.12); color: #7dd3fc; }
.badge.computed { background: rgba(129,140,248,.14); color: #c7d2fe; }
.badge.ocr { background: rgba(251,191,36,.14); color: var(--warning); }
.badge.filesystem { background: rgba(148,163,184,.16); color: #cbd5e1; }
.badge.external { background: rgba(52,211,153,.14); color: var(--success); }
.badge.inferred { background: rgba(248,113,113,.12); color: #fca5a5; }
nav.toc { max-width: 1180px; margin: 0 auto; padding: 14px 22px 0; display: flex; flex-wrap: wrap; gap: 8px; }
nav.toc a { background: var(--panel); border: 1px solid var(--border); padding: 5px 11px; border-radius: 8px; font-size: 12.5px; color: var(--text); }
nav.toc a:hover { border-color: var(--accent); text-decoration: none; }
.container { max-width: 1180px; margin: 0 auto; padding: 22px; }
section.card { background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 20px 22px; margin: 18px 0; }
section.card h2 { margin: 0 0 14px; font-size: 17px; color: var(--heading); display: flex; align-items: center; gap: 8px; }
section.card h2::before { content: ""; width: 4px; height: 18px; background: var(--primary); border-radius: 2px; display: inline-block; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 8px; }
.stat { background: var(--panel-2); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }
.stat .label { color: var(--muted); font-size: 11.5px; text-transform: uppercase; letter-spacing: .08em; }
.stat .value { font-size: 18px; font-weight: 700; color: var(--heading); margin-top: 3px; word-break: break-word; }
.stat .sub { color: var(--muted); font-size: 12px; margin-top: 2px; }
table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }
th { color: var(--muted); font-weight: 650; font-size: 12px; text-transform: uppercase; letter-spacing: .06em; background: var(--panel-2); }
tr:last-child td { border-bottom: none; }
td.key { width: 24%; color: #cbd5e1; font-weight: 600; }
td.val { word-break: break-word; }
.table-wrap { overflow-x: auto; border: 1px solid var(--border); border-radius: 10px; }
pre { background: var(--panel-2); border: 1px solid var(--border); border-radius: 10px; padding: 13px 14px; overflow-x: auto;
  white-space: pre-wrap; word-break: break-word; font-size: 12.5px; color: #dbeafe; margin: 10px 0; max-height: 520px; }
.hash { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; word-break: break-all; color: #bfdbfe; }
.muted { color: var(--muted); }
.small { font-size: 12.5px; }
.note { color: var(--muted); font-size: 12.5px; margin-top: 10px; border-left: 3px solid var(--border); padding-left: 10px; }
.callout { border: 1px dashed var(--border); border-radius: 10px; padding: 12px 14px; color: var(--muted); background: var(--panel-2); }
.callout.warn { border-color: rgba(251,191,36,.4); color: #fde68a; }
.callout.error { border-color: rgba(248,113,113,.4); color: #fecaca; }
ul.clean { margin: 6px 0; padding-left: 20px; }
ul.clean li { margin: 4px 0; }
details { border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; margin: 10px 0; background: var(--panel-2); }
details summary { cursor: pointer; font-weight: 650; color: #cbd5e1; }
.grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; }
.gps-box { background: var(--panel-2); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }
.gps-coord { font-size: 22px; font-weight: 750; color: var(--heading); letter-spacing: .01em; }
.map-links { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.btn { display: inline-block; padding: 6px 11px; border-radius: 8px; background: rgba(56,189,248,.12); border: 1px solid rgba(56,189,248,.35); color: #7dd3fc; font-size: 12.5px; }
footer { max-width: 1180px; margin: 0 auto; padding: 20px 22px 36px; color: var(--muted); font-size: 12.5px; border-top: 1px solid var(--border); }
footer strong { color: var(--text); }
@media (max-width: 640px) { .brand .meta { text-align: left; } .container { padding: 14px; } section.card { padding: 15px; } }
@media print { body { background: #fff; color: #111; } .hero { background: #fff; border-bottom: 2px solid #111; } nav.toc { display: none; }
  section.card, .stat, .gps-box, pre, details, .table-wrap { background: #fff; border-color: #bbb; color: #111; } th { background: #eee; color: #111; }
  a { color: #0b4f9c; } .brand h1, .brand .tagline, .hero h2, section.card h2, .stat .value { color: #111; } }
"""


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _safe_href(url: str) -> str | None:
    text = str(url or "").strip()
    if text.lower().startswith(("http://", "https://", "mailto:", "geo:")):
        return html.escape(text, quote=True)
    return None


def _provenance_badge(provenance: str) -> str:
    key = str(provenance or "unknown").lower()
    css = key if key in {"embedded", "computed", "ocr", "filesystem", "external", "inferred"} else "skip"
    return f'<span class="badge {css}">{_e(key)}</span>'


def _status_badge(status: str) -> str:
    key = str(status or "").lower()
    css = {"ok": "ok", "partial": "partial", "unavailable": "warn", "error": "err", "skipped": "skip"}.get(key, "skip")
    return f'<span class="badge {css}">{_e(key or "unknown")}</span>'


def _kv_table(rows: list[tuple[str, str]]) -> str:
    if not rows:
        return ""
    body = "".join(f'<tr><td class="key">{key}</td><td class="val">{value}</td></tr>' for key, value in rows)
    return f'<div class="table-wrap"><table><tbody>{body}</tbody></table></div>'


def _render_metadata(result: ExtractionResult) -> str:
    if not result.metadata:
        return '<div class="callout">No normalized metadata fields were extracted.</div>'
    rows = []
    for key in sorted(result.metadata):
        value = _e(display_value(result.metadata[key], max_len=4000)).replace("\n", "<br>")
        provenance = _provenance_badge(result.field_provenance.get(key, "unknown"))
        rows.append(f'<tr><td class="key mono">{_e(key)}</td><td class="val">{value}</td><td style="width:120px">{provenance}</td></tr>')
    return (
        '<div class="table-wrap"><table><thead><tr><th>Field</th><th>Value</th><th>Provenance</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def _render_gps(result: ExtractionResult) -> str:
    gps = result.gps or {}
    if not gps.get("found"):
        return (
            '<div class="callout">No embedded GPS coordinates were found in this file. '
            "No location was inferred or invented.</div>"
        )
    links = []
    for name, url in (gps.get("map_links") or {}).items():
        href = _safe_href(url)
        if href:
            label = {"openstreetmap": "OpenStreetMap", "google_maps": "Google Maps", "geo_uri": "geo: URI"}.get(name, name)
            links.append(f'<a class="btn" href="{href}" rel="noopener noreferrer" target="_blank">{_e(label)}</a>')
    altitude = ""
    if gps.get("altitude_m") is not None:
        altitude = f'<div class="small muted" style="margin-top:8px">Altitude: {_e(gps.get("altitude_m"))} m ({_e(gps.get("altitude_ref") or "reference unknown")})</div>'
    timestamp = f'<div class="small muted" style="margin-top:4px">GPS time (UTC): {_e(gps.get("timestamp_utc"))}</div>' if gps.get("timestamp_utc") else ""
    source = _e(gps.get("source") or "unknown")
    return f"""
    <div class="gps-box">
      <div class="gps-coord">{_e(gps.get("latitude"))}, {_e(gps.get("longitude"))}</div>
      <div class="small muted" style="margin-top:4px">Decimal degrees — source: {source} (embedded metadata)</div>
      {altitude}{timestamp}
      <div class="map-links">{''.join(links)}</div>
      <div class="note">Coordinates are reported as embedded in the file. They have not been independently verified. Opening a map link sends the coordinates to that third-party service.</div>
    </div>
    """


def _render_ocr(result: ExtractionResult) -> str:
    ocr = result.ocr or {}
    if not ocr:
        return '<div class="callout">OCR was not run or is not applicable to this file type.</div>'
    text = ocr.get("text") or ""
    if not text:
        reason = ocr.get("reason") or "No visible text above the confidence threshold was detected."
        return f'<div class="callout">{_e(reason)}</div>'
    stats = (
        f"Engine: {_e(ocr.get('engine', 'unknown'))} &middot; Mean confidence: {_e(ocr.get('mean_confidence', 'n/a'))}% "
        f"&middot; Words: {_e(ocr.get('word_count', 'n/a'))}"
    )
    entities_html = ""
    entities = ocr.get("entities") or {}
    entity_items = []
    for label, key in (("Emails", "emails"), ("Phone numbers", "phone_numbers"), ("URLs", "urls")):
        values = entities.get(key) or []
        if values:
            entity_items.append(f"<li><strong>{label}:</strong> {_e(', '.join(str(v) for v in values[:100]))}</li>")
    if entity_items:
        entities_html = f'<div style="margin-top:12px"><strong>Entities in visible text</strong><ul class="clean">{"".join(entity_items)}</ul></div>'
    return f'<div class="small muted">{stats}</div><pre>{_e(text)}</pre>{entities_html}<div class="note">OCR text is machine-recognised from visible pixels and may contain errors; low-confidence results should be verified against the image.</div>'


def _render_text_preview(result: ExtractionResult) -> str:
    ocr_text = (result.ocr or {}).get("text") if isinstance(result.ocr, dict) else ""
    if not result.text or result.text == ocr_text:
        return ""
    preview = result.text[:6000]
    more = f'<div class="note">Showing {len(preview):,} of {len(result.text):,} characters. The JSON report contains the complete extracted text.</div>' if len(result.text) > len(preview) else ""
    return f'<pre>{_e(preview)}</pre>{more}'


def _render_links(result: ExtractionResult) -> str:
    if not result.links:
        return '<div class="callout">No links were extracted.</div>'
    rows = []
    for link in result.links[:200]:
        url = str(link.get("url") or link.get("href") or "")
        href = _safe_href(url)
        url_html = f'<a href="{href}" rel="noopener noreferrer" target="_blank">{_e(url)}</a>' if href else f'<span class="mono">{_e(url)}</span>'
        rows.append(
            f'<tr><td class="val">{url_html}</td><td>{_e(link.get("text") or "")}</td>'
            f'<td>{_e(link.get("type") or link.get("source") or "")}</td></tr>'
        )
    more = f'<div class="note">{len(result.links) - 200} additional links are available in the JSON report.</div>' if len(result.links) > 200 else ""
    return f'<div class="table-wrap"><table><thead><tr><th>URL</th><th>Text</th><th>Type / source</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>{more}<div class="note">Links are listed for reference only and were not opened or fetched.</div>'


def _render_tables(result: ExtractionResult) -> str:
    if not result.tables:
        return ""
    parts = []
    for index, table in enumerate(result.tables[:50]):
        name = table.get("sheet") or table.get("name") or table.get("caption") or f"Table {table.get('index', index + 1)}"
        headers = table.get("headers") or []
        rows = table.get("rows") or []
        if not headers and rows:
            headers = rows[0] if isinstance(rows[0], list) else []
        display_rows = rows[:60]
        head_html = "".join(f"<th>{_e(cell)}</th>" for cell in headers[:30]) if headers else ""
        body_html = ""
        for row in display_rows:
            cells = row if isinstance(row, list) else [row]
            body_html += "<tr>" + "".join(f"<td>{_e(display_value(cell, max_len=500))}</td>" for cell in cells[:30]) + "</tr>"
        caption = f"{_e(name)} — {_e(table.get('row_count', len(rows)))} rows &times; {_e(table.get('column_count', len(headers)))} columns"
        parts.append(
            f'<details {"open" if index == 0 else ""}><summary>{caption}</summary>'
            f'<div class="table-wrap" style="margin-top:10px"><table>'
            + (f"<thead><tr>{head_html}</tr></thead>" if head_html else "")
            + f"<tbody>{body_html}</tbody></table></div>"
            + (f'<div class="note">Preview limited to 60 rows / 30 columns; full extracted rows are in the JSON report.</div>' if len(rows) > 60 or len(headers) > 30 else "")
            + "</details>"
        )
    return "".join(parts)


def _render_timestamps(result: ExtractionResult) -> str:
    ts = result.timestamps or {}
    if not ts:
        return '<div class="callout">Timestamp analysis was skipped or unavailable for this run.</div>'
    fs = ts.get("filesystem") or {}
    embedded = ts.get("embedded") or []
    parts = []
    if fs:
        fs_rows = []
        for key in ("created", "modified", "changed", "accessed"):
            entry = fs.get(key)
            if isinstance(entry, dict) and entry.get("iso"):
                fs_rows.append(f'<tr><td class="key">{_e(key)}</td><td class="mono">{_e(entry.get("iso"))}</td><td>{_e(entry.get("meaning", ""))}</td></tr>')
        parts.append('<h3 class="small muted" style="text-transform:uppercase;letter-spacing:.06em">Filesystem facts (OS metadata)</h3><div class="table-wrap"><table><thead><tr><th>Kind</th><th>Timestamp</th><th>Meaning</th></tr></thead><tbody>' + "".join(fs_rows) + "</tbody></table></div>")
    if embedded:
        rows = []
        for event in embedded:
            rows.append(
                f'<tr><td class="mono">{_e(event.get("timestamp"))}</td><td>{_e(event.get("label"))}</td>'
                f'<td>{_provenance_badge(event.get("provenance", "embedded"))}</td><td class="mono small">{_e(event.get("source"))}</td></tr>'
            )
        parts.append('<h3 class="small muted" style="text-transform:uppercase;letter-spacing:.06em;margin-top:18px">Embedded timestamps</h3><div class="table-wrap"><table><thead><tr><th>Timestamp</th><th>Meaning</th><th>Provenance</th><th>Source</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")
    comparisons = ts.get("comparisons") or {}
    for name, info in comparisons.items():
        if isinstance(info, dict):
            parts.append(f'<div class="note"><strong>{_e(name)}:</strong> delta {_e(info.get("delta_human"))} — {_e(info.get("interpretation"))}</div>')
    for note in ts.get("notes") or []:
        parts.append(f'<div class="note">{_e(note)}</div>')
    for warning in ts.get("warnings") or []:
        parts.append(f'<div class="callout warn" style="margin-top:10px">{_e(warning)}</div>')
    return "".join(parts)


def render_html(result: ExtractionResult) -> str:
    meta = report_metadata()
    gps = result.gps or {}
    ocr = result.ocr or {}
    engine = result_engine_summary(result)
    fs = (result.timestamps or {}).get("filesystem", {}) if isinstance(result.timestamps, dict) else {}
    file_rows = [
        ("Source path", f'<span class="mono">{_e(result.artifact.path)}</span>'),
        ("File name", _e(result.artifact.name)),
        ("Detected type", f"{_e(result.file_type.description)} <span class='muted'>({_e(result.file_type.kind)} / {_e(result.file_type.category)})</span>"),
        ("MIME type", f'<span class="mono">{_e(result.file_type.mime_type)}</span>'),
        ("Size", f"{_e(human_size(result.artifact.size_bytes))} ({_e(result.artifact.size_bytes)} bytes)"),
        ("Extension check", _e({True: "Extension matches signature", False: "Extension does not match signature", None: "Not determined"}.get(result.artifact.extension_matches, "Not determined"))),
    ]
    if result.artifact.signature:
        file_rows.append(("Signature", f"{_e(result.artifact.signature)} <span class='muted mono'>({_e(result.artifact.signature_hex or 'n/a')})</span>"))
    if result.artifact.expected_extensions:
        file_rows.append(("Expected extensions", _e(", ".join(result.artifact.expected_extensions))))
    file_rows.append(("Extraction time", f"{_e(result.extracted_at)} <span class='muted'>({result.duration_ms:.1f} ms)</span>"))
    if result.workflow:
        file_rows.append(("Workflow", f"{_e(result.workflow)} <span class='muted'>({_e(' → '.join(result.workflow_steps))})</span>"))
    if (fs.get("modified") or {}).get("iso"):
        file_rows.append(("Filesystem modified", f'<span class="mono">{_e(fs["modified"]["iso"])}</span>'))
    file_rows.append(("Engine", f"{_e(APP_NAME)} {_e(VERSION)}"))

    hashes_html = ""
    if result.hashes:
        rows = "".join(f'<tr><td class="key">{_e(algo.upper())}</td><td class="hash">{_e(digest)}</td></tr>' for algo, digest in result.hashes.items())
        hashes_html = f'<div class="table-wrap"><table><tbody>{rows}</tbody></table></div><div class="note">Digest equality establishes byte identity for that algorithm; it does not establish provenance or authenticity.</div>'
    else:
        hashes_html = '<div class="callout">No hashes were computed for this run.</div>'

    extractor_rows = []
    for item in extractor_summary(result):
        extractor_rows.append(
            f'<tr><td class="mono">{_e(item["name"])}</td><td>{_status_badge(item["status"])}</td>'
            f'<td>{_provenance_badge(item["provenance"])}</td><td>{item["duration_ms"]:.1f} ms</td>'
            f'<td>{_e(item["description"])}</td></tr>'
        )
    extractors_html = '<div class="table-wrap"><table><thead><tr><th>Extractor</th><th>Status</th><th>Provenance</th><th>Duration</th><th>Description</th></tr></thead><tbody>' + "".join(extractor_rows) + "</tbody></table></div>" if extractor_rows else '<div class="callout">No extractors ran for this file.</div>'

    warnings_html = ""
    if result.warnings:
        warnings_html += '<ul class="clean">' + "".join(f"<li>{_e(w)}</li>" for w in result.warnings) + "</ul>"
    if result.errors:
        warnings_html += '<div class="callout error"><strong>Errors</strong><ul class="clean">' + "".join(f"<li>{_e(e)}</li>" for e in result.errors) + "</ul></div>"
    if not result.warnings and not result.errors:
        warnings_html = '<div class="callout">No warnings or errors were recorded.</div>'

    if result.missing_fields:
        missing_html = '<div class="callout warn">The following expected fields were not present. OmniTrace reports them as missing rather than inventing values:<ul class="clean">' + "".join(f"<li><span class='mono'>{_e(field)}</span></li>" for field in result.missing_fields) + "</ul></div>"
    else:
        missing_html = '<div class="callout">None of the expected metadata fields are missing.</div>'

    sections_html = ""
    if result.sections:
        for name, data in result.sections.items():
            rendered = pretty_json(data, max_chars=200_000)
            sections_html += f'<details><summary>{_e(name)} <span class="muted small">(structured data)</span></summary><pre>{_e(rendered)}</pre></details>'
    else:
        sections_html = '<div class="callout">No structured sections were produced.</div>'

    text_preview = _render_text_preview(result)
    tables_html = _render_tables(result)
    links_html = _render_links(result)
    ocr_html = _render_ocr(result)
    gps_html = _render_gps(result)
    timestamps_html = _render_timestamps(result)
    metadata_html = _render_metadata(result)

    badges = [
        f'<span class="badge type">{_e(result.file_type.description)}</span>',
        f'<span class="badge">{_e(result.file_type.category)}</span>',
        f'<span class="badge">{_e(human_size(result.artifact.size_bytes))}</span>',
    ]
    if gps.get("found"):
        badges.append('<span class="badge ok">GPS present</span>')
    if result.hashes:
        badges.append('<span class="badge ok">Hashes computed</span>')
    if result.warnings:
        badges.append(f'<span class="badge warn">{len(result.warnings)} warning(s)</span>')
    if result.errors:
        badges.append(f'<span class="badge err">{len(result.errors)} error(s)</span>')

    toc_items = [("file-info", "File"), ("hashes", "Hashes"), ("gps", "GPS"), ("metadata", "Metadata"), ("ocr", "OCR"), ("timestamps", "Timestamps"), ("extractors", "Engines"), ("warnings", "Warnings")]
    if text_preview:
        toc_items.insert(5, ("text", "Text"))
    if tables_html:
        toc_items.append(("tables", "Tables"))
    if result.links:
        toc_items.append(("links", "Links"))
    toc_html = "".join(f'<a href="#{anchor}">{label}</a>' for anchor, label in toc_items)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="{_e(APP_NAME)} {_e(VERSION)}">
<title>{_e(APP_NAME)} Report — {_e(result.artifact.name)}</title>
<style>{CSS}</style>
</head>
<body>
<header class="hero">
  <div class="hero-inner">
    <div class="brand">
      <div>
        <h1>{_e(APP_NAME.upper())}</h1>
        <div class="tagline">{_e(TAGLINE)}</div>
      </div>
      <div class="meta">
        <div><strong>{_e(meta['report_title'])}</strong></div>
        <div>Generated {_e(meta['generated_at'])}</div>
        <div>Engine {_e(APP_NAME)} {_e(VERSION)}</div>
        <div>Creator {_e(CREATOR)} &middot; <a href="{_e(GITHUB_URL)}">GitHub</a> &middot; <a href="{_e(INSTAGRAM_URL)}">Instagram</a></div>
      </div>
    </div>
    <h2>{_e(result.artifact.name)}</h2>
    <div class="path mono">{_e(result.artifact.path)}</div>
    <div class="badges">{''.join(badges)}</div>
  </div>
</header>
<nav class="toc" aria-label="Report sections">{toc_html}</nav>
<main class="container">
  <div class="cards">
    <div class="stat"><div class="label">Detected type</div><div class="value">{_e(result.file_type.description)}</div><div class="sub">{_e(result.file_type.kind)} &middot; {_e(result.file_type.category)}</div></div>
    <div class="stat"><div class="label">File size</div><div class="value">{_e(human_size(result.artifact.size_bytes))}</div><div class="sub">{_e(result.artifact.size_bytes)} bytes</div></div>
    <div class="stat"><div class="label">Metadata fields</div><div class="value">{len(result.metadata)}</div><div class="sub">{len(result.missing_fields)} expected field(s) missing</div></div>
    <div class="stat"><div class="label">Extraction time</div><div class="value">{result.duration_ms:.0f} ms</div><div class="sub">{len(result.extractors)} extractor(s) ran</div></div>
    <div class="stat"><div class="label">Warnings</div><div class="value">{len(result.warnings)}</div><div class="sub">{len(result.errors)} error(s)</div></div>
  </div>

  <section class="card" id="file-info"><h2>File Information</h2>{_kv_table(file_rows)}</section>
  <section class="card" id="hashes"><h2>Integrity Hashes</h2>{hashes_html}</section>
  <section class="card" id="gps"><h2>GPS Location</h2>{gps_html}</section>
  <section class="card" id="metadata"><h2>Extracted Metadata</h2>{metadata_html}<div class="note">Provenance labels distinguish original embedded metadata, filesystem facts, computed values, OCR results and external sources.</div></section>
  <section class="card" id="ocr"><h2>OCR / Visible Text</h2>{ocr_html}</section>
  {f'<section class="card" id="text"><h2>Extracted Text Preview</h2>{text_preview}</section>' if text_preview else ''}
  {f'<section class="card" id="tables"><h2>Tables</h2>{tables_html}</section>' if tables_html else ''}
  {f'<section class="card" id="links"><h2>Links</h2>{links_html}</section>' if result.links else ''}
  <section class="card" id="timestamps"><h2>Timestamps</h2>{timestamps_html}</section>
  <section class="card" id="extractors"><h2>Extraction Engines</h2>{extractors_html}</section>
  <section class="card" id="warnings"><h2>Warnings, Errors &amp; Missing Fields</h2><h3 class="small muted" style="text-transform:uppercase;letter-spacing:.06em">Warnings &amp; errors</h3>{warnings_html}<h3 class="small muted" style="text-transform:uppercase;letter-spacing:.06em;margin-top:16px">Missing metadata fields</h3>{missing_html}</section>
  <section class="card" id="sections"><h2>Structured Sections</h2><div class="note" style="margin-bottom:8px">Complete structured output from each extractor. Expand a section to inspect its JSON.</div>{sections_html}</section>
  <section class="card" id="engine"><h2>Engine Information</h2><div class="table-wrap"><table><tbody>
    <tr><td class="key">Engine</td><td>{_e(engine.get('name', APP_NAME))} {_e(engine.get('version', VERSION))}</td></tr>
    <tr><td class="key">Route</td><td>{_e(engine.get('route_category'))} / {_e(engine.get('route_kind'))}</td></tr>
    <tr><td class="key">Extractors run</td><td class="mono">{_e(', '.join(engine.get('extractors_run', [])) or 'none')}</td></tr>
    <tr><td class="key">Extractors planned</td><td class="mono">{_e(', '.join(engine.get('extractors_planned', [])) or 'none')}</td></tr>
    <tr><td class="key">Plugin extractors</td><td class="mono">{_e(', '.join(engine.get('plugin_extractors', [])) or 'none')}</td></tr>
    <tr><td class="key">Hash algorithms</td><td>{_e(', '.join(engine.get('hash_algorithms', [])) or 'none')}</td></tr>
    <tr><td class="key">Source URL</td><td class="mono">{_e(engine.get('source_url') or 'local file')}</td></tr>
  </tbody></table></div></section>
</main>
<footer>
  <strong>{_e(APP_NAME)} {_e(VERSION)}</strong> — {_e(TAGLINE)}<br>
  Creator {_e(CREATOR)} &middot; <a href="{_e(GITHUB_URL)}">{_e(GITHUB_URL.replace('https://', ''))}</a> &middot; <a href="{_e(INSTAGRAM_URL)}">{_e(INSTAGRAM_URL.replace('https://', ''))}</a><br>
  Generated locally by {_e(APP_NAME)}. Original files were not modified. Reports may contain sensitive metadata; handle accordingly.
</footer>
</body>
</html>
"""


def write_html_reports(results: ExtractionResult | list[ExtractionResult], output_dir: str | Path) -> list[Path]:
    items = as_result_list(results)
    root = Path(output_dir).expanduser()
    stamp = report_timestamp()
    paths: list[Path] = []
    for result in items:
        path = unique_output_path(root, f"omnitrace_{result_slug(result)}_{stamp}", "html")
        path.write_text(render_html(result), encoding="utf-8")
        paths.append(path)
    return paths

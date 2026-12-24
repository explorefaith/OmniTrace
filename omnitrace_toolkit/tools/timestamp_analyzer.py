"""Timestamp collection and comparison across filesystem and embedded metadata."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import timestamp_to_iso


def _iso_from_epoch(value: float | None) -> str | None:
    if value is None:
        return None
    try:
        return dt.datetime.fromtimestamp(float(value), tz=dt.timezone.utc).astimezone().replace(microsecond=0).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _parse_iso(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed
    except ValueError:
        normalized = timestamp_to_iso(value)
        if not normalized:
            return None
        try:
            parsed = dt.datetime.fromisoformat(normalized.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            return None


def _human_delta(seconds: float) -> str:
    absolute = abs(seconds)
    if absolute < 60:
        return f"{seconds:+.1f} seconds"
    if absolute < 3600:
        return f"{seconds / 60:+.2f} minutes"
    if absolute < 86400:
        return f"{seconds / 3600:+.2f} hours"
    return f"{seconds / 86400:+.2f} days"


def filesystem_timestamps(path: str | Path) -> dict[str, Any]:
    """Return OS timestamp facts with platform-aware interpretation notes."""
    stat = os.stat(path)
    out: dict[str, Any] = {
        "modified": {
            "epoch": stat.st_mtime,
            "iso": _iso_from_epoch(stat.st_mtime),
            "utc_iso": dt.datetime.fromtimestamp(stat.st_mtime, tz=dt.timezone.utc).isoformat(),
            "meaning": "Filesystem content modification time (mtime).",
        },
        "accessed": {
            "epoch": stat.st_atime,
            "iso": _iso_from_epoch(stat.st_atime),
            "utc_iso": dt.datetime.fromtimestamp(stat.st_atime, tz=dt.timezone.utc).isoformat(),
            "meaning": "Filesystem last access time (atime); may be disabled or updated lazily by the OS.",
        },
    }
    birth = getattr(stat, "st_birthtime", None)
    if birth is not None:
        out["created"] = {
            "epoch": birth,
            "iso": _iso_from_epoch(birth),
            "utc_iso": dt.datetime.fromtimestamp(birth, tz=dt.timezone.utc).isoformat(),
            "meaning": "Filesystem birth/creation time (st_birthtime).",
        }
    if os.name == "nt":
        out["changed"] = {
            "epoch": stat.st_ctime,
            "iso": _iso_from_epoch(stat.st_ctime),
            "utc_iso": dt.datetime.fromtimestamp(stat.st_ctime, tz=dt.timezone.utc).isoformat(),
            "meaning": "Windows creation time (st_ctime).",
        }
    else:
        out["changed"] = {
            "epoch": stat.st_ctime,
            "iso": _iso_from_epoch(stat.st_ctime),
            "utc_iso": dt.datetime.fromtimestamp(stat.st_ctime, tz=dt.timezone.utc).isoformat(),
            "meaning": "POSIX inode change time (ctime): metadata change, NOT original creation time.",
        }
    return out


def _add(events: list[dict[str, Any]], value: Any, label: str, provenance: str, source: str, note: str = "") -> None:
    normalized = timestamp_to_iso(value)
    if not normalized:
        return
    event = {
        "timestamp": normalized,
        "label": label,
        "provenance": provenance,
        "source": source,
    }
    if note:
        event["note"] = note
    events.append(event)


def embedded_timestamps(
    metadata: dict[str, Any] | None = None,
    sections: dict[str, Any] | None = None,
    field_provenance: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Collect embedded timestamp observations from normalized metadata + raw sections."""
    events: list[dict[str, Any]] = []
    metadata = metadata or {}
    sections = sections or {}
    field_provenance = field_provenance or {}

    # 1. EXIF raw timestamps retain their precise semantics.
    exif = sections.get("exif", {}) or {}
    ts = exif.get("timestamps", {}) if isinstance(exif, dict) else {}
    if isinstance(ts, dict):
        _add(events, ts.get("date_time_original"), "EXIF DateTimeOriginal (capture time)", "embedded", "exif.timestamps.date_time_original")
        _add(events, ts.get("date_time_digitized"), "EXIF DateTimeDigitized (digitisation time)", "embedded", "exif.timestamps.date_time_digitized")
        _add(events, ts.get("date_time"), "EXIF DateTime (file change date per EXIF spec)", "embedded", "exif.timestamps.date_time")
        _add(events, ts.get("metadata_date"), "XMP metadata date", "embedded", "exif.timestamps.metadata_date")

    # 2. Extractor-standardised timestamps.
    for section_name, section in sections.items():
        if not isinstance(section, dict):
            continue
        if section_name == "exif":
            continue
        ts_block = section.get("timestamps")
        if isinstance(ts_block, dict):
            for key, value in ts_block.items():
                if not isinstance(value, (str, int, float)):
                    continue
                label = {
                    "created": "Embedded creation timestamp",
                    "creation_date": "Embedded creation timestamp",
                    "modified": "Embedded modification timestamp",
                    "modification_date": "Embedded modification timestamp",
                    "date_time_original": "Embedded original capture timestamp",
                }.get(key, f"Embedded {key.replace('_', ' ')}")
                _add(events, value, label, "embedded", f"{section_name}.timestamps.{key}")

    # 3. GPS UTC timestamp.
    gps = sections.get("gps", {}) or {}
    if isinstance(gps, dict):
        _add(
            events,
            gps.get("timestamp_utc"),
            "GPS timestamp (UTC; from satellite fix/time fields)",
            "embedded",
            "gps.timestamp_utc",
            note="The GPS date/time is normally UTC; verify offset before local-time comparisons.",
        )

    # 4. Normalised metadata creation/modification dates (covers XMP, Office, PDF, etc.).
    for key, label in (
        ("created", "Embedded creation timestamp"),
        ("modified", "Embedded modification timestamp"),
        ("digital_created", "Embedded digital creation timestamp"),
    ):
        if metadata.get(key):
            provenance = field_provenance.get(key, "embedded")
            source = "metadata.created" if key == "created" else f"metadata.{key}"
            _add(events, metadata[key], label, provenance, source)

    # De-duplicate exact observations while retaining distinct sources.
    seen: set[tuple[str, str, str]] = set()
    unique: list[dict[str, Any]] = []
    for event in events:
        key = (event["timestamp"], event["label"], event["source"])
        if key not in seen:
            seen.add(key)
            unique.append(event)
    return unique


def analyze_timestamps(
    path: str | Path,
    metadata: dict[str, Any] | None = None,
    sections: dict[str, Any] | None = None,
    field_provenance: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build filesystem facts, embedded observations, timeline and comparisons."""
    target = Path(path)
    fs = filesystem_timestamps(target)
    embedded = embedded_timestamps(metadata, sections, field_provenance)

    timeline: list[dict[str, Any]] = []
    for key, entry in fs.items():
        timeline.append(
            {
                "timestamp": entry["iso"],
                "label": {
                    "modified": "Filesystem modified (mtime)",
                    "accessed": "Filesystem accessed (atime)",
                    "changed": "Windows creation time (ctime)" if os.name == "nt" else "Filesystem inode change (ctime)",
                    "created": "Filesystem birth time",
                }.get(key, key),
                "provenance": "filesystem",
                "source": f"filesystem.{key}",
                "note": entry.get("meaning", ""),
            }
        )
    timeline.extend(embedded)
    # Sort by parsed timestamp; unknown values go last.
    def sort_key(item: dict[str, Any]) -> tuple[float, str]:
        parsed = _parse_iso(item.get("timestamp"))
        return (parsed.timestamp() if parsed else float("inf"), item.get("source", ""))

    timeline.sort(key=sort_key)

    warnings: list[str] = []
    notes: list[str] = [
        "Filesystem timestamps describe the copy on this machine and can change during copying, extraction, download or backup restoration.",
        "POSIX ctime is inode metadata-change time, not file creation time.",
        "Timestamps without a timezone offset are ambiguous; OmniTrace does not invent a timezone.",
    ]
    comparisons: dict[str, Any] = {}
    fs_modified = fs.get("modified", {}).get("iso")
    embedded_created = next((e["timestamp"] for e in embedded if e.get("label") == "Embedded creation timestamp"), None)
    if not embedded_created:
        embedded_created = next((e["timestamp"] for e in embedded if "creation" in e.get("label", "").lower() or "original" in e.get("label", "").lower()), None)
    if embedded_created and fs_modified:
        created_dt = _parse_iso(embedded_created)
        modified_dt = _parse_iso(fs_modified)
        if created_dt and modified_dt:
            delta = (created_dt - modified_dt).total_seconds()
            comparisons["embedded_created_vs_filesystem_modified"] = {
                "embedded_created": embedded_created,
                "filesystem_modified": fs_modified,
                "delta_seconds": round(delta, 3),
                "delta_human": _human_delta(delta),
                "interpretation": (
                    "Embedded creation is later than filesystem mtime; check timezone, clock settings and copy history."
                    if delta > 86400
                    else "Difference is within a plausible timezone/copy-clock margin; not evidence of manipulation."
                ),
            }
            if delta > 86400:
                warnings.append(
                    f"Embedded creation timestamp is {_human_delta(delta)} relative to filesystem modification time. "
                    "This is an observation, not proof of tampering."
                )
    if "created" not in fs:
        notes.append("This platform/filesystem does not expose a reliable filesystem birth time; use embedded metadata with caution.")

    parsed_times = [p for p in (_parse_iso(e["timestamp"]) for e in timeline) if p is not None]
    summary = {
        "event_count": len(timeline),
        "embedded_event_count": len(embedded),
        "earliest": min(parsed_times).isoformat() if parsed_times else None,
        "latest": max(parsed_times).isoformat() if parsed_times else None,
    }
    return {
        "filesystem": fs,
        "embedded": embedded,
        "timeline": timeline,
        "summary": summary,
        "comparisons": comparisons,
        "warnings": warnings,
        "notes": notes,
    }


def compare_timestamp_sets(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """Compare timestamp bundles from two files (forensic helper)."""
    out: dict[str, Any] = {}
    for key in ("filesystem", "embedded"):
        first_values = first.get(key)
        second_values = second.get(key)
        out[key] = {"left": first_values, "right": second_values, "same": first_values == second_values}
    return out

"""Field-level comparison of two extraction results."""

from __future__ import annotations

import difflib
import hashlib
import json
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import json_safe

VOLATILE_ENGINE_KEYS = {"options", "source_url", "fetch"}


def _stable(value: Any, limit: int = 4000) -> Any:
    value = json_safe(value)
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + f"... [truncated {len(value) - limit} chars]"
    if isinstance(value, list) and len(value) > 200:
        return value[:200] + [f"... {len(value) - 200} more items"]
    if isinstance(value, dict) and len(value) > 200:
        keys = list(value.keys())[:200]
        return {k: value[k] for k in keys}
    return value


def _canonical_hash(value: Any) -> str:
    try:
        payload = json.dumps(json_safe(value), sort_keys=True, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        payload = repr(value)
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()


def _text_similarity(left: str, right: str) -> dict[str, Any]:
    left = left or ""
    right = right or ""
    if not left and not right:
        return {"both_empty": True, "identical": True, "similarity_ratio": 1.0, "left_chars": 0, "right_chars": 0}
    # Bound comparison work for huge documents.
    l_cmp = left[:100_000]
    r_cmp = right[:100_000]
    ratio = difflib.SequenceMatcher(None, l_cmp, r_cmp).ratio() if (l_cmp or r_cmp) else 1.0
    return {
        "both_empty": False,
        "identical": left == right,
        "similarity_ratio": round(ratio, 4),
        "left_chars": len(left),
        "right_chars": len(right),
        "comparison_truncated": len(left) > 100_000 or len(right) > 100_000,
    }


def compare_results(left: Any, right: Any) -> dict[str, Any]:
    """Compare two ExtractionResult objects and report every difference."""
    left_meta = left.metadata or {}
    right_meta = right.metadata or {}
    keys = sorted(set(left_meta) | set(right_meta))
    changed: list[dict[str, Any]] = []
    unchanged: list[str] = []
    missing_left: list[str] = []
    missing_right: list[str] = []
    for key in keys:
        in_left = key in left_meta
        in_right = key in right_meta
        if not in_left:
            missing_left.append(key)
            continue
        if not in_right:
            missing_right.append(key)
            continue
        lv, rv = left_meta[key], right_meta[key]
        if lv == rv:
            unchanged.append(key)
        else:
            changed.append(
                {
                    "field": key,
                    "left": _stable(lv),
                    "right": _stable(rv),
                    "left_provenance": left.field_provenance.get(key),
                    "right_provenance": right.field_provenance.get(key),
                }
            )

    sections: dict[str, Any] = {}
    all_sections = sorted(set(left.sections) | set(right.sections))
    for name in all_sections:
        l_section = left.sections.get(name)
        r_section = right.sections.get(name)
        left_hash = _canonical_hash(l_section) if l_section is not None else None
        right_hash = _canonical_hash(r_section) if r_section is not None else None
        sections[name] = {
            "left_present": l_section is not None,
            "right_present": r_section is not None,
            "identical": left_hash == right_hash and left_hash is not None,
            "left_sha256": left_hash,
            "right_sha256": right_hash,
        }

    left_gps = left.gps or {}
    right_gps = right.gps or {}
    gps_fields = ("found", "latitude", "longitude", "altitude_m", "timestamp_utc", "source")
    gps_diff = {
        field: {"left": _stable(left_gps.get(field)), "right": _stable(right_gps.get(field))}
        for field in gps_fields
        if left_gps.get(field) != right_gps.get(field)
    }

    left_hashes = left.hashes or {}
    right_hashes = right.hashes or {}
    hash_comparison: dict[str, Any] = {}
    for algorithm in sorted(set(left_hashes) | set(right_hashes)):
        lh, rh = left_hashes.get(algorithm), right_hashes.get(algorithm)
        hash_comparison[algorithm] = {"left": lh, "right": rh, "identical": lh == rh and lh is not None}
    byte_identical = any(v["identical"] for v in hash_comparison.values()) if hash_comparison else None

    def _timestamp_facts(result: Any) -> dict[str, Any]:
        ts = result.timestamps or {}
        fs = ts.get("filesystem", {}) if isinstance(ts, dict) else {}
        embedded = ts.get("embedded", []) if isinstance(ts, dict) else []
        return {
            "filesystem_modified": (fs.get("modified") or {}).get("iso") if isinstance(fs, dict) else None,
            "embedded_count": len(embedded) if isinstance(embedded, list) else 0,
            "embedded_timeline": [
                {"timestamp": e.get("timestamp"), "label": e.get("label"), "source": e.get("source")}
                for e in (embedded if isinstance(embedded, list) else [])
            ],
        }

    left_ts = _timestamp_facts(left)
    right_ts = _timestamp_facts(right)
    timestamp_changes = {
        key: {"left": left_ts.get(key), "right": right_ts.get(key)}
        for key in left_ts
        if left_ts.get(key) != right_ts.get(key)
    }

    left_ocr_text = (left.ocr or {}).get("text", "") if isinstance(left.ocr, dict) else ""
    right_ocr_text = (right.ocr or {}).get("text", "") if isinstance(right.ocr, dict) else ""
    text_comp = _text_similarity(left.text or "", right.text or "")
    ocr_comp = _text_similarity(left_ocr_text or "", right_ocr_text or "")

    differences: list[str] = []
    if left.file_type.kind != right.file_type.kind:
        differences.append(f"file type: {left.file_type.kind} vs {right.file_type.kind}")
    if left.artifact.size_bytes != right.artifact.size_bytes:
        differences.append(f"size: {left.artifact.size_bytes} vs {right.artifact.size_bytes} bytes")
    for item in changed:
        differences.append(f"metadata.{item['field']}")
    for name in missing_left:
        differences.append(f"metadata.{name} only in right")
    for name in missing_right:
        differences.append(f"metadata.{name} only in left")
    for name, info in sections.items():
        if not info["identical"]:
            differences.append(f"section.{name}")
    if gps_diff:
        differences.append("gps")
    if timestamp_changes:
        differences.append("timestamps")
    if not text_comp["identical"]:
        differences.append("text")
    if not ocr_comp["identical"]:
        differences.append("ocr_text")

    return {
        "files": {"left": left.artifact.path, "right": right.artifact.path},
        "artifact": {
            "left": {"name": left.artifact.name, "size_bytes": left.artifact.size_bytes, "detected_type": left.file_type.kind, "category": left.file_type.category},
            "right": {"name": right.artifact.name, "size_bytes": right.artifact.size_bytes, "detected_type": right.file_type.kind, "category": right.file_type.category},
        },
        "byte_identical": byte_identical,
        "hashes": hash_comparison,
        "metadata": {
            "left_field_count": len(left_meta),
            "right_field_count": len(right_meta),
            "unchanged_fields": unchanged,
            "changed_fields": changed,
            "only_in_right": missing_left,
            "only_in_left": missing_right,
            "equal": not changed and not missing_left and not missing_right,
        },
        "gps": {"equal": not gps_diff, "differences": gps_diff},
        "timestamps": {"equal": not timestamp_changes, "changes": timestamp_changes, "left": left_ts, "right": right_ts},
        "sections": sections,
        "text": text_comp,
        "ocr_text": ocr_comp,
        "tables": {"left_count": len(left.tables), "right_count": len(right.tables), "identical": _canonical_hash(left.tables) == _canonical_hash(right.tables)},
        "links": {"left_count": len(left.links), "right_count": len(right.links), "identical": _canonical_hash(left.links) == _canonical_hash(right.links)},
        "warnings": {
            "left_count": len(left.warnings),
            "right_count": len(right.warnings),
            "only_left": [w for w in left.warnings if w not in right.warnings][:50],
            "only_right": [w for w in right.warnings if w not in left.warnings][:50],
        },
        "differences": differences,
        "difference_count": len(differences),
        "identical": len(differences) == 0,
        "notes": [
            "Comparisons are exact for scalar metadata values; text similarity uses difflib on the first 100,000 characters.",
            "Different filesystem timestamps between two copies of the same bytes are expected and do not imply content changes.",
        ],
    }


def compare_files(path_a: str | Path, path_b: str | Path, *, engine: Any | None = None, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Analyse two files with the same engine/options and compare the results."""
    if engine is None:
        from omnitrace_toolkit.core.engine import OmniTraceEngine

        engine = OmniTraceEngine()
    left = engine.analyze(path_a, options=options)
    right = engine.analyze(path_b, options=options)
    report = compare_results(left, right)
    report["left_result"] = left.to_dict()
    report["right_result"] = right.to_dict()
    return report

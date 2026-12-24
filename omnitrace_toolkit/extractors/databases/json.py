"""JSON / JSON Lines inspection and structure analysis."""

from __future__ import annotations

import json
import re
from typing import Any

from omnitrace_toolkit.core.utils import extract_entities, json_safe, timestamp_to_iso, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult

URL_RE = re.compile(r"\bhttps?://[^\s<>\"'\)\]]+", re.IGNORECASE)
TOP_LEVEL_META_KEYS = {
    "title": "title",
    "name": "title",
    "author": "author",
    "creator": "author",
    "description": "description",
    "summary": "description",
    "created": "created",
    "created_at": "created",
    "creation_date": "created",
    "date": "created",
    "modified": "modified",
    "updated": "modified",
    "updated_at": "modified",
    "modified_at": "modified",
    "keywords": "keywords",
    "tags": "keywords",
    "version": "version",
    "license": "license",
    "language": "language",
}


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _summarize(value: Any, *, depth: int, max_depth: int = 5, node_budget: list[int], max_keys: int = 50, max_sample: int = 3) -> Any:
    if node_budget[0] <= 0:
        return {"type": _type_name(value), "truncated": True}
    node_budget[0] -= 1
    if isinstance(value, dict):
        keys = list(value.keys())
        result: dict[str, Any] = {"type": "object", "key_count": len(keys), "keys": [str(k) for k in keys[:max_keys]]}
        if depth < max_depth:
            result["fields"] = {
                str(k): _summarize(value[k], depth=depth + 1, max_depth=max_depth, node_budget=node_budget, max_keys=max_keys, max_sample=max_sample)
                for k in keys[:max_keys]
            }
        else:
            result["depth_limit"] = True
        return result
    if isinstance(value, list):
        item_types: dict[str, int] = {}
        for item in value[:2000]:
            key = _type_name(item)
            item_types[key] = item_types.get(key, 0) + 1
        result = {"type": "array", "length": len(value), "item_types": item_types}
        if depth < max_depth:
            result["sample"] = [
                _summarize(item, depth=depth + 1, max_depth=max_depth, node_budget=node_budget, max_keys=max_keys, max_sample=max_sample)
                for item in value[:max_sample]
            ]
        return result
    if isinstance(value, str):
        preview = value if len(value) <= 200 else value[:200] + "..."
        return {"type": "string", "length": len(value), "preview": preview}
    return {"type": _type_name(value), "value": value}


def _estimate_nodes(value: Any, limit: int = 200_000) -> tuple[int, int]:
    """Iteratively count nodes and compute max depth (bounded)."""
    count = 0
    max_depth = 0
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack and count < limit:
        current, depth = stack.pop()
        count += 1
        max_depth = max(max_depth, depth)
        if isinstance(current, dict):
            for child in current.values():
                if isinstance(child, (dict, list)):
                    stack.append((child, depth + 1))
        elif isinstance(current, list):
            for child in current:
                if isinstance(child, (dict, list)):
                    stack.append((child, depth + 1))
    return count, max_depth


def _tabular_from_records(records: list[Any], max_rows: int, max_cols: int = 50) -> dict[str, Any] | None:
    if not records or not all(isinstance(item, dict) for item in records[: min(len(records), 100)]):
        return None
    headers: list[str] = []
    for item in records[: max_rows * 2]:
        for key in item.keys():
            if str(key) not in headers:
                headers.append(str(key))
            if len(headers) >= max_cols:
                break
        if len(headers) >= max_cols:
            break
    rows: list[list[Any]] = []
    for item in records[:max_rows]:
        row = []
        for header in headers:
            value = item.get(header)
            if isinstance(value, (dict, list)):
                row.append(json.dumps(value, ensure_ascii=False)[:500])
            else:
                row.append(value)
        rows.append(row)
    return {
        "name": "records",
        "row_count": len(records),
        "column_count": len(headers),
        "headers": headers,
        "rows": rows,
        "truncated": len(records) > max_rows or any(len(item) > len(headers) for item in records[:max_rows]),
    }


class JsonExtractor(BaseExtractor):
    name = "json"
    display_name = "JSON Data Explorer"
    category = "database"
    provenance = "embedded"
    description = "JSON/JSON Lines validation, structure tree, key/type analysis, tabular previews and embedded top-level metadata."
    steps = ("json", "database", "metadata", "tables", "schema", "text")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        max_mb = float(context.option("json_max_mb", 50) or 50)
        raw = context.path.read_bytes()
        truncated = False
        if len(raw) > max_mb * 1024 * 1024:
            raise RuntimeError(f"JSON file exceeds configured analysis limit ({max_mb:g} MiB). Increase json_max_mb if needed.")
        try:
            text = raw.decode("utf-8-sig")
            encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        except UnicodeDecodeError:
            try:
                text = raw.decode("utf-16")
                encoding = "utf-16"
            except UnicodeDecodeError as exc:
                raise RuntimeError("JSON is not valid UTF-8 or UTF-16 text.") from exc

        duplicates: list[str] = []
        jsonl = False
        is_jsonl = context.path.suffix.lower() in {".jsonl", ".ndjson"}
        values: list[Any] = []
        parsed: Any = None
        if is_jsonl:
            for line_number, line in enumerate(text.splitlines(), start=1):
                if not line.strip():
                    continue
                try:
                    values.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise RuntimeError(f"Invalid JSON Lines at line {line_number}: {exc.msg}") from exc
            parsed = values
            jsonl = True
        else:
            def reject_constant(constant: str) -> Any:
                raise ValueError(f"Non-standard JSON constant {constant} is not accepted")

            def pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
                obj: dict[str, Any] = {}
                for key, value in pairs:
                    if key in obj:
                        duplicates.append(key)
                    obj[key] = value
                return obj

            try:
                parsed = json.loads(text, object_pairs_hook=pairs_hook, parse_constant=reject_constant)
            except (json.JSONDecodeError, ValueError) as exc:
                raise RuntimeError(f"Invalid JSON: {exc}") from exc
        if duplicates:
            unique_dups = sorted(set(duplicates))
            result.warn(f"Duplicate JSON object keys detected (last value kept by parser): {', '.join(unique_dups[:20])}")

        node_count, max_depth = _estimate_nodes(parsed)
        root_type = _type_name(parsed)
        node_budget = [4000]
        structure = _summarize(parsed, depth=0, node_budget=node_budget)

        tables: list[dict[str, Any]] = []
        if isinstance(parsed, list) and parsed:
            table = _tabular_from_records(parsed, context.max_table_rows)
            if table:
                tables.append(table)
        elif isinstance(parsed, dict):
            for key, value in parsed.items():
                if isinstance(value, list) and value:
                    table = _tabular_from_records(value, min(context.max_table_rows, 200))
                    if table:
                        table["name"] = str(key)
                        table["source_path"] = f"$.{key}"
                        tables.append(table)
                        if len(tables) >= 10:
                            break

        metadata: dict[str, Any] = {}
        if isinstance(parsed, dict):
            lowered = {str(k).lower(): k for k in parsed.keys()}
            for source_key, out_key in TOP_LEVEL_META_KEYS.items():
                if source_key in lowered:
                    value = parsed[lowered[source_key]]
                    if isinstance(value, (str, int, float, bool)) and value not in ("", None):
                        if out_key in {"created", "modified"}:
                            normalized = timestamp_to_iso(value)
                            if normalized:
                                metadata.setdefault(out_key, normalized)
                        elif out_key in {"keywords", "author"} and isinstance(value, list):
                            metadata.setdefault(out_key, ", ".join(str(v) for v in value[:50]))
                        else:
                            metadata.setdefault(out_key, json_safe(value))
        # Extract links from a bounded text preview.
        preview_limit = min(len(text), max(200_000, int(context.option("max_text_chars", 500_000) or 500_000)))
        text_preview = text[:preview_limit]
        entities = extract_entities(text_preview)
        links = [{"url": url, "text": "", "type": "json_value"} for url in entities.get("urls", [])]
        preview_payload = json_safe(parsed) if len(raw) <= 500_000 else None
        top_keys = list(parsed.keys())[:200] if isinstance(parsed, dict) else []
        data: dict[str, Any] = {
            "format": "jsonl" if jsonl else "json",
            "encoding": encoding,
            "bytes_read": len(raw),
            "root_type": root_type,
            "root_length": len(parsed) if isinstance(parsed, (list, dict)) else None,
            "top_level_keys": top_keys,
            "record_count": len(values) if jsonl else (len(parsed) if isinstance(parsed, list) else None),
            "node_count_estimate": node_count,
            "max_depth_estimate": max_depth,
            "structure": structure,
            "structure_truncated": node_budget[0] <= 0,
            "tables": tables,
            "duplicate_keys": sorted(set(duplicates)),
            "metadata": metadata,
            "entities": entities,
            "timestamps": {"created": metadata.get("created"), "modified": metadata.get("modified")},
            "data_preview": preview_payload,
            "data_preview_omitted_reason": None if preview_payload is not None else "Document exceeds 500 KB; only structure and tables are included.",
            "valid": True,
        }
        result.data = data
        result.tables = tables
        result.links = links[: int(context.option("max_links", 2000) or 2000)]
        result.text = truncate_text(text_preview, context.max_text_chars) if len(text) <= 200_000 else ""
        result.metadata = metadata
        if result.data["structure_truncated"]:
            result.warn("JSON structure tree reached its node budget and was truncated.")
        if node_count >= 200_000:
            result.warn("JSON node count reached the analysis cap; counts are lower bounds.")
        return result

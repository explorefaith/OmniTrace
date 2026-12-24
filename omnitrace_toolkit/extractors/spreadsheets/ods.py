"""OpenDocument Spreadsheet (.ods) extraction via direct ZIP/XML parsing."""

from __future__ import annotations

import zipfile
from typing import Any

from omnitrace_toolkit.core.utils import extract_entities, json_safe
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.documents.other import NS, _odf_metadata, _odf_text, _q, _read_xml


def column_letter(index: int) -> str:
    """Convert a zero-based column index to spreadsheet letters."""
    letters = ""
    value = index + 1
    while value > 0:
        value, remainder = divmod(value - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _cell_value(cell: Any) -> tuple[Any, str | None]:
    formula = cell.get(_q("table", "formula"))
    value_type = cell.get(_q("office", "value-type"))
    value: Any = None
    if value_type in {"float", "percentage", "currency"}:
        raw = cell.get(_q("office", "value"))
        try:
            number = float(raw) if raw is not None else None
            value = int(number) if number is not None and number.is_integer() else number
        except (TypeError, ValueError):
            value = raw
    elif value_type == "boolean":
        value = (cell.get(_q("office", "boolean-value")) or "").lower() == "true"
    elif value_type == "date":
        value = cell.get(_q("office", "date-value"))
    elif value_type == "time":
        value = cell.get(_q("office", "time-value"))
    elif value_type == "string":
        value = cell.get(_q("office", "string-value"))
    if value is None:
        paragraphs = [_odf_text(child) for child in cell if child.tag in {_q("text", "p"), _q("text", "h")}]
        text = "\n".join(p for p in paragraphs if p)
        if text:
            value = text
        elif value_type is None:
            value = None
    return value, formula


class OdsExtractor(BaseExtractor):
    name = "ods"
    display_name = "OpenDocument Spreadsheet"
    category = "spreadsheet"
    provenance = "embedded"
    description = "ODS sheets, hidden sheets, values, formulas, repeated cells and metadata."
    steps = ("ods", "spreadsheet", "sheets", "cells", "formulas", "metadata", "tables")

    def availability(self) -> tuple[bool, str]:
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        max_scan_rows = int(context.option("spreadsheet_max_scan_rows", 2000) or 2000)
        max_preview_rows = context.max_table_rows
        max_cols = int(context.option("spreadsheet_max_columns", 100) or 100)
        max_formulas = int(context.option("spreadsheet_max_formulas", 1000) or 1000)
        sheets: list[dict[str, Any]] = []
        all_formulas: list[dict[str, Any]] = []
        tables_out: list[dict[str, Any]] = []
        hidden_sheets: list[str] = []
        metadata: dict[str, Any] = {}
        truncated_any = False

        with zipfile.ZipFile(context.path) as archive:
            content = _read_xml(archive, "content.xml")
            meta_root = _read_xml(archive, "meta.xml")
            if content is None:
                raise RuntimeError("ODS archive has no content.xml")
            metadata = _odf_metadata(meta_root) if meta_root is not None else {}
            spreadsheet = content.find(f".//{_q('office', 'spreadsheet')}")
            if spreadsheet is None:
                raise RuntimeError("ODS content.xml has no office:spreadsheet element")
            for table in spreadsheet.findall(_q("table", "table")):
                name = table.get(_q("table", "name")) or f"Sheet{len(sheets) + 1}"
                display = table.get(_q("table", "display")) or "true"
                hidden = display.lower() == "false"
                if hidden:
                    hidden_sheets.append(name)
                    result.warn(f"Hidden sheet detected: {name!r}.")
                preview: list[list[Any]] = []
                rows_scanned = 0
                row_truncated = False
                col_truncated = False
                non_empty_cells = 0
                formula_count = 0
                for row in table.iter(_q("table", "table-row")):
                    repeat_raw = row.get(_q("table", "number-rows-repeated")) or "1"
                    try:
                        repeat = max(1, int(repeat_raw))
                    except ValueError:
                        repeat = 1
                    values: list[Any] = []
                    for cell in row:
                        if cell.tag not in {_q("table", "table-cell"), _q("table", "covered-table-cell")}:
                            continue
                        cell_repeat_raw = cell.get(_q("table", "number-columns-repeated")) or "1"
                        try:
                            cell_repeat = max(1, int(cell_repeat_raw))
                        except ValueError:
                            cell_repeat = 1
                        value, formula = _cell_value(cell)
                        if cell_repeat > 1 and len(values) + cell_repeat > max_cols:
                            col_truncated = True
                        for offset in range(min(cell_repeat, max(0, max_cols - len(values)))):
                            col_index = len(values)
                            if formula:
                                formula_count += 1
                                if len(all_formulas) < max_formulas:
                                    coordinate = f"{column_letter(col_index)}{rows_scanned + 1}"
                                    all_formulas.append(
                                        {
                                            "sheet": name,
                                            "cell": coordinate,
                                            "formula": formula,
                                            "cached_value": json_safe(value),
                                        }
                                    )
                            values.append(json_safe(value))
                            if value is not None and value != "":
                                non_empty_cells += 1
                        if len(values) >= max_cols:
                            break
                    if len(values) > max_cols:
                        values = values[:max_cols]
                    has_content = any(v is not None and v != "" for v in values)
                    if repeat > 1 and rows_scanned + repeat > max_scan_rows:
                        row_truncated = True
                    allowed = min(repeat, max(0, max_scan_rows - rows_scanned))
                    for _ in range(allowed):
                        if rows_scanned >= max_scan_rows:
                            break
                        if len(preview) < max_preview_rows:
                            preview.append(list(values))
                        rows_scanned += 1
                    if rows_scanned >= max_scan_rows:
                        row_truncated = True
                        break
                # Trim preview to widest non-empty column.
                width = max(
                    (max((i + 1 for i, v in enumerate(r) if v not in (None, "")), default=0) for r in preview),
                    default=0,
                )
                preview = [r[: max(width, 1)] for r in preview]
                headers = preview[0] if preview else []
                non_empty_rows = sum(1 for r in preview if any(v not in (None, "") for v in r))
                sheet_truncated = row_truncated or col_truncated or len(preview) >= max_preview_rows and rows_scanned > max_preview_rows
                truncated_any = truncated_any or sheet_truncated
                sheet = {
                    "name": name,
                    "hidden": hidden,
                    "state": "hidden" if hidden else "visible",
                    "rows_analyzed": rows_scanned,
                    "columns_analyzed": width,
                    "non_empty_rows": non_empty_rows,
                    "non_empty_cells": non_empty_cells,
                    "formula_count": formula_count,
                    "headers": headers,
                    "rows": preview,
                    "truncated": sheet_truncated,
                }
                sheets.append(sheet)
                tables_out.append(
                    {
                        "sheet": name,
                        "row_count": rows_scanned,
                        "column_count": width,
                        "headers": headers,
                        "rows": preview,
                        "truncated": sheet_truncated,
                    }
                )
            images = [n for n in archive.namelist() if n.lower().startswith(("pictures/", "media/", "object"))]

        if truncated_any:
            result.warn(f"ODS scanning was capped at {max_scan_rows} rows x {max_cols} columns per sheet.")
        if len(all_formulas) >= max_formulas:
            result.warn(f"Formula extraction capped at {max_formulas} entries.")
        result.data = {
            "metadata": metadata,
            "sheet_count": len(sheets),
            "sheets": sheets,
            "hidden_sheets": hidden_sheets,
            "tables": tables_out,
            "formulas": all_formulas,
            "formula_count": sum(s["formula_count"] for s in sheets),
            "media_or_objects": images[:200],
            "scan_truncated": truncated_any,
            "timestamps": {"created": metadata.get("created"), "modified": metadata.get("modified")},
            "note": "ODS formulas are reported as stored (OpenFormula syntax) with cached cell values; nothing was evaluated.",
        }
        result.tables = tables_out
        result.metadata = metadata
        if not sheets:
            result.warn("ODS workbook contains no sheets.")
        return result

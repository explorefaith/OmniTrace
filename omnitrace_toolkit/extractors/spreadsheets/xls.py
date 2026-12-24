"""Legacy Excel .xls extraction via the optional xlrd library."""

from __future__ import annotations

from typing import Any

from omnitrace_toolkit.core.utils import json_safe
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult


def _require_xlrd():
    try:
        import xlrd  # type: ignore

        return xlrd
    except ImportError as exc:
        raise DependencyUnavailable("xlrd", "legacy .xls extraction") from exc


class XlsExtractor(BaseExtractor):
    name = "xls"
    display_name = "Legacy Excel Workbook (.xls)"
    category = "spreadsheet"
    provenance = "embedded"
    description = "BIFF .xls sheets, hidden sheets, cell values and dates (formula text unavailable)."
    steps = ("xls", "spreadsheet", "sheets", "cells", "metadata", "tables")
    required_modules = ("xlrd",)

    def availability(self) -> tuple[bool, str]:
        try:
            _require_xlrd()
            return True, "ready"
        except DependencyUnavailable as exc:
            return False, str(exc)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        xlrd = _require_xlrd()
        result = self._result(provenance="embedded")
        workbook = xlrd.open_workbook(filename=str(context.path), on_demand=True)
        max_scan_rows = int(context.option("spreadsheet_max_scan_rows", 2000) or 2000)
        max_preview_rows = context.max_table_rows
        max_cols = int(context.option("spreadsheet_max_columns", 100) or 100)
        sheets: list[dict[str, Any]] = []
        tables_out: list[dict[str, Any]] = []
        hidden_sheets: list[str] = []
        truncated_any = False
        try:
            for sheet in workbook.sheets():
                visibility = int(getattr(sheet, "visibility", 0) or 0)
                hidden = visibility != 0
                if hidden:
                    hidden_sheets.append(sheet.name)
                    result.warn(f"Hidden sheet detected: {sheet.name!r}.")
                rows_scan = min(sheet.nrows, max_scan_rows)
                cols_scan = min(sheet.ncols, max_cols)
                if sheet.nrows > rows_scan or sheet.ncols > cols_scan:
                    truncated_any = True
                preview: list[list[Any]] = []
                non_empty_cells = 0
                non_empty_rows = 0
                for r in range(rows_scan):
                    if len(preview) < max_preview_rows:
                        row_values: list[Any] = []
                        row_has = False
                    else:
                        row_values = None
                    for c in range(cols_scan):
                        cell = sheet.cell(r, c)
                        ctype = cell.ctype
                        value: Any = cell.value
                        if ctype == xlrd.XL_CELL_DATE:
                            try:
                                value = xlrd.xldate_as_datetime(cell.value, workbook.datemode).isoformat()
                            except Exception:  # noqa: BLE001
                                value = cell.value
                        elif ctype == xlrd.XL_CELL_BOOLEAN:
                            value = bool(cell.value)
                        elif ctype == xlrd.XL_CELL_ERROR:
                            value = f"#ERROR({int(cell.value)})"
                        elif ctype == xlrd.XL_CELL_EMPTY or ctype == xlrd.XL_CELL_BLANK:
                            value = None
                        if value is not None and value != "":
                            non_empty_cells += 1
                            row_has = True
                        if row_values is not None:
                            row_values.append(json_safe(value))
                    if row_values is not None:
                        if row_has:
                            non_empty_rows += 1
                        preview.append(row_values)
                width = max((len([v for v in r if v not in (None, "")]) for r in preview), default=0)
                preview = [r[: max(width, 1)] for r in preview]
                headers = preview[0] if preview else []
                sheet_truncated = sheet.nrows > rows_scan or sheet.ncols > cols_scan or sheet.nrows > max_preview_rows
                sheet_info = {
                    "name": sheet.name,
                    "state": "hidden" if hidden else "visible",
                    "hidden": hidden,
                    "declared_row_count": sheet.nrows,
                    "declared_column_count": sheet.ncols,
                    "rows_analyzed": rows_scan,
                    "columns_analyzed": cols_scan,
                    "non_empty_rows": non_empty_rows,
                    "non_empty_cells": non_empty_cells,
                    "headers": headers,
                    "rows": preview,
                    "truncated": sheet_truncated,
                }
                sheets.append(sheet_info)
                tables_out.append(
                    {
                        "sheet": sheet.name,
                        "row_count": sheet.nrows,
                        "column_count": sheet.ncols,
                        "headers": headers,
                        "rows": preview,
                        "truncated": sheet_truncated,
                    }
                )
        finally:
            workbook.release_resources()
        if truncated_any:
            result.warn(f"XLS scanning was capped at {max_scan_rows} rows x {max_cols} columns per sheet.")
        result.warn("Legacy .xls formula expressions are not exposed by xlrd; cached cell values are shown.")
        result.warn("Legacy .xls OLE document-summary metadata is not parsed by this backend.")
        metadata: dict[str, Any] = {"sheet_count": len(sheets), "sheets": [s["name"] for s in sheets]}
        if hidden_sheets:
            metadata["hidden_sheets"] = hidden_sheets
        result.data = {
            "metadata": {},
            "sheet_count": len(sheets),
            "sheets": sheets,
            "hidden_sheets": hidden_sheets,
            "tables": tables_out,
            "scan_truncated": truncated_any,
            "formula_text_available": False,
            "timestamps": {"created": None, "modified": None},
        }
        result.tables = tables_out
        result.metadata = metadata
        if not sheets:
            result.warn("Workbook contains no sheets.")
        return result

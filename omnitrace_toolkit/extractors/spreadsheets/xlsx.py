"""XLSX / XLSM workbook intelligence using openpyxl (macros are never executed)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import json_safe, timestamp_to_iso
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult


def _require_openpyxl():
    try:
        import openpyxl  # type: ignore

        return openpyxl
    except ImportError as exc:
        raise DependencyUnavailable("openpyxl", "XLSX extraction") from exc


def _format_cell_value(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:  # noqa: BLE001
            pass
    return json_safe(value)


def _has_vba(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            names = {n.lower() for n in archive.namelist()}
            return "xl/vbaproject.bin" in names or any("vbadata" in n for n in names)
    except (zipfile.BadZipFile, OSError):
        return False


class XlsxExtractor(BaseExtractor):
    name = "xlsx"
    display_name = "Excel Workbook Intelligence"
    category = "spreadsheet"
    provenance = "embedded"
    description = "Sheets (including hidden), cells, formulas with cached values, tables, merges and workbook metadata."
    steps = ("xlsx", "spreadsheet", "sheets", "cells", "formulas", "metadata", "tables")
    required_modules = ("openpyxl",)

    def availability(self) -> tuple[bool, str]:
        try:
            _require_openpyxl()
            return True, "ready"
        except DependencyUnavailable as exc:
            return False, str(exc)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        openpyxl = _require_openpyxl()
        result = self._result(provenance="embedded")
        path = context.path
        try:
            wb_formula = openpyxl.load_workbook(filename=str(path), read_only=False, data_only=False, keep_vba=False, keep_links=False)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Unable to open workbook: {type(exc).__name__}: {exc}") from exc

        max_scan_rows = int(context.option("spreadsheet_max_scan_rows", 2000) or 2000)
        max_preview_rows = context.max_table_rows
        max_cols = int(context.option("spreadsheet_max_columns", 100) or 100)
        max_formulas = int(context.option("spreadsheet_max_formulas", 1000) or 1000)

        # First pass: detect formulas and collect coordinates that need cached values.
        formula_coords: list[tuple[str, str]] = []
        try:
            for ws in wb_formula.worksheets:
                scan_rows = min(ws.max_row or 0, max_scan_rows)
                scan_cols = min(ws.max_column or 0, max_cols)
                for row in ws.iter_rows(min_row=1, max_row=scan_rows, max_col=scan_cols):
                    for cell in row:
                        if cell.data_type == "f" or (isinstance(cell.value, str) and cell.value.startswith("=")):
                            formula_coords.append((ws.title, cell.coordinate))
                            if len(formula_coords) >= max_formulas:
                                break
                    if len(formula_coords) >= max_formulas:
                        break
                if len(formula_coords) >= max_formulas:
                    break
        except Exception as exc:  # noqa: BLE001
            result.warn(f"Formula scan warning: {type(exc).__name__}: {exc}")

        cached_values: dict[tuple[str, str], Any] = {}
        wb_values = None
        if formula_coords:
            try:
                wb_values = openpyxl.load_workbook(filename=str(path), read_only=True, data_only=True, keep_vba=False, keep_links=False)
                needed_by_sheet: dict[str, set[str]] = {}
                for sheet_name, coordinate in formula_coords:
                    needed_by_sheet.setdefault(sheet_name, set()).add(coordinate)
                for sheet_name, coords in needed_by_sheet.items():
                    if sheet_name in wb_values.sheetnames:
                        ws_val = wb_values[sheet_name]
                        for row in ws_val.iter_rows():
                            for cell in row:
                                coordinate = getattr(cell, "coordinate", None)
                                if coordinate in coords:
                                    cached_values[(sheet_name, coordinate)] = _format_cell_value(getattr(cell, "value", None))
            except Exception as exc:  # noqa: BLE001
                result.warn(f"Cached formula values could not be loaded: {type(exc).__name__}: {exc}")

        props = wb_formula.properties
        metadata: dict[str, Any] = {}
        for attr, key in (
            ("title", "title"),
            ("creator", "author"),
            ("subject", "subject"),
            ("description", "description"),
            ("keywords", "keywords"),
            ("category", "category"),
            ("lastModifiedBy", "last_modified_by"),
            ("company", "company"),
            ("manager", "manager"),
            ("contentStatus", "content_status"),
            ("language", "language"),
            ("version", "version"),
            ("revision", "revision"),
            ("identifier", "identifier"),
        ):
            value = getattr(props, attr, None)
            if value is not None and str(value).strip():
                metadata[key] = json_safe(value) if not isinstance(value, str) else value.strip()
        created = timestamp_to_iso(getattr(props, "created", None))
        modified = timestamp_to_iso(getattr(props, "modified", None))
        if created:
            metadata["created"] = created
        if modified:
            metadata["modified"] = modified
        if getattr(props, "lastPrinted", None):
            printed = timestamp_to_iso(props.lastPrinted)
            if printed:
                metadata["last_printed"] = printed

        sheets: list[dict[str, Any]] = []
        tables_out: list[dict[str, Any]] = []
        all_formulas: list[dict[str, Any]] = []
        hidden_sheets: list[str] = []
        total_non_empty = 0
        scan_truncated = False
        try:
            for ws in wb_formula.worksheets:
                state = str(getattr(ws, "sheet_state", "visible") or "visible")
                hidden = state.lower() != "visible"
                if hidden:
                    hidden_sheets.append(ws.title)
                declared_rows = int(ws.max_row or 0)
                declared_cols = int(ws.max_column or 0)
                scan_rows = min(declared_rows, max_scan_rows)
                scan_cols = min(declared_cols, max_cols)
                if declared_rows > scan_rows or declared_cols > scan_cols:
                    scan_truncated = True
                rows_preview: list[list[Any]] = []
                non_empty_rows = 0
                non_empty_cells = 0
                formula_count = 0
                rows_examined = 0
                for row_index, row in enumerate(
                    ws.iter_rows(min_row=1, max_row=scan_rows, max_col=scan_cols), start=1
                ):
                    rows_examined = row_index
                    values: list[Any] = []
                    row_has_value = False
                    for cell in row:
                        raw = cell.value
                        formatted = _format_cell_value(raw)
                        is_formula = cell.data_type == "f" or (isinstance(raw, str) and raw.startswith("="))
                        if is_formula:
                            formula_count += 1
                            cached = cached_values.get((ws.title, cell.coordinate))
                            formula_text = formatted if isinstance(formatted, str) else str(formatted)
                            values.append(formula_text)
                            if len(all_formulas) < max_formulas:
                                all_formulas.append(
                                    {
                                        "sheet": ws.title,
                                        "cell": cell.coordinate,
                                        "formula": formula_text,
                                        "cached_value": cached,
                                        "number_format": cell.number_format,
                                    }
                                )
                            row_has_value = True
                            non_empty_cells += 1
                        else:
                            values.append(formatted)
                            if formatted is not None and formatted != "":
                                row_has_value = True
                                non_empty_cells += 1
                    if row_has_value:
                        non_empty_rows += 1
                    if len(rows_preview) < max_preview_rows:
                        rows_preview.append(values)
                    if row_index >= scan_rows and len(rows_preview) >= max_preview_rows:
                        continue
                # Trim trailing empty columns from preview.
                width = max((len([v for v in r if v is not None and v != ""]) for r in rows_preview), default=0)
                trimmed_preview = [r[: max(width, 1)] for r in rows_preview]
                headers = trimmed_preview[0] if trimmed_preview else []
                sheet_tables: list[dict[str, Any]] = []
                try:
                    for table in getattr(ws, "tables", {}).values():
                        table_info = {
                            "name": getattr(table, "displayName", None) or getattr(table, "name", ""),
                            "ref": getattr(table, "ref", ""),
                            "columns": [getattr(col, "name", "") for col in getattr(table, "tableColumns", [])][:max_cols],
                        }
                        sheet_tables.append(table_info)
                        tables_out.append({"sheet": ws.title, **table_info})
                except Exception:  # noqa: BLE001
                    pass
                merged: list[str] = []
                try:
                    merged = [str(rng) for rng in list(ws.merged_cells.ranges)[:200]]
                except Exception:  # noqa: BLE001
                    pass
                defined_tables = sheet_tables
                sheet_payload: dict[str, Any] = {
                    "name": ws.title,
                    "state": state,
                    "hidden": hidden,
                    "declared_row_count": declared_rows,
                    "declared_column_count": declared_cols,
                    "rows_analyzed": min(declared_rows, scan_rows),
                    "columns_analyzed": min(declared_cols, scan_cols),
                    "non_empty_rows": non_empty_rows,
                    "non_empty_cells": non_empty_cells,
                    "formula_count": formula_count,
                    "headers": headers,
                    "rows": trimmed_preview,
                    "tables": defined_tables,
                    "merged_cells": merged,
                    "max_row_fully_scanned": declared_rows <= scan_rows,
                    "max_column_fully_scanned": declared_cols <= scan_cols,
                    "freeze_panes": str(ws.freeze_panes) if ws.freeze_panes else None,
                    "auto_filter": str(ws.auto_filter.ref) if ws.auto_filter and ws.auto_filter.ref else None,
                }
                sheets.append(sheet_payload)
                total_non_empty += non_empty_cells
                if hidden:
                    result.warn(f"Hidden sheet detected: {ws.title!r} (state: {state}).")
        finally:
            wb_formula.close()
            if wb_values is not None:
                wb_values.close()

        # Defined names.
        defined_names: list[dict[str, Any]] = []
        try:
            for name_obj in list(wb_formula.defined_names.values())[:200] if hasattr(wb_formula.defined_names, "values") else []:
                defined_names.append({"name": getattr(name_obj, "name", ""), "value": getattr(name_obj, "attr_text", "")})
        except Exception:  # noqa: BLE001
            pass

        has_vba = _has_vba(path)
        if has_vba:
            result.warn("Workbook contains VBA macro project data. Macros were not executed or extracted.")
        if scan_truncated:
            result.warn(
                f"Large workbook: scanning was capped at {max_scan_rows} rows x {max_cols} columns per sheet; "
                "declared dimensions may be larger."
            )
        if len(all_formulas) >= max_formulas:
            result.warn(f"Formula extraction capped at {max_formulas} entries.")

        external_links = []
        try:
            external_links = [str(getattr(link, "Target", link)) for link in getattr(wb_formula, "_external_links", []) or []][:100]
        except Exception:  # noqa: BLE001
            pass
        if external_links:
            result.warn("Workbook contains external links; links were listed but not fetched.")

        result.data = {
            "metadata": metadata,
            "sheet_count": len(sheets),
            "sheets": sheets,
            "hidden_sheets": hidden_sheets,
            "formulas": all_formulas,
            "formula_count": sum(s["formula_count"] for s in sheets),
            "tables": tables_out,
            "defined_names": defined_names,
            "has_macros": has_vba,
            "external_links": external_links,
            "non_empty_cells_total": total_non_empty,
            "scan_truncated": scan_truncated,
            "timestamps": {"created": created, "modified": modified},
            "note": "Formulas are reported as text with cached values where available; nothing was recalculated or executed.",
        }
        result.tables = [
            {
                "sheet": sheet["name"],
                "row_count": sheet["rows_analyzed"],
                "column_count": sheet["columns_analyzed"],
                "headers": sheet["headers"],
                "rows": sheet["rows"],
            }
            for sheet in sheets
        ]
        sheet_names = [sheet["name"] for sheet in sheets]
        norm_metadata = dict(metadata)
        norm_metadata["sheet_count"] = len(sheets)
        norm_metadata["sheets"] = sheet_names
        if hidden_sheets:
            norm_metadata["hidden_sheets"] = hidden_sheets
        if has_vba:
            norm_metadata["has_macros"] = True
        result.metadata = norm_metadata
        if not sheets:
            result.warn("Workbook contains no worksheets.")
        return result

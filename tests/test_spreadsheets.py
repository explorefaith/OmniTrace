from __future__ import annotations

from pathlib import Path

from omnitrace_toolkit.core.engine import OmniTraceEngine


def test_xlsx_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_spreadsheet.xlsx", options={"ocr_enabled": False})
    assert result.file_type.kind == "xlsx"
    assert result.metadata["title"] == "OmniTrace Sample Workbook"
    assert result.metadata["author"] == "Dave Example"
    assert result.metadata["sheet_count"] == 3
    assert result.metadata["hidden_sheets"] == ["InternalNotes"]
    assert any("Hidden sheet" in w for w in result.warnings)
    section = result.sections["xlsx"]
    sheets = {s["name"]: s for s in section["sheets"]}
    assert sheets["Sales"]["state"] == "visible"
    assert sheets["InternalNotes"]["hidden"] is True
    sales = sheets["Sales"]
    assert sales["headers"] == ["Region", "Units", "Price", "Revenue"]
    assert sales["rows"][1] == ["North", 10, 12.5, "=B2*C2"]
    assert sales["formula_count"] == 5
    formulas = {f["cell"]: f for f in section["formulas"]}
    assert formulas["D2"]["formula"] == "=B2*C2"
    assert formulas["B6"]["formula"] == "=SUM(B2:B4)"
    assert "cached_value" in formulas["D2"]
    assert section["has_macros"] is False
    assert len(section["tables"]) == 0  # no Excel ListObjects, only cell tables
    assert len(result.tables) == 3


def test_xlsx_macro_detection_without_execution(engine, tmp_path):
    # Build a minimal OOXML package with a fake vbaProject.bin marker.
    from openpyxl import Workbook

    path = tmp_path / "macro.xlsm"
    wb = Workbook()
    wb.active["A1"] = "hello"
    wb.save(path)
    # Inject a fake vbaProject.bin member into the ZIP container.
    import zipfile

    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("xl/vbaProject.bin", b"NOT REAL VBA - must never be executed")
    result = engine.analyze(path, options={"ocr_enabled": False})
    assert result.file_type.kind == "xlsx"
    section = result.sections["xlsx"]
    assert section["has_macros"] is True
    assert any("macro" in w.lower() for w in result.warnings)
    # The fake VBA bytes must not appear anywhere in the extraction output.
    assert "NOT REAL VBA" not in result.model_dump_json()


def test_csv_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_data.csv", options={"ocr_enabled": False})
    assert result.file_type.kind == "csv"
    section = result.sections["csv"]
    assert section["delimiter"] == ","
    assert section["total_rows"] == 4
    assert section["data_rows"] == 3
    assert section["headers"] == ["id", "name", "email", "score"]
    assert section["rows"][0] == ["1", "Alice", "alice@example.com", "98"]
    assert section["field_statistics"][0]["name"] == "id"
    assert len(result.tables) == 1
    assert result.tables[0]["data_row_count"] == 3
    assert "alice@example.com" in section["entities"]["emails"]


def test_tsv_and_semicolon_and_ragged(engine, tmp_path):
    tsv = tmp_path / "data.tsv"
    tsv.write_text("a\tb\tc\n1\t2\t3\n4\t5\n", encoding="utf-8")
    result = engine.analyze(tsv, options={"ocr_enabled": False})
    section = result.sections["csv"]
    assert section["delimiter"] == "\t"
    assert section["headers"] == ["a", "b", "c"]
    assert section["ragged_rows"] == 1
    assert any("ragged" in w.lower() for w in result.warnings)
    semi = tmp_path / "semi.csv"
    semi.write_text("a;b\n1;2\n", encoding="utf-8")
    result2 = engine.analyze(semi, options={"ocr_enabled": False})
    assert result2.sections["csv"]["delimiter"] == ";"


def test_ods_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_workbook.ods", options={"ocr_enabled": False})
    assert result.file_type.kind == "ods"
    assert result.metadata["title"] == "OmniTrace Sample ODS"
    section = result.sections["ods"]
    assert section["sheet_count"] == 1
    sheet = section["sheets"][0]
    assert sheet["name"] == "Inventory"
    assert sheet["headers"] == ["Item", "Quantity", "Unit Price"]
    assert sheet["rows"][1] == ["Sensor", 12, 4.5]
    assert sheet["formula_count"] == 1
    formula = section["formulas"][0]
    assert formula["cell"] == "B5"
    assert formula["formula"] == "of:=SUM([.B2:.B4])"
    assert formula["cached_value"] == 47
    assert len(result.tables) == 1


def test_spreadsheet_workflow_runs(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_spreadsheet.xlsx", workflow="spreadsheet_full")
    assert result.workflow == "spreadsheet_full"
    assert [r.name for r in result.extractors] == ["xlsx", "sidecar_notes"]
    assert result.sections["xlsx"]["sheet_count"] == 3


def test_spreadsheet_export_csv_and_json(engine, examples_dir, tmp_path):
    import csv
    import json

    from omnitrace_toolkit.extractors.spreadsheets.export import export_sheets, extract_sheet_payloads

    result = engine.analyze(examples_dir / "sample_spreadsheet.xlsx", options={"ocr_enabled": False})
    payloads = extract_sheet_payloads(result)
    assert [p["name"] for p in payloads] == ["Sales", "InternalNotes", "PublicNotes"]
    sales = payloads[0]
    assert sales["headers"] == ["Region", "Units", "Price", "Revenue"]
    assert sales["rows"][0] == ["North", 10, 12.5, "=B2*C2"]
    out = tmp_path / "exported"
    paths = export_sheets(result, out, ("csv", "json"))
    assert len(paths) == 6
    csv_files = sorted(out.glob("*Sales*.csv"))
    assert len(csv_files) == 1
    with csv_files[0].open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ["Region", "Units", "Price", "Revenue"]
    assert rows[1] == ["North", "10", "12.5", "=B2*C2"]
    json_files = sorted(out.glob("*Sales*.json"))
    assert len(json_files) == 1
    payload = json.loads(json_files[0].read_text(encoding="utf-8"))
    assert payload["sheet"] == "Sales"
    assert payload["source_format"] == "xlsx"
    assert payload["row_count"] == 5
    assert payload["rows"][0][0] == "North"
    # Never overwrite existing exports.
    paths2 = export_sheets(result, out, ("csv",))
    assert all(p not in paths for p in paths2)
    assert len(list(out.glob("*Sales*.csv"))) == 2


def test_csv_and_ods_sheet_export(engine, examples_dir, tmp_path):
    import csv
    import json

    from omnitrace_toolkit.extractors.spreadsheets.export import export_sheets, extract_sheet_payloads

    csv_result = engine.analyze(examples_dir / "sample_data.csv", options={"ocr_enabled": False})
    payloads = extract_sheet_payloads(csv_result)
    assert len(payloads) == 1
    assert payloads[0]["headers"] == ["id", "name", "email", "score"]
    assert payloads[0]["rows"][0] == ["1", "Alice", "alice@example.com", "98"]
    paths = export_sheets(csv_result, tmp_path / "csv_out", ("csv", "json"))
    assert len(paths) == 2
    ods_result = engine.analyze(examples_dir / "sample_workbook.ods", options={"ocr_enabled": False})
    ods_payloads = extract_sheet_payloads(ods_result)
    assert ods_payloads[0]["name"] == "Inventory"
    assert ods_payloads[0]["rows"][0] == ["Sensor", 12, 4.5]
    out = tmp_path / "ods_out"
    ods_paths = export_sheets(ods_result, out, ("json",))
    assert len(ods_paths) == 1
    data = json.loads(ods_paths[0].read_text(encoding="utf-8"))
    assert data["source_format"] == "ods"
    assert data["rows"][1] == ["Cable", 30, 1.25]

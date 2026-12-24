from __future__ import annotations

import csv
import json
from pathlib import Path

from omnitrace_toolkit.reports.csv_report import CSV_COLUMNS
from omnitrace_toolkit.reports.generator import generate_batch_outputs, generate_reports
from omnitrace_toolkit.reports.html_report import render_html
from omnitrace_toolkit.reports.json_report import render_json
from omnitrace_toolkit.reports.text_report import render_result_text
from omnitrace_toolkit.tools.batch_processor import BatchProcessor


def test_generate_all_report_formats(engine, examples_dir, tmp_path):
    result = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": False})
    paths = generate_reports(result, tmp_path / "out", ["json", "csv", "txt", "html"])
    assert len(paths) == 4
    suffixes = sorted(p.suffix for p in paths)
    assert suffixes == [".csv", ".html", ".json", ".txt"]
    for path in paths:
        assert path.exists() and path.stat().st_size > 200
    # Unique naming: generating again never overwrites.
    paths2 = generate_reports(result, tmp_path / "out", ["json"])
    assert paths2[0].exists() and paths2[0] != next(p for p in paths if p.suffix == ".json")


def test_json_report_contents(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": False})
    payload = json.loads(render_json(result))
    assert payload["report"]["generator"] == "OmniTrace"
    assert payload["report"]["generator_version"] == "1.0.0"
    assert payload["report"]["tagline"] == "Explore. Extract. Understand."
    assert payload["report"]["creator"] == "@explorefaith"
    r = payload["result"]
    assert r["artifact"]["name"] == "sample_image.jpg"
    assert r["file_type"]["kind"] == "jpeg"
    assert r["metadata"]["camera_make"] == "OmniTrace Labs"
    assert r["field_provenance"]["camera_make"] == "embedded"
    assert r["gps"]["found"] is True
    assert r["hashes"]["sha256"]
    assert r["timestamps"]["timeline"]
    assert "ocr" in r["sections"]
    assert r["extractors"]
    assert r["missing_fields"] == []


def test_csv_report_columns_and_rows(engine, examples_dir, tmp_path):
    left = engine.analyze(examples_dir / "sample_data.json", options={"ocr_enabled": False})
    right = engine.analyze(examples_dir / "sample_plain.txt", options={"ocr_enabled": False})
    paths = generate_reports([left, right], tmp_path, ["csv"])
    assert len(paths) == 1
    with paths[0].open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == CSV_COLUMNS
        rows = list(reader)
    assert len(rows) == 2
    by_name = {row["file_name"]: row for row in rows}
    assert by_name["sample_data.json"]["detected_type"] == "json"
    assert by_name["sample_plain.txt"]["detected_type"] == "txt"
    assert by_name["sample_data.json"]["title"] == "OmniTrace Sample JSON"
    assert by_name["sample_data.json"]["sha256"]
    metadata = json.loads(by_name["sample_data.json"]["metadata_json"])
    assert metadata["author"] == "Alice Example"
    provenance = json.loads(by_name["sample_data.json"]["field_provenance_json"])
    assert provenance["title"] == "embedded"


def test_txt_report_branded_and_complete(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": False})
    text = render_result_text(result)
    assert "OMNITRACE  |  Explore. Extract. Understand." in text
    assert "OmniTrace Extraction Report" in text
    assert "FILE INFORMATION" in text
    assert "INTEGRITY HASHES" in text
    assert "EXTRACTED METADATA" in text
    assert "GPS LOCATION" in text
    assert "EXTRACTION ENGINES" in text
    assert "MISSING METADATA FIELDS" in text
    assert "WARNINGS & ERRORS" in text
    assert "camera_make [embedded]" in text
    assert "openstreetmap.org" in text
    assert "No embedded GPS" not in text
    assert "Creator: @explorefaith" in text
    assert result.hashes["sha256"] in text


def test_txt_report_missing_gps_explicit(engine, tmp_path):
    from PIL import Image

    path = tmp_path / "plain.png"
    Image.new("RGB", (32, 32), "blue").save(path)
    result = engine.analyze(path, options={"ocr_enabled": False})
    text = render_result_text(result)
    assert "No embedded GPS coordinates were found" in text
    assert "No location was inferred or invented" in text
    assert "gps_latitude" in text


def test_html_report_self_contained_and_escaped(engine, examples_dir, tmp_path):
    result = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": False})
    html = render_html(result)
    assert html.startswith("<!DOCTYPE html>")
    assert '<meta name="viewport"' in html
    assert "<style>" in html and "</style>" in html
    assert "http://" not in html.split("</style>")[0].replace("http://www.w3.org", "")  # no external CSS/JS links
    assert "OMNITRACE" in html and "Explore. Extract. Understand." in html
    assert "@explorefaith" in html
    assert "camera_make" in html and "embedded" in html
    assert "openstreetmap.org" in html
    assert "google.com/maps" in html
    assert "Integrity Hashes" in html
    assert "Structured Sections" in html
    assert "<script" not in html.lower()

    # HTML escaping of untrusted values (text + metadata + paths).
    evil = tmp_path / "evil_<script>alert(1)_end.txt"
    evil.write_text("<script>alert('xss')</script> & <b>bold</b>", encoding="utf-8")
    result2 = engine.analyze(evil, options={"ocr_enabled": False})
    html2 = render_html(result2)
    assert "<script>alert('xss')</script>" not in html2
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html2
    assert "evil_&lt;script&gt;alert(1)_end.txt" in html2


def test_html_report_no_gps_state(engine, tmp_path):
    from PIL import Image

    path = tmp_path / "plain.png"
    Image.new("RGB", (32, 32), "white").save(path)
    html = render_html(engine.analyze(path, options={"ocr_enabled": False}))
    assert "No embedded GPS coordinates were found" in html
    assert "openstreetmap.org" not in html
    assert "No location was inferred or invented" in html


def test_batch_reports_unique_names_for_same_stem(engine, examples_dir, tmp_path):
    processor = BatchProcessor(engine.config, engine)
    summary = processor.process([examples_dir / "sample_data.csv", examples_dir / "sample_data.json", examples_dir / "sample_data.xml"], options={"ocr_enabled": False})
    paths = generate_batch_outputs(summary, tmp_path / "batch_reports", ["json"])
    json_paths = [p for p in paths if p.suffix == ".json" and "batch_summary" not in p.name]
    assert len(json_paths) == 3
    assert len(set(json_paths)) == 3
    summary_paths = [p for p in paths if "batch_summary" in p.name]
    assert len(summary_paths) == 1
    summary_payload = json.loads(summary_paths[0].read_text(encoding="utf-8"))
    assert summary_payload["batch"]["total"] == 3
    assert summary_payload["batch"]["succeeded"] == 3


def test_report_unknown_format_rejected(engine, examples_dir, tmp_path):
    import pytest

    result = engine.analyze(examples_dir / "sample_plain.txt", options={"ocr_enabled": False})
    with pytest.raises(ValueError, match="Unsupported report format"):
        generate_reports(result, tmp_path, ["pdf"])
    with pytest.raises(ValueError):
        generate_reports([], tmp_path, ["json"])

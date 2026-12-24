from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omnitrace_toolkit.ui.cli import app

runner = CliRunner()


def invoke(*args: str):
    return runner.invoke(app, ["--no-color", *args], catch_exceptions=False)


def test_cli_version_and_help():
    version = invoke("--version")
    assert version.exit_code == 0
    assert "OmniTrace 1.0.0" in version.stdout
    assert "Explore. Extract. Understand." in version.stdout
    help_result = runner.invoke(app, ["--help"])
    assert help_result.exit_code == 0
    for command in ("scan", "image", "metadata", "batch", "hash", "compare", "report", "themes", "workflow", "plugins"):
        assert command in help_result.stdout


def test_cli_scan_print_json(examples_dir, isolated_user_config):
    result = invoke("scan", str(examples_dir / "sample_plain.txt"), "--no-ocr", "--print-json")
    assert result.exit_code == 0, result.stdout
    payload = json.loads(result.stdout)
    assert payload["file_type"]["kind"] == "txt"
    assert payload["hashes"]["sha256"]
    assert payload["artifact"]["name"] == "sample_plain.txt"
    assert "txt" in [e["name"] for e in payload["extractors"]]


def test_cli_image_and_reports(examples_dir, tmp_path):
    out = tmp_path / "reports"
    result = invoke("image", str(examples_dir / "sample_image.jpg"), "--no-ocr", "--format", "json,html", "--output", str(out))
    assert result.exit_code == 0, result.stdout
    assert "JPEG image" in result.stdout
    files = sorted(p.name for p in out.iterdir())
    assert any(name.endswith(".json") for name in files)
    assert any(name.endswith(".html") for name in files)
    # Category validation: a PDF is not an image.
    bad = invoke("image", str(examples_dir / "sample_document.pdf"), "--no-ocr")
    assert bad.exit_code == 2
    assert "not an image" in bad.stdout


def test_cli_metadata_document_spreadsheet_database(examples_dir):
    meta = invoke("metadata", str(examples_dir / "sample_document.pdf"), "--print-json")
    assert meta.exit_code == 0, meta.stdout
    payload = json.loads(meta.stdout)
    assert payload["metadata"]["title"] == "OmniTrace Sample Report"
    assert payload["workflow"] == "forensic_triage"
    doc = invoke("document", str(examples_dir / "sample_document.docx"), "--no-ocr", "--print-json")
    assert doc.exit_code == 0
    assert json.loads(doc.stdout)["file_type"]["kind"] == "docx"
    sheet = invoke("spreadsheet", str(examples_dir / "sample_spreadsheet.xlsx"), "--print-json")
    assert sheet.exit_code == 0
    assert json.loads(sheet.stdout)["metadata"]["hidden_sheets"] == ["InternalNotes"]
    db = invoke("database", str(examples_dir / "sample_database.sqlite"), "--print-json")
    assert db.exit_code == 0
    assert json.loads(db.stdout)["metadata"]["table_count"] == 2
    archive = invoke("archive", str(examples_dir / "sample_archive.zip"), "--print-json")
    assert archive.exit_code == 0
    assert json.loads(archive.stdout)["metadata"]["archive_format"] == "ZIP"


def test_cli_scan_custom_extractors_and_workflow(examples_dir):
    custom = invoke("scan", str(examples_dir / "sample_image.jpg"), "--extractors", "exif,gps,hash", "--no-ocr", "--print-json")
    assert custom.exit_code == 0, custom.stdout
    payload = json.loads(custom.stdout)
    assert [e["name"] for e in payload["extractors"]] == ["exif", "gps", "sidecar_notes"]
    assert payload["hashes"]
    both = invoke("scan", str(examples_dir / "sample_image.jpg"), "--workflow", "image_metadata", "--extractors", "exif")
    assert both.exit_code == 2
    missing_wf = invoke("scan", str(examples_dir / "sample_image.jpg"), "--workflow", "nope")
    assert missing_wf.exit_code == 1
    assert "Unknown workflow" in missing_wf.stdout


def test_cli_hash_and_verify(examples_dir):
    import hashlib

    path = examples_dir / "sample_plain.txt"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    hashed = invoke("hash", str(path), "--algorithms", "sha256")
    assert hashed.exit_code == 0
    assert digest in hashed.stdout
    verified = invoke("hash", str(path), "--verify", digest)
    assert verified.exit_code == 0
    assert "VERIFIED" not in verified.stdout  # panel shows Verified YES
    assert "YES" in verified.stdout
    mismatch = invoke("hash", str(path), "--verify", "0" * 64)
    assert mismatch.exit_code == 1
    assert "NO" in mismatch.stdout
    json_result = invoke("hash", str(path), "--verify", digest, "--print-json")
    assert json_result.exit_code == 0
    assert json.loads(json_result.stdout)["verified"] is True


def test_cli_compare_and_json_output(examples_dir, tmp_path):
    out_json = tmp_path / "compare.json"
    result = invoke("compare", str(examples_dir / "sample_data.json"), str(examples_dir / "sample_data.xml"), "--output-json", str(out_json))
    assert result.exit_code == 0, result.stdout
    assert "Metadata Comparison" in result.stdout
    assert out_json.exists()
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["comparison"]["identical"] is False
    assert payload["left_result"]["file_type"]["kind"] == "json"
    assert payload["right_result"]["file_type"]["kind"] == "xml"
    same = invoke("compare", str(examples_dir / "sample_plain.txt"), str(examples_dir / "sample_plain.txt"))
    assert same.exit_code == 0
    assert "No metadata, GPS, timestamp, section or text differences" in same.stdout


def test_cli_report_from_files_directory_and_existing_json(examples_dir, tmp_path):
    out1 = tmp_path / "r1"
    result = invoke("report", str(examples_dir / "sample_plain.txt"), str(examples_dir / "sample_data.csv"), "--format", "json,csv,txt,html", "--output", str(out1))
    assert result.exit_code == 0, result.stdout
    files = list(out1.iterdir())
    assert len([p for p in files if p.suffix == ".json"]) == 2
    assert len([p for p in files if p.suffix == ".csv"]) == 1
    assert len([p for p in files if p.suffix == ".txt"]) == 2
    assert len([p for p in files if p.suffix == ".html"]) == 2
    existing = next(p for p in files if p.suffix == ".json")
    out2 = tmp_path / "r2"
    rerender = invoke("report", str(existing), "--format", "html", "--output", str(out2))
    assert rerender.exit_code == 0, rerender.stdout
    assert len(list(out2.glob("*.html"))) == 1
    out3 = tmp_path / "r3"
    dir_result = invoke("report", str(examples_dir / "sample_plain.txt"), "--format", "json", "--output", str(out3))
    assert dir_result.exit_code == 0
    # Empty directory produces a clear error and exit code 1.
    empty = tmp_path / "empty"
    empty.mkdir()
    none = invoke("report", str(empty), "--format", "json", "--output", str(tmp_path / "r4"))
    assert none.exit_code == 1
    assert "No results" in none.stdout


def test_cli_workflow_lifecycle(examples_dir, tmp_path):
    listed = invoke("workflow", "list")
    assert listed.exit_code == 0
    assert "image_full" in listed.stdout
    created = invoke("workflow", "create", "cli_pipe", "--steps", "exif -> gps -> timestamp -> hash -> json_report", "--categories", "image", "--title", "CLI Pipe")
    assert created.exit_code == 0, created.stdout
    assert "cli_pipe" in invoke("workflow", "list").stdout
    shown = invoke("workflow", "show", "cli_pipe")
    assert "exif -> gps -> timestamp -> hash -> json_report" in shown.stdout
    out = tmp_path / "wf_out"
    ran = invoke("workflow", "run", "cli_pipe", str(examples_dir / "sample_image.jpg"), "--output", str(out), "--no-ocr")
    assert ran.exit_code == 0, ran.stdout
    assert any(p.suffix == ".json" for p in out.iterdir())
    deleted = invoke("workflow", "delete", "cli_pipe", "--yes")
    assert deleted.exit_code == 0
    assert "cli_pipe" not in invoke("workflow", "list").stdout
    reserved = invoke("workflow", "delete", "image_full", "--yes")
    assert reserved.exit_code == 1


def test_cli_plugins_themes_doctor_about_coords(examples_dir, tmp_path):
    plugins = invoke("plugins", "list")
    assert plugins.exit_code == 0
    assert "sidecar_notes" in plugins.stdout
    assert invoke("plugins", "disable", "sidecar_notes").exit_code == 0
    assert "no" in invoke("plugins", "list").stdout
    assert invoke("plugins", "enable", "sidecar_notes").exit_code == 0
    themes = invoke("themes")
    assert themes.exit_code == 0
    for name in ("classic", "dark", "monochrome", "high_contrast"):
        assert name in themes.stdout
    selected = invoke("themes", "--set", "dark")
    assert selected.exit_code == 0
    assert "Dark" in selected.stdout
    bad_theme = invoke("themes", "--set", "neon")
    assert bad_theme.exit_code == 2
    doctor = invoke("doctor")
    assert doctor.exit_code == 0
    assert "Extractor Modules" in doctor.stdout
    about = invoke("about")
    assert about.exit_code == 0
    assert "Version: 1.0.0" in about.stdout
    assert "github.com/explorefaith" in about.stdout
    coords = invoke("coords", "34.0522,-118.2437")
    assert coords.exit_code == 0
    assert "openstreetmap.org" in coords.stdout
    bad_coords = invoke("coords", "not-coords")
    assert bad_coords.exit_code == 2


def test_cli_extract_archive_safe(examples_dir, tmp_path):
    out = tmp_path / "archive_out"
    result = invoke("extract-archive", str(examples_dir / "sample_archive.zip"), "--output", str(out), "--yes")
    assert result.exit_code == 0, result.stdout
    assert (out / "docs" / "readme.txt").exists()
    assert (out / "nested.zip").exists()
    assert "Extracted 3 file(s)" in result.stdout
    # Non-empty destination is refused.
    again = invoke("extract-archive", str(examples_dir / "sample_archive.zip"), "--output", str(out), "--yes")
    assert again.exit_code == 1
    assert "not empty" in again.stdout.lower() or "must be empty" in again.stdout.lower()
    # Non-interactive confirmation is required.
    no_yes = runner.invoke(app, ["--no-color", "extract-archive", str(examples_dir / "sample_archive.zip"), "--output", str(tmp_path / "other")])
    assert no_yes.exit_code == 2


def test_cli_batch_and_frames_and_duplicates(examples_dir, tmp_path):
    out = tmp_path / "batch"
    result = invoke("batch", str(examples_dir / "sample_plain.txt"), str(examples_dir / "sample_data.csv"), "--format", "json", "--output", str(out), "--no-ocr", "--workers", "2")
    assert result.exit_code == 0, result.stdout
    assert "Succeeded: 2" in result.stdout
    assert len(list(out.glob("*.json"))) == 3  # 2 results + batch summary
    no_reports = invoke("batch", str(examples_dir / "sample_plain.txt"), "--no-reports", "--no-ocr")
    assert no_reports.exit_code == 0
    frames_out = tmp_path / "frames"
    frames = invoke("frames", str(examples_dir / "sample_video.mp4"), "--output", str(frames_out), "--count", "2")
    assert frames.exit_code == 0, frames.stdout
    assert len(list(frames_out.glob("*.jpg"))) == 2
    dup_out = tmp_path / "dups"
    dup_out.mkdir()
    (dup_out / "a.bin").write_bytes(b"same")
    (dup_out / "b.bin").write_bytes(b"same")
    dups = invoke("duplicates", str(dup_out), "--no-similar", "--print-json")
    assert dups.exit_code == 0
    payload = json.loads(dups.stdout)
    assert payload["exact_duplicate_groups"] == 1


def test_cli_invalid_theme_global(examples_dir):
    result = runner.invoke(app, ["--theme", "nonexistent", "scan", str(examples_dir / "sample_plain.txt")])
    assert result.exit_code != 0
    assert "Unknown theme" in result.output or "Invalid value" in result.output


def test_interactive_startup_and_exit(project_root, isolated_user_config):
    env = {**os.environ, "OMNITRACE_CONFIG_DIR": str(isolated_user_config)}
    completed = subprocess.run(
        [sys.executable, str(project_root / "main.py"), "--no-color"],
        input="0\n",
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(project_root),
        env=env,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "OMNITRACE" in completed.stdout
    assert "Explore. Extract. Understand." in completed.stdout
    assert "Main Menu" in completed.stdout
    assert "Goodbye" in completed.stdout


def test_interactive_image_flow(project_root, isolated_user_config, examples_dir):
    env = {**os.environ, "OMNITRACE_CONFIG_DIR": str(isolated_user_config)}
    # Main: 3 (Image) -> 2 (metadata only) -> file -> action 0 -> image menu 0 -> main 0.
    input_text = f"3\n2\n{examples_dir / 'sample_image.jpg'}\n0\n0\n0\n"
    completed = subprocess.run(
        [sys.executable, str(project_root / "main.py"), "--no-color"],
        input=input_text,
        capture_output=True,
        text=True,
        timeout=120,
        cwd=str(project_root),
        env=env,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout[-2000:]
    assert "Image Intelligence" in completed.stdout
    assert "OmniTrace Sample Image" in completed.stdout
    assert "Unexpected error" not in completed.stdout
    assert "Goodbye" in completed.stdout

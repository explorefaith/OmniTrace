"""Tests for the public pip-library API (import omnitrace_toolkit)."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import omnitrace_toolkit as ot


def test_public_exports_and_version():
    assert ot.__version__ == "1.0.0"
    assert ot.APP_NAME == "OmniTrace"
    assert ot.CREATOR == "@explorefaith"
    assert ot.GITHUB_URL == "https://github.com/explorefaith"
    for name in (
        "OmniTrace", "OmniTraceEngine", "ConfigManager", "ExtractionResult", "FileTypeInfo",
        "analyze", "scan", "extract_metadata", "detect_file_type", "hash_file", "verify_file",
        "compare_files", "generate_report", "batch_analyze", "run_workflow", "analyze_url",
        "extract_archive", "find_duplicates", "parse_location", "analyze_timestamps",
        "list_workflows", "list_themes",
    ):
        assert hasattr(ot, name), name


def test_public_analyze_and_metadata(examples_dir):
    result = ot.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": False})
    assert isinstance(result, ot.ExtractionResult)
    assert result.file_type.kind == "jpeg"
    assert result.metadata["camera_model"] == "OT-Cam X1"
    assert result.gps["found"] is True
    assert result.hashes["sha256"]
    assert ot.scan is ot.analyze
    metadata = ot.extract_metadata(examples_dir / "sample_document.pdf")
    assert metadata["title"] == "OmniTrace Sample Report"
    assert metadata["author"] == "Alice Example"
    assert ot.detect_file_type(examples_dir / "sample_plain.txt").kind == "txt"


def test_public_hash_verify_and_compare(examples_dir, tmp_path):
    path = examples_dir / "sample_plain.txt"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    hashes = ot.hash_file(path)
    assert hashes["sha256"] == digest
    assert set(hashes) == {"sha256", "sha1", "md5"}
    assert ot.hash_file(path, ["sha256", "sha512"])["sha256"] == digest
    verified = ot.verify_file(path, digest)
    assert verified["verified"] is True
    assert ot.verify_file(path, "0" * 64)["verified"] is False
    comparison = ot.compare_files(path, path, options={"ocr_enabled": False})
    assert comparison["identical"] is True
    assert "left_result" not in comparison
    full = ot.compare_files(path, path, options={"ocr_enabled": False}, include_results=True)
    assert "left_result" in full and "right_result" in full


def test_public_reports_and_workflow(examples_dir, tmp_path):
    result = ot.analyze(examples_dir / "sample_plain.txt", options={"ocr_enabled": False})
    paths = ot.generate_report(result, tmp_path / "reports", "json,html")
    assert len(paths) == 2
    assert sorted(p.suffix for p in paths) == [".html", ".json"]
    assert all(p.exists() for p in paths)
    run = ot.run_workflow(
        "image_metadata",
        examples_dir / "sample_image.jpg",
        output_dir=tmp_path / "wf",
        formats=["json", "txt"],
        options={"ocr_enabled": False},
    )
    assert run.success is True
    assert run.result is not None
    assert run.result.metadata["camera_model"] == "OT-Cam X1"
    assert len(run.report_paths) == 2
    assert all(Path(p).exists() for p in run.report_paths)


def test_public_batch_and_archive(examples_dir, tmp_path):
    summary = ot.batch_analyze(
        [examples_dir / "sample_plain.txt", examples_dir / "sample_data.csv"],
        options={"ocr_enabled": False},
        max_workers=2,
    )
    assert isinstance(summary, ot.BatchSummary)
    assert summary.total == 2 and summary.succeeded == 2 and summary.failed == 0
    extracted = ot.extract_archive(examples_dir / "sample_archive.zip", tmp_path / "extracted")
    assert extracted["extracted_count"] == 3
    assert (tmp_path / "extracted" / "docs" / "readme.txt").exists()


def test_public_duplicates_and_location(examples_dir, tmp_path):
    a = tmp_path / "a.bin"
    b = tmp_path / "b.bin"
    a.write_bytes(b"same")
    b.write_bytes(b"same")
    duplicates = ot.find_duplicates(tmp_path, include_images=False)
    assert duplicates["exact_duplicate_groups"] == 1
    parsed = ot.parse_location("34.0522, -118.2437")
    assert parsed["latitude"] == 34.0522
    assert "openstreetmap.org" in parsed["map_links"]["openstreetmap"]
    timestamps = ot.analyze_timestamps(examples_dir / "sample_plain.txt")
    assert timestamps["filesystem"]["modified"]["iso"]
    assert "timeline" in timestamps


def test_public_workflows_themes_and_facade(examples_dir, tmp_path):
    assert "image_full" in [w["name"] for w in ot.list_workflows()]
    assert "classic" in [t["name"] for t in ot.list_themes()]
    facade = ot.OmniTrace()
    result = facade.analyze(examples_dir / "sample_plain.txt", options={"ocr_enabled": False})
    assert result.metadata is not None
    digest = facade.hash(examples_dir / "sample_plain.txt")["sha256"]
    assert facade.verify(examples_dir / "sample_plain.txt", digest)["verified"] is True
    metadata = facade.extract_metadata(examples_dir / "sample_data.json")
    assert metadata["title"] == "OmniTrace Sample JSON"
    paths = facade.generate_report(result, tmp_path / "facade_reports", "json")
    assert len(paths) == 1 and paths[0].exists()
    summary = facade.batch(examples_dir / "sample_plain.txt", options={"ocr_enabled": False})
    assert summary.succeeded == 1


def test_module_entrypoint_and_packaged_data(project_root, isolated_user_config):
    env = {**os.environ, "OMNITRACE_CONFIG_DIR": str(isolated_user_config)}
    completed = subprocess.run(
        [sys.executable, "-m", "omnitrace_toolkit", "--version"],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(project_root),
        env=env,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "OmniTrace 1.0.0" in completed.stdout
    assert "Explore. Extract. Understand." in completed.stdout
    # Package data is resolved inside the package directory, not the repo root.
    import omnitrace_toolkit.core.config_manager as cm

    assert cm.APP_ROOT.name == "omnitrace_toolkit"
    assert (cm.APP_ROOT / "config" / "settings.toml").exists()
    assert (cm.BUILTIN_THEMES_DIR / "classic.toml").exists()
    assert (cm.APP_ROOT / "plugins" / "sidecar_notes.py").exists()

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from omnitrace_toolkit.core.engine import OmniTraceEngine
from omnitrace_toolkit.tools.batch_processor import BatchProcessor, collect_files
from omnitrace_toolkit.tools.metadata_comparator import compare_results


def test_collect_files_filters_and_dedup(tmp_path):
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "b.jpg").write_text("b", encoding="utf-8")
    (tmp_path / ".hidden.txt").write_text("hidden", encoding="utf-8")
    hidden_dir = tmp_path / ".secret"
    hidden_dir.mkdir()
    (hidden_dir / "c.txt").write_text("c", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "d.txt").write_text("d", encoding="utf-8")
    files, errors = collect_files([tmp_path], recursive=True)
    names = sorted(p.name for p in files)
    assert names == ["a.txt", "b.jpg", "d.txt"]
    files2, _ = collect_files([tmp_path], recursive=True, include_hidden=True)
    assert sorted(p.name for p in files2) == [".hidden.txt", "a.txt", "b.jpg", "c.txt", "d.txt"]
    files3, _ = collect_files([tmp_path], recursive=False)
    assert sorted(p.name for p in files3) == ["a.txt", "b.jpg"]
    files4, _ = collect_files([tmp_path], extensions=["txt"])
    assert sorted(p.name for p in files4) == ["a.txt", "d.txt"]
    files5, _ = collect_files([tmp_path], exclude_globs=["sub/*"])
    assert "d.txt" not in [p.name for p in files5]
    # Duplicate inputs are deduplicated.
    dup, _ = collect_files([tmp_path / "a.txt", tmp_path])
    assert [p.name for p in dup].count("a.txt") == 1
    missing, errors_missing = collect_files([tmp_path / "missing"])
    assert missing == [] and errors_missing


def test_batch_error_isolation_and_workers(engine, examples_dir, tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7\nnot really a pdf")
    good_txt = tmp_path / "good.txt"
    good_txt.write_text("hello batch", encoding="utf-8")
    good_json = tmp_path / "good.json"
    good_json.write_text('{"a": 1}', encoding="utf-8")
    events = []

    def progress(event, current, total, detail=""):
        events.append((event, current, total))

    processor = BatchProcessor(engine.config, engine)
    summary = processor.process([tmp_path], options={"ocr_enabled": False}, max_workers=2, progress=progress)
    assert summary.total == 3
    assert summary.succeeded == 2
    assert summary.failed == 1
    assert summary.duration_ms > 0
    by_name = {Path(item.path).name: item for item in summary.items}
    assert by_name["good.txt"].status == "ok" and by_name["good.txt"].result is not None
    assert by_name["good.json"].status == "ok"
    assert by_name["broken.pdf"].status == "error"
    assert "error" in (by_name["broken.pdf"].error or "").lower() or "pdf" in (by_name["broken.pdf"].error or "").lower()
    assert any("broken.pdf" in e for e in summary.errors)
    assert any(e[0] == "batch_start" for e in events)
    assert sum(1 for e in events if e[0] == "item_done") == 3
    # Deterministic ordering despite parallel workers.
    assert [Path(i.path).name for i in summary.items] == sorted(Path(i.path).name for i in summary.items)


def test_batch_expand_archives(engine, examples_dir, tmp_path):
    archive = examples_dir / "sample_archive.zip"
    processor = BatchProcessor(engine.config, engine)
    summary = processor.process([archive], options={"ocr_enabled": False}, expand_archives=True)
    assert summary.total == 4
    assert summary.succeeded == 4
    assert summary.failed == 0
    paths = [item.path for item in summary.items]
    assert str(archive) in paths
    assert any("::docs/readme.txt" in p for p in paths)
    member = next(item for item in summary.items if item.path.endswith("::docs/readme.txt"))
    assert member.result is not None
    assert member.result.artifact.path == member.path
    assert member.result.engine["archive_container"] == str(archive)
    assert member.result.engine["archive_member"] == "docs/readme.txt"
    assert member.result.artifact.filesystem["source"] == "archive_member"
    assert not Path(member.result.artifact.path).exists()  # display path is virtual, temp file cleaned


def test_batch_archive_expansion_failure_is_isolated(engine, tmp_path):
    bomb = tmp_path / "bomb.zip"
    import zipfile

    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeros.bin", b"\x00" * (12 * 1024 * 1024))
    good = tmp_path / "ok.txt"
    good.write_text("ok", encoding="utf-8")
    processor = BatchProcessor(engine.config, engine)
    summary = processor.process([tmp_path], options={"ocr_enabled": False}, expand_archives=True)
    assert summary.failed == 0  # archive itself still analysed; expansion failure is reported, not fatal
    assert any("bomb.zip" in e and "archive expansion skipped" in e for e in summary.errors)
    assert summary.succeeded == 2


def test_compare_identical_file(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_data.json", options={"ocr_enabled": False})
    comparison = compare_results(result, result)
    assert comparison["identical"] is True
    assert comparison["difference_count"] == 0
    assert comparison["byte_identical"] is True
    assert comparison["metadata"]["equal"] is True
    assert comparison["gps"]["equal"] is True
    assert comparison["text"]["identical"] is True
    assert comparison["text"]["similarity_ratio"] == 1.0
    assert all(info["identical"] for info in comparison["sections"].values())


def test_compare_modified_copy(engine, examples_dir, tmp_path):
    original = examples_dir / "sample_data.json"
    modified = tmp_path / "modified.json"
    data = json.loads(original.read_text(encoding="utf-8"))
    data["title"] = "Changed Title"
    data["version"] = "2.0"
    modified.write_text(json.dumps(data, indent=2), encoding="utf-8")
    left = engine.analyze(original, options={"ocr_enabled": False})
    right = engine.analyze(modified, options={"ocr_enabled": False})
    comparison = compare_results(left, right)
    assert comparison["identical"] is False
    assert comparison["byte_identical"] is False
    assert comparison["metadata"]["equal"] is False
    changed = {item["field"]: item for item in comparison["metadata"]["changed_fields"]}
    assert changed["title"]["left"] == "OmniTrace Sample JSON"
    assert changed["title"]["right"] == "Changed Title"
    assert "version" in comparison["metadata"]["only_in_right"]
    assert any(d.startswith("metadata.title") for d in comparison["differences"])
    assert comparison["sections"]["json"]["identical"] is False
    assert "json" in [name for name, info in comparison["sections"].items() if not info["identical"]]


def test_compare_images_gps_difference(engine, examples_dir, tmp_path):
    from PIL import Image

    plain = tmp_path / "no_gps.png"
    Image.new("RGB", (64, 64), "red").save(plain)
    left = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": False})
    right = engine.analyze(plain, options={"ocr_enabled": False})
    comparison = compare_results(left, right)
    assert comparison["byte_identical"] is False
    assert comparison["gps"]["equal"] is False
    assert "latitude" in comparison["gps"]["differences"]
    assert comparison["gps"]["differences"]["latitude"]["left"] == pytest.approx(34.0583333)
    assert comparison["gps"]["differences"]["latitude"]["right"] is None
    assert comparison["text"]["identical"] is True  # neither has primary document text
    assert comparison["ocr_text"]["both_empty"] is True


def test_compare_files_cli_helper(engine, examples_dir, tmp_path):
    from omnitrace_toolkit.tools.metadata_comparator import compare_files

    copy = tmp_path / "copy.json"
    shutil.copyfile(examples_dir / "sample_data.json", copy)
    report = compare_files(examples_dir / "sample_data.json", copy, engine=engine, options={"ocr_enabled": False})
    assert report["byte_identical"] is True
    assert "left_result" in report and "right_result" in report
    assert report["left_result"]["hashes"]["sha256"] == report["right_result"]["hashes"]["sha256"]

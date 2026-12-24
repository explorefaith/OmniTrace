from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest

from omnitrace_toolkit.core.file_detector import category_for_kind, detect_bytes, detect_file


@pytest.mark.parametrize(
    "name,expected_kind,expected_category",
    [
        ("sample_image.jpg", "jpeg", "image"),
        ("sample_document.pdf", "pdf", "document"),
        ("sample_document.docx", "docx", "document"),
        ("sample_presentation.pptx", "pptx", "document"),
        ("sample_spreadsheet.xlsx", "xlsx", "spreadsheet"),
        ("sample_workbook.ods", "ods", "spreadsheet"),
        ("sample_data.csv", "csv", "spreadsheet"),
        ("sample_notes.md", "markdown", "document"),
        ("sample_plain.txt", "txt", "document"),
        ("sample_audio.mp3", "mp3", "audio"),
        ("sample_video.mp4", "mp4", "video"),
        ("sample_archive.zip", "zip", "archive"),
        ("sample_archive.tar.gz", "tar", "archive"),
        ("sample_database.sqlite", "sqlite", "database"),
        ("sample_data.json", "json", "database"),
        ("sample_events.jsonl", "json", "database"),
        ("sample_data.xml", "xml", "database"),
        ("sample_page.html", "html", "web"),
    ],
)
def test_detects_sample_types(examples_dir, name, expected_kind, expected_category):
    info = detect_file(examples_dir / name)
    assert info.kind == expected_kind
    assert info.category == expected_category
    assert info.confidence >= 0.5
    assert info.extension_matches is True
    assert category_for_kind(expected_kind) == expected_category


def test_extension_mismatch_is_reported(examples_dir, tmp_path):
    disguised = tmp_path / "disguised.zip"
    shutil.copyfile(examples_dir / "sample_document.docx", disguised)
    info = detect_file(disguised)
    assert info.kind == "docx"
    assert info.category == "document"
    assert info.extension_matches is False
    assert "docx" in info.description.lower() or "word" in info.description.lower()


def test_renamed_image_detected_by_signature(examples_dir, tmp_path):
    disguised = tmp_path / "photo.txt"
    shutil.copyfile(examples_dir / "sample_image.jpg", disguised)
    info = detect_file(disguised)
    assert info.kind == "jpeg"
    assert info.extension_matches is False


def test_unknown_binary(tmp_path):
    path = tmp_path / "mystery.bin"
    path.write_bytes(bytes(range(256)) * 4)
    info = detect_file(path)
    assert info.kind == "unknown"
    assert info.category == "unknown"
    assert info.confidence < 0.5


def test_png_and_webp_signatures(tmp_path):
    from PIL import Image

    png = tmp_path / "a.png"
    Image.new("RGB", (10, 10), "red").save(png)
    assert detect_file(png).kind == "png"
    webp = tmp_path / "a.webp"
    Image.new("RGB", (10, 10), "blue").save(webp, format="WEBP")
    assert detect_file(webp).kind == "webp"


def test_plain_text_json_xml_html_from_bytes():
    assert detect_bytes(b'{"a": 1}', "x.json").kind == "json"
    assert detect_bytes(b"<root><a>1</a></root>", "x.xml").kind == "xml"
    assert detect_bytes(b"<!doctype html><html><body>Hi</body></html>", "x.html").kind == "html"
    assert detect_bytes(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "x.svg").kind == "svg"
    assert detect_bytes(b"hello world\n", "x.unknown").kind == "txt"


def test_zip_based_office_detection_requires_real_file(examples_dir):
    data = (examples_dir / "sample_spreadsheet.xlsx").read_bytes()[:8192]
    # Without a path only the extension hint is available, never OOXML inspection.
    info = detect_bytes(data, "book.xlsx")
    assert info.kind == "xlsx"
    info_real = detect_file(examples_dir / "sample_spreadsheet.xlsx")
    assert info_real.kind == "xlsx"
    assert info_real.confidence >= 0.95


def test_zip_archive_without_office_markers(tmp_path):
    archive_path = tmp_path / "plain.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("readme.txt", "hello")
    assert detect_file(archive_path).kind == "zip"


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        detect_file(tmp_path / "missing.bin")
    with pytest.raises(IsADirectoryError):
        detect_file(tmp_path)

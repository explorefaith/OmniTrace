from __future__ import annotations

import gzip
import io
import os
import stat
import tarfile
import zipfile
from pathlib import Path

import pytest

from omnitrace_toolkit.extractors.archives.common import analyze_entry_path, safe_extract


def test_zip_inspection(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_archive.zip", options={"ocr_enabled": False})
    assert result.file_type.kind == "zip"
    section = result.sections["zip"]
    summary = section["summary"]
    assert summary["file_count"] == 3
    assert summary["suspicious"] is False
    assert summary["nested_archives"] == [{"path": "nested.zip", "type": "zip"}]
    assert section["archive_comment"] == "OmniTrace sample archive comment"
    entries = {e["path"]: e for e in section["entries"]}
    assert entries["docs/readme.txt"]["size"] == 33
    assert entries["nested.zip"]["nested_archive"] == "zip"
    assert "`-- nested.zip" in section["tree_text"]
    assert result.metadata["archive_format"] == "ZIP"
    assert result.metadata["nested_archives"] == 1


def test_tar_gz_inspection(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_archive.tar.gz", options={"ocr_enabled": False})
    assert result.file_type.kind == "tar"
    section = result.sections["tar"]
    assert section["compression"] == "gzip"
    assert section["summary"]["file_count"] == 1
    assert section["entries"][0]["path"] == "sample/readme.txt"
    assert section["entries"][0]["size"] == 35
    assert result.metadata["archive_format"] == "TAR"


def test_safe_extract_zip_and_tar(engine, examples_dir, tmp_path):
    out_zip = tmp_path / "zip_out"
    result = safe_extract(examples_dir / "sample_archive.zip", "zip", out_zip, engine._build_options({}))
    assert result["extracted_count"] == 3
    assert result["skipped_count"] == 0
    assert (out_zip / "docs" / "readme.txt").read_text() == "OmniTrace sample archive readme.\n"
    assert (out_zip / "data" / "records.json").exists()
    assert (out_zip / "nested.zip").exists()
    # Non-empty output must be refused.
    with pytest.raises(FileExistsError):
        safe_extract(examples_dir / "sample_archive.zip", "zip", out_zip, engine._build_options({}))
    out_tar = tmp_path / "tar_out"
    result_tar = safe_extract(examples_dir / "sample_archive.tar.gz", "tar", out_tar, engine._build_options({}))
    assert result_tar["extracted_count"] == 1
    assert (out_tar / "sample" / "readme.txt").exists()


def test_zip_traversal_is_rejected(engine, tmp_path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../../escape.txt", "evil")
        zf.writestr("/absolute.txt", "evil")
        zf.writestr("safe.txt", "ok")
    result = engine.analyze(archive, options={"ocr_enabled": False})
    section = result.sections["zip"]
    assert section["summary"]["suspicious"] is True
    assert len(section["summary"]["unsafe_paths"]) == 2
    issues = {item["path"]: item["issues"] for item in section["summary"]["unsafe_paths"]}
    assert "parent-directory traversal" in issues["../../escape.txt"]
    assert "absolute path" in issues["/absolute.txt"]
    assert any("traversal" in f.lower() for f in section["summary"]["findings"])
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="Unsafe archive member paths"):
        safe_extract(archive, "zip", out, engine._build_options({}))
    assert not (tmp_path / "escape.txt").exists()
    assert not Path("/absolute.txt").exists()


def test_zip_symlink_and_encrypted_flags_are_skipped(engine, tmp_path):
    archive = tmp_path / "links.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        info = zipfile.ZipInfo("link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "target.txt")
        zf.writestr("regular.txt", "content")
        encrypted = zipfile.ZipInfo("secret.txt")
        encrypted.flag_bits |= 0x1
        zf.writestr(encrypted, b"ciphertext")
    # zipfile does not preserve a manually-set encrypted flag while writing;
    # set the general-purpose bit in both local and central headers to model a
    # genuinely encrypted member for inspection/extraction safety tests.
    raw = bytearray(archive.read_bytes())
    # (signature, flag offset, filename-length offset, filename offset)
    for signature, flag_offset, name_len_offset, name_offset in (
        (b"PK\x03\x04", 6, 26, 30),   # local file header
        (b"PK\x01\x02", 8, 28, 46),   # central directory header
    ):
        start = 0
        while True:
            idx = raw.find(signature, start)
            if idx < 0:
                break
            name_len = int.from_bytes(raw[idx + name_len_offset : idx + name_len_offset + 2], "little")
            name = bytes(raw[idx + name_offset : idx + name_offset + name_len])
            if name == b"secret.txt":
                raw[idx + flag_offset] |= 0x1
            start = idx + 4
    archive.write_bytes(bytes(raw))
    result = engine.analyze(archive, options={"ocr_enabled": False})
    entries = {e["path"]: e for e in result.sections["zip"]["entries"]}
    assert entries["link"]["is_symlink"] is True
    assert entries["secret.txt"]["encrypted"] is True
    out = tmp_path / "out"
    extracted = safe_extract(archive, "zip", out, engine._build_options({}))
    assert extracted["extracted_count"] == 1
    assert extracted["skipped_count"] == 2
    reasons = {item["path"]: item["reason"] for item in extracted["skipped"]}
    assert "symlink" in reasons["link"]
    assert "encrypted" in reasons["secret.txt"]
    assert not (out / "link").exists() and not (out / "secret.txt").exists()
    assert (out / "regular.txt").read_text() == "content"


def test_zip_bomb_ratio_detection(engine, tmp_path):
    archive = tmp_path / "bomb.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeros.bin", b"\x00" * (12 * 1024 * 1024))
    result = engine.analyze(archive, options={"ocr_enabled": False})
    summary = result.sections["zip"]["summary"]
    assert summary["suspicious"] is True
    assert any("ratio" in finding.lower() or "bomb" in finding.lower() for finding in summary["findings"])
    with pytest.raises(ValueError, match="(?i)ratio|exceed"):
        safe_extract(archive, "zip", tmp_path / "bomb_out", engine._build_options({}))
    assert not (tmp_path / "bomb_out").exists() or not any((tmp_path / "bomb_out").iterdir())


def test_zip_entry_limit(engine, tmp_path):
    archive = tmp_path / "many.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for i in range(25):
            zf.writestr(f"f{i}.txt", "x")
    out = tmp_path / "limited"
    with pytest.raises(ValueError, match="max_entries"):
        safe_extract(archive, "zip", out, engine._build_options({"archive_max_entries": 10}))
    result = engine.analyze(archive, options={"ocr_enabled": False, "archive_max_entries": 10})
    summary = result.sections["zip"]["summary"]
    assert summary["suspicious"] is True
    assert result.sections["zip"]["listing_truncated"] is True


def test_tar_links_and_special_files_are_skipped(engine, tmp_path):
    archive = tmp_path / "links.tar"
    with tarfile.open(archive, "w") as tf:
        data = b"regular content"
        info = tarfile.TarInfo("regular.txt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
        symlink = tarfile.TarInfo("symlink")
        symlink.type = tarfile.SYMTYPE
        symlink.linkname = "/etc/passwd"
        tf.addfile(symlink)
        hardlink = tarfile.TarInfo("hardlink")
        hardlink.type = tarfile.LNKTYPE
        hardlink.linkname = "regular.txt"
        tf.addfile(hardlink)
    result = engine.analyze(archive, options={"ocr_enabled": False})
    entries = {e["path"]: e for e in result.sections["tar"]["entries"]}
    assert entries["symlink"]["is_symlink"] is True
    assert entries["hardlink"]["is_hardlink"] is True
    assert result.sections["tar"]["summary"]["suspicious"] is True
    out = tmp_path / "tar_out"
    extracted = safe_extract(archive, "tar", out, engine._build_options({}))
    assert extracted["extracted_count"] == 1
    assert extracted["skipped_count"] == 2
    assert not (out / "symlink").exists() and not (out / "hardlink").exists()
    assert (out / "regular.txt").read_bytes() == b"regular content"


def test_gzip_stream_inspection(engine, tmp_path):
    path = tmp_path / "hello.txt.gz"
    with gzip.open(path, "wb") as handle:
        handle.write(b"Hello compressed OmniTrace data\n" * 100)
    result = engine.analyze(path, options={"ocr_enabled": False})
    assert result.file_type.kind == "gz"
    section = result.sections["compressed_stream"]
    assert section["format"] == "gz"
    assert section["entries"][0]["size"] == len(b"Hello compressed OmniTrace data\n" * 100)
    assert result.metadata["archive_format"] == "GZ"
    assert section["summary"]["suspicious"] is False


def test_entry_path_analysis():
    assert analyze_entry_path("a/b/c.txt")["safe"] is True
    assert analyze_entry_path("../a")["safe"] is False
    assert analyze_entry_path("/etc/passwd")["safe"] is False
    assert analyze_entry_path("C:\\Windows\\evil.dll")["safe"] is False
    assert analyze_entry_path("a/../../b")["safe"] is False

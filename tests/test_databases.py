from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest


def test_sqlite_extraction_preserves_original(engine, examples_dir):
    path = examples_dir / "sample_database.sqlite"
    before_bytes = path.read_bytes()
    before_hash = hashlib.sha256(before_bytes).hexdigest()
    result = engine.analyze(path, options={"ocr_enabled": False})
    assert result.file_type.kind == "sqlite"
    section = result.sections["sqlite"]
    assert section["integrity"]["ok"] is True
    assert section["integrity"]["quick_check"] == "ok"
    assert section["table_count_total"] == 2
    assert section["view_count"] == 1
    assert section["index_count"] == 1
    assert section["snapshot"]["opened_from"] == "snapshot_copy"
    tables = {t["name"]: t for t in section["tables"]}
    assert set(tables) == {"people", "notes"}
    people = tables["people"]
    assert people["row_count"] == 2
    assert [c["name"] for c in people["columns"]] == ["id", "name", "email", "score"]
    assert people["columns"][0]["primary_key"] is True
    assert people["sample_rows"][0]["name"] == "Alice"
    assert people["sample_rows"][0]["email"] == "alice@example.com"
    assert people["sample_rows"][0]["score"] == pytest.approx(98.5)
    assert people["sample_truncated"] is False
    assert section["views"][0]["name"] == "people_scores"
    assert result.metadata["table_count"] == 2
    assert result.metadata["total_rows"] == 4
    assert result.metadata["sqlite_integrity"] == "ok"
    # Original database must remain byte-identical.
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before_hash


def test_sqlite_weird_table_name_and_views(engine, tmp_path):
    path = tmp_path / "weird.sqlite"
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE "odd ""name"" table" (id INTEGER PRIMARY KEY, "select" TEXT)')
    con.execute('INSERT INTO "odd ""name"" table" ("select") VALUES (?)', ("value",))
    con.execute("CREATE VIEW v_test AS SELECT * FROM \"odd \"\"name\"\" table\"")
    con.commit()
    con.close()
    result = engine.analyze(path, options={"ocr_enabled": False, "sqlite_sample_rows": 1})
    section = result.sections["sqlite"]
    assert section["tables"][0]["name"] == 'odd "name" table'
    assert section["tables"][0]["row_count"] == 1
    assert section["tables"][0]["sample_rows"][0]["select"] == "value"
    assert section["view_count"] == 1


def test_json_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_data.json", options={"ocr_enabled": False})
    assert result.file_type.kind == "json"
    assert result.metadata["title"] == "OmniTrace Sample JSON"
    assert result.metadata["author"] == "Alice Example"
    assert result.metadata["created"].startswith("2024-05-17T14:22:10")
    section = result.sections["json"]
    assert section["root_type"] == "object"
    assert section["valid"] is True
    assert section["top_level_keys"] == ["title", "author", "created", "description", "records"]
    assert len(section["tables"]) == 1
    table = section["tables"][0]
    assert table["name"] == "records"
    assert table["headers"] == ["id", "name", "tags", "active"]
    assert table["row_count"] == 3
    assert table["rows"][0][1] == "Alpha"
    assert section["data_preview"]["records"][0]["active"] is True
    assert section["structure"]["type"] == "object"
    assert section["structure"]["fields"]["records"]["type"] == "array"


def test_jsonl_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_events.jsonl", options={"ocr_enabled": False})
    assert result.file_type.kind == "json"
    section = result.sections["json"]
    assert section["format"] == "jsonl"
    assert section["root_type"] == "array"
    assert section["record_count"] == 4
    assert len(result.tables) == 1
    assert result.tables[0]["headers"] == ["event", "seq", "ok"]
    assert result.tables[0]["rows"][0] == ["start", 1, False]


def test_json_duplicate_keys_and_invalid(engine, tmp_path):
    dup = tmp_path / "dup.json"
    dup.write_text('{"a": 1, "a": 2, "b": 3}', encoding="utf-8")
    result = engine.analyze(dup, options={"ocr_enabled": False})
    section = result.sections["json"]
    assert section["duplicate_keys"] == ["a"]
    assert any("Duplicate JSON object keys" in w for w in result.warnings)
    bad = tmp_path / "bad.json"
    bad.write_text('{"a": 1,', encoding="utf-8")
    result_bad = engine.analyze(bad, options={"ocr_enabled": False})
    report = next(r for r in result_bad.extractors if r.name == "json")
    assert report.status == "error"
    assert "Invalid JSON" in " ".join(report.errors)


def test_json_nan_constant_rejected(engine, tmp_path):
    path = tmp_path / "nan.json"
    path.write_text('{"x": NaN}', encoding="utf-8")
    result = engine.analyze(path, options={"ocr_enabled": False})
    report = next(r for r in result.extractors if r.name == "json")
    assert report.status == "error"


def test_xml_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_data.xml", options={"ocr_enabled": False})
    assert result.file_type.kind == "xml"
    assert result.metadata["title"] == "OmniTrace Sample Catalog"
    assert result.metadata["author"] == "Alice Example"
    section = result.sections["xml"]
    assert section["root_tag"] == "catalog"
    assert "dc" in section["namespaces"]
    assert section["namespaces"]["dc"] == "http://purl.org/dc/elements/1.1/"
    assert section["element_count"] >= 11
    assert section["tag_counts"]["book"] == 2
    assert any(link["url"] == "https://example.com/books/b1" for link in result.links)
    assert "Forensic Metadata Handbook" in result.text
    assert section["structure"]["tag"] == "catalog"
    assert section["security_note"]


def test_xml_dtd_and_entities_refused(engine, tmp_path):
    xxe = tmp_path / "xxe.xml"
    xxe.write_text(
        """<?xml version="1.0"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<foo>&xxe;</foo>""",
        encoding="utf-8",
    )
    result = engine.analyze(xxe, options={"ocr_enabled": False})
    report = next(r for r in result.extractors if r.name == "xml")
    assert report.status == "error"
    assert "DOCTYPE" in " ".join(report.errors) or "security" in " ".join(report.errors).lower()
    assert "root:" not in result.model_dump_json()


def test_xml_malformed(engine, tmp_path):
    path = tmp_path / "broken.xml"
    path.write_text("<root><unclosed></root>", encoding="utf-8")
    result = engine.analyze(path, options={"ocr_enabled": False})
    report = next(r for r in result.extractors if r.name == "xml")
    assert report.status == "error"


def test_database_workflow_on_json(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_data.json", workflow="database_full")
    assert [r.name for r in result.extractors] == ["json", "sidecar_notes"]
    assert "json" in result.sections

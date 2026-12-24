from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PIL import Image

from omnitrace_toolkit.core.engine import OmniTraceEngine
from omnitrace_toolkit.tools.duplicate_detector import find_duplicates, hamming_distance, perceptual_hash


def test_sample_image_full_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": True})
    assert result.success
    assert result.file_type.kind == "jpeg"
    assert result.metadata["camera_make"] == "OmniTrace Labs"
    assert result.metadata["camera_model"] == "OT-Cam X1"
    assert result.metadata["lens_model"] == "OmniTrace 50mm f/2.8 Sample Lens"
    assert result.metadata["iso"] == 200
    assert result.metadata["aperture"] == pytest.approx(2.8)
    assert result.metadata["shutter_speed"] == "1/125 s"
    assert result.metadata["focal_length_mm"] == 50
    assert result.metadata["artist"] == "Alice Example"
    assert result.metadata["title"] == "OmniTrace Sample Image"
    assert result.metadata["creator_tool"] == "OmniTrace Sample Generator 1.0"
    assert result.metadata["author"] == "Alice Example"
    assert result.metadata["width"] == 1000 and result.metadata["height"] == 640
    assert result.field_provenance["camera_make"] == "embedded"
    assert result.field_provenance["width"] == "computed"
    assert result.field_provenance["ocr_text"] == "ocr"
    assert {"sha256", "sha1", "md5"} <= set(result.hashes)
    assert result.hashes["sha256"] == __import__("hashlib").sha256((examples_dir / "sample_image.jpg").read_bytes()).hexdigest()
    assert result.missing_fields == []


def test_image_gps_and_map_links(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": False})
    gps = result.gps
    assert gps and gps["found"] is True
    assert gps["source"] == "exif"
    assert gps["latitude"] == pytest.approx(34.0583333, abs=1e-6)
    assert gps["longitude"] == pytest.approx(-118.25, abs=1e-6)
    assert gps["altitude_m"] == pytest.approx(123.4)
    assert gps["altitude_ref"] == "Above sea level"
    assert gps["timestamp_utc"].startswith("2024-05-17T14:22:10")
    assert gps["map_links"]["openstreetmap"].startswith("https://www.openstreetmap.org/")
    assert "google.com/maps" in gps["map_links"]["google_maps"]
    assert result.metadata["gps_latitude"] == pytest.approx(34.0583333)
    assert result.metadata["gps_longitude"] == pytest.approx(-118.25)
    assert "map_url" in result.metadata


def test_image_ocr_entities(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": True})
    assert "OMNITRACE" in result.ocr["text"].upper()
    assert "alice@example.com" in result.ocr["entities"]["emails"]
    assert any("example.com/omnitrace" in url for url in result.ocr["entities"]["urls"])
    assert result.ocr["mean_confidence"] > 50
    assert result.ocr["engine"] in {"pytesseract", "tesseract-cli"}


def test_ocr_disabled_is_skipped_not_fabricated(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": False})
    ocr_report = next(r for r in result.extractors if r.name == "ocr")
    assert ocr_report.status == "skipped"
    assert "ocr_text" not in result.metadata
    assert "ocr_text" not in result.missing_fields  # OCR was disabled, not "missing"


def test_image_without_gps_never_invents_location(engine, tmp_path):
    path = tmp_path / "plain.png"
    Image.new("RGB", (64, 48), (10, 20, 30)).save(path)
    result = engine.analyze(path, options={"ocr_enabled": False})
    assert result.gps is None or result.gps.get("found") is False
    assert "gps_latitude" not in result.metadata
    assert "gps_latitude" in result.missing_fields
    gps_report = next(r for r in result.extractors if r.name == "gps")
    assert gps_report.status == "ok"
    assert gps_report.data["found"] is False
    assert "No embedded GPS" in gps_report.data.get("reason", "")


def test_image_workflow_metadata_skips_ocr(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_image.jpg", workflow="image_metadata")
    assert result.workflow == "image_metadata"
    assert "ocr" not in [r.name for r in result.extractors]
    assert "ocr" in result.engine["extractors_skipped_by_workflow"]
    assert result.metadata["title"] == "OmniTrace Sample Image"
    assert "ocr_text" not in result.metadata


def test_image_workflow_ocr_focus(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_image.jpg", workflow="image_ocr")
    names = [r.name for r in result.extractors]
    assert "ocr" in names
    assert "exif" not in names
    assert "ocr_text" in result.metadata
    assert result.metadata.get("ocr_text")


def test_perceptual_hash_and_duplicates(engine, examples_dir, tmp_path):
    source = examples_dir / "sample_image.jpg"
    copy_exact = tmp_path / "copy.jpg"
    shutil.copyfile(source, copy_exact)
    resized = tmp_path / "resized.jpg"
    with Image.open(source) as image:
        image.resize((500, 320)).save(resized, quality=80)
    other = tmp_path / "other.jpg"
    Image.new("RGB", (500, 320), (250, 250, 250)).save(other, quality=80)
    phash = perceptual_hash(source)
    assert phash and len(phash) == 16
    assert hamming_distance(phash, perceptual_hash(resized)) <= 8
    result = find_duplicates([source, copy_exact, resized, other], include_images=True, perceptual_threshold=8)
    assert result["exact_duplicate_groups"] == 1
    assert result["exact_groups"][0]["file_count"] == 2
    assert str(copy_exact) in result["exact_groups"][0]["files"]
    similar_sets = [set(group["files"]) for group in result["similar_image_groups"]]
    assert any({str(source), str(resized)} <= group for group in similar_sets)


def test_duplicate_detection_without_images(tmp_path):
    a = tmp_path / "a.bin"
    b = tmp_path / "b.bin"
    c = tmp_path / "c.bin"
    a.write_bytes(b"same bytes")
    b.write_bytes(b"same bytes")
    c.write_bytes(b"different")
    result = find_duplicates([tmp_path], include_images=False)
    assert result["exact_duplicate_groups"] == 1
    assert set(result["exact_groups"][0]["files"]) == {str(a), str(b)}
    assert result["similar_image_groups"] == []


def test_xmp_gps_fallback_without_exif_gps(engine, tmp_path):
    """XMP GPS should be used only when EXIF GPS is absent."""
    from PIL import Image

    image_path = tmp_path / "xmp_only.jpg"
    Image.new("RGB", (64, 64), "green").save(image_path)
    xmp = b"""<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
    <rdf:Description rdf:about="" xmlns:exif="http://ns.adobe.com/exif/1.0/">
    <exif:GPSLatitude>51,30.5N</exif:GPSLatitude><exif:GPSLongitude>0,7.5W</exif:GPSLongitude>
    <exif:GPSAltitude>42.5</exif:GPSAltitude></rdf:Description></rdf:RDF></x:xmpmeta>"""
    payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    raw = image_path.read_bytes()
    segment = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    # Insert after APP0 if present.
    if raw[:4] == b"\xff\xd8\xff\xe0":
        offset = 4 + int.from_bytes(raw[4:6], "big")
    else:
        offset = 2
    image_path.write_bytes(raw[:offset] + segment + raw[offset:])
    result = engine.analyze(image_path, options={"ocr_enabled": False})
    assert result.gps and result.gps["found"] is True
    assert result.gps["source"] == "xmp"
    assert result.gps["latitude"] == pytest.approx(51.5083333, abs=1e-5)
    assert result.gps["longitude"] == pytest.approx(-0.125, abs=1e-5)
    assert result.gps["altitude_m"] == pytest.approx(42.5)


def test_scene_description_is_opt_in_and_never_fabricated(engine, examples_dir):
    import importlib.util

    default_result = engine.analyze(examples_dir / "sample_image.jpg", options={"ocr_enabled": False})
    assert "scene_description" not in [r.name for r in default_result.extractors]
    assert "scene_description" not in default_result.metadata
    result = engine.analyze(examples_dir / "sample_image.jpg", workflow="image_scene", options={"ocr_enabled": False})
    scene = next(r for r in result.extractors if r.name == "scene_description")
    assert scene.provenance == "inferred"
    runtime_installed = all(importlib.util.find_spec(m) is not None for m in ("transformers", "torch"))
    if not runtime_installed:
        assert scene.status == "unavailable"
        assert "scene_description" not in result.metadata
        assert any("scene_description" in w and "unavailable" in w for w in result.warnings)
        assert "No model is downloaded automatically" in " ".join(scene.errors)
    else:
        assert scene.status in {"ok", "partial", "unavailable", "error"}
        if scene.status == "unavailable":
            assert "scene_description" not in result.metadata
        else:
            assert result.field_provenance.get("scene_description") == "inferred"
            assert any("AI-generated" in w for w in result.warnings)


def test_svg_static_inspection(engine, tmp_path):
    svg = tmp_path / "vector.svg"
    svg.write_text(
        """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100" viewBox="0 0 200 100">
        <title>Vector Sample</title><desc>Simple SVG</desc>
        <script>alert('never executed')</script>
        <text x="10" y="20">Hello SVG</text>
        <image href="https://example.com/pic.png"/>
        </svg>""",
        encoding="utf-8",
    )
    result = engine.analyze(svg, options={"ocr_enabled": False})
    assert result.file_type.kind == "svg"
    section = result.sections["svg"]
    assert section["width"] == "200"
    assert section["script_elements"] == 1
    assert section["titles"] == ["Vector Sample"]
    assert "Hello SVG" in result.text
    assert result.metadata["title"] == "Vector Sample"
    assert any("script" in w.lower() for w in result.warnings)
    assert any("external" in w.lower() for w in result.warnings)

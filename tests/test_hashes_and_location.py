from __future__ import annotations

import hashlib
import hmac

import pytest

from omnitrace_toolkit.tools.file_hash import compute_hashes, infer_algorithm, normalize_algorithms, verify_hash
from omnitrace_toolkit.tools.location_parser import format_dms, parse_coordinate_pair, parse_location


def test_hashes_match_hashlib(tmp_path):
    data = b"OmniTrace hash test data\n" * 1000
    path = tmp_path / "data.bin"
    path.write_bytes(data)
    before = path.stat().st_mtime_ns
    results = compute_hashes(path, ["sha256", "sha1", "md5", "sha512"], chunk_size=4096)
    assert results["sha256"].digest == hashlib.sha256(data).hexdigest()
    assert results["sha1"].digest == hashlib.sha1(data).hexdigest()
    assert results["md5"].digest == hashlib.md5(data).hexdigest()
    assert results["sha512"].digest == hashlib.sha512(data).hexdigest()
    assert results["sha256"].bytes_read == len(data)
    assert path.stat().st_mtime_ns == before
    assert path.read_bytes() == data


def test_empty_file_hashes(tmp_path):
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    results = compute_hashes(path, ["sha256", "md5"])
    assert results["sha256"].digest == hashlib.sha256(b"").hexdigest()
    assert results["md5"].digest == hashlib.md5(b"").hexdigest()


def test_normalize_algorithms_aliases_and_errors():
    assert normalize_algorithms(["SHA-256", "md5", "sha_256"]) == ["sha256", "md5"]
    with pytest.raises(ValueError):
        normalize_algorithms(["not-a-hash"])
    # None/empty means "use defaults".
    assert normalize_algorithms([]) == ["sha256", "sha1", "md5"]
    assert normalize_algorithms(None) == ["sha256", "sha1", "md5"]


def test_verify_hash_match_and_mismatch(tmp_path):
    path = tmp_path / "sample.txt"
    path.write_text("hello OmniTrace", encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    ok = verify_hash(path, digest)
    assert ok["verified"] is True
    assert ok["status"] == "match"
    assert ok["algorithm"] == "sha256"
    bad = verify_hash(path, "0" * 64)
    assert bad["verified"] is False
    assert bad["status"] == "mismatch"
    invalid = verify_hash(path, "not-hex!")
    assert invalid["verified"] is False
    assert invalid["status"] == "invalid"


def test_infer_algorithm_lengths():
    assert infer_algorithm("a" * 32) == "md5"
    assert infer_algorithm("a" * 40) == "sha1"
    assert infer_algorithm("a" * 64) == "sha256"
    assert infer_algorithm("a" * 128) == "sha512"
    assert infer_algorithm("zz") is None


def test_verify_explicit_algorithm_constant_time_path(tmp_path):
    path = tmp_path / "x.bin"
    path.write_bytes(b"abc")
    md5_hex = hashlib.md5(b"abc").hexdigest()
    result = verify_hash(path, md5_hex.upper(), algorithm="md5")
    assert result["verified"] is True
    assert hmac.compare_digest(result["computed"], md5_hex)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("34.0522, -118.2437", (34.0522, -118.2437)),
        ("34.0522 -118.2437", (34.0522, -118.2437)),
        ("geo:51.5007,-0.1246", (51.5007, -0.1246)),
        ("https://www.openstreetmap.org/?mlat=48.8584&mlon=2.2945#map=15/48.8584/2.2945", (48.8584, 2.2945)),
        ("https://www.google.com/maps/@40.6892,-74.0445,15z", (40.6892, -74.0445)),
        ("34°3'30\"N 118°15'0\"W", (34.0583333, -118.25)),
    ],
)
def test_parse_coordinates(text, expected):
    lat, lon = parse_coordinate_pair(text)
    assert lat == pytest.approx(expected[0], abs=1e-5)
    assert lon == pytest.approx(expected[1], abs=1e-5)


def test_parse_coordinates_rejects_invalid():
    with pytest.raises(ValueError):
        parse_coordinate_pair("95, 200")
    with pytest.raises(ValueError):
        parse_coordinate_pair("not coordinates")
    with pytest.raises(ValueError):
        parse_coordinate_pair("")


def test_parse_location_builds_dms_and_links():
    parsed = parse_location("34.0522, -118.2437")
    assert parsed["latitude_dms"].endswith("N")
    assert parsed["longitude_dms"].endswith("W")
    assert "openstreetmap.org" in parsed["map_links"]["openstreetmap"]
    assert parsed["map_links"]["geo_uri"].startswith("geo:")
    assert format_dms(-33.8688, True).endswith("S")

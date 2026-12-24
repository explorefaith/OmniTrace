"""IPTC IIM metadata extraction (Pillow plus a defensive JPEG/Photoshop IRB parser)."""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import json_safe, timestamp_to_iso
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.images.common import open_image

IPTC_DATASETS: dict[tuple[int, int], str] = {
    (1, 90): "Coded Character Set",
    (1, 0): "Model Version",
    (2, 0): "Record Version",
    (2, 5): "Object Name",
    (2, 10): "Urgency",
    (2, 15): "Category",
    (2, 20): "Supplemental Categories",
    (2, 25): "Keywords",
    (2, 40): "Special Instructions",
    (2, 55): "Date Created",
    (2, 60): "Time Created",
    (2, 62): "Digital Creation Date",
    (2, 63): "Digital Creation Time",
    (2, 65): "Originating Program",
    (2, 70): "Program Version",
    (2, 80): "By-line",
    (2, 85): "By-line Title",
    (2, 90): "City",
    (2, 92): "Sub-location",
    (2, 95): "Province/State",
    (2, 100): "Country/Primary Location Code",
    (2, 101): "Country/Primary Location Name",
    (2, 103): "Original Transmission Reference",
    (2, 105): "Headline",
    (2, 110): "Credit",
    (2, 115): "Source",
    (2, 116): "Copyright Notice",
    (2, 118): "Contact",
    (2, 120): "Caption/Abstract",
    (2, 122): "Writer/Editor",
    (2, 125): "Rasterized Caption",
    (2, 130): "Image Type",
    (2, 131): "Image Orientation",
    (2, 135): "Language Identifier",
    (2, 150): "Audio Type",
    (2, 151): "Audio Sampling Rate",
    (2, 152): "Audio Sampling Resolution",
    (2, 153): "Audio Duration",
    (2, 154): "Audio Outcue",
    (2, 200): "Object Preview File Format",
    (2, 201): "Object Preview File Format Version",
    (2, 202): "Object Preview Data",
}

_MULTI_VALUE_DATASETS = {(2, 20), (2, 25)}
_SKIP_PREVIEW = {(2, 202)}


def _clean_bytes(value: bytes, encoding: str = "utf-8") -> str:
    for candidate in (encoding, "utf-8", "latin-1"):
        try:
            text = value.decode(candidate)
            return text.replace("\x00", "").strip()
        except (UnicodeDecodeError, LookupError):
            continue
    return value.decode("latin-1", errors="replace").replace("\x00", "").strip()


def _parse_iim(data: bytes) -> dict[tuple[int, int], list[bytes]]:
    """Parse IPTC Information Interchange Model datasets."""
    records: dict[tuple[int, int], list[bytes]] = {}
    index = 0
    length = len(data)
    while index + 5 <= length:
        if data[index] != 0x1C:
            # Resynchronise to the next tag marker.
            nxt = data.find(b"\x1c", index + 1)
            if nxt < 0:
                break
            index = nxt
            continue
        record = data[index + 1]
        dataset = data[index + 2]
        size = struct.unpack(">H", data[index + 3 : index + 5])[0]
        cursor = index + 5
        if size & 0x8000:
            # Extended dataset: lower 15 bits give the byte count of the length field.
            count_bytes = size & 0x7FFF
            if count_bytes > 4 or cursor + count_bytes > length:
                break
            size = int.from_bytes(data[cursor : cursor + count_bytes], "big")
            cursor += count_bytes
        if cursor + size > length:
            # Truncated dataset: keep what is available.
            value = data[cursor:length]
            records.setdefault((record, dataset), []).append(value)
            break
        records.setdefault((record, dataset), []).append(data[cursor : cursor + size])
        index = cursor + size
    return records


def _parse_photoshop_resources(segment: bytes) -> list[tuple[int, bytes]]:
    resources: list[tuple[int, bytes]] = []
    data = segment
    if data.startswith(b"Photoshop 3.0\x00"):
        data = data[len(b"Photoshop 3.0\x00") :]
    index = 0
    total = len(data)
    while index + 12 <= total:
        if data[index : index + 4] not in {b"8BIM", b"PHUT", b"DCSR", b"AgHg", b"MeSa"}:
            nxt = data.find(b"8BIM", index + 1)
            if nxt < 0:
                break
            index = nxt
            continue
        resource_id = struct.unpack(">H", data[index + 4 : index + 6])[0]
        name_len = data[index + 6]
        name_total = 1 + name_len
        if name_total % 2:
            name_total += 1
        cursor = index + 6 + name_total
        if cursor + 4 > total:
            break
        size = struct.unpack(">I", data[cursor : cursor + 4])[0]
        cursor += 4
        if cursor + size > total:
            resources.append((resource_id, data[cursor:total]))
            break
        resources.append((resource_id, data[cursor : cursor + size]))
        index = cursor + size + (size % 2)
    return resources


def _extract_jpeg_iptc(path: Path, max_bytes: int = 32 * 1024 * 1024) -> dict[tuple[int, int], list[bytes]]:
    try:
        with path.open("rb") as handle:
            data = handle.read(max_bytes)
    except OSError:
        return {}
    if not data.startswith(b"\xff\xd8"):
        return {}
    merged: dict[tuple[int, int], list[bytes]] = {}
    index = 2
    total = len(data)
    while index + 4 <= total:
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if marker in {0xD8, 0x01} or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        if marker == 0xDA:  # Start of scan: metadata segments are done.
            break
        if index + 4 > total:
            break
        size = struct.unpack(">H", data[index + 2 : index + 4])[0]
        if size < 2:
            break
        payload = data[index + 4 : index + 2 + size]
        if marker == 0xED:  # APP13
            for resource_id, resource in _parse_photoshop_resources(payload):
                if resource_id == 0x0404:
                    for key, values in _parse_iim(resource).items():
                        merged.setdefault(key, []).extend(values)
        index += 2 + size
    return merged


def _normalize_records(records: dict[tuple[int, int], list[bytes]]) -> tuple[dict[str, Any], str]:
    encoding = "utf-8"
    charset_values = records.get((1, 90), [])
    charset_raw = b"".join(charset_values).decode("latin-1", errors="ignore")
    if "\x1b%G" not in charset_raw:
        encoding = "latin-1"
    datasets: dict[str, Any] = {}
    for (record, dataset), raw_values in sorted(records.items()):
        if (record, dataset) in _SKIP_PREVIEW:
            continue
        name = IPTC_DATASETS.get((record, dataset), f"Dataset {record}:{dataset:02d}")
        decoded = [_clean_bytes(v, encoding) for v in raw_values]
        decoded = [v for v in decoded if v]
        if not decoded:
            continue
        key = f"{record}:{dataset:02d}"
        if (record, dataset) in _MULTI_VALUE_DATASETS:
            # Keywords/supplemental categories retain each repeatable value.
            datasets[key] = {"name": name, "value": decoded if len(decoded) > 1 else decoded[0]}
        else:
            datasets[key] = {"name": name, "value": decoded[-1] if len(decoded) > 1 else decoded[0]}
    return datasets, encoding


def _single(datasets: dict[str, Any], record: int, dataset: int) -> Any:
    entry = datasets.get(f"{record}:{dataset:02d}")
    return entry.get("value") if isinstance(entry, dict) else None


class IptcExtractor(BaseExtractor):
    name = "iptc"
    display_name = "IPTC Metadata"
    category = "image"
    provenance = "embedded"
    description = "IPTC IIM caption, by-line, keywords, credit, rights and location fields."
    steps = ("iptc",)
    required_modules = ("PIL",)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        records: dict[tuple[int, int], list[bytes]] = {}
        # Raw JPEG Photoshop resource parsing is authoritative and handles
        # APP13 blocks Pillow may skip.
        if context.file_type.kind == "jpeg":
            records = _extract_jpeg_iptc(context.path)
        if not records:
            try:
                with open_image(context.path) as image:
                    iptc = image.getiptcinfo() if hasattr(image, "getiptcinfo") else None
                    if isinstance(iptc, dict):
                        for key, value in iptc.items():
                            if isinstance(key, tuple) and len(key) == 2:
                                record, dataset = int(key[0]), int(key[1])
                            elif isinstance(key, str) and ":" in key:
                                parts = key.split(":", 1)
                                record, dataset = int(parts[0]), int(parts[1])
                            else:
                                continue
                            values = value if isinstance(value, list) else [value]
                            for item in values:
                                if isinstance(item, str):
                                    item = item.encode("utf-8")
                                if isinstance(item, (bytes, bytearray)):
                                    records.setdefault((record, dataset), []).append(bytes(item))
            except Exception as exc:  # noqa: BLE001
                result.warn(f"IPTC block could not be read through Pillow: {type(exc).__name__}: {exc}")

        if not records:
            result.data = {"found": False, "datasets": {}, "dataset_count": 0}
            return result

        datasets, encoding = _normalize_records(records)
        result.data = {
            "found": bool(datasets),
            "dataset_count": len(datasets),
            "encoding_detected": encoding,
            "datasets": datasets,
        }
        metadata: dict[str, Any] = {}
        mapping = {
            "title": (2, 5),
            "description": (2, 120),
            "headline": (2, 105),
            "author": (2, 80),
            "authors_position": (2, 85),
            "copyright": (2, 116),
            "credit": (2, 110),
            "source": (2, 115),
            "city": (2, 90),
            "sublocation": (2, 92),
            "state": (2, 95),
            "country_code": (2, 100),
            "country": (2, 101),
            "transmission_reference": (2, 103),
            "originating_program": (2, 65),
            "program_version": (2, 70),
            "category": (2, 15),
            "special_instructions": (2, 40),
            "writer_editor": (2, 122),
            "language": (2, 135),
            "urgency": (2, 10),
        }
        for out_key, coords in mapping.items():
            value = _single(datasets, *coords)
            if value:
                metadata[out_key] = value
        keywords = _single(datasets, 2, 25)
        if keywords:
            metadata["keywords"] = keywords if isinstance(keywords, list) else [keywords]
        supplemental = _single(datasets, 2, 20)
        if supplemental:
            metadata["supplemental_categories"] = supplemental if isinstance(supplemental, list) else [supplemental]

        def _iptc_datetime(date_key: tuple[int, int], time_key: tuple[int, int]) -> str | None:
            date_value = _single(datasets, *date_key)
            time_value = _single(datasets, *time_key)
            if not date_value:
                return None
            date_text = str(date_value).strip()
            if len(date_text) == 8 and date_text.isdigit():
                date_text = f"{date_text[:4]}-{date_text[4:6]}-{date_text[6:8]}"
            elif len(date_text) == 4 and date_text.isdigit():
                # IPTC allows YYYYMMDD or YYYYMM or YYYY; partial dates are not ISO timestamps.
                return None
            time_text = ""
            if time_value:
                digits = "".join(ch for ch in str(time_value) if ch.isdigit())
                if len(digits) >= 6:
                    time_text = f"T{digits[:2]}:{digits[2:4]}:{digits[4:6]}"
                    if len(digits) >= 7:
                        time_text += f".{digits[6:]}"
                    if len(digits) >= 11:
                        sign = str(time_value)[len(digits) + 1 : len(digits) + 2] or "+"
                        time_text += f"{sign}{digits[-4:-2]}:{digits[-2:]}"
                    else:
                        time_text += "Z"
            return timestamp_to_iso(date_text + time_text) or timestamp_to_iso(date_text)

        created = _iptc_datetime((2, 55), (2, 60))
        if created:
            metadata["created"] = created
        digital_created = _iptc_datetime((2, 62), (2, 63))
        if digital_created:
            metadata["digital_created"] = digital_created
        result.metadata = metadata
        return result

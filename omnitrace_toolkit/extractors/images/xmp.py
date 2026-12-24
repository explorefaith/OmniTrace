"""XMP (Extensible Metadata Platform) extraction from image containers."""

from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import json_safe, timestamp_to_iso, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.images.common import open_image

XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
_XMPMETA_RE = re.compile(rb"<x:xmpmeta\b[^>]*>.*?</x:xmpmeta>", re.DOTALL | re.IGNORECASE)
_RDF_RE = re.compile(rb"<rdf:RDF\b[^>]*>.*?</rdf:RDF>", re.DOTALL | re.IGNORECASE)
_MAX_SCAN_BYTES = 16 * 1024 * 1024


def _register_heif() -> None:
    try:
        from omnitrace_toolkit.extractors.images.common import register_heif

        register_heif()
    except Exception:  # noqa: BLE001
        pass


def find_xmp_packet(path: Path, *, max_scan_bytes: int = _MAX_SCAN_BYTES) -> bytes | None:
    """Locate an XMP packet in a file without interpreting it."""
    try:
        with open_image(path) as image:
            for key in ("xmp", "XML:com.adobe.xmp", "XML:com.adobe.xmp "):
                value = image.info.get(key)
                if isinstance(value, bytes) and value.strip():
                    return value
                if isinstance(value, str) and value.strip():
                    return value.encode("utf-8", errors="replace")
            try:
                tag_v2 = getattr(image, "tag_v2", None)
                if tag_v2 is not None and 700 in tag_v2:
                    raw = tag_v2[700]
                    if isinstance(raw, (bytes, bytearray)) and raw.strip():
                        return bytes(raw)
                    if isinstance(raw, str) and raw.strip():
                        return raw.encode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass

    try:
        with path.open("rb") as handle:
            data = handle.read(max_scan_bytes)
    except OSError:
        return None
    # APP1 XMP segments should contain the standard header. Search directly for
    # the packet as a robust fallback for PNG/WebP/JPEG variants.
    for pattern in (_XMPMETA_RE, _RDF_RE):
        match = pattern.search(data)
        if match:
            packet = match.group(0)
            # Expand to xpacket wrapper only if immediately adjacent is harmless;
            # the xmpmeta/RDF element is sufficient for XML parsing.
            return packet
    header_index = data.find(XMP_HEADER)
    if header_index >= 0:
        remainder = data[header_index + len(XMP_HEADER) :]
        end = remainder.find(b"<?xpacket end=")
        if end < 0:
            end = remainder.find(b"\x00")
        if end > 0:
            return remainder[:end].strip()
    return None


def _parse_xml(packet: bytes) -> Any:
    try:
        from defusedxml import ElementTree as DefusedET  # type: ignore

        return DefusedET.fromstring(packet)
    except ImportError:
        import xml.etree.ElementTree as ET

        return ET.fromstring(packet)


def _collect_namespaces(packet: bytes) -> dict[str, str]:
    namespaces: dict[str, str] = {}
    try:
        import xml.etree.ElementTree as ET

        for _event, (prefix, uri) in ET.iterparse(io.BytesIO(packet), events=("start-ns",)):
            if prefix and uri:
                namespaces.setdefault(prefix, uri)
    except Exception:  # noqa: BLE001
        pass
    return namespaces


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _qname(tag: str, uri_to_prefix: dict[str, str]) -> str:
    if tag.startswith("{") and "}" in tag:
        uri, local = tag[1:].split("}", 1)
        prefix = uri_to_prefix.get(uri)
        return f"{prefix}:{local}" if prefix else local
    return tag


def _text_of(element: Any, uri_to_prefix: dict[str, str]) -> Any:
    # rdf:resource attribute
    for key, value in element.attrib.items():
        if _local(key) == "resource":
            return value.strip()
    children = list(element)
    if not children:
        return (element.text or "").strip()
    # Containers (Bag/Seq/Alt) -> list of item values.
    containers = [c for c in children if _local(c.tag) in {"Bag", "Seq", "Alt"}]
    if containers:
        items: list[Any] = []
        for container in containers:
            for item in list(container):
                if _local(item.tag) == "li":
                    value = _text_of(item, uri_to_prefix)
                    lang = next((v for k, v in item.attrib.items() if _local(k) == "lang"), None)
                    if lang:
                        items.append({"lang": lang, "value": value})
                    elif value not in items:
                        items.append(value)
        return items
    # Structured value: nested field elements.
    nested: dict[str, Any] = {}
    for child in children:
        key = _qname(child.tag, uri_to_prefix)
        value = _text_of(child, uri_to_prefix)
        if key in nested:
            if not isinstance(nested[key], list):
                nested[key] = [nested[key]]
            nested[key].append(value)
        else:
            nested[key] = value
    if (element.text or "").strip():
        nested["#text"] = element.text.strip()
    return nested


def _flatten_properties(properties: dict[str, Any]) -> dict[str, Any]:
    """Also expose unprefixed local-name aliases for convenient access."""
    flat: dict[str, Any] = {}
    for key, value in properties.items():
        flat[key] = value
        if ":" in key:
            local = key.split(":", 1)[1]
            flat.setdefault(local, value)
    return flat


def _preferred_text(value: Any) -> str | None:
    """Pick a string from a plain/list/x-default XMP value."""
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        preferred = None
        for item in value:
            if isinstance(item, dict) and item.get("lang") in {"x-default", "x-repair"}:
                preferred = str(item.get("value") or "").strip()
                break
        if preferred:
            return preferred
        for item in value:
            if isinstance(item, dict):
                candidate = str(item.get("value") or "").strip()
            else:
                candidate = str(item).strip()
            if candidate:
                return candidate
    if isinstance(value, dict):
        if "#text" in value:
            return str(value["#text"]).strip() or None
        for candidate in value.values():
            text = _preferred_text(candidate)
            if text:
                return text
    return str(value).strip() or None


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if isinstance(item, dict):
                text = str(item.get("value") or "").strip()
            else:
                text = str(item).strip()
            if text and text not in out:
                out.append(text)
        return out
    if isinstance(value, dict):
        return [str(v).strip() for v in value.values() if str(v).strip()]
    return [part.strip() for part in re.split(r"[,;]", str(value)) if part.strip()]


def _parse_xmp_coordinate(raw: Any, ref: str | None) -> float | None:
    """Parse XMP GPS coordinates such as '34,3.5N' or '118,15,30W'."""
    if raw is None:
        return None
    text = str(raw).strip()
    direction = None
    match = re.search(r"([NSEWnsew])\s*$", text)
    if match:
        direction = match.group(1).upper()
        text = text[: match.start()].strip()
    if not text:
        return None
    sign = -1.0 if text.startswith("-") else 1.0
    text = text.lstrip("+-").strip()
    parts = [p.strip() for p in re.split(r"[,;\s]+", text) if p.strip()]
    try:
        numbers = [float(p) for p in parts]
    except ValueError:
        return None
    if not numbers or len(numbers) > 3:
        return None
    value = numbers[0]
    if len(numbers) >= 2:
        value += numbers[1] / 60.0
    if len(numbers) == 3:
        value += numbers[2] / 3600.0
    value *= sign
    ref_upper = (ref or direction or "").strip().upper()
    if ref_upper in {"S", "W"}:
        value = -abs(value)
    elif ref_upper in {"N", "E"}:
        value = abs(value)
    return round(value, 7)


def _parse_xmp_altitude(raw: Any, ref: Any) -> float | None:
    if raw is None:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(raw))
    if not match:
        return None
    value = float(match.group(0))
    try:
        if int(float(str(ref).strip())) == 1:
            value = -abs(value)
    except (TypeError, ValueError):
        pass
    return value


class XmpExtractor(BaseExtractor):
    name = "xmp"
    display_name = "XMP Metadata"
    category = "image"
    provenance = "embedded"
    description = "Adobe XMP packets: titles, creators, rights, editing history, keywords and GPS fallback."
    steps = ("xmp",)
    required_modules = ("PIL",)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        packet = find_xmp_packet(context.path)
        result.data = {"found": False, "properties": {}, "namespaces": {}, "gps": None}
        if not packet:
            return result
        packet = packet[:4 * 1024 * 1024]
        result.data["packet_bytes"] = len(packet)
        result.data["packet_sha256"] = hashlib.sha256(packet).hexdigest()
        try:
            root = _parse_xml(packet)
        except Exception as exc:  # noqa: BLE001
            result.warn(f"XMP packet is present but could not be parsed: {type(exc).__name__}: {exc}")
            result.data["found"] = True
            result.data["parse_error"] = True
            return result

        namespaces = _collect_namespaces(packet)
        uri_to_prefix: dict[str, str] = {}
        for prefix, uri in namespaces.items():
            uri_to_prefix.setdefault(uri, prefix)
        properties: dict[str, Any] = {}
        rdf_local = _local(root.tag)
        descriptions = []
        if rdf_local == "RDF":
            descriptions = [child for child in list(root) if _local(child.tag) == "Description"]
        elif rdf_local == "Description":
            descriptions = [root]
        else:
            descriptions = [el for el in root.iter() if _local(el.tag) == "Description"]
        for description in descriptions:
            for attr, value in description.attrib.items():
                if _local(attr) in {"about", "ID", "nodeID"}:
                    continue
                properties[_qname(attr, uri_to_prefix)] = value.strip()
            for child in list(description):
                key = _qname(child.tag, uri_to_prefix)
                value = _text_of(child, uri_to_prefix)
                properties[key] = value
        if not properties and root is not None:
            # Some minimal packets put properties directly beneath rdf:RDF.
            for child in list(root):
                if _local(child.tag) != "Description":
                    properties[_qname(child.tag, uri_to_prefix)] = _text_of(child, uri_to_prefix)

        flat = _flatten_properties(properties)
        result.data["found"] = bool(properties)
        result.data["properties"] = json_safe(properties)
        result.data["namespaces"] = namespaces

        metadata: dict[str, Any] = {}
        title = _preferred_text(flat.get("dc:title") or flat.get("title"))
        if title:
            metadata["title"] = title
        description = _preferred_text(flat.get("dc:description") or flat.get("description"))
        if description:
            metadata["description"] = description
        creators = _as_list(flat.get("dc:creator") or flat.get("creator"))
        if creators:
            metadata["author"] = ", ".join(creators)
            metadata["creators"] = creators
        keywords = _as_list(flat.get("dc:subject") or flat.get("subject"))
        if keywords:
            metadata["keywords"] = keywords
        rights = _preferred_text(flat.get("dc:rights") or flat.get("rights"))
        if rights:
            metadata["rights"] = rights
        creator_tool = _preferred_text(flat.get("xmp:CreatorTool") or flat.get("CreatorTool"))
        if creator_tool:
            metadata["creator_tool"] = creator_tool
            metadata["software"] = creator_tool
        created = timestamp_to_iso(
            flat.get("xmp:CreateDate")
            or flat.get("photoshop:DateCreated")
            or flat.get("exif:DateTimeOriginal")
        )
        if created:
            metadata["created"] = created
        modified = timestamp_to_iso(flat.get("xmp:ModifyDate") or flat.get("xmp:MetadataDate"))
        if modified:
            metadata["modified"] = modified
        for xmp_key, out_key in (
            ("xmp:Rating", "rating"),
            ("xmp:Label", "label"),
            ("photoshop:Headline", "headline"),
            ("photoshop:Credit", "credit"),
            ("photoshop:Source", "source"),
            ("photoshop:AuthorsPosition", "authors_position"),
            ("photoshop:City", "city"),
            ("photoshop:State", "state"),
            ("photoshop:Country", "country"),
            ("Iptc4xmpCore:Location", "location"),
            ("Iptc4xmpCore:CountryCode", "country_code"),
            ("photoshop:Instructions", "instructions"),
            ("xmp:Nickname", "nickname"),
            ("exif:Make", "camera_make"),
            ("exif:Model", "camera_model"),
            ("exif:LensModel", "lens_model"),
        ):
            value = flat.get(xmp_key)
            text_value = _preferred_text(value)
            if text_value:
                metadata.setdefault(out_key, text_value)
        history = flat.get("xmpMM:History")
        if history:
            result.data["history"] = history

        # GPS fallback supplied by XMP (used when EXIF GPS is absent).
        lat_raw = flat.get("exif:GPSLatitude") or flat.get("GPSLatitude")
        lon_raw = flat.get("exif:GPSLongitude") or flat.get("GPSLongitude")
        lat_ref = _preferred_text(flat.get("exif:GPSLatitudeRef"))
        lon_ref = _preferred_text(flat.get("exif:GPSLongitudeRef"))
        latitude = _parse_xmp_coordinate(lat_raw, lat_ref) if lat_raw is not None else None
        longitude = _parse_xmp_coordinate(lon_raw, lon_ref) if lon_raw is not None else None
        gps: dict[str, Any] | None = None
        if latitude is not None and longitude is not None and -90 <= latitude <= 90 and -180 <= longitude <= 180:
            gps = {"latitude": latitude, "longitude": longitude, "source": "xmp"}
            altitude = _parse_xmp_altitude(flat.get("exif:GPSAltitude"), flat.get("exif:GPSAltitudeRef"))
            if altitude is not None:
                gps["altitude_m"] = altitude
            timestamp = _preferred_text(flat.get("exif:GPSTimeStamp"))
            datestamp = _preferred_text(flat.get("exif:GPSDateStamp"))
            if timestamp:
                gps["timestamp"] = f"{datestamp}T{timestamp}Z" if datestamp else timestamp
            result.data["gps"] = gps
            metadata["gps_latitude"] = latitude
            metadata["gps_longitude"] = longitude
            if altitude is not None:
                metadata["gps_altitude_m"] = altitude
        result.metadata = metadata
        if not properties:
            result.warn("XMP container was found but contained no readable properties.")
        return result

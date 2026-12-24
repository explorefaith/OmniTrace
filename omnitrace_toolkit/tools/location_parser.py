"""Coordinate parsing, formatting and map-link helpers."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from omnitrace_toolkit.core.utils import EMAIL_RE, URL_RE

DMS_PART_RE = re.compile(
    r"""(?P<deg>-?\d+(?:\.\d+)?)\s*[°ºd]\s*
        (?:(?P<min>\d+(?:\.\d+)?)\s*['′’m]\s*)?
        (?:(?P<sec>\d+(?:\.\d+)?)\s*["″”s]\s*)?
        (?P<hemi>[NSEWnsew])?""",
    re.VERBOSE,
)
DECIMAL_PAIR_RE = re.compile(
    r"^\s*([+-]?\d{1,3}(?:\.\d+)?)\s*[,;\s]\s*([+-]?\d{1,3}(?:\.\d+)?)\s*$"
)


def _validate(latitude: float, longitude: float) -> tuple[float, float]:
    if not (-90.0 <= latitude <= 90.0):
        raise ValueError(f"Latitude out of range (-90..90): {latitude}")
    if not (-180.0 <= longitude <= 180.0):
        raise ValueError(f"Longitude out of range (-180..180): {longitude}")
    if latitude != latitude or longitude != longitude:  # NaN check
        raise ValueError("Coordinates must be finite numbers")
    return round(latitude, 7), round(longitude, 7)


def dms_to_decimal(degrees: float, minutes: float = 0.0, seconds: float = 0.0, hemisphere: str = "") -> float:
    if minutes < 0 or seconds < 0 or minutes >= 60 or seconds >= 60:
        raise ValueError("Minutes and seconds must be in [0, 60)")
    value = abs(degrees) + minutes / 60.0 + seconds / 3600.0
    if degrees < 0:
        value = -value
    hemisphere = (hemisphere or "").strip().upper()
    if hemisphere in {"S", "W"}:
        value = -abs(value)
    elif hemisphere in {"N", "E"}:
        value = abs(value)
    return value


def parse_dms(text: str) -> tuple[float, float] | None:
    """Parse a DMS pair such as ``34°3'30"N 118°15'0"W``."""
    parts = [m for m in DMS_PART_RE.finditer(text) if m.group("deg") is not None]
    if len(parts) < 2:
        return None
    values: list[float] = []
    hemispheres: list[str] = []
    for match in parts[:2]:
        value = dms_to_decimal(
            float(match.group("deg")),
            float(match.group("min") or 0),
            float(match.group("sec") or 0),
            match.group("hemi") or "",
        )
        values.append(value)
        hemispheres.append((match.group("hemi") or "").upper())
    lat, lon = values
    # If the first is E/W and second is N/S, swap them.
    if hemispheres[0] in {"E", "W"} and hemispheres[1] in {"N", "S"}:
        lat, lon = lon, lat
    return lat, lon


def parse_coordinate_pair(text: str) -> tuple[float, float]:
    """Parse decimal or DMS coordinate pairs; raises ValueError on failure."""
    if not text or not text.strip():
        raise ValueError("Empty coordinate string")
    cleaned = text.strip()
    # geo: URI
    geo_match = re.search(r"geo:([+-]?\d+(?:\.\d+)?),([+-]?\d+(?:\.\d+)?)", cleaned, re.IGNORECASE)
    if geo_match:
        return _validate(float(geo_match.group(1)), float(geo_match.group(2)))
    # Map URLs: @lat,lon / query=lat,lon / mlat=..&mlon=.. / ll=lat,lon
    if cleaned.lower().startswith(("http://", "https://")):
        decoded = unquote(cleaned)
        at_match = re.search(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", decoded)
        if at_match:
            return _validate(float(at_match.group(1)), float(at_match.group(2)))
        query = parse_qs(urlparse(decoded).query)
        if "mlat" in query and "mlon" in query:
            return _validate(float(query["mlat"][0]), float(query["mlon"][0]))
        for key in ("q", "query", "ll", "center", "destination"):
            if key in query:
                candidate = query[key][0]
                pair = re.match(r"^\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)", candidate)
                if pair:
                    return _validate(float(pair.group(1)), float(pair.group(2)))
        pair = re.search(r"(-?\d{1,2}(?:\.\d+)?),(-?\d{1,3}(?:\.\d+)?)", decoded)
        if pair:
            return _validate(float(pair.group(1)), float(pair.group(2)))
        raise ValueError("No coordinates found in URL")
    # Decimal pair.
    match = DECIMAL_PAIR_RE.match(cleaned)
    if match:
        return _validate(float(match.group(1)), float(match.group(2)))
    # DMS pair.
    dms = parse_dms(cleaned)
    if dms is not None:
        return _validate(*dms)
    # Single DMS component with hemisphere plus a second component.
    if cleaned.upper().count("N") + cleaned.upper().count("S") == 1:
        raise ValueError("Need both latitude and longitude")
    raise ValueError(
        "Could not parse coordinates. Use 'lat, lon' (e.g. 34.0522, -118.2437), "
        "DMS (34°3'30\"N 118°15'0\"W), a geo: URI, or a map URL."
    )


def format_dms(value: float, is_latitude: bool) -> str:
    hemisphere = ("N" if value >= 0 else "S") if is_latitude else ("E" if value >= 0 else "W")
    absolute = abs(float(value))
    degrees = int(absolute)
    minutes_float = (absolute - degrees) * 60
    minutes = int(minutes_float)
    seconds = (minutes_float - minutes) * 60
    return f"{degrees}°{minutes:02d}'{seconds:05.2f}\"{hemisphere}"


def parse_location(text: str) -> dict[str, Any]:
    """Parse a coordinate string and attach DMS + map links."""
    latitude, longitude = parse_coordinate_pair(text)
    from omnitrace_toolkit.extractors.images.gps import build_map_links

    return {
        "latitude": latitude,
        "longitude": longitude,
        "latitude_dms": format_dms(latitude, True),
        "longitude_dms": format_dms(longitude, False),
        "decimal": f"{latitude:.6f}, {longitude:.6f}",
        "map_links": build_map_links(latitude, longitude),
        "input": text,
    }


def extract_mentions(text: str) -> list[str]:
    """Return map/location-like URLs found in text (helper for OCR results)."""
    found: list[str] = []
    for url in URL_RE.findall(text or ""):
        lower = url.lower()
        if any(token in lower for token in ("maps.", "google.com/maps", "openstreetmap", "geo:", "maps.apple")):
            if url not in found:
                found.append(url)
    return found


def looks_like_location_text(text: str) -> bool:
    if not text:
        return False
    if EMAIL_RE.search(text):
        return False
    try:
        parse_coordinate_pair(text)
        return True
    except ValueError:
        return extract_mentions(text) != []

"""GPS coordinate extraction from EXIF (and XMP fallback when EXIF is absent)."""

from __future__ import annotations

import datetime as dt
from typing import Any
from urllib.parse import quote

from PIL import ExifTags, TiffImagePlugin

from omnitrace_toolkit.core.utils import timestamp_to_iso
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.images.common import open_image

ALTITUDE_REF = {0: "Above sea level", 1: "Below sea level", 2: "Above sea level (ellipsoidal)", 3: "Below sea level (ellipsoidal)"}
STATUS_NAMES = {"A": "Measurement in progress", "V": "Measurement interrupted"}
SPEED_REF_UNITS = {"K": "km/h", "M": "mph", "N": "knots"}
DIRECTION_REF = {"T": "True direction", "M": "Magnetic direction"}


def _rational(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, TiffImagePlugin.IFDRational):
        try:
            return float(value.numerator) / float(value.denominator) if value.denominator else None
        except (ZeroDivisionError, ValueError, OverflowError):
            return None
    if isinstance(value, (tuple, list)) and len(value) == 2 and all(isinstance(v, (int, float)) for v in value):
        return float(value[0]) / float(value[1]) if value[1] else None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _dms_to_decimal(dms: Any) -> float | None:
    if not isinstance(dms, (tuple, list)) or len(dms) != 3:
        if isinstance(dms, (int, float)):
            return float(dms)
        return None
    degrees = _rational(dms[0])
    minutes = _rational(dms[1])
    seconds = _rational(dms[2])
    if degrees is None or minutes is None or seconds is None:
        return None
    return round(degrees + minutes / 60.0 + seconds / 3600.0, 7)


def _decode_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("ascii", errors="ignore").strip("\x00 ") or None
    return str(value).strip("\x00 ") or None


def build_map_links(latitude: float, longitude: float, zoom: int = 15) -> dict[str, str]:
    lat = f"{latitude:.6f}"
    lon = f"{longitude:.6f}"
    return {
        "openstreetmap": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map={zoom}/{lat}/{lon}",
        "google_maps": f"https://www.google.com/maps/search/?api=1&query={quote(lat + ',' + lon)}",
        "geo_uri": f"geo:{lat},{lon}",
    }


def _gps_timestamp(date_stamp: str | None, time_stamp: Any) -> str | None:
    if not date_stamp:
        return None
    try:
        if isinstance(time_stamp, (tuple, list)) and len(time_stamp) == 3:
            hour = _rational(time_stamp[0])
            minute = _rational(time_stamp[1])
            second = _rational(time_stamp[2])
            if None in (hour, minute, second):
                return None
            date_part = date_stamp.strip().replace(":", "-")
            year, month, day = (int(part) for part in date_part.split("-")[:3])
            whole_seconds = int(second)
            micro = int(round((second - whole_seconds) * 1_000_000))
            if micro == 1_000_000:
                whole_seconds += 1
                micro = 0
            value = dt.datetime(
                year, month, day, int(hour), int(minute), whole_seconds, micro, tzinfo=dt.timezone.utc
            )
            return value.isoformat()
        return timestamp_to_iso(date_stamp)
    except (ValueError, TypeError, OverflowError):
        return None


class GpsExtractor(BaseExtractor):
    name = "gps"
    display_name = "GPS Location"
    category = "image"
    provenance = "embedded"
    description = "Embedded GPS coordinates, altitude, direction and UTC timestamp with map links."
    steps = ("gps",)
    required_modules = ("PIL",)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        gps_tags: dict[str, Any] = {}
        try:
            with open_image(context.path) as image:
                exif = image.getexif()
                if exif:
                    ifd = exif.get_ifd(ExifTags.IFD.GPSInfo) or {}
                    gps_tags = {str(ExifTags.GPSTAGS.get(k, f"GPS{k}")): v for k, v in ifd.items()}
        except Exception as exc:  # noqa: BLE001
            result.warn(f"Could not read EXIF GPS IFD: {type(exc).__name__}: {exc}")

        gps: dict[str, Any] = {"found": False, "source": None}
        raw_tags: dict[str, Any] = {}
        for key, value in gps_tags.items():
            if isinstance(value, bytes):
                raw_tags[key] = _decode_text(value)
            elif isinstance(value, (tuple, list)):
                raw_tags[key] = [_rational(v) if _rational(v) is not None else _decode_text(v) for v in value]
            else:
                num = _rational(value)
                raw_tags[key] = num if num is not None else _decode_text(value)
        if gps_tags:
            latitude = _dms_to_decimal(gps_tags.get("GPSLatitude"))
            longitude = _dms_to_decimal(gps_tags.get("GPSLongitude"))
            lat_ref = (_decode_text(gps_tags.get("GPSLatitudeRef")) or "N").upper()[:1]
            lon_ref = (_decode_text(gps_tags.get("GPSLongitudeRef")) or "E").upper()[:1]
            if latitude is not None and lat_ref == "S":
                latitude = -abs(latitude)
            if longitude is not None and lon_ref == "W":
                longitude = -abs(longitude)
            if latitude is not None and longitude is not None:
                if -90 <= latitude <= 90 and -180 <= longitude <= 180:
                    gps.update(
                        {
                            "found": True,
                            "source": "exif",
                            "latitude": round(latitude, 7),
                            "longitude": round(longitude, 7),
                            "latitude_ref": lat_ref,
                            "longitude_ref": lon_ref,
                        }
                    )
                    altitude = _rational(gps_tags.get("GPSAltitude"))
                    altitude_ref = gps_tags.get("GPSAltitudeRef")
                    alt_ref_value = None
                    if altitude_ref is not None:
                        try:
                            alt_ref_value = int(altitude_ref[0] if isinstance(altitude_ref, (tuple, list)) else altitude_ref)
                        except (TypeError, ValueError):
                            alt_ref_value = None
                    if altitude is not None:
                        if alt_ref_value in {1, 3}:
                            altitude = -abs(altitude)
                        gps["altitude_m"] = round(altitude, 3)
                        gps["altitude_ref"] = ALTITUDE_REF.get(alt_ref_value or 0)
                    timestamp = _gps_timestamp(
                        _decode_text(gps_tags.get("GPSDateStamp")), gps_tags.get("GPSTimeStamp")
                    )
                    if timestamp:
                        gps["timestamp_utc"] = timestamp
                        gps["date_stamp"] = _decode_text(gps_tags.get("GPSDateStamp"))
                        gps["time_stamp_utc"] = raw_tags.get("GPSTimeStamp")
                    speed = _rational(gps_tags.get("GPSSpeed"))
                    if speed is not None:
                        speed_ref = (_decode_text(gps_tags.get("GPSSpeedRef")) or "K").upper()
                        gps["speed"] = round(speed, 3)
                        gps["speed_unit"] = SPEED_REF_UNITS.get(speed_ref, speed_ref)
                    direction = _rational(gps_tags.get("GPSImgDirection"))
                    if direction is not None:
                        gps["image_direction_deg"] = round(direction, 2)
                        gps["image_direction_ref"] = DIRECTION_REF.get(
                            (_decode_text(gps_tags.get("GPSImgDirectionRef")) or "T").upper(), "Unknown"
                        )
                    for tag_key, out_key, cast in (
                        ("GPSSatellites", "satellites", _decode_text),
                        ("GPSStatus", "status", _decode_text),
                        ("GPSMeasureMode", "measure_mode", _decode_text),
                        ("GPSDOP", "dilution_of_precision", _rational),
                        ("GPSMapDatum", "map_datum", _decode_text),
                        ("GPSProcessingMethod", "processing_method", _decode_text),
                        ("GPSAreaInformation", "area_information", _decode_text),
                        ("GPSDestLatitude", "dest_latitude", _dms_to_decimal),
                        ("GPSDestLongitude", "dest_longitude", _dms_to_decimal),
                    ):
                        if gps_tags.get(tag_key) is not None:
                            converted = cast(gps_tags[tag_key])
                            if converted is not None:
                                gps[out_key] = converted
                else:
                    result.warn(f"EXIF GPS coordinates are out of range ({latitude}, {longitude}); ignored.")
            else:
                result.warn("EXIF GPS IFD is present but latitude/longitude could not be decoded.")
            gps["raw_tags"] = raw_tags

        xmp_gps = context.prior_data("xmp", {}) or {}
        if isinstance(xmp_gps, dict) and not gps.get("found") and isinstance(xmp_gps.get("gps"), dict):
            candidate = xmp_gps["gps"]
            lat, lon = candidate.get("latitude"), candidate.get("longitude")
            if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and -90 <= lat <= 90 and -180 <= lon <= 180:
                gps.update({"found": True, "source": "xmp", "latitude": round(float(lat), 7), "longitude": round(float(lon), 7)})
                if candidate.get("altitude_m") is not None:
                    gps["altitude_m"] = candidate["altitude_m"]
                if candidate.get("timestamp"):
                    gps["timestamp_utc"] = candidate["timestamp"]
                gps["exif_tags"] = raw_tags or None

        if gps.get("found"):
            gps["decimal"] = f"{gps['latitude']:.6f}, {gps['longitude']:.6f}"
            gps["iso6709"] = f"{gps.get('altitude_m', '')}{'+' if gps['latitude'] >= 0 else '-'}{abs(gps['latitude']):.6f}{'+' if gps['longitude'] >= 0 else '-'}{abs(gps['longitude']):.6f}/"
            gps["map_links"] = build_map_links(gps["latitude"], gps["longitude"])
            provider = str(context.option("map_provider", "openstreetmap") or "openstreetmap")
            gps["preferred_map_link"] = gps["map_links"].get(provider, gps["map_links"]["openstreetmap"])
            result.metadata = {
                "gps_latitude": gps["latitude"],
                "gps_longitude": gps["longitude"],
                "map_url": gps["preferred_map_link"],
            }
            if gps.get("altitude_m") is not None:
                result.metadata["gps_altitude_m"] = gps["altitude_m"]
            if gps.get("timestamp_utc"):
                result.metadata["gps_timestamp_utc"] = gps["timestamp_utc"]
        else:
            gps.setdefault("reason", "No embedded GPS coordinates found in EXIF or XMP.")
            if raw_tags:
                gps["exif_tags"] = raw_tags
        result.data = gps
        return result

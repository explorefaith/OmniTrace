"""EXIF metadata extraction for images (Pillow core with optional ExifTool)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PIL import ExifTags, TiffImagePlugin

from omnitrace_toolkit.core.utils import json_safe, timestamp_to_iso
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.images.common import open_image

ORIENTATION_NAMES = {
    1: "Normal (no rotation)",
    2: "Mirrored horizontally",
    3: "Rotated 180 degrees",
    4: "Mirrored vertically",
    5: "Mirrored horizontally, rotated 270 CW",
    6: "Rotated 90 CW",
    7: "Mirrored horizontally, rotated 90 CW",
    8: "Rotated 270 CW",
}

COLOR_SPACE_NAMES = {1: "sRGB", 2: "Adobe RGB", 65535: "Uncalibrated"}
EXPOSURE_PROGRAM_NAMES = {
    0: "Not defined",
    1: "Manual",
    2: "Normal program",
    3: "Aperture priority",
    4: "Shutter priority",
    5: "Creative program",
    6: "Action program",
    7: "Portrait mode",
    8: "Landscape mode",
}
METERING_MODE_NAMES = {
    0: "Unknown",
    1: "Average",
    2: "Center-weighted average",
    3: "Spot",
    4: "Multi-spot",
    5: "Multi-segment / Pattern",
    6: "Partial",
    255: "Other",
}
LIGHT_SOURCE_NAMES = {
    0: "Unknown",
    1: "Daylight",
    2: "Fluorescent",
    3: "Tungsten (incandescent)",
    4: "Flash",
    9: "Fine weather",
    10: "Cloudy weather",
    11: "Shade",
    12: "Daylight fluorescent (D 5700-7100K)",
    13: "Day white fluorescent (N 4600-5400K)",
    14: "Cool white fluorescent (W 3900-4500K)",
    15: "White fluorescent (WW 3200-3700K)",
    17: "Standard light A",
    18: "Standard light B",
    19: "Standard light C",
    20: "D55",
    21: "D65",
    22: "D75",
    23: "D50",
    24: "ISO studio tungsten",
    255: "Other",
}
EXPOSURE_MODE_NAMES = {0: "Auto exposure", 1: "Manual exposure", 2: "Auto bracket"}
WHITE_BALANCE_NAMES = {0: "Auto white balance", 1: "Manual white balance"}
SCENE_CAPTURE_NAMES = {0: "Standard", 1: "Landscape", 2: "Portrait", 3: "Night scene"}
RESOLUTION_UNIT_NAMES = {1: "none", 2: "inches", 3: "centimeters"}
SENSITIVITY_TYPE_NAMES = {0: "Unknown", 1: "Standard output sensitivity", 2: "Recommended exposure index", 3: "ISO speed", 4: "Standard output sensitivity and recommended exposure index", 5: "Standard output sensitivity and ISO speed", 6: "Recommended exposure index and ISO speed", 7: "Standard output sensitivity, recommended exposure index and ISO speed"}

# Tags that hold binary blobs or pointers we do not want to expand.
_SKIP_TAGS = {34665, 34853, 40965, 37500, 513, 514, 700, 33723, 34377}
_SENSITIVE_BINARY_TAGS = {"MakerNote", "UserComment", "PrintImageMatching", "ImageSourceData"}


def _tag_name(tag: int) -> str:
    return str(ExifTags.TAGS.get(tag, f"Tag0x{tag:04x}"))


def _normalize(value: Any, *, tag_name: str = "", depth: int = 0) -> Any:
    if depth > 6:
        return "<max-depth>"
    if isinstance(value, bytes):
        if tag_name in _SENSITIVE_BINARY_TAGS or len(value) > 512:
            return f"<binary data: {len(value)} bytes>"
        for encoding in ("utf-8", "utf-16", "latin-1"):
            try:
                decoded = value.decode(encoding).replace("\x00", "").strip()
                if decoded:
                    return decoded
            except UnicodeDecodeError:
                continue
        return f"<binary data: {len(value)} bytes>"
    if isinstance(value, TiffImagePlugin.IFDRational):
        try:
            denominator = value.denominator
            numerator = value.numerator
            if denominator == 0:
                return str(value)
            return round(float(numerator) / float(denominator), 8)
        except (ZeroDivisionError, ValueError, OverflowError):
            return str(value)
    if isinstance(value, (tuple, list)):
        return [_normalize(v, tag_name=tag_name, depth=depth + 1) for v in value]
    if isinstance(value, dict):
        return {str(k): _normalize(v, depth=depth + 1) for k, v in value.items()}
    return value


def _first_number(value: Any) -> float | int | None:
    if isinstance(value, (list, tuple)):
        if not value:
            return None
        value = value[0]
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        rounded = round(value, 8)
        return int(rounded) if float(rounded).is_integer() else rounded
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_exposure_time(seconds: float | int | None) -> str | None:
    if seconds is None or seconds <= 0:
        return None
    if seconds >= 1:
        return f"{seconds:g} s"
    denominator = round(1 / seconds)
    return f"1/{denominator} s" if denominator > 0 else None


def _combine_offset(date_value: str | None, offset: str | None) -> str | None:
    if not date_value:
        return None
    text = str(date_value).strip()
    if offset and len(offset) >= 5:
        clean_offset = offset.strip().replace(":", "")[:5]
        if clean_offset[0] in "+-" and ":" not in text:
            candidate = timestamp_to_iso(f"{text}{clean_offset[:3]}:{clean_offset[3:]}")
            if candidate:
                return candidate
    return timestamp_to_iso(text)


def _extract_with_exiftool(path: Path, options: dict[str, Any]) -> dict[str, Any] | None:
    """Optional ExifTool enrichment when the binary is installed/configured."""
    configured = str(options.get("exiftool_cmd") or "").strip()
    binary = configured if configured and Path(configured).expanduser().exists() else shutil.which("exiftool")
    if not binary:
        return None
    try:
        completed = subprocess.run(
            [binary, "-j", "-G1", "-s", "-api", "LargeFileSupport=1", "--", str(path)],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        if completed.returncode != 0:
            return {"error": (completed.stderr or "ExifTool failed").strip()[:500]}
        payload = json.loads(completed.stdout or "[]")
        if isinstance(payload, list) and payload and isinstance(payload[0], dict):
            return json_safe(payload[0])
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        return {"error": f"ExifTool enrichment failed: {type(exc).__name__}: {exc}"}
    return None


class ExifExtractor(BaseExtractor):
    name = "exif"
    display_name = "EXIF Metadata"
    category = "image"
    provenance = "embedded"
    description = "Camera, lens, exposure, orientation, authorship and embedded capture timestamps."
    steps = ("exif",)
    required_modules = ("PIL",)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        tags: dict[str, Any] = {}
        exif_ifd: dict[str, Any] = {}
        with open_image(context.path) as image:
            try:
                exif = image.getexif()
            except Exception as exc:  # noqa: BLE001
                result.warn(f"EXIF block could not be parsed: {type(exc).__name__}: {exc}")
                exif = None
            if exif:
                for tag, value in exif.items():
                    if tag in _SKIP_TAGS:
                        continue
                    name = _tag_name(tag)
                    tags[name] = _normalize(value, tag_name=name)
                try:
                    ifd = exif.get_ifd(ExifTags.IFD.Exif)
                except Exception:  # noqa: BLE001
                    ifd = {}
                for tag, value in (ifd or {}).items():
                    if tag in _SKIP_TAGS:
                        continue
                    name = _tag_name(tag)
                    exif_ifd[name] = _normalize(value, tag_name=name)

        found = bool(tags or exif_ifd)
        normalized = {**tags, **exif_ifd}
        result.data = {
            "found": found,
            "tag_count": len(normalized),
            "camera": {},
            "lens": {},
            "exposure": {},
            "timestamps": {},
            "image": {},
            "author": {},
            "tags": normalized,
            "ifd0_tags": tags,
            "exif_ifd_tags": exif_ifd,
        }
        if not found:
            result.metadata = {}
            return result

        camera: dict[str, Any] = {}
        make = normalized.get("Make")
        model = normalized.get("Model")
        if make is not None:
            camera["make"] = str(make).strip().strip("\x00")
        if model is not None:
            camera["model"] = str(model).strip().strip("\x00")
        if normalized.get("HostComputer"):
            camera["host_computer"] = str(normalized["HostComputer"])
        if normalized.get("Orientation") is not None:
            orientation_value = _first_number(normalized["Orientation"])
            camera["orientation"] = orientation_value
            camera["orientation_label"] = ORIENTATION_NAMES.get(int(orientation_value or 0))
        if normalized.get("ColorSpace") is not None:
            cs = _first_number(normalized["ColorSpace"])
            camera["color_space"] = COLOR_SPACE_NAMES.get(int(cs or 0), f"Code {cs}")
        if normalized.get("WhiteBalance") is not None:
            wb = _first_number(normalized["WhiteBalance"])
            camera["white_balance"] = WHITE_BALANCE_NAMES.get(int(wb or 0), f"Code {wb}")
        result.data["camera"] = camera

        lens: dict[str, Any] = {}
        if normalized.get("LensMake"):
            lens["make"] = str(normalized["LensMake"]).strip()
        if normalized.get("LensModel"):
            lens["model"] = str(normalized["LensModel"]).strip()
        if normalized.get("LensSerialNumber"):
            lens["serial_number"] = str(normalized["LensSerialNumber"]).strip()
        if normalized.get("LensSpecification") is not None:
            spec = normalized["LensSpecification"]
            lens["specification"] = spec
            if isinstance(spec, list) and len(spec) == 4:
                lens["min_focal_length_mm"] = spec[0]
                lens["max_focal_length_mm"] = spec[1]
                lens["max_aperture_at_min_focal"] = spec[2]
                lens["max_aperture_at_max_focal"] = spec[3]
        result.data["lens"] = lens

        exposure: dict[str, Any] = {}
        iso_raw = normalized.get("ISOSpeedRatings", normalized.get("PhotographicSensitivity"))
        iso = _first_number(iso_raw)
        if iso is not None:
            exposure["iso"] = int(iso) if float(iso).is_integer() else iso
        if normalized.get("SensitivityType") is not None:
            exposure["sensitivity_type"] = SENSITIVITY_TYPE_NAMES.get(int(_first_number(normalized["SensitivityType"]) or 0))
        f_number = _first_number(normalized.get("FNumber"))
        if f_number is not None:
            exposure["f_number"] = f_number
            exposure["aperture"] = f"f/{f_number:g}"
        if normalized.get("ApertureValue") is not None:
            exposure["apex_aperture_value"] = _first_number(normalized["ApertureValue"])
        exposure_time = _first_number(normalized.get("ExposureTime"))
        if exposure_time is not None:
            exposure["exposure_time_seconds"] = exposure_time
            exposure["shutter_speed"] = _format_exposure_time(exposure_time)
        if normalized.get("ShutterSpeedValue") is not None:
            exposure["apex_shutter_speed_value"] = _first_number(normalized["ShutterSpeedValue"])
        if normalized.get("FocalLength") is not None:
            exposure["focal_length_mm"] = _first_number(normalized["FocalLength"])
        if normalized.get("FocalLengthIn35mmFilm") is not None:
            exposure["focal_length_35mm"] = _first_number(normalized["FocalLengthIn35mmFilm"])
        if normalized.get("ExposureBiasValue") is not None:
            exposure["exposure_bias_ev"] = _first_number(normalized["ExposureBiasValue"])
        if normalized.get("ExposureProgram") is not None:
            exposure["program"] = EXPOSURE_PROGRAM_NAMES.get(int(_first_number(normalized["ExposureProgram"]) or 0))
        if normalized.get("ExposureMode") is not None:
            exposure["mode"] = EXPOSURE_MODE_NAMES.get(int(_first_number(normalized["ExposureMode"]) or 0))
        if normalized.get("MeteringMode") is not None:
            exposure["metering_mode"] = METERING_MODE_NAMES.get(int(_first_number(normalized["MeteringMode"]) or 0))
        if normalized.get("LightSource") is not None:
            exposure["light_source"] = LIGHT_SOURCE_NAMES.get(int(_first_number(normalized["LightSource"]) or 0))
        if normalized.get("Flash") is not None:
            flash_value = _first_number(normalized["Flash"])
            exposure["flash_value"] = flash_value
            if isinstance(flash_value, (int, float)):
                exposure["flash_fired"] = bool(int(flash_value) & 0x1)
        if normalized.get("DigitalZoomRatio") is not None:
            exposure["digital_zoom_ratio"] = _first_number(normalized["DigitalZoomRatio"])
        if normalized.get("SceneCaptureType") is not None:
            exposure["scene_capture_type"] = SCENE_CAPTURE_NAMES.get(int(_first_number(normalized["SceneCaptureType"]) or 0))
        if normalized.get("BrightnessValue") is not None:
            exposure["brightness_value"] = _first_number(normalized["BrightnessValue"])
        result.data["exposure"] = exposure

        timestamps: dict[str, Any] = {}
        original = _combine_offset(normalized.get("DateTimeOriginal"), normalized.get("OffsetTimeOriginal"))
        digitized = _combine_offset(normalized.get("DateTimeDigitized"), normalized.get("OffsetTimeDigitized"))
        file_changed = _combine_offset(normalized.get("DateTime"), normalized.get("OffsetTime"))
        metadata_date = timestamp_to_iso(normalized.get("MetadataDate"))
        if original:
            timestamps["date_time_original"] = original
        if digitized:
            timestamps["date_time_digitized"] = digitized
        if file_changed:
            timestamps["date_time"] = file_changed
        if normalized.get("SubsecTimeOriginal"):
            timestamps["subsec_time_original"] = str(normalized["SubsecTimeOriginal"])
        if normalized.get("SubsecTimeDigitized"):
            timestamps["subsec_time_digitized"] = str(normalized["SubsecTimeDigitized"])
        for raw_key, out_key in (
            ("DateTimeOriginal", "date_time_original_raw"),
            ("DateTimeDigitized", "date_time_digitized_raw"),
            ("DateTime", "date_time_raw"),
        ):
            if normalized.get(raw_key):
                timestamps[out_key] = str(normalized[raw_key])
        result.data["timestamps"] = timestamps

        image_info: dict[str, Any] = {}
        if normalized.get("ExifImageWidth") is not None:
            image_info["exif_image_width"] = _first_number(normalized["ExifImageWidth"])
        if normalized.get("ExifImageHeight") is not None:
            image_info["exif_image_height"] = _first_number(normalized["ExifImageHeight"])
        if normalized.get("XResolution") is not None:
            image_info["x_resolution"] = _first_number(normalized["XResolution"])
        if normalized.get("YResolution") is not None:
            image_info["y_resolution"] = _first_number(normalized["YResolution"])
        if normalized.get("ResolutionUnit") is not None:
            image_info["resolution_unit"] = RESOLUTION_UNIT_NAMES.get(int(_first_number(normalized["ResolutionUnit"]) or 0))
        if normalized.get("ImageDescription"):
            image_info["description"] = str(normalized["ImageDescription"]).strip()
        result.data["image"] = image_info

        author: dict[str, Any] = {}
        for raw_key, out_key in (
            ("Artist", "artist"),
            ("Copyright", "copyright"),
            ("Software", "software"),
            ("CameraOwnerName", "camera_owner_name"),
            ("BodySerialNumber", "body_serial_number"),
            ("LensSerialNumber", "lens_serial_number"),
            ("ImageUniqueID", "image_unique_id"),
            ("XPAuthor", "xp_author"),
            ("XPComment", "xp_comment"),
            ("XPKeywords", "xp_keywords"),
            ("XPSubject", "xp_subject"),
            ("XPTitle", "xp_title"),
        ):
            if normalized.get(raw_key):
                author[out_key] = str(normalized[raw_key]).strip()
        result.data["author"] = author

        metadata: dict[str, Any] = {}
        if camera.get("make"):
            metadata["camera_make"] = camera["make"]
        if camera.get("model"):
            metadata["camera_model"] = camera["model"]
        if lens.get("model"):
            metadata["lens_model"] = lens["model"]
        if lens.get("make"):
            metadata["lens_make"] = lens["make"]
        if exposure.get("iso") is not None:
            metadata["iso"] = exposure["iso"]
        if exposure.get("f_number") is not None:
            metadata["aperture"] = exposure["f_number"]
        if exposure.get("shutter_speed"):
            metadata["shutter_speed"] = exposure["shutter_speed"]
        if exposure.get("focal_length_mm") is not None:
            metadata["focal_length_mm"] = exposure["focal_length_mm"]
        if author.get("artist"):
            metadata["artist"] = author["artist"]
        if author.get("copyright"):
            metadata["copyright"] = author["copyright"]
        if author.get("software"):
            metadata["software"] = author["software"]
        if original:
            metadata["created"] = original
        elif digitized:
            metadata["created"] = digitized
        if file_changed:
            metadata["modified"] = file_changed
        if image_info.get("description"):
            metadata["description"] = image_info["description"]
        if camera.get("orientation_label"):
            metadata["orientation"] = camera["orientation_label"]
        result.metadata = metadata

        exiftool = _extract_with_exiftool(context.path, context.options)
        if exiftool is not None:
            result.data["exiftool"] = exiftool
            if exiftool.get("error"):
                result.warn(str(exiftool["error"]))
        return result

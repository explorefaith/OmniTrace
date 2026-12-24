"""Basic image properties, color profile and computed visual statistics."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageCms, ImageStat

from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.images.common import open_image

BITS_PER_CHANNEL = {
    "1": 1,
    "L": 8,
    "P": 8,
    "RGB": 8,
    "RGBA": 8,
    "CMYK": 8,
    "YCbCr": 8,
    "LAB": 8,
    "HSV": 8,
    "I": 32,
    "F": 32,
    "I;16": 16,
    "I;16B": 16,
    "I;16L": 16,
    "RGBX": 8,
    "LA": 8,
    "PA": 8,
}


def _icc_info(icc_profile: bytes | None) -> dict[str, Any]:
    info: dict[str, Any] = {"present": bool(icc_profile)}
    if not icc_profile:
        return info
    info["size_bytes"] = len(icc_profile)
    try:
        profile = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
        info["description"] = (ImageCms.getProfileDescription(profile) or "").strip()
        info["name"] = (ImageCms.getProfileName(profile) or "").strip()
        info["info"] = (ImageCms.getProfileInfo(profile) or "").strip()
        info["copyright"] = (ImageCms.getProfileCopyright(profile) or "").strip()
        info["xcolor_space"] = profile.profile.xcolor_space.strip() if profile.profile.xcolor_space else ""
    except Exception as exc:  # noqa: BLE001 - malformed embedded profile
        info["error"] = f"Could not parse ICC profile: {type(exc).__name__}: {exc}"
    return info


def _visual_stats(image: Image.Image) -> dict[str, Any]:
    """Compute approximate average colour/brightness on a small thumbnail."""
    try:
        rgb = image.convert("RGB")
        rgb.thumbnail((128, 128), Image.Resampling.LANCZOS)
        stat = ImageStat.Stat(rgb)
        mean = [round(v, 2) for v in stat.mean[:3]]
        brightness = round(0.2126 * mean[0] + 0.7152 * mean[1] + 0.0722 * mean[2], 2)
        # Coarse 8-bin quantisation is a lightweight dominant-color estimate.
        quant = rgb.quantize(colors=5, method=Image.Quantize.MEDIANCUT)
        palette = quant.getpalette() or []
        counts = sorted(quant.getcolors(maxcolors=256) or [], reverse=True)
        dominant: list[dict[str, Any]] = []
        total = sum(c for c, _ in counts) or 1
        for count, idx in counts[:5]:
            base = idx * 3
            if base + 2 < len(palette):
                dominant.append(
                    {
                        "rgb": palette[base : base + 3],
                        "hex": "#{:02x}{:02x}{:02x}".format(*palette[base : base + 3]),
                        "share": round(count / total, 3),
                    }
                )
        return {
            "mean_rgb": mean,
            "brightness_0_255": brightness,
            "dominant_colors": dominant,
            "sample": "computed on a maximum 128px RGB thumbnail",
        }
    except Exception:  # noqa: BLE001
        return {}


class ImagePropertiesExtractor(BaseExtractor):
    name = "image_properties"
    display_name = "Image Properties"
    category = "image"
    provenance = "computed"
    description = "Decoded dimensions, colour mode, frames, DPI, ICC profile and visual statistics."
    steps = ("properties", "image_properties")
    required_modules = ("PIL",)

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="computed")
        with open_image(context.path) as image:
            width, height = image.size
            info = dict(image.info)
            dpi = info.get("dpi")
            data: dict[str, Any] = {
                "format": image.format,
                "format_description": image.format_description,
                "width": width,
                "height": height,
                "mode": image.mode,
                "bands": list(image.getbands()),
                "bits_per_channel_estimate": BITS_PER_CHANNEL.get(image.mode),
                "megapixels": round((width * height) / 1_000_000, 3),
                "aspect_ratio": round(width / height, 4) if height else None,
                "aspect_ratio_label": _aspect_label(width, height),
                "dpi": [float(dpi[0]), float(dpi[1])] if isinstance(dpi, (tuple, list)) and len(dpi) >= 2 else None,
                "is_animated": bool(getattr(image, "is_animated", False)),
                "n_frames": int(getattr(image, "n_frames", 1) or 1),
                "transparency": "transparency" in info or image.mode in {"RGBA", "LA", "PA"},
                "progressive": bool(info.get("progressive") or info.get("progression")),
                "icc_profile": _icc_info(info.get("icc_profile")),
                "exif_orientation": None,
                "visual_stats": {},
                "metadata_keys": sorted(str(k) for k in info.keys() if k not in {"exif", "icc_profile"}),
            }
            try:
                exif = image.getexif()
                orientation = exif.get(274) if exif else None
                if orientation is not None:
                    data["exif_orientation"] = int(orientation)
                    data["orientation_label"] = _orientation_label(int(orientation))
            except Exception:  # noqa: BLE001
                pass
            try:
                image.load()
                data["decoded_ok"] = True
                data["visual_stats"] = _visual_stats(image)
            except Exception as exc:  # noqa: BLE001
                data["decoded_ok"] = False
                result.warn(f"Image pixels could not be fully decoded: {type(exc).__name__}: {exc}")

        result.data = data
        metadata: dict[str, Any] = {
            "width": data["width"],
            "height": data["height"],
            "format": data["format"],
            "color_mode": data["mode"],
        }
        if data.get("dpi"):
            metadata["dpi"] = data["dpi"]
        if data["icc_profile"].get("description"):
            metadata["icc_profile"] = data["icc_profile"]["description"]
        result.metadata = metadata
        return result


def _aspect_label(width: int, height: int) -> str:
    from math import gcd

    divisor = gcd(width, height) or 1
    return f"{width // divisor}:{height // divisor}"


def _orientation_label(value: int) -> str:
    labels = {
        1: "Normal (no rotation)",
        2: "Mirrored horizontally",
        3: "Rotated 180 degrees",
        4: "Mirrored vertically",
        5: "Mirrored horizontally, rotated 270 CW",
        6: "Rotated 90 CW",
        7: "Mirrored horizontally, rotated 90 CW",
        8: "Rotated 270 CW",
    }
    return labels.get(value, f"Unknown orientation ({value})")

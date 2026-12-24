"""Shared helpers for image extractors (Pillow + optional HEIF support)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageFile

# Truncated images are common in forensic work; decode what is available and
# report the truncation rather than crashing the whole pipeline.
ImageFile.LOAD_TRUNCATED_IMAGES = True

_HEIF_REGISTERED = False


def register_heif() -> bool:
    """Register the optional pillow-heif opener once. Returns True if available."""
    global _HEIF_REGISTERED
    if _HEIF_REGISTERED:
        return True
    try:
        from pillow_heif import register_heif_opener  # type: ignore

        register_heif_opener()
        _HEIF_REGISTERED = True
        return True
    except Exception:  # noqa: BLE001 - optional dependency
        return False


def open_image(path: str | Path, *, max_pixels: int = 180_000_000) -> Image.Image:
    """Open an image with Pillow, guarding against decompression bombs."""
    register_heif()
    previous = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        image = Image.open(str(path))
    finally:
        Image.MAX_IMAGE_PIXELS = previous
    return image


def probe_heif_support() -> bool:
    import importlib.util

    return importlib.util.find_spec("pillow_heif") is not None


def image_metadata_from_exif(image: Image.Image) -> dict[str, Any]:
    """Best-effort EXIF lookup used by helper extractors."""
    try:
        exif = image.getexif()
    except Exception:  # noqa: BLE001
        return {}
    return dict(exif) if exif else {}

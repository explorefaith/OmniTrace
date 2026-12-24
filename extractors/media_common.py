"""Shared FFprobe/FFmpeg helpers for audio and video extractors."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


def find_media_binary(name: str, options: dict[str, Any] | None = None) -> str | None:
    """Locate ffmpeg/ffprobe using configured paths, then PATH."""
    options = options or {}
    key = "ffmpeg_cmd" if name == "ffmpeg" else "ffprobe_cmd"
    configured = str(options.get(key) or "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.exists() and candidate.is_file():
            return str(candidate)
    return shutil.which(name)


def ffprobe_json(path: str | Path, options: dict[str, Any] | None = None, timeout: int = 60) -> dict[str, Any]:
    """Run ffprobe read-only and return parsed JSON."""
    binary = find_media_binary("ffprobe", options)
    if not binary:
        raise FileNotFoundError("ffprobe executable not found. Install FFmpeg or configure ffmpeg.ffprobe_cmd.")
    command = [
        binary,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        "-show_chapters",
        "-show_error",
        str(path),
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ffprobe timed out after {timeout}s") from exc
    if completed.returncode != 0 and not completed.stdout.strip():
        raise RuntimeError((completed.stderr or "ffprobe failed").strip()[:800])
    try:
        payload = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"ffprobe returned unreadable JSON: {exc}") from exc
    if "error" in payload:
        raise RuntimeError(f"ffprobe error: {payload['error'].get('string', payload['error'])}")
    return payload


def to_float(value: Any) -> float | None:
    try:
        if value in (None, "", "N/A"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def to_int(value: Any) -> int | None:
    try:
        if value in (None, "", "N/A"):
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def parse_fraction(value: Any) -> float | None:
    if value in (None, "", "N/A"):
        return None
    text = str(value)
    if "/" in text:
        numerator, denominator = text.split("/", 1)
        try:
            den = float(denominator)
            return float(numerator) / den if den else None
        except ValueError:
            return None
    return to_float(text)


def normalize_tags(tags: Any) -> dict[str, Any]:
    """Normalise container/stream tags to lower-case keys with values intact."""
    if not isinstance(tags, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in tags.items():
        if value is None:
            continue
        clean = str(key).strip()
        if not clean:
            continue
        out[clean] = value if isinstance(value, (str, int, float, bool)) else str(value)
        out.setdefault(clean.lower(), value)
    return out


def pick_tag(tags: dict[str, Any], *names: str) -> Any:
    for name in names:
        for candidate in (name, name.lower(), name.upper()):
            value = tags.get(candidate)
            if value not in (None, ""):
                return value
    return None


def format_duration(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    seconds = max(0.0, float(seconds))
    hours, remainder = divmod(int(seconds), 3600)
    minutes, secs = divmod(remainder, 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def media_binary_status(options: dict[str, Any] | None = None) -> dict[str, Any]:
    ffmpeg = find_media_binary("ffmpeg", options)
    ffprobe = find_media_binary("ffprobe", options)
    versions: dict[str, str] = {}
    for name, binary in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)):
        if not binary:
            continue
        try:
            completed = subprocess.run([binary, "-version"], capture_output=True, text=True, timeout=10, check=False)
            first = (completed.stdout or completed.stderr).splitlines()[0] if (completed.stdout or completed.stderr) else ""
            versions[name] = first.strip()
        except (OSError, subprocess.SubprocessError):
            versions[name] = "unknown"
    return {"ffmpeg": ffmpeg, "ffprobe": ffprobe, "versions": versions, "available": bool(ffmpeg and ffprobe)}

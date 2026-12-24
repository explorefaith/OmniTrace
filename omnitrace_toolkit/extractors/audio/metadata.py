"""Audio container and tag metadata extraction (FFprobe primary, Mutagen fallback)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import json_safe, timestamp_to_iso
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.media_common import (
    ffprobe_json,
    find_media_binary,
    format_duration,
    normalize_tags,
    pick_tag,
    to_float,
    to_int,
)

TAG_METADATA_MAP = (
    ("title", ("title", "title")),
    ("artist", ("artist",)),
    ("album", ("album",)),
    ("album_artist", ("album_artist", "albumartist", "album artist")),
    ("genre", ("genre",)),
    ("date", ("date", "year")),
    ("track", ("track", "tracknumber")),
    ("disc", ("disc", "discnumber")),
    ("composer", ("composer",)),
    ("comment", ("comment", "description")),
    ("copyright", ("copyright",)),
    ("publisher", ("publisher", "organization")),
    ("encoder", ("encoder", "encoded_by", "encoding")),
    ("lyrics", ("lyrics", "unsyncedlyrics")),
)


def _metadata_from_tags(tags: dict[str, Any], creation_time: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    normalized: dict[str, Any] = {}
    for out_key, candidates in TAG_METADATA_MAP:
        value = pick_tag(tags, *candidates)
        if value not in (None, ""):
            normalized[out_key] = str(value).strip() if not isinstance(value, (int, float)) else value
    created = timestamp_to_iso(creation_time) if creation_time else None
    if created:
        normalized["created"] = created
    return normalized, {"created": created}


def _extract_with_ffprobe(context: ExtractionContext, result: ModuleResult) -> ModuleResult:
    payload = ffprobe_json(context.path, context.options)
    fmt = payload.get("format", {}) or {}
    streams = payload.get("streams", []) or []
    chapters = payload.get("chapters", []) or []
    tags = normalize_tags(fmt.get("tags", {}))
    audio_streams: list[dict[str, Any]] = []
    cover_streams: list[dict[str, Any]] = []
    other_streams: list[dict[str, Any]] = []
    for stream in streams:
        codec_type = stream.get("codec_type")
        stream_tags = normalize_tags(stream.get("tags", {}))
        entry: dict[str, Any] = {
            "index": stream.get("index"),
            "codec_type": codec_type,
            "codec_name": stream.get("codec_name"),
            "codec_long_name": stream.get("codec_long_name"),
            "profile": stream.get("profile"),
            "sample_rate": to_int(stream.get("sample_rate")),
            "channels": to_int(stream.get("channels")),
            "channel_layout": stream.get("channel_layout"),
            "bit_rate": to_int(stream.get("bit_rate")),
            "bits_per_sample": to_int(stream.get("bits_per_sample") or stream.get("bits_per_raw_sample")),
            "duration_seconds": to_float(stream.get("duration")),
            "start_time": to_float(stream.get("start_time")),
            "tags": stream_tags,
        }
        if codec_type == "audio":
            audio_streams.append(entry)
        elif codec_type == "video" and (stream.get("disposition", {}) or {}).get("attached_pic"):
            cover_streams.append({**entry, "codec_name": stream.get("codec_name"), "width": stream.get("width"), "height": stream.get("height")})
        else:
            other_streams.append(entry)

    # Tags may live on the format or the first audio stream.
    combined_tags = dict(tags)
    for key, value in (audio_streams[0]["tags"].items() if audio_streams else []):
        if key not in combined_tags:
            combined_tags[key] = value
    creation_time = pick_tag(combined_tags, "creation_time")
    metadata, ts = _metadata_from_tags(combined_tags, creation_time)
    if not metadata.get("created") and len(audio_streams) == 1 and audio_streams[0].get("tags"):
        stream_meta, stream_ts = _metadata_from_tags(audio_streams[0]["tags"], None)
        for key, value in stream_meta.items():
            metadata.setdefault(key, value)
        if stream_ts.get("created"):
            ts["created"] = stream_ts["created"]
            metadata["created"] = stream_ts["created"]
    duration = to_float(fmt.get("duration"))
    if duration is None and audio_streams:
        duration = audio_streams[0].get("duration_seconds")
    primary = audio_streams[0] if audio_streams else {}
    bit_rate = to_int(fmt.get("bit_rate")) or primary.get("bit_rate")
    data: dict[str, Any] = {
        "backend": "ffprobe",
        "format": {
            "format_name": fmt.get("format_name"),
            "format_long_name": fmt.get("format_long_name"),
            "duration_seconds": duration,
            "duration_hms": format_duration(duration),
            "size_bytes": to_int(fmt.get("size")),
            "bit_rate": bit_rate,
            "probe_score": to_int(fmt.get("probe_score")),
            "start_time": to_float(fmt.get("start_time")),
            "tags": tags,
        },
        "audio_streams": audio_streams,
        "cover_art_streams": cover_streams,
        "other_streams": other_streams,
        "stream_count": len(streams),
        "chapters": [
            {
                "index": ch.get("index"),
                "start_time": to_float(ch.get("start_time")),
                "end_time": to_float(ch.get("end_time")),
                "tags": normalize_tags(ch.get("tags", {})),
            }
            for ch in chapters[:200]
        ],
        "duration_seconds": duration,
        "duration_hms": format_duration(duration),
        "codec": primary.get("codec_name"),
        "sample_rate": primary.get("sample_rate"),
        "channels": primary.get("channels"),
        "channel_layout": primary.get("channel_layout"),
        "bit_rate": bit_rate,
        "bit_depth": primary.get("bits_per_sample"),
        "container": fmt.get("format_name"),
        "tags": combined_tags,
        "metadata": metadata,
        "timestamps": {"created": metadata.get("created")},
        "cover_art_count": len(cover_streams),
    }
    result.data = data
    result.metadata = metadata
    result.provenance = "embedded"
    if not audio_streams:
        result.warn("No audio stream was found in this media file.")
    if not metadata:
        result.warn("No descriptive audio tags were found (title/artist/album).")
    return result


def _extract_with_mutagen(context: ExtractionContext, result: ModuleResult) -> ModuleResult:
    try:
        import mutagen  # type: ignore
    except ImportError as exc:
        raise DependencyUnavailable("mutagen or ffprobe", "audio metadata extraction") from exc
    try:
        media = mutagen.File(str(context.path))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Mutagen could not parse audio: {type(exc).__name__}: {exc}") from exc
    if media is None:
        raise RuntimeError("Unrecognised audio container by Mutagen")
    info = getattr(media, "info", None)
    tags_raw: dict[str, Any] = {}
    if media.tags is not None:
        try:
            for key, value in media.tags.items():
                tags_raw[str(key)] = str(value[0]) if isinstance(value, (list, tuple)) and value else str(value)
        except Exception:  # noqa: BLE001
            pass
    tags = normalize_tags(tags_raw)
    metadata, ts = _metadata_from_tags(tags, pick_tag(tags, "creation_time"))
    duration = to_float(getattr(info, "length", None))
    bit_rate = to_int(getattr(info, "bitrate", None))
    sample_rate = to_int(getattr(info, "sample_rate", None))
    channels = to_int(getattr(info, "channels", None))
    data = {
        "backend": "mutagen",
        "format": {
            "format_name": type(media).__name__,
            "duration_seconds": duration,
            "duration_hms": format_duration(duration),
            "size_bytes": context.path.stat().st_size,
            "bit_rate": bit_rate,
            "tags": tags,
        },
        "audio_streams": [
            {
                "codec_name": getattr(media, "mime", None),
                "sample_rate": sample_rate,
                "channels": channels,
                "bit_rate": bit_rate,
                "duration_seconds": duration,
                "bits_per_sample": to_int(getattr(info, "bits_per_sample", None) or getattr(info, "bits_per_sample", None)),
            }
        ],
        "cover_art_streams": [],
        "other_streams": [],
        "stream_count": 1,
        "chapters": [],
        "duration_seconds": duration,
        "duration_hms": format_duration(duration),
        "codec": getattr(media, "mime", None),
        "sample_rate": sample_rate,
        "channels": channels,
        "channel_layout": None,
        "bit_rate": bit_rate,
        "bit_depth": to_int(getattr(info, "bits_per_sample", None)),
        "container": type(media).__name__,
        "tags": tags,
        "metadata": metadata,
        "timestamps": {"created": metadata.get("created")},
        "cover_art_count": 0,
        "note": "FFprobe was not available; technical fields are from Mutagen.",
    }
    result.data = data
    result.metadata = metadata
    return result


class AudioMetadataExtractor(BaseExtractor):
    name = "audio_metadata"
    display_name = "Audio Metadata"
    category = "audio"
    provenance = "embedded"
    description = "Audio duration, codec, bitrate, channels, tags, embedded creation time and chapters."
    steps = ("audio_metadata", "metadata", "audio")

    def availability(self) -> tuple[bool, str]:
        self._detect_backend()
        return True, "ready"

    def _detect_backend(self) -> str | None:
        if find_media_binary("ffprobe", self._options if hasattr(self, "_options") else None):
            return "ffprobe"
        if importlib.util.find_spec("mutagen") is not None:
            return "mutagen"
        return None

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self._options = options or {}

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        if find_media_binary("ffprobe", context.options):
            try:
                return _extract_with_ffprobe(context, result)
            except Exception as exc:  # noqa: BLE001
                if importlib.util.find_spec("mutagen") is None:
                    raise
                result.warn(f"FFprobe failed ({type(exc).__name__}: {exc}); used Mutagen fallback.")
        elif importlib.util.find_spec("mutagen") is None:
            raise DependencyUnavailable("ffprobe or mutagen", "audio metadata extraction")
        return _extract_with_mutagen(context, result)

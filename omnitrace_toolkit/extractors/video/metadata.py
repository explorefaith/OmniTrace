"""Video container, stream and tag metadata extraction with FFprobe."""

from __future__ import annotations

from typing import Any

from omnitrace_toolkit.core.utils import json_safe, timestamp_to_iso
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.media_common import (
    ffprobe_json,
    find_media_binary,
    format_duration,
    normalize_tags,
    parse_fraction,
    pick_tag,
    to_float,
    to_int,
)

TAG_METADATA_MAP = (
    ("title", ("title",)),
    ("artist", ("artist",)),
    ("album", ("album",)),
    ("genre", ("genre",)),
    ("date", ("date", "year")),
    ("comment", ("comment", "description")),
    ("copyright", ("copyright",)),
    ("publisher", ("publisher", "organization")),
    ("encoder", ("encoder", "encoded_by")),
)


def _rotation_of(stream: dict[str, Any]) -> int | None:
    tags = normalize_tags(stream.get("tags", {}))
    if "rotate" in tags:
        try:
            return int(float(tags["rotate"]))
        except (TypeError, ValueError):
            pass
    for side in stream.get("side_data_list", []) or []:
        if "rotation" in side:
            try:
                return int(float(side["rotation"]))
            except (TypeError, ValueError):
                pass
    return None


def _stream_summary(stream: dict[str, Any]) -> dict[str, Any]:
    tags = normalize_tags(stream.get("tags", {}))
    disposition = stream.get("disposition", {}) or {}
    item: dict[str, Any] = {
        "index": stream.get("index"),
        "codec_type": stream.get("codec_type"),
        "codec_name": stream.get("codec_name"),
        "codec_long_name": stream.get("codec_long_name"),
        "profile": stream.get("profile"),
        "duration_seconds": to_float(stream.get("duration")),
        "bit_rate": to_int(stream.get("bit_rate")),
        "tags": tags,
        "is_default": bool(disposition.get("default")),
        "is_forced": bool(disposition.get("forced")),
        "is_attached_pic": bool(disposition.get("attached_pic")),
    }
    if stream.get("codec_type") == "video":
        item.update(
            {
                "width": to_int(stream.get("width")),
                "height": to_int(stream.get("height")),
                "coded_width": to_int(stream.get("coded_width")),
                "coded_height": to_int(stream.get("coded_height")),
                "pix_fmt": stream.get("pix_fmt"),
                "sample_aspect_ratio": stream.get("sample_aspect_ratio"),
                "display_aspect_ratio": stream.get("display_aspect_ratio"),
                "r_frame_rate": stream.get("r_frame_rate"),
                "avg_frame_rate": stream.get("avg_frame_rate"),
                "fps": round(parse_fraction(stream.get("avg_frame_rate")) or parse_fraction(stream.get("r_frame_rate")) or 0.0, 4),
                "nb_frames": to_int(stream.get("nb_frames")),
                "rotation_degrees": _rotation_of(stream),
                "color_space": stream.get("color_space"),
                "color_transfer": stream.get("color_transfer"),
                "color_primaries": stream.get("color_primaries"),
                "field_order": stream.get("field_order"),
            }
        )
    elif stream.get("codec_type") == "audio":
        item.update(
            {
                "sample_rate": to_int(stream.get("sample_rate")),
                "channels": to_int(stream.get("channels")),
                "channel_layout": stream.get("channel_layout"),
                "bits_per_sample": to_int(stream.get("bits_per_sample") or stream.get("bits_per_raw_sample")),
                "sample_fmt": stream.get("sample_fmt"),
            }
        )
    elif stream.get("codec_type") == "subtitle":
        item.update({"width": to_int(stream.get("width")), "height": to_int(stream.get("height"))})
    return item


class VideoMetadataExtractor(BaseExtractor):
    name = "video_metadata"
    display_name = "Video Metadata"
    category = "video"
    provenance = "embedded"
    description = "Duration, codecs, resolution, frame rate, audio streams, chapters, tags and creation time."
    steps = ("video_metadata", "metadata", "video")

    def availability(self) -> tuple[bool, str]:
        if find_media_binary("ffprobe") is None:
            return False, "Video analysis requires the FFprobe executable (install FFmpeg)."
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        if find_media_binary("ffprobe", context.options) is None:
            raise DependencyUnavailable("ffprobe", "video metadata extraction")
        result = self._result(provenance="embedded")
        payload = ffprobe_json(context.path, context.options)
        fmt = payload.get("format", {}) or {}
        streams = payload.get("streams", []) or []
        chapters_raw = payload.get("chapters", []) or []
        tags = normalize_tags(fmt.get("tags", {}))

        video_streams: list[dict[str, Any]] = []
        audio_streams: list[dict[str, Any]] = []
        subtitle_streams: list[dict[str, Any]] = []
        other_streams: list[dict[str, Any]] = []
        for stream in streams:
            summary = _stream_summary(stream)
            ctype = summary.get("codec_type")
            if ctype == "video" and summary.get("is_attached_pic"):
                other_streams.append(summary)
            elif ctype == "video":
                video_streams.append(summary)
            elif ctype == "audio":
                audio_streams.append(summary)
            elif ctype == "subtitle":
                subtitle_streams.append(summary)
            else:
                other_streams.append(summary)

        # Merge stream tags as fallback for title/creation_time.
        combined_tags = dict(tags)
        for stream in [*video_streams, *audio_streams]:
            for key, value in stream.get("tags", {}).items():
                combined_tags.setdefault(key, value)

        metadata: dict[str, Any] = {}
        for out_key, candidates in TAG_METADATA_MAP:
            value = pick_tag(combined_tags, *candidates)
            if value not in (None, ""):
                metadata[out_key] = str(value).strip() if not isinstance(value, (int, float)) else value
        created = timestamp_to_iso(pick_tag(combined_tags, "creation_time", "date_recorded", "date"))
        if created:
            metadata["created"] = created

        duration = to_float(fmt.get("duration"))
        if duration is None:
            durations = [s.get("duration_seconds") for s in video_streams + audio_streams if s.get("duration_seconds")]
            duration = max(durations) if durations else None
        primary_video = video_streams[0] if video_streams else {}
        primary_audio = audio_streams[0] if audio_streams else {}
        fps = primary_video.get("fps") or None
        width = primary_video.get("width")
        height = primary_video.get("height")
        rotation = primary_video.get("rotation_degrees")
        display_width, display_height = width, height
        if rotation in {90, 270, -90, -270} and width and height:
            display_width, display_height = height, width

        chapters = [
            {
                "index": ch.get("index"),
                "start_time": to_float(ch.get("start_time")),
                "end_time": to_float(ch.get("end_time")),
                "start_hms": format_duration(to_float(ch.get("start_time"))),
                "end_hms": format_duration(to_float(ch.get("end_time"))),
                "tags": normalize_tags(ch.get("tags", {})),
            }
            for ch in chapters_raw[:500]
        ]
        bit_rate = to_int(fmt.get("bit_rate"))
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
            "video_streams": video_streams,
            "audio_streams": audio_streams,
            "subtitle_streams": subtitle_streams,
            "other_streams": other_streams,
            "stream_count": len(streams),
            "duration_seconds": duration,
            "duration_hms": format_duration(duration),
            "width": display_width,
            "height": display_height,
            "coded_width": width,
            "coded_height": height,
            "resolution": f"{display_width}x{display_height}" if display_width and display_height else None,
            "frame_rate": fps,
            "frame_rate_rational": primary_video.get("avg_frame_rate"),
            "video_codec": primary_video.get("codec_name"),
            "pix_fmt": primary_video.get("pix_fmt"),
            "audio_codec": primary_audio.get("codec_name"),
            "audio_channels": primary_audio.get("channels"),
            "audio_sample_rate": primary_audio.get("sample_rate"),
            "bit_rate": bit_rate,
            "container": fmt.get("format_name"),
            "rotation_degrees": rotation,
            "chapters": chapters,
            "tags": combined_tags,
            "metadata": metadata,
            "timestamps": {"created": metadata.get("created")},
            "subtitle_stream_count": len(subtitle_streams),
            "audio_stream_count": len(audio_streams),
            "video_stream_count": len(video_streams),
        }
        result.data = data
        result.metadata = metadata
        if not video_streams:
            result.warn("No video stream was found in this container.")
        if not metadata:
            result.warn("No descriptive video tags were found (title/artist/creation_time).")
        return result

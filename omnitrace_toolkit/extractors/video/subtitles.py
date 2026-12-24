"""Subtitle discovery and extraction (sidecar SRT/VTT/ASS + embedded text streams)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import extract_entities, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.media_common import ffprobe_json, find_media_binary

TIME_SRT_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")
TIME_VTT_RE = re.compile(r"(?:(\d{1,2}):)?(\d{2}):(\d{2})[.,](\d{1,3})")
ASS_TIME_RE = re.compile(r"(\d+):(\d{2}):(\d{2})\.(\d{2})")
TAG_RE = re.compile(r"<[^>]+>|\{[^}]*\}")


def _to_seconds(match: re.Match[str], has_hours: bool = True) -> float:
    if has_hours:
        hours, minutes, seconds, frac = match.groups()
        hours_i = int(hours or 0)
    else:
        hours, minutes, seconds, frac = match.groups()
        hours_i = int(hours or 0)
    milliseconds = int(str(frac).ljust(3, "0")[:3])
    return round(hours_i * 3600 + int(minutes) * 60 + int(seconds) + milliseconds / 1000.0, 3)


def _clean_caption(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\{\\[^}]*\}", "", text)
    return "\n".join(line.strip() for line in text.replace("\r\n", "\n").split("\n") if line.strip())


def parse_subtitle_text(text: str, fmt: str = "srt") -> list[dict[str, Any]]:
    """Parse SRT, WebVTT or ASS subtitle content into cue dictionaries."""
    cues: list[dict[str, Any]] = []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    fmt = fmt.lower()
    if fmt in {"ass", "ssa"} or "[events]" in normalized.lower():
        in_events = False
        for line in normalized.splitlines():
            stripped = line.strip()
            if stripped.lower().startswith("[") and stripped.endswith("]"):
                in_events = stripped.lower() == "[events]"
                continue
            if not in_events or not stripped.lower().startswith("dialogue:"):
                continue
            body = stripped.split(":", 1)[1]
            fields = body.split(",", 9)
            if len(fields) < 10:
                continue
            start_raw, end_raw, style, speaker, effect, plain = fields[1], fields[2], fields[3], fields[4], fields[5], fields[9]
            start_m = ASS_TIME_RE.search(start_raw)
            end_m = ASS_TIME_RE.search(end_raw)
            if not start_m or not end_m:
                continue
            start = _to_seconds(start_m)
            end = _to_seconds(end_m)
            caption = _clean_caption(plain.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " "))
            if caption:
                cues.append({"index": len(cues) + 1, "start_seconds": start, "end_seconds": end, "start": start_raw.strip(), "end": end_raw.strip(), "text": caption})
        return cues

    # Normalise cue timestamps to a simple line-based parser.
    lines = normalized.splitlines()
    if fmt == "vtt" or lines and lines[0].strip().upper().startswith("WEBVTT"):
        # Drop header and NOTE/STYLE/REGION blocks.
        cleaned_lines: list[str] = []
        skipping_block = False
        for line in lines:
            stripped = line.strip()
            if not cleaned_lines and (stripped.upper().startswith("WEBVTT") or stripped.startswith("Kind:") or stripped.startswith("Language:")):
                continue
            if stripped.startswith(("NOTE", "STYLE", "REGION")):
                skipping_block = True
                continue
            if skipping_block:
                if not stripped:
                    skipping_block = False
                continue
            cleaned_lines.append(line)
        lines = cleaned_lines
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if "-->" not in line:
            index += 1
            continue
        timing = line
        start_raw, end_raw = [part.strip() for part in timing.split("-->", 1)]
        end_raw = end_raw.split(" ", 1)[0] if end_raw else ""
        start_m = TIME_VTT_RE.search(start_raw)
        end_m = TIME_VTT_RE.search(end_raw)
        if not start_m or not end_m:
            index += 1
            continue
        start = _to_seconds(start_m)
        end = _to_seconds(end_m)
        index += 1
        text_lines: list[str] = []
        while index < len(lines) and lines[index].strip():
            text_lines.append(lines[index].strip())
            index += 1
        caption = _clean_caption("\n".join(text_lines))
        if caption:
            cues.append({"index": len(cues) + 1, "start_seconds": start, "end_seconds": end, "start": start_raw, "end": end_raw, "text": caption})
    return cues


def find_sidecar_subtitles(media_path: Path) -> list[Path]:
    candidates: list[Path] = []
    stem = media_path.stem
    parent = media_path.parent
    try:
        for entry in sorted(parent.iterdir()):
            if not entry.is_file() or entry.resolve() == media_path.resolve():
                continue
            name = entry.name
            lower = name.lower()
            if entry.suffix.lower() not in {".srt", ".vtt", ".ass", ".ssa"}:
                continue
            if name.startswith(stem + ".") or name.startswith(stem + "_"):
                candidates.append(entry)
    except OSError:
        return []
    return candidates


class SubtitleExtractor(BaseExtractor):
    name = "subtitles"
    display_name = "Subtitle Extraction"
    category = "video"
    provenance = "embedded"
    description = "Sidecar and embedded subtitle streams (SRT/VTT/ASS), cue text and timing."
    steps = ("subtitles", "subtitle", "video", "text")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        max_cues = int(context.option("subtitle_max_cues", 2000) or 2000)
        sidecars: list[dict[str, Any]] = []
        embedded: list[dict[str, Any]] = []
        warnings: list[str] = []
        all_cue_texts: list[str] = []
        total_cues = 0

        for sidecar in find_sidecar_subtitles(context.path):
            try:
                if sidecar.stat().st_size > 5 * 1024 * 1024:
                    warnings.append(f"Sidecar subtitle {sidecar.name} exceeds 5 MiB and was skipped.")
                    continue
                raw = sidecar.read_bytes()
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252", errors="replace")
                warnings.append(f"Sidecar subtitle {sidecar.name} was not UTF-8; decoded as Windows-1252.")
            except OSError as exc:
                warnings.append(f"Could not read sidecar subtitle {sidecar.name}: {exc}")
                continue
            fmt = sidecar.suffix.lower().lstrip(".")
            cues = parse_subtitle_text(text, fmt)
            kept = cues[: max(0, max_cues - total_cues)]
            total_cues += len(kept)
            all_cue_texts.extend(cue["text"] for cue in kept)
            sidecars.append(
                {
                    "path": str(sidecar),
                    "format": fmt,
                    "cue_count": len(cues),
                    "cues_included": len(kept),
                    "cues": kept,
                    "truncated": len(cues) > len(kept),
                }
            )
            if len(cues) > len(kept):
                warnings.append(f"Subtitle cue limit ({max_cues}) reached; remaining cues omitted.")

        # Embedded text subtitle streams via ffmpeg -> stdout SRT.
        subtitle_streams: list[dict[str, Any]] = []
        try:
            probe = ffprobe_json(context.path, context.options)
            subtitle_streams = [s for s in probe.get("streams", []) if s.get("codec_type") == "subtitle"]
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Could not probe embedded subtitle streams: {type(exc).__name__}: {exc}")
        ffmpeg = find_media_binary("ffmpeg", context.options)
        text_codecs = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text", "microdvd", "sami", "realtext", "subviewer", "subviewer1", "vplayer", "stl", "pjs", "mpl2", "jacosub"}
        for ordinal, stream in enumerate(subtitle_streams):
            codec = str(stream.get("codec_name") or "")
            tags = {str(k).lower(): v for k, v in (stream.get("tags", {}) or {}).items()}
            info: dict[str, Any] = {
                "stream_index": stream.get("index"),
                "subtitle_ordinal": ordinal,
                "codec": codec,
                "language": tags.get("language"),
                "title": tags.get("title"),
                "extractable": codec in text_codecs and ffmpeg is not None,
                "cue_count": 0,
                "cues": [],
            }
            if codec not in text_codecs:
                info["note"] = "Bitmap or unsupported subtitle codec; OCR-based subtitle extraction is not implemented."
                warnings.append(f"Embedded subtitle stream {ordinal} uses {codec or 'unknown'} codec; not text-extractable.")
            elif ffmpeg is None:
                info["note"] = "ffmpeg not available to extract embedded subtitle stream."
            elif total_cues < max_cues:
                command = [ffmpeg, "-v", "error", "-i", str(context.path), "-map", f"0:s:{ordinal}", "-f", "srt", "-"]
                try:
                    completed = subprocess.run(command, capture_output=True, timeout=90, check=False)
                    if completed.returncode == 0 and completed.stdout.strip():
                        raw_text = completed.stdout.decode("utf-8", errors="replace")
                        cues = parse_subtitle_text(raw_text, "srt")
                        kept = cues[: max(0, max_cues - total_cues)]
                        total_cues += len(kept)
                        all_cue_texts.extend(cue["text"] for cue in kept)
                        info.update({"cue_count": len(cues), "cues_included": len(kept), "cues": kept, "truncated": len(cues) > len(kept)})
                        if len(cues) > len(kept):
                            warnings.append(f"Subtitle cue limit ({max_cues}) reached while extracting stream {ordinal}.")
                    else:
                        info["note"] = "ffmpeg returned no subtitle text for this stream."
                except subprocess.TimeoutExpired:
                    info["note"] = "Subtitle extraction timed out."
                    warnings.append(f"Subtitle stream {ordinal} extraction timed out.")
            else:
                info["note"] = "Subtitle cue limit reached."
            embedded.append(info)

        found = bool(sidecars or embedded)
        combined_text = truncate_text("\n".join(all_cue_texts), context.max_text_chars)
        result.data = {
            "found": found,
            "sidecars": sidecars,
            "embedded_streams": embedded,
            "embedded_stream_count": len(subtitle_streams),
            "cue_count_total": total_cues,
            "entities": extract_entities(combined_text),
            "note": "Sidecar subtitles are local files matching the media filename; embedded subtitles are decoded locally with ffmpeg.",
        }
        result.text = combined_text
        result.links = []
        for url in result.data["entities"].get("urls", []):
            result.links.append({"url": url, "text": "", "type": "subtitle_text"})
        for warning in warnings:
            result.warn(warning)
        if not found:
            result.data["reason"] = "No sidecar subtitle files or embedded subtitle streams were found."
        return result

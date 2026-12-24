"""Still-frame extraction from video using FFmpeg."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import safe_filename
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.media_common import ffprobe_json, find_media_binary, to_float


def extract_frames(
    path: str | Path,
    output_dir: str | Path,
    *,
    times: list[float] | None = None,
    count: int | None = None,
    options: dict[str, Any] | None = None,
    quality: int = 2,
    max_width: int | None = None,
) -> list[dict[str, Any]]:
    """Extract frames at explicit timestamps or evenly spaced positions.

    Existing files are never overwritten. Returns metadata for each written JPEG.
    """
    options = options or {}
    ffmpeg = find_media_binary("ffmpeg", options)
    if not ffmpeg:
        raise DependencyUnavailable("ffmpeg", "video frame extraction")
    source = Path(path)
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    max_count = int(options.get("frame_max_count", 12) or 12)
    probe = ffprobe_json(source, options)
    duration = to_float((probe.get("format") or {}).get("duration"))
    if duration is None:
        durations = [to_float(s.get("duration")) for s in probe.get("streams", []) if s.get("codec_type") == "video"]
        duration = next((d for d in durations if d is not None), None)
    if duration is None or duration <= 0:
        raise RuntimeError("Could not determine a positive video duration for frame sampling.")

    if times:
        timestamps = []
        for value in times:
            try:
                seconds = float(value)
            except (TypeError, ValueError):
                continue
            if 0 <= seconds <= duration:
                timestamps.append(seconds)
        if not timestamps:
            raise ValueError(f"No requested timestamps are within the video duration (0..{duration:.3f}s).")
    else:
        requested = int(count if count is not None else max_count)
        requested = max(1, min(requested, max_count))
        if requested == 1:
            timestamps = [min(duration * 0.5, max(0.0, duration - 0.05))]
        else:
            timestamps = [duration * (i + 0.5) / requested for i in range(requested)]
    timestamps = timestamps[:max_count]

    stem = safe_filename(source.stem, "video")
    frames: list[dict[str, Any]] = []
    for index, seconds in enumerate(timestamps, start=1):
        base = f"{stem}_frame_{index:03d}_{seconds:.3f}s.jpg"
        target = root / base
        counter = 1
        while target.exists():
            target = root / f"{stem}_frame_{index:03d}_{seconds:.3f}s_{counter}.jpg"
            counter += 1
        command = [
            ffmpeg,
            "-v",
            "error",
            "-ss",
            f"{seconds:.3f}",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-q:v",
            str(max(1, min(int(quality), 31))),
        ]
        if max_width:
            command.extend(["-vf", f"scale='min({int(max_width)},iw)':-2"])
        command.extend(["-y", str(target)])
        try:
            completed = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
        except subprocess.TimeoutExpired:
            frames.append({"index": index, "timestamp_seconds": round(seconds, 3), "written": False, "error": "ffmpeg timed out"})
            continue
        if completed.returncode != 0 or not target.exists() or target.stat().st_size == 0:
            frames.append(
                {
                    "index": index,
                    "timestamp_seconds": round(seconds, 3),
                    "written": False,
                    "error": (completed.stderr or "ffmpeg did not produce a frame").strip()[:400],
                }
            )
            if target.exists() and target.stat().st_size == 0:
                try:
                    target.unlink()
                except OSError:
                    pass
            continue
        frames.append(
            {
                "index": index,
                "timestamp_seconds": round(seconds, 3),
                "written": True,
                "path": str(target),
                "size_bytes": target.stat().st_size,
                "note": "Timestamp is relative to the start of the media, not a wall-clock time.",
            }
        )
    return frames


class FramesExtractor(BaseExtractor):
    name = "frames"
    display_name = "Video Frame Extraction"
    category = "video"
    provenance = "computed"
    description = "Writes still JPEG frames at chosen or evenly spaced media timestamps."
    steps = ("frames", "frame_extraction", "thumbnails")

    def availability(self) -> tuple[bool, str]:
        if find_media_binary("ffmpeg") is None:
            return False, "Frame extraction requires the FFmpeg executable."
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="computed")
        if not context.option("extract_frames", False):
            result.status = "skipped"
            result.data = {"enabled": False, "reason": "Frame extraction was not requested."}
            return result
        if find_media_binary("ffmpeg", context.options) is None:
            raise DependencyUnavailable("ffmpeg", "video frame extraction")
        output_dir = context.option("frames_output_dir") or context.output_dir
        if not output_dir:
            output_dir = context.path.parent / f"{context.path.stem}_frames"
        raw_times = context.option("frame_times")
        times = None
        if isinstance(raw_times, str):
            times = [part.strip() for part in raw_times.split(",") if part.strip()]
        elif isinstance(raw_times, (list, tuple)):
            times = list(raw_times)
        frames = extract_frames(
            context.path,
            output_dir,
            times=times,
            count=context.option("frame_count"),
            options=context.options,
            quality=int(context.option("frame_quality", 2) or 2),
            max_width=context.option("frame_max_width"),
        )
        written = [f for f in frames if f.get("written")]
        result.data = {"output_dir": str(Path(output_dir).expanduser().resolve()), "frames": frames, "written_count": len(written), "requested_count": len(frames)}
        for frame in frames:
            if not frame.get("written"):
                result.warn(f"Frame {frame.get('index')} at {frame.get('timestamp_seconds')}s failed: {frame.get('error')}")
        if not written:
            result.fail("No video frames were written.")
        return result

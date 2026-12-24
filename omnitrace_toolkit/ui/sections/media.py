"""Audio & Video Analysis section."""

from __future__ import annotations

from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.extractors.audio.transcription import transcription_status
from omnitrace_toolkit.extractors.video.frames import extract_frames
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, make_table, muted, print_header, run_with_progress, success, warning
from omnitrace_toolkit.ui.sections.common import ask_directory, ask_file, clean_path, require_category, run_analysis_interactive, run_custom_steps, section_menu

AUDIO_CATEGORIES = {"audio"}
VIDEO_CATEGORIES = {"video"}


def frames_flow(ctx: AppContext, path=None) -> None:
    path = path or ask_file(ctx, "Video file")
    if not path:
        return
    if not require_category(ctx, path, VIDEO_CATEGORIES, "a video"):
        return
    output = ask_directory(ctx, "Frames output directory", must_exist=False, default=f"{path.stem}_frames")
    if output is None:
        return
    mode = Prompt.ask("Choose frames by [c]ount or explicit [t]imestamps (seconds)", choices=["c", "t"], default="c", console=ctx.console)
    times = None
    count = None
    if mode == "t":
        raw = Prompt.ask("Timestamps in seconds, comma-separated (e.g. 1.5, 10, 30.25)", console=ctx.console).strip()
        times = [part.strip() for part in raw.split(",") if part.strip()]
        if not times:
            warning(ctx, "No timestamps entered.")
            return
    else:
        raw = Prompt.ask("Number of evenly spaced frames", default=str(ctx.config.get("ffmpeg.frame_max_count", 6)), console=ctx.console).strip()
        try:
            count = max(1, int(raw))
        except ValueError:
            count = 6
    options = ctx.engine._build_options({"output_dir": str(output)})
    try:
        frames = run_with_progress(
            ctx,
            lambda callback: _extract_frames_action(callback, path, output, times, count, options),
            "Extracting video frames",
        )
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Frame extraction failed: {type(exc).__name__}: {exc}")
        return
    rows = [
        [str(f.get("index")), f"{f.get('timestamp_seconds')} s", "written" if f.get("written") else "failed", f.get("path") or f.get("error", ""), str(f.get("size_bytes", ""))]
        for f in frames
    ]
    ctx.console.print(make_table(ctx, "Extracted Frames", ["#", "Media time", "Status", "Path / error", "Bytes"], rows))
    written = sum(1 for f in frames if f.get("written"))
    if written:
        success(ctx, f"Wrote {written} frame(s) to {output.resolve()}. Timestamps are relative media times, not wall-clock times.")
    else:
        error(ctx, "No frames were written.")


def _extract_frames_action(callback, path, output, times, count, options):
    callback("extractor", "(1/1) FFmpeg frame extraction")
    frames = extract_frames(path, output, times=times, count=count, options=options)
    callback("done", "Frames extracted")
    return frames


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Audio & Video Analysis",
        "Metadata, codecs, streams, subtitles, optional local transcription and frame extraction.",
        breadcrumb="OmniTrace > Audio & Video Analysis",
    )
    info(ctx, "FFmpeg/FFprobe provide local media inspection. No media is uploaded.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Audio analysis", "Duration, codec, bitrate, channels, tags, chapters, timestamps and hashes"),
                ("Audio transcription", "Optional local Whisper / faster-whisper speech-to-text"),
                ("Video analysis", "Streams, resolution, frame rate, tags, subtitles, timestamps and hashes"),
                ("Video + frame extraction", "Video analysis plus still JPEG frames at chosen media times"),
                ("Extract video frames only", "Write frames without running full analysis"),
                ("Custom step pipeline", "Choose audio/video steps such as metadata, subtitles, frames, transcribe"),
            ],
        )
        if choice == "0":
            return
        if choice == "5":
            path = ask_file(ctx, "Audio or video file")
            if path and require_category(ctx, path, AUDIO_CATEGORIES | VIDEO_CATEGORIES, "audio/video"):
                run_custom_steps(ctx, path, categories=["audio", "video"])
            continue
        if choice in {"1", "2"}:
            path = ask_file(ctx, "Audio file (mp3, wav, flac, ogg, m4a, aiff, midi)")
            if not path or not require_category(ctx, path, AUDIO_CATEGORIES, "audio"):
                continue
            if choice == "1":
                run_analysis_interactive(ctx, path, workflow="audio_full")
            else:
                ok, reason = transcription_status()
                if not ok:
                    warning(ctx, reason)
                    muted(ctx, "Install optional 'faster-whisper' (pip install faster-whisper) or 'openai-whisper' to enable local transcription.")
                    continue
                info(ctx, "Transcription runs locally and may download/load a model on first use. This can take time.")
                if not Confirm.ask("Proceed with local transcription?", default=False, console=ctx.console):
                    continue
                model = Prompt.ask("Whisper model", default=str(ctx.config.get("transcription.model", "base")), console=ctx.console).strip() or "base"
                language = Prompt.ask("Language code (blank = auto-detect)", default=str(ctx.config.get("transcription.language", "") or ""), console=ctx.console).strip()
                options = {"transcribe_enabled": True, "transcription_model": model, "transcription_language": language or None}
                run_analysis_interactive(ctx, path, workflow="audio_transcribe", options=options)
            continue
        if choice == "3":
            path = ask_file(ctx, "Video file (mp4, mkv, mov, avi, webm, flv, mpg, ts)")
            if not path or not require_category(ctx, path, VIDEO_CATEGORIES, "video"):
                continue
            output = ask_directory(ctx, "Frames output directory", must_exist=False, default=f"{path.stem}_frames")
            if output is None:
                continue
            raw = Prompt.ask("Number of evenly spaced frames", default=str(min(6, int(ctx.config.get("ffmpeg.frame_max_count", 6) or 6))), console=ctx.console).strip()
            try:
                count = max(1, int(raw))
            except ValueError:
                count = 6
            options = {"extract_frames": True, "frames_output_dir": str(output), "frame_count": count}
            run_analysis_interactive(ctx, path, workflow="video_frames", options=options)
            continue
        if choice == "4":
            frames_flow(ctx)
            continue

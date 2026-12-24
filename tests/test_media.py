from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from omnitrace_toolkit.extractors.audio.transcription import transcription_status
from omnitrace_toolkit.extractors.video.frames import extract_frames
from omnitrace_toolkit.extractors.video.subtitles import parse_subtitle_text


def test_audio_metadata(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_audio.mp3", options={"ocr_enabled": False})
    assert result.file_type.kind == "mp3"
    assert result.metadata["title"] == "OmniTrace Tone"
    assert result.metadata["artist"] == "OmniTrace Sample"
    assert result.metadata["album"] == "Local Test Assets"
    assert result.metadata["created"].startswith("2024-05-17T14:22:10")
    section = result.sections["audio_metadata"]
    assert section["backend"] == "ffprobe"
    assert section["duration_seconds"] == pytest.approx(2.0, abs=0.15)
    assert section["codec"] == "mp3"
    assert section["channels"] == 1
    assert section["sample_rate"] == 44100
    assert section["bit_rate"] and section["bit_rate"] > 32000
    assert len(section["audio_streams"]) == 1
    assert [r.name for r in result.extractors] == ["audio_metadata", "sidecar_notes"]


def test_video_metadata_and_sidecar_subtitles(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_video.mp4", options={"ocr_enabled": False})
    assert result.file_type.kind == "mp4"
    assert result.metadata["title"] == "OmniTrace Sample Clip"
    section = result.sections["video_metadata"]
    assert section["resolution"] == "320x240"
    assert section["frame_rate"] == pytest.approx(15.0, abs=0.2)
    assert section["duration_seconds"] == pytest.approx(2.0, abs=0.25)
    assert section["video_codec"] == "h264"
    assert section["audio_codec"] == "aac"
    assert section["audio_channels"] == 1
    subs = result.sections["subtitles"]
    assert subs["found"] is True
    assert len(subs["sidecars"]) == 1
    sidecar = subs["sidecars"][0]
    assert sidecar["format"] == "srt"
    assert sidecar["cue_count"] == 2
    assert "Explore. Extract. Understand." in result.text
    assert "Welcome to the OmniTrace sample clip." in result.text
    assert result.engine["extractors_run"] == ["video_metadata", "subtitles", "sidecar_notes"]


def test_video_frames_extraction(engine, examples_dir, tmp_path):
    out = tmp_path / "frames"
    frames = extract_frames(examples_dir / "sample_video.mp4", out, count=2, options=engine._build_options({}))
    assert len(frames) == 2
    assert all(frame["written"] for frame in frames)
    for frame in frames:
        path = Path(frame["path"])
        assert path.exists() and path.stat().st_size > 0
        assert path.suffix == ".jpg"
        assert 0 <= frame["timestamp_seconds"] <= 2.0
    # Second run must not overwrite existing files.
    frames2 = extract_frames(examples_dir / "sample_video.mp4", out, times=[0.5], options=engine._build_options({}))
    assert frames2[0]["written"] is True
    assert frames2[0]["path"] != frames[0]["path"]
    assert len(list(out.glob("*.jpg"))) == 3


def test_video_frames_workflow(engine, examples_dir, tmp_path):
    out = tmp_path / "frames_wf"
    result = engine.analyze(examples_dir / "sample_video.mp4", workflow="video_frames", options={"frames_output_dir": str(out), "frame_count": 2})
    frames_section = result.sections["frames"]
    assert frames_section["written_count"] == 2
    assert all(Path(f["path"]).exists() for f in frames_section["frames"])
    assert result.workflow_steps == ["video", "metadata", "subtitles", "frames", "timestamp", "hash", "report"]


def test_frames_invalid_timestamps(engine, examples_dir, tmp_path):
    with pytest.raises(ValueError):
        extract_frames(examples_dir / "sample_video.mp4", tmp_path / "bad", times=[9999], options=engine._build_options({}))


def test_audio_transcription_is_optional_and_clear(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_audio.mp3", workflow="audio_transcribe", options={"transcribe_enabled": True})
    report = next(r for r in result.extractors if r.name == "transcription")
    ok, reason = transcription_status()
    if not ok:
        assert report.status == "unavailable"
        assert "transcription" in " ".join(report.errors).lower() or "whisper" in " ".join(report.errors).lower()
        assert any("transcription" in w.lower() for w in result.warnings)
        assert "transcript" not in result.metadata
    else:
        assert report.status in {"ok", "partial", "error"}


def test_parse_subtitle_formats():
    srt = "1\n00:00:01,500 --> 00:00:03,000\nHello <i>world</i>\n\n2\n00:00:04,000 --> 00:00:05,250\nSecond cue\n"
    cues = parse_subtitle_text(srt, "srt")
    assert len(cues) == 2
    assert cues[0]["start_seconds"] == pytest.approx(1.5)
    assert cues[0]["end_seconds"] == pytest.approx(3.0)
    assert cues[0]["text"] == "Hello world"
    vtt = "WEBVTT\n\nNOTE comment\n\n00:01.000 --> 00:02.500\nVTT cue\n"
    cues_vtt = parse_subtitle_text(vtt, "vtt")
    assert len(cues_vtt) == 1
    assert cues_vtt[0]["start_seconds"] == pytest.approx(1.0)
    ass = "[Script Info]\nTitle: Test\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\nDialogue: 0,0:00:01.00,0:00:02.50,Default,,0,0,0,,Hello {\\i1}ASS{\\i0}\\NSecond line\n"
    cues_ass = parse_subtitle_text(ass, "ass")
    assert len(cues_ass) == 1
    assert cues_ass[0]["start_seconds"] == pytest.approx(1.0)
    assert "ASS" in cues_ass[0]["text"] and "Second line" in cues_ass[0]["text"]

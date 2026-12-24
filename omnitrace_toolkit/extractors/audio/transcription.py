"""Optional local audio transcription (faster-whisper Python API or Whisper CLI)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult


def transcription_status() -> tuple[bool, str]:
    if importlib.util.find_spec("faster_whisper") is not None:
        return True, "faster-whisper Python package available (local model)"
    if importlib.util.find_spec("whisper") is not None:
        return True, "OpenAI Whisper Python package available (local model)"
    if shutil.which("whisper"):
        return True, "Whisper CLI available on PATH"
    return (
        False,
        "No transcription engine installed. Install optional 'faster-whisper' (pip install faster-whisper) "
        "or 'openai-whisper', or place the 'whisper' CLI on PATH. Models are downloaded/loaded locally by those tools.",
    )


class AudioTranscriptionExtractor(BaseExtractor):
    name = "transcription"
    display_name = "Speech Transcription"
    category = "audio"
    provenance = "computed"
    description = "Optional local speech-to-text transcription using faster-whisper or Whisper."
    steps = ("transcribe", "transcription", "speech")

    def availability(self) -> tuple[bool, str]:
        return transcription_status()

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="computed")
        if not context.option("transcribe_enabled", False):
            result.status = "skipped"
            result.data = {"enabled": False, "reason": "Transcription was not requested."}
            return result
        engine = str(context.option("transcription_engine", "auto") or "auto").lower()
        model_name = str(context.option("transcription_model", "base") or "base")
        language = context.option("transcription_language") or None
        timeout = int(context.option("transcription_timeout_seconds", 1800) or 1800)
        max_chars = context.max_text_chars

        if engine in {"auto", "faster-whisper"} and importlib.util.find_spec("faster_whisper") is not None:
            try:
                from faster_whisper import WhisperModel  # type: ignore
            except ImportError:
                WhisperModel = None  # type: ignore
            if WhisperModel is not None:
                device = str(context.option("transcription_device", "auto") or "auto")
                compute_type = str(context.option("transcription_compute_type", "int8") or "int8")
                model = WhisperModel(model_name, device=device, compute_type=compute_type)
                segments_iter, info = model.transcribe(str(context.path), language=language, beam_size=5)
                segments: list[dict[str, Any]] = []
                parts: list[str] = []
                for segment in segments_iter:
                    item = {
                        "start_seconds": round(float(segment.start), 3),
                        "end_seconds": round(float(segment.end), 3),
                        "text": (segment.text or "").strip(),
                    }
                    segments.append(item)
                    parts.append(item["text"])
                text = truncate_text("\n".join(parts), max_chars)
                result.data = {
                    "engine": "faster-whisper",
                    "model": model_name,
                    "language": getattr(info, "language", language),
                    "language_probability": round(float(getattr(info, "language_probability", 0.0) or 0.0), 4),
                    "duration_seconds": round(float(getattr(info, "duration", 0.0) or 0.0), 3),
                    "segments": segments[:5000],
                    "segment_count": len(segments),
                    "text": text,
                    "is_machine_transcription": True,
                }
                result.text = text
                result.metadata = {"transcript": text} if text.strip() else {}
                result.warn("Transcript is machine-generated and may contain recognition errors; timestamps are segment-level.")
                return result

        if importlib.util.find_spec("whisper") is None and shutil.which("whisper") is None:
            raise DependencyUnavailable(
                "faster-whisper or Whisper", "audio transcription (install faster-whisper or openai-whisper)"
            )

        if engine in {"auto", "whisper", "openai-whisper"} and (importlib.util.find_spec("whisper") is not None or shutil.which("whisper")):
            with tempfile.TemporaryDirectory(prefix="omnitrace_whisper_") as tmp:
                if shutil.which("whisper"):
                    command = [shutil.which("whisper"), str(context.path), "--model", model_name, "--output_format", "json", "--output_dir", tmp, "--fp16", "False"]
                    if language:
                        command.extend(["--language", str(language)])
                    completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
                    if completed.returncode != 0:
                        raise RuntimeError((completed.stderr or "Whisper CLI failed").strip()[:800])
                    json_files = list(Path(tmp).glob("*.json"))
                    if not json_files:
                        raise RuntimeError("Whisper CLI produced no JSON output")
                    payload = json.loads(json_files[0].read_text(encoding="utf-8"))
                    text = truncate_text(str(payload.get("text") or "").strip(), max_chars)
                    segments = [
                        {
                            "start_seconds": seg.get("start"),
                            "end_seconds": seg.get("end"),
                            "text": str(seg.get("text") or "").strip(),
                        }
                        for seg in payload.get("segments", [])[:5000]
                    ]
                    detected_language = payload.get("language") or language
                    engine_used = "whisper-cli"
                else:
                    import whisper  # type: ignore

                    model = whisper.load_model(model_name)
                    options: dict[str, Any] = {"fp16": False}
                    if language:
                        options["language"] = str(language)
                    payload = model.transcribe(str(context.path), **options)
                    text = truncate_text(str(payload.get("text") or "").strip(), max_chars)
                    segments = [
                        {
                            "start_seconds": round(float(seg.get("start", 0.0)), 3),
                            "end_seconds": round(float(seg.get("end", 0.0)), 3),
                            "text": str(seg.get("text") or "").strip(),
                        }
                        for seg in payload.get("segments", [])[:5000]
                    ]
                    detected_language = payload.get("language") or language
                    engine_used = "openai-whisper"
        result.data = {
            "engine": engine_used,
            "model": model_name,
            "language": detected_language,
            "segments": segments,
            "segment_count": len(segments),
            "text": text,
            "is_machine_transcription": True,
        }
        result.text = text
        result.metadata = {"transcript": text} if text.strip() else {}
        result.warn("Transcript is machine-generated and may contain recognition errors; timestamps are segment-level.")
        return result

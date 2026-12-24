"""OCR text extraction from raster images using a local Tesseract engine."""

from __future__ import annotations

import csv
import io
import importlib.util
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

from omnitrace_toolkit.core.utils import extract_entities, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.images.common import open_image

DEFAULT_MAX_DIMENSION = 2600


def tesseract_binary(options: dict[str, Any] | None = None) -> str | None:
    options = options or {}
    configured = str(options.get("tesseract_cmd") or "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.exists() and candidate.is_file():
            return str(candidate)
    return shutil.which("tesseract")


def ocr_availability(options: dict[str, Any] | None = None) -> tuple[bool, str]:
    binary = tesseract_binary(options)
    if binary:
        return True, f"Tesseract CLI available at {binary}"
    if importlib.util.find_spec("pytesseract") is not None:
        return False, "pytesseract is installed but the 'tesseract' executable was not found on PATH"
    return False, "OCR requires Tesseract (install tesseract-ocr) or the pytesseract package"


def _prepare_image(image: Image.Image, max_dimension: int) -> Image.Image:
    if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        prepared = background
    elif image.mode not in {"RGB", "L"}:
        prepared = image.convert("RGB")
    else:
        prepared = image.copy()
    if max_dimension and max(prepared.size) > max_dimension:
        ratio = max_dimension / float(max(prepared.size))
        prepared = prepared.resize(
            (max(1, int(prepared.width * ratio)), max(1, int(prepared.height * ratio))),
            Image.Resampling.LANCZOS,
        )
    return prepared


def _parse_tsv(tsv_text: str, min_confidence: float) -> dict[str, Any]:
    reader = csv.DictReader(io.StringIO(tsv_text), delimiter="\t", quoting=csv.QUOTE_NONE)
    lines: dict[tuple[str, str, str, str], list[tuple[str, float, tuple[int, int, int, int]]]] = {}
    word_count = 0
    confidences: list[float] = []
    for row in reader:
        text = (row.get("text") or "").strip()
        if not text:
            continue
        try:
            conf = float(row.get("conf", "-1"))
        except (TypeError, ValueError):
            conf = -1.0
        if conf < 0:
            continue
        if conf < min_confidence:
            continue
        key = (
            row.get("page_num", "0"),
            row.get("block_num", "0"),
            row.get("par_num", "0"),
            row.get("line_num", "0"),
        )
        try:
            box = (
                int(row.get("left", 0)),
                int(row.get("top", 0)),
                int(row.get("width", 0)),
                int(row.get("height", 0)),
            )
        except ValueError:
            box = (0, 0, 0, 0)
        lines.setdefault(key, []).append((text, conf, box))
        word_count += 1
        confidences.append(conf)

    line_texts: list[str] = []
    words: list[dict[str, Any]] = []
    for key in sorted(lines, key=lambda k: tuple(int(p) if p.isdigit() else 0 for p in k)):
        entries = lines[key]
        line_texts.append(" ".join(item[0] for item in entries))
        for text, conf, box in entries:
            words.append(
                {
                    "text": text,
                    "confidence": round(conf, 1),
                    "bbox": {"left": box[0], "top": box[1], "width": box[2], "height": box[3]},
                }
            )
    # Separate paragraphs with blank lines when block/paragraph changes.
    paragraphs: list[str] = []
    current_key: tuple[str, ...] | None = None
    current: list[str] = []
    for key in sorted(lines, key=lambda k: tuple(int(p) if p.isdigit() else 0 for p in k)):
        para_key = key[:3]
        if current_key is not None and para_key != current_key:
            paragraphs.append(" ".join(current))
            current = []
        current_key = para_key
        current.append(" ".join(item[0] for item in lines[key]))
    if current:
        paragraphs.append(" ".join(current))
    return {
        "lines": line_texts,
        "paragraphs": paragraphs,
        "words": words,
        "word_count": word_count,
        "mean_confidence": round(sum(confidences) / len(confidences), 2) if confidences else 0.0,
        "text": "\n".join(paragraphs if paragraphs else line_texts).strip(),
    }


def _ocr_with_pytesseract(image: Image.Image, options: dict[str, Any], binary: str) -> dict[str, Any]:
    import pytesseract  # type: ignore

    pytesseract.pytesseract.tesseract_cmd = binary
    config = f"--psm {int(options.get('ocr_psm', 6) or 6)}"
    language = str(options.get("ocr_language") or "eng").strip() or "eng"
    timeout = int(options.get("ocr_timeout_seconds", 120) or 120)
    data = pytesseract.image_to_data(
        image,
        lang=language,
        config=config,
        output_type=pytesseract.Output.DICT,
        timeout=timeout,
    )
    # Convert the dict-of-lists into TSV so both engines share parsing logic.
    fields = ["level", "page_num", "block_num", "par_num", "line_num", "word_num", "left", "top", "width", "height", "conf", "text"]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, delimiter="\t", quoting=csv.QUOTE_NONE, extrasaction="ignore", escapechar="\\")
    writer.writeheader()
    count = len(data.get("text", []))
    for idx in range(count):
        row = {field: (data.get(field, [""] * count)[idx] if field in data else "") for field in fields}
        writer.writerow(row)
    return _parse_tsv(buffer.getvalue(), float(options.get("ocr_min_confidence", 35) or 0))


def _ocr_with_cli(image: Image.Image, options: dict[str, Any], binary: str) -> dict[str, Any]:
    """Fallback: write a temporary PNG and parse Tesseract's TSV stdout."""
    with tempfile.TemporaryDirectory(prefix="omnitrace_ocr_") as tmp:
        tmp_path = Path(tmp) / "page.png"
        image.save(tmp_path, format="PNG")
        language = str(options.get("ocr_language") or "eng").strip() or "eng"
        psm = int(options.get("ocr_psm", 6) or 6)
        timeout = int(options.get("ocr_timeout_seconds", 120) or 120)
        command = [binary, str(tmp_path), "stdout", "-l", language, "--psm", str(psm), "tsv"]
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError((completed.stderr or "Tesseract failed").strip()[:500])
        return _parse_tsv(completed.stdout, float(options.get("ocr_min_confidence", 35) or 0))


def ocr_image(image: Image.Image, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run local OCR against a PIL image and return text, words and entities."""
    options = dict(options or {})
    binary = tesseract_binary(options)
    if not binary:
        raise DependencyUnavailable("tesseract", "OCR text extraction")
    max_dimension = int(options.get("image_ocr_max_dimension", DEFAULT_MAX_DIMENSION) or DEFAULT_MAX_DIMENSION)
    prepared = _prepare_image(image, max_dimension)
    errors: list[str] = []
    parsed: dict[str, Any] | None = None
    engine_used = "tesseract-cli"
    if importlib.util.find_spec("pytesseract") is not None:
        try:
            parsed = _ocr_with_pytesseract(prepared, options, binary)
            engine_used = "pytesseract"
        except Exception as exc:  # noqa: BLE001 - fall back to CLI
            errors.append(f"pytesseract path failed ({type(exc).__name__}: {exc}); used tesseract CLI")
    if parsed is None:
        parsed = _ocr_with_cli(prepared, options, binary)
    version = ""
    try:
        probe = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=10, check=False)
        version = (probe.stdout or probe.stderr).splitlines()[0].strip() if (probe.stdout or probe.stderr) else ""
    except (OSError, subprocess.SubprocessError):
        pass
    text = truncate_text(parsed["text"], int(options.get("max_text_chars", 500_000) or 500_000))
    entities = extract_entities(text)
    return {
        "engine": engine_used,
        "engine_version": version,
        "language": str(options.get("ocr_language") or "eng"),
        "psm": int(options.get("ocr_psm", 6) or 6),
        "min_confidence": float(options.get("ocr_min_confidence", 35) or 0),
        "image_size": {"width": prepared.width, "height": prepared.height},
        "mean_confidence": parsed["mean_confidence"],
        "word_count": parsed["word_count"],
        "text": text,
        "lines": parsed["lines"][:2000],
        "paragraphs": parsed["paragraphs"][:500],
        "words": parsed["words"][:5000],
        "entities": entities,
        "warnings": errors,
    }


def ocr_image_path(path: str | Path, options: dict[str, Any] | None = None) -> dict[str, Any]:
    with open_image(path) as image:
        image.load()
        return ocr_image(image, options)


class OcrExtractor(BaseExtractor):
    name = "ocr"
    display_name = "OCR Text Extraction"
    category = "image"
    provenance = "ocr"
    description = "Extracts visible text from images with local Tesseract OCR."
    steps = ("ocr",)

    def availability(self) -> tuple[bool, str]:
        return ocr_availability({"tesseract_cmd": self._configured_cmd})

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self._configured_cmd = (options or {}).get("tesseract_cmd", "")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="ocr")
        if not context.ocr_enabled:
            result.status = "skipped"
            result.data = {"enabled": False, "reason": "OCR disabled by configuration/workflow"}
            return result
        if context.file_type.kind == "svg":
            result.status = "skipped"
            result.data = {"enabled": False, "reason": "OCR does not apply to SVG vector images"}
            return result
        try:
            with open_image(context.path) as image:
                image.load()
                ocr = ocr_image(image, context.options)
        except DependencyUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Unable to OCR image: {exc}") from exc
        for warning in ocr.get("warnings", []):
            result.warn(warning)
        text = ocr.get("text", "")
        ocr["text_found"] = bool(text.strip())
        result.data = ocr
        result.text = text
        if not text.strip():
            result.warn("OCR completed but found no visible text above the confidence threshold.")
        elif ocr.get("mean_confidence", 0) < 60:
            result.warn(f"OCR mean confidence is low ({ocr.get('mean_confidence')}%). Treat text as approximate.")
        result.metadata = {"ocr_text": text} if text.strip() else {}
        return result

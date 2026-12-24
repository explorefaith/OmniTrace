"""Built-in example plugin: attach analyst sidecar notes to an artifact.

This is a real, local-only plugin. It looks for a small text file next to the
analysed file using one of these naming patterns:

    photo.jpg.notes.txt   photo.jpg.notes.md
    photo.notes.txt       photo.notes.md

Only explicitly present sidecar files are read; nothing is inferred. Sidecars
are treated as external analyst input and are marked with provenance "external".
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from omnitrace_toolkit.core.utils import extract_entities, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult

PLUGIN = {
    "name": "sidecar_notes",
    "version": "1.0.0",
    "author": "@explorefaith",
    "description": "Reads optional analyst sidecar notes (*.notes.txt / *.notes.md) next to a file.",
}

MAX_SIDECAR_BYTES = 128 * 1024


class SidecarNotesExtractor(BaseExtractor):
    name = "sidecar_notes"
    display_name = "Sidecar Notes"
    version = "1.0.0"
    category = "any"
    provenance = "external"
    description = "Reads optional analyst sidecar notes (*.notes.txt / *.notes.md) placed beside the artifact."
    steps = ("*", "sidecar", "sidecar_notes")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="external")
        if not context.option("include_sidecars", True):
            result.status = "skipped"
            result.data = {"found": False, "reason": "Sidecar notes disabled by option include_sidecars=false."}
            return result
        source = context.path
        candidates = [
            source.with_name(source.name + ".notes.txt"),
            source.with_name(source.name + ".notes.md"),
            source.with_name(source.stem + ".notes.txt"),
            source.with_name(source.stem + ".notes.md"),
        ]
        existing = [candidate for candidate in candidates if candidate.is_file()]
        if not existing:
            result.data = {"found": False, "candidates_checked": [str(c) for c in candidates]}
            return result
        # Deterministic choice: first candidate in priority order.
        sidecar = existing[0]
        try:
            stat = sidecar.stat()
            raw = sidecar.read_bytes()
        except OSError as exc:
            raise RuntimeError(f"Could not read sidecar notes {sidecar.name}: {exc}") from exc
        truncated = len(raw) > MAX_SIDECAR_BYTES
        if truncated:
            raw = raw[:MAX_SIDECAR_BYTES]
            result.warn(f"Sidecar notes {sidecar.name} exceed {MAX_SIDECAR_BYTES} bytes; only the prefix was read.")
        try:
            text = raw.decode("utf-8-sig")
            encoding = "utf-8"
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
            encoding = "cp1252"
            result.warn(f"Sidecar notes {sidecar.name} were not UTF-8; decoded as Windows-1252.")
        text = truncate_text(text, context.max_text_chars)
        entities = extract_entities(text)
        result.data = {
            "found": True,
            "sidecar_path": str(sidecar.resolve()),
            "size_bytes": stat.st_size,
            "bytes_read": len(raw),
            "encoding": encoding,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "text": text,
            "entities": entities,
            "truncated": truncated,
            "note": "Sidecar notes are analyst-supplied external context, not embedded file metadata.",
        }
        result.text = text
        result.metadata = {
            "external_notes": text,
            "sidecar_path": str(sidecar.resolve()),
        }
        for url in entities.get("urls", []):
            result.links.append({"url": url, "text": "", "type": "sidecar_notes"})
        return result


def get_extractors():
    return [SidecarNotesExtractor]

"""Plain text, Markdown and RTF document extraction."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import extract_entities, timestamp_to_iso, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult

MARKDOWN_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
URL_RE = re.compile(r"\bhttps?://[^\s<>\"'\)\]]+", re.IGNORECASE)
TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?)\n(?:---|\.\.\.)\s*\n", re.DOTALL)


def decode_text_bytes(data: bytes) -> tuple[str, str, bool]:
    """Decode text with BOM awareness. Returns (text, encoding, lossy)."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace"), "utf-8-sig", False
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return data.decode("utf-32", errors="replace"), "utf-32", False
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), "utf-16", False
    try:
        return data.decode("utf-8"), "utf-8", False
    except UnicodeDecodeError:
        pass
    try:
        import charset_normalizer  # type: ignore

        best = charset_normalizer.from_bytes(data).best()
        if best is not None:
            encoding = best.encoding or "utf-8"
            normalized = encoding.lower().replace("-", "_")
            # Without a BOM, short single-byte buffers are frequently
            # misidentified as UTF-16/32 or obscure code pages (e.g. cp1006).
            # Accept only common, plausible guesses; otherwise fall back to cp1252.
            plausible = normalized in {"utf_8", "ascii"} or normalized.startswith(
                ("cp125", "iso8859", "iso_8859", "latin", "shift_jis", "euc_jp", "gb", "big5", "koi8", "mac_roman", "cp932", "cp949", "cp950")
            )
            if plausible and len(data) >= 64:
                return data.decode(encoding, errors="replace"), encoding, True
    except Exception:  # noqa: BLE001
        pass
    for encoding in ("cp1252", "latin-1"):
        try:
            return data.decode(encoding), encoding, True
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace"), "latin-1", True


def _rtf_to_text(raw: str) -> str:
    """Small, defensive RTF-to-text conversion (no external binary required)."""
    text = raw
    # Remove destination groups that are not document text.
    for destination in ("fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer", "footnote", "xmlnstbl", "listtable", "listoverridetable", "rsidtbl", "generator"):
        pattern = re.compile(r"\{\\" + destination + r"\b[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", re.DOTALL)
        for _ in range(3):
            text = pattern.sub("", text)
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1252", errors="replace"), text)
    replacements = {
        r"\par": "\n",
        r"\line": "\n",
        r"\tab": "\t",
        r"\emdash": "—",
        r"\endash": "–",
        r"\bullet": "•",
        r"\lquote": "‘",
        r"\rquote": "’",
        r"\ldblquote": "“",
        r"\rdblquote": "”",
    }
    for token, replacement in replacements.items():
        text = text.replace(token + " ", replacement).replace(token, replacement)
    # Control words and their optional numeric parameter.
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("\\{", "\x00LBRACE\x00").replace("\\}", "\x00RBRACE\x00").replace("\\\\", "\\")
    text = text.replace("{", "").replace("}", "")
    text = text.replace("\x00LBRACE\x00", "{").replace("\x00RBRACE\x00", "}")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _markdown_front_matter(text: str) -> tuple[dict[str, Any], str]:
    match = FRONT_MATTER_RE.match(text)
    if not match:
        return {}, text
    raw = match.group(1)
    parsed: dict[str, Any] = {}
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(raw)
        if isinstance(loaded, dict):
            parsed = {str(k): v for k, v in loaded.items()}
    except Exception:  # noqa: BLE001
        # Minimal key: value fallback.
        for line in raw.splitlines():
            if ":" in line and not line.lstrip().startswith("#"):
                key, value = line.split(":", 1)
                value = value.strip().strip('"').strip("'")
                parsed[key.strip()] = value
    if not parsed:
        return {}, text
    return parsed, text[match.end() :]


def _parse_markdown_tables(lines: list[str], max_rows: int, max_tables: int = 100) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    index = 0
    while index + 1 < len(lines) and len(tables) < max_tables:
        line = lines[index]
        if "|" in line and TABLE_SEPARATOR_RE.match(lines[index + 1]):
            def split_row(row: str) -> list[str]:
                stripped = row.strip()
                if stripped.startswith("|"):
                    stripped = stripped[1:]
                if stripped.endswith("|"):
                    stripped = stripped[:-1]
                return [cell.strip() for cell in stripped.split("|")]

            headers = split_row(line)
            rows: list[list[str]] = []
            cursor = index + 2
            while cursor < len(lines) and "|" in lines[cursor] and lines[cursor].strip():
                if len(rows) < max_rows:
                    rows.append(split_row(lines[cursor]))
                cursor += 1
            tables.append(
                {
                    "line": index + 1,
                    "row_count": len(rows),
                    "column_count": max([len(headers), *[len(r) for r in rows]]),
                    "headers": headers,
                    "rows": rows,
                    "truncated": cursor - (index + 2) > max_rows,
                }
            )
            index = cursor
        else:
            index += 1
    return tables


def _line_ending(data: bytes) -> str:
    if b"\r\n" in data:
        return "CRLF"
    if b"\n" in data and b"\r" in data:
        return "mixed CR/LF"
    if b"\n" in data:
        return "LF"
    if b"\r" in data:
        return "CR"
    return "none"


class TxtExtractor(BaseExtractor):
    name = "txt"
    display_name = "Text / Markdown Document"
    category = "document"
    provenance = "embedded"
    description = "Encoding-aware text extraction, line/word structure, Markdown headings, links and tables."
    steps = ("txt", "document", "text", "metadata", "links", "tables", "markdown")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        max_bytes = int(context.option("max_file_size_mb", 512) or 512) * 1024 * 1024
        raw = context.path.read_bytes()
        if len(raw) > max_bytes:
            result.warn(f"Text file exceeds {max_bytes} bytes; only the first {max_bytes} bytes were read.")
            raw = raw[:max_bytes]
        text, encoding, lossy = decode_text_bytes(raw)
        if "\x00" in text and encoding not in {"utf-16", "utf-32"} and raw[:4] not in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):
            # Allow a few NULs from UTF-16 without BOM, otherwise refuse binary noise.
            if text.count("\x00") > max(2, len(text) // 100):
                raise RuntimeError("File contains binary NUL bytes; not a readable text document.")
        if lossy:
            result.warn(f"Text was not valid UTF-8; decoded using {encoding}. Check encoding-related character corruption.")

        kind = context.file_type.kind
        front_matter: dict[str, Any] = {}
        if kind == "rtf" or text.lstrip().startswith("{\\rtf"):
            body_for_text = _rtf_to_text(text)
        else:
            if kind in {"markdown", "txt"}:
                front_matter, text = _markdown_front_matter(text)
            body_for_text = text

        full_text = truncate_text(body_for_text, context.max_text_chars)
        truncated = len(body_for_text) > context.max_text_chars
        lines = full_text.splitlines()

        headings: list[dict[str, Any]] = []
        if kind == "markdown":
            for line_number, line in enumerate(lines, start=1):
                match = MARKDOWN_HEADING_RE.match(line)
                if match:
                    headings.append({"line": line_number, "level": len(match.group(1)), "text": match.group(2).strip()})

        links: list[dict[str, Any]] = []
        seen_links: set[tuple[str, str]] = set()
        if kind == "markdown":
            for match in MARKDOWN_LINK_RE.finditer(full_text):
                label, url = match.group(1).strip(), match.group(2).strip()
                if url.startswith("<") and url.endswith(">"):
                    url = url[1:-1]
                key = (url, label)
                if key not in seen_links:
                    seen_links.add(key)
                    links.append({"url": url, "text": label, "type": "markdown_link"})
        for match in URL_RE.finditer(full_text):
            url = match.group(0).rstrip(".,;:")
            if not any(existing["url"] == url for existing in links):
                line_number = full_text.count("\n", 0, match.start()) + 1
                links.append({"url": url, "text": "", "type": "url", "line": line_number})
        if len(links) > int(context.option("max_links", 2000) or 2000):
            links = links[: int(context.option("max_links", 2000) or 2000)]

        tables = _parse_markdown_tables(lines, context.max_table_rows) if kind == "markdown" else []

        metadata: dict[str, Any] = {}
        for key, value in front_matter.items():
            lower = key.lower()
            if lower in {"title", "author", "authors", "description", "date", "created", "modified", "tags", "keywords", "language"}:
                out_key = {"authors": "author", "tags": "keywords"}.get(lower, lower)
                if out_key in {"created", "modified"}:
                    normalized = timestamp_to_iso(value)
                    if normalized:
                        metadata[out_key] = normalized
                else:
                    metadata[out_key] = value
        inferred_title = next((h["text"] for h in headings if h["level"] == 1), None)

        original_line_count = body_for_text.count("\n") + (1 if body_for_text and not body_for_text.endswith("\n") else 0)
        data: dict[str, Any] = {
            "encoding": encoding,
            "lossy_decoding": lossy,
            "bytes_read": len(raw),
            "line_count": original_line_count,
            "lines_analysed": len(lines),
            "word_count": len(full_text.split()),
            "char_count": len(body_for_text),
            "non_empty_lines": sum(1 for line in lines if line.strip()),
            "longest_line": max((len(line) for line in lines), default=0),
            "line_ending": _line_ending(raw[:1_000_000]),
            "has_bom": raw.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")),
            "headings": headings,
            "front_matter": front_matter,
            "inferred_title_from_first_h1": inferred_title,
            "tables": tables,
            "links": links,
            "entities": extract_entities(full_text),
            "timestamps": {"created": metadata.get("created"), "modified": metadata.get("modified")},
            "text_truncated": truncated,
            "observed_format": "rtf" if (kind == "rtf" or body_for_text != text and text.lstrip().startswith("{\\rtf")) else kind,
        }
        result.data = data
        result.text = full_text
        result.tables = tables
        result.links = links
        result.metadata = metadata
        if not full_text.strip():
            result.warn("Text file is empty after decoding.")
        if metadata.get("title") is None and inferred_title:
            # Visible content observation, not an embedded metadata claim.
            result.data["title_observation"] = {
                "value": inferred_title,
                "provenance": "derived_from_visible_content",
                "note": "First Markdown H1 heading; not stored as embedded metadata.",
            }
        return result

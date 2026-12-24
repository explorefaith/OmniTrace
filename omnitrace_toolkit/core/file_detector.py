"""Magic-signature and extension based file type detection.

The detector combines byte signatures with container inspection (ZIP/OOXML,
OLE, ISO-BMFF) and uses extensions only as a lower-confidence fallback. It
never executes or imports the file being inspected.
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.models import FileTypeInfo
from omnitrace_toolkit.core.utils import read_limited


@dataclass(frozen=True)
class TypeSpec:
    kind: str
    category: str
    mime: str
    description: str
    extensions: tuple[str, ...]


TYPE_SPECS: dict[str, TypeSpec] = {
    # Images
    "jpeg": TypeSpec("jpeg", "image", "image/jpeg", "JPEG image", (".jpg", ".jpeg", ".jpe", ".jfif", ".jpeg2000")),
    "png": TypeSpec("png", "image", "image/png", "PNG image", (".png", ".apng")),
    "gif": TypeSpec("gif", "image", "image/gif", "GIF image", (".gif",)),
    "bmp": TypeSpec("bmp", "image", "image/bmp", "Bitmap image", (".bmp", ".dib")),
    "tiff": TypeSpec("tiff", "image", "image/tiff", "TIFF image", (".tif", ".tiff")),
    "webp": TypeSpec("webp", "image", "image/webp", "WebP image", (".webp",)),
    "heic": TypeSpec("heic", "image", "image/heic", "HEIC/HEIF image", (".heic", ".heif", ".hif")),
    "avif": TypeSpec("avif", "image", "image/avif", "AVIF image", (".avif",)),
    "ico": TypeSpec("ico", "image", "image/x-icon", "Icon image", (".ico",)),
    "svg": TypeSpec("svg", "image", "image/svg+xml", "SVG vector image", (".svg",)),
    "psd": TypeSpec("psd", "image", "image/vnd.adobe.photoshop", "Adobe Photoshop document", (".psd", ".psb")),
    # Documents
    "pdf": TypeSpec("pdf", "document", "application/pdf", "PDF document", (".pdf",)),
    "docx": TypeSpec(
        "docx", "document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "Word document (OOXML)", (".docx", ".docm", ".dotx"),
    ),
    "pptx": TypeSpec(
        "pptx", "document", "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "PowerPoint presentation (OOXML)", (".pptx", ".pptm", ".ppsx"),
    ),
    "odt": TypeSpec(
        "odt", "document", "application/vnd.oasis.opendocument.text", "OpenDocument text", (".odt",)
    ),
    "odp": TypeSpec(
        "odp", "document", "application/vnd.oasis.opendocument.presentation",
        "OpenDocument presentation", (".odp",),
    ),
    "epub": TypeSpec("epub", "document", "application/epub+zip", "EPUB ebook", (".epub",)),
    "rtf": TypeSpec("rtf", "document", "application/rtf", "Rich Text Format document", (".rtf",)),
    "txt": TypeSpec("txt", "document", "text/plain", "Plain text document", (".txt", ".text", ".log", ".nfo")),
    "markdown": TypeSpec("markdown", "document", "text/markdown", "Markdown document", (".md", ".markdown", ".mdown")),
    "doc": TypeSpec("doc", "document", "application/msword", "Legacy Word document", (".doc", ".dot")),
    "ppt": TypeSpec("ppt", "document", "application/vnd.ms-powerpoint", "Legacy PowerPoint presentation", (".ppt", ".pps")),
    # Spreadsheets
    "xlsx": TypeSpec(
        "xlsx", "spreadsheet", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "Excel workbook (OOXML)", (".xlsx", ".xlsm", ".xltx", ".xltm"),
    ),
    "xls": TypeSpec("xls", "spreadsheet", "application/vnd.ms-excel", "Legacy Excel workbook", (".xls", ".xlt")),
    "ods": TypeSpec(
        "ods", "spreadsheet", "application/vnd.oasis.opendocument.spreadsheet",
        "OpenDocument spreadsheet", (".ods",),
    ),
    "csv": TypeSpec("csv", "spreadsheet", "text/csv", "Comma-separated values", (".csv",)),
    "tsv": TypeSpec("tsv", "spreadsheet", "text/tab-separated-values", "Tab-separated values", (".tsv", ".tab")),
    # Audio
    "mp3": TypeSpec("mp3", "audio", "audio/mpeg", "MP3 audio", (".mp3", ".mp2", ".mpga")),
    "wav": TypeSpec("wav", "audio", "audio/wav", "WAVE audio", (".wav", ".wave")),
    "flac": TypeSpec("flac", "audio", "audio/flac", "FLAC lossless audio", (".flac",)),
    "ogg": TypeSpec("ogg", "audio", "audio/ogg", "Ogg audio", (".ogg", ".oga", ".opus")),
    "m4a": TypeSpec("m4a", "audio", "audio/mp4", "MPEG-4 audio", (".m4a", ".m4b", ".aac")),
    "aiff": TypeSpec("aiff", "audio", "audio/aiff", "AIFF audio", (".aif", ".aiff")),
    "midi": TypeSpec("midi", "audio", "audio/midi", "MIDI sequence", (".mid", ".midi")),
    # Video
    "mp4": TypeSpec("mp4", "video", "video/mp4", "MPEG-4 video", (".mp4", ".m4v")),
    "mkv": TypeSpec("mkv", "video", "video/x-matroska", "Matroska/WebM video", (".mkv", ".mka", ".webm")),
    "mov": TypeSpec("mov", "video", "video/quicktime", "QuickTime movie", (".mov", ".qt")),
    "avi": TypeSpec("avi", "video", "video/x-msvideo", "AVI video", (".avi",)),
    "flv": TypeSpec("flv", "video", "video/x-flv", "Flash video", (".flv",)),
    "wmv": TypeSpec("wmv", "video", "video/x-ms-wmv", "Windows Media video", (".wmv", ".asf")),
    "mpeg": TypeSpec("mpeg", "video", "video/mpeg", "MPEG video", (".mpg", ".mpeg", ".mpe")),
    "ts": TypeSpec("ts", "video", "video/mp2t", "MPEG transport stream", (".ts", ".mts", ".m2ts")),
    # Archives
    "zip": TypeSpec("zip", "archive", "application/zip", "ZIP archive", (".zip",)),
    "tar": TypeSpec("tar", "archive", "application/x-tar", "TAR archive", (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")),
    "gz": TypeSpec("gz", "archive", "application/gzip", "Gzip compressed stream", (".gz", ".tgz", ".z")),
    "bz2": TypeSpec("bz2", "archive", "application/x-bzip2", "Bzip2 compressed stream", (".bz2", ".tbz2")),
    "xz": TypeSpec("xz", "archive", "application/x-xz", "XZ compressed stream", (".xz", ".txz")),
    "zstd": TypeSpec("zstd", "archive", "application/zstd", "Zstandard compressed stream", (".zst", ".zstd")),
    "rar": TypeSpec("rar", "archive", "application/vnd.rar", "RAR archive", (".rar",)),
    "7z": TypeSpec("7z", "archive", "application/x-7z-compressed", "7-Zip archive", (".7z",)),
    "jar": TypeSpec("jar", "archive", "application/java-archive", "Java archive", (".jar", ".war", ".ear")),
    "apk": TypeSpec("apk", "archive", "application/vnd.android.package-archive", "Android package", (".apk", ".aab")),
    "iso": TypeSpec("iso", "archive", "application/x-iso9660-image", "Optical disc image", (".iso", ".img")),
    # Web
    "html": TypeSpec("html", "web", "text/html", "HTML document", (".html", ".htm", ".xhtml", ".shtml")),
    # Databases / structured data
    "sqlite": TypeSpec("sqlite", "database", "application/vnd.sqlite3", "SQLite database", (".sqlite", ".sqlite3", ".db", ".db3", ".s3db")),
    "json": TypeSpec("json", "database", "application/json", "JSON data", (".json", ".geojson", ".jsonl", ".ndjson", ".webmanifest")),
    "xml": TypeSpec("xml", "database", "application/xml", "XML data", (".xml", ".xsd", ".xsl", ".xslt", ".rss", ".atom", ".plist")),
    # Unknown/catch-all
    "unknown": TypeSpec("unknown", "unknown", "application/octet-stream", "Unknown binary data", ()),
}

# Aliases map convenient names to canonical kinds.
KIND_ALIASES = {
    "jpg": "jpeg",
    "tif": "tiff",
    "text": "txt",
    "sqlite3": "sqlite",
    "db": "sqlite",
    "htm": "html",
    "xhtml": "html",
    "md": "markdown",
    "mpga": "mp3",
    "webm": "mkv",
    "mka": "mkv",
    "tgz": "tar",
    "tbz2": "tar",
    "txz": "tar",
}

EXTENSION_FALLBACK: dict[str, str] = {}
for _kind, _spec in TYPE_SPECS.items():
    for _ext in _spec.extensions:
        EXTENSION_FALLBACK.setdefault(_ext, _kind)

# A few extension-specific hints where a container signature is shared.
CONTAINER_EXTENSION_HINTS = {
    ".docx": "docx", ".docm": "docx", ".dotx": "docx",
    ".pptx": "pptx", ".pptm": "pptx", ".ppsx": "pptx",
    ".xlsx": "xlsx", ".xlsm": "xlsx", ".xltx": "xlsx", ".xltm": "xlsx",
    ".odt": "odt", ".ods": "ods", ".odp": "odp", ".epub": "epub",
    ".jar": "jar", ".war": "jar", ".ear": "jar", ".apk": "apk", ".aab": "apk",
    ".mp4": "mp4", ".m4v": "mp4", ".m4a": "m4a", ".m4b": "m4a", ".aac": "m4a",
    ".mov": "mov", ".qt": "mov", ".heic": "heic", ".heif": "heic", ".avif": "avif",
}

TEXT_EXTENSIONS = {".txt", ".text", ".log", ".nfo", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".xml", ".html", ".htm", ".xhtml", ".svg", ".ini", ".cfg", ".conf", ".yaml", ".yml", ".toml", ".rst", ".sql", ".py", ".js", ".ts", ".css"}

# Common compound suffixes checked before the final suffix.
COMPOUND_SUFFIXES = (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")


def _extension_of(path: Path) -> str:
    name = path.name.lower()
    for suffix in COMPOUND_SUFFIXES:
        if name.endswith(suffix):
            return suffix
    return Path(name).suffix


def _result(
    kind: str,
    *,
    signature: str | None,
    signature_hex: str | None = None,
    confidence: float = 0.95,
    detected_by: str = "signature",
    notes: list[str] | None = None,
    ext: str = "",
    expected_extensions: list[str] | None = None,
) -> FileTypeInfo:
    spec = TYPE_SPECS.get(kind, TYPE_SPECS["unknown"])
    expected = list(expected_extensions) if expected_extensions is not None else list(spec.extensions)
    extension_matches: bool | None = None
    if ext and expected:
        extension_matches = ext in expected
    return FileTypeInfo(
        kind=spec.kind,
        category=spec.category,
        mime_type=spec.mime,
        description=spec.description,
        signature=signature,
        signature_hex=signature_hex,
        confidence=confidence,
        extension_matches=extension_matches,
        expected_extensions=expected,
        detected_by=detected_by,
        notes=notes or [],
    )


def _zip_kind(path: Path, ext: str) -> tuple[str, str, float]:
    """Inspect a ZIP central directory to distinguish OOXML/ODF/APK/EPUB."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist()[:2000])
            names_lower = {n.lower() for n in names}
            if "word/document.xml" in names_lower:
                return "docx", "ZIP container containing word/document.xml", 0.99
            if "xl/workbook.xml" in names_lower:
                return "xlsx", "ZIP container containing xl/workbook.xml", 0.99
            if "ppt/presentation.xml" in names_lower:
                return "pptx", "ZIP container containing ppt/presentation.xml", 0.99
            if "androidmanifest.xml" in names_lower:
                return "apk", "ZIP container containing AndroidManifest.xml", 0.97
            if "meta-inf/manifest.mf" in names_lower and ext in {".jar", ".war", ".ear"}:
                return "jar", "ZIP container with Java manifest", 0.95
            if "mimetype" in names:
                try:
                    mimetype = archive.read("mimetype")[:200].decode("ascii", errors="ignore").strip().lower()
                except (KeyError, OSError):
                    mimetype = ""
                odf_map = {
                    "application/vnd.oasis.opendocument.text": "odt",
                    "application/vnd.oasis.opendocument.spreadsheet": "ods",
                    "application/vnd.oasis.opendocument.presentation": "odp",
                    "application/epub+zip": "epub",
                }
                if mimetype in odf_map:
                    return odf_map[mimetype], f"ZIP container mimetype: {mimetype}", 0.99
            if ext in CONTAINER_EXTENSION_HINTS:
                hinted = CONTAINER_EXTENSION_HINTS[ext]
                if hinted in {"docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "apk", "jar"}:
                    return hinted, f"ZIP container with {ext} extension", 0.8
    except (zipfile.BadZipFile, OSError, RuntimeError):
        pass
    if ext in CONTAINER_EXTENSION_HINTS:
        hinted = CONTAINER_EXTENSION_HINTS[ext]
        if hinted in {"docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "apk", "jar"}:
            return hinted, f"ZIP container with {ext} extension (content not inspectable without a path)", 0.75
    if ext == ".epub":
        return "epub", "ZIP container with .epub extension", 0.75
    return "zip", "ZIP local-file signature", 0.98


def _iso_bmff_kind(header: bytes, ext: str) -> tuple[str, str, float]:
    brand = header[8:12].decode("ascii", errors="ignore").lower()
    if brand in {"heic", "heix", "hevc", "hevx", "mif1", "msf1"} or ext in {".heic", ".heif"}:
        return "heic", f"ISO-BMFF ftyp brand {brand or 'unknown'}", 0.96
    if brand in {"avif", "avis"} or ext == ".avif":
        return "avif", f"ISO-BMFF ftyp brand {brand or 'unknown'}", 0.96
    if brand in {"qt  "} or ext in {".mov", ".qt"}:
        return "mov", f"QuickTime ftyp brand {brand or 'unknown'}", 0.95
    if brand in {"m4a ", "m4b ", "m4p "} or ext in {".m4a", ".m4b", ".aac"}:
        return "m4a", f"ISO-BMFF audio brand {brand or 'unknown'}", 0.94
    return "mp4", f"ISO-BMFF ftyp brand {brand or 'unknown'}", 0.94


def _text_kind(path: Path, data: bytes, ext: str) -> tuple[str, str, float, str | None]:
    """Classify text-like content using content + extension hints."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("utf-16")
        except UnicodeDecodeError:
            return "unknown", "Unrecognised binary signature", 0.0, None
    if not text:
        return "txt", "Empty file treated as plain text", 0.4, "Empty file"
    sample = text.lstrip()[:4096].lower()
    ext_kind = EXTENSION_FALLBACK.get(ext) or CONTAINER_EXTENSION_HINTS.get(ext)
    # Markup first.
    if re.match(r"^(?:<\?xml[^>]*>\s*)?(?:<!--.*?-->\s*)*(?:<!doctype\s+html|<html\b)", sample, re.DOTALL):
        return "html", "HTML document markup", 0.92, "Text signature: HTML"
    if re.search(r"<(?:head|body|meta|title|div|script|table)\b", sample) and ext in {".html", ".htm", ".xhtml"}:
        return "html", "HTML-like tags with web extension", 0.9, "Text signature: HTML"
    if sample.startswith("<?xml") or (sample.startswith("<") and ext in {".xml", ".xsd", ".xsl", ".xslt", ".rss", ".atom", ".plist", ".svg"}):
        if ext == ".svg" or (sample.startswith("<svg") or "<svg " in sample[:500]):
            return "svg", "SVG XML markup", 0.93, "Text signature: SVG"
        return "xml", "XML markup", 0.9, "Text signature: XML"
    # JSON.
    if ext in {".json", ".jsonl", ".ndjson", ".geojson", ".webmanifest"} or sample[:1] in {"{", "["}:
        if ext in {".jsonl", ".ndjson"}:
            return "json", "JSON Lines (extension)", 0.85, "Text signature: JSON Lines"
        candidate = text.strip()
        if candidate[:1] in "{[":
            try:
                json.loads(candidate[:200_000] if len(candidate) <= 200_000 else candidate)
                return "json", "Valid JSON document", 0.93, "Text signature: JSON"
            except (json.JSONDecodeError, RecursionError):
                if ext in {".json", ".geojson", ".webmanifest"}:
                    return "json", "JSON extension (content not fully validated)", 0.6, "Malformed JSON suspected"
        if ext == ".json":
            return "json", "JSON extension", 0.6, "Content is not a complete JSON document in sample"
    # Delimited text and plain text.
    if ext in {".csv"}:
        return "csv", "CSV extension", 0.85, "Text signature: delimited text"
    if ext in {".tsv", ".tab"}:
        return "tsv", "TSV extension", 0.85, "Text signature: delimited text"
    if ext == ".md" or ext == ".markdown":
        return "markdown", "Markdown extension", 0.9, "Text signature: Markdown"
    if ext == ".svg":
        return "svg", "SVG extension", 0.8, "Text signature: SVG"
    if ext in {".html", ".htm", ".xhtml"}:
        return "html", "HTML extension", 0.85, "Text signature: HTML"
    if ext == ".xml":
        return "xml", "XML extension", 0.8, "Text signature: XML"
    if ext == ".json":
        return "json", "JSON extension", 0.7, "Text signature: JSON"
    if ext == ".rtf" or sample.startswith("{\\rtf"):
        return "rtf", "RTF document markup", 0.92, "Text signature: RTF"
    if ext in {".txt", ".text", ".log", ".nfo", ".rst", ".ini", ".cfg", ".conf", ".yaml", ".yml", ".toml", ".sql", ".py", ".js", ".ts", ".css"}:
        kind = ext_kind if ext_kind and TYPE_SPECS[ext_kind].category != "spreadsheet" else "txt"
        if kind in {"unknown", "csv", "tsv", "json", "xml", "html", "markdown", "svg"}:
            kind = "txt"
        return kind, TYPE_SPECS[kind].description + " (extension)", 0.8, "Text signature: plain text"
    return "txt", "Printable UTF-8/UTF-16 text", 0.65, "Text signature: generic text"


def detect_bytes(
    data: bytes,
    filename: str = "",
    *,
    ext: str | None = None,
    source_path: str | Path | None = None,
) -> FileTypeInfo:
    """Detect a type from a prefix buffer plus filename.

    ``source_path`` lets container inspection (ZIP/OOXML) open the real file;
    without it, only the byte prefix and extension are available.
    """
    path = Path(source_path) if source_path is not None else (Path(filename) if filename else Path(""))
    ext = (ext if ext is not None else _extension_of(path)).lower()
    head = data[:8192] or b""
    signature_hex = head[:16].hex()

    # --- Strong binary signatures ---------------------------------------
    if head.startswith(b"%PDF-"):
        return _result("pdf", signature="PDF document", signature_hex=signature_hex, ext=ext)
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return _result("png", signature="PNG image", signature_hex=signature_hex, ext=ext)
    if head[:3] == b"\xff\xd8\xff":
        return _result("jpeg", signature="JPEG image (SOI marker)", signature_hex=signature_hex, ext=ext)
    if head[:6] in {b"GIF87a", b"GIF89a"}:
        return _result("gif", signature="GIF image", signature_hex=signature_hex, ext=ext)
    if head[:2] == b"BM":
        return _result("bmp", signature="Windows bitmap", signature_hex=signature_hex, ext=ext)
    if head[:4] in {b"II*\x00", b"MM\x00*"}:
        return _result("tiff", signature="TIFF image", signature_hex=signature_hex, ext=ext)
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return _result("webp", signature="RIFF/WEBP image", signature_hex=signature_hex, ext=ext)
    if head[:4] in {b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"} and ext == ".ico":
        return _result("ico", signature="ICO icon image", signature_hex=signature_hex, ext=ext)
    if head[:4] == b"8BPS":
        return _result("psd", signature="Adobe Photoshop document", signature_hex=signature_hex, ext=ext)
    if len(head) >= 12 and head[4:8] == b"ftyp":
        kind, note, conf = _iso_bmff_kind(head, ext)
        # ISO-BMFF is used for images, audio and video; expected types follow extension.
        expected = list(TYPE_SPECS[kind].extensions)
        if ext in {".heic", ".heif", ".hif"} and kind != "heic":
            kind, expected = "heic", list(TYPE_SPECS["heic"].extensions)
        return _result(kind, signature=note, signature_hex=signature_hex, confidence=conf, ext=ext, expected_extensions=expected)

    # --- Containers and archives ---------------------------------------
    if head[:4] in {b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"}:
        kind, note, conf = _zip_kind(path, ext)
        return _result(kind, signature=note, signature_hex=signature_hex, confidence=conf, ext=ext)
    if head[:4] == b"Rar!\x1a\x07":
        return _result("rar", signature="RAR archive", signature_hex=signature_hex, ext=ext)
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return _result("7z", signature="7-Zip archive", signature_hex=signature_hex, ext=ext)
    if head[:2] == b"\x1f\x8b":
        # A compressed TAR stream keeps its tar extension.
        if ext in {".tar.gz", ".tgz"}:
            return _result("tar", signature="Gzip-compressed TAR archive", signature_hex=signature_hex, ext=ext)
        return _result("gz", signature="Gzip compressed stream", signature_hex=signature_hex, ext=ext)
    if head[:3] == b"BZh":
        if ext in {".tar.bz2", ".tbz2"}:
            return _result("tar", signature="Bzip2-compressed TAR archive", signature_hex=signature_hex, ext=ext)
        return _result("bz2", signature="Bzip2 compressed stream", signature_hex=signature_hex, ext=ext)
    if head[:6] == b"\xfd7zXZ\x00":
        if ext in {".tar.xz", ".txz"}:
            return _result("tar", signature="XZ-compressed TAR archive", signature_hex=signature_hex, ext=ext)
        return _result("xz", signature="XZ compressed stream", signature_hex=signature_hex, ext=ext)
    if head[:4] == b"\x28\xb5\x2f\xfd":
        return _result("zstd", signature="Zstandard compressed stream", signature_hex=signature_hex, ext=ext)
    if len(head) >= 265 and head[257:262] == b"ustar":
        return _result("tar", signature="POSIX TAR archive (ustar)", signature_hex=signature_hex, ext=ext)
    if head[:4] == b"MSCF":
        return _result("unknown", signature="Microsoft Cabinet (CAB) - extraction not supported", signature_hex=signature_hex, confidence=0.8, ext=ext)
    # ISO9660 signature at byte 32769; extension fallback below handles .iso.
    # --- OLE compound documents ----------------------------------------
    if head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        if ext in {".xls", ".xlt", ".xlsm"}:
            return _result("xls", signature="OLE compound file (Excel hints)", signature_hex=signature_hex, confidence=0.85, ext=ext)
        if ext in {".ppt", ".pps"}:
            return _result("ppt", signature="OLE compound file (PowerPoint hints)", signature_hex=signature_hex, confidence=0.85, ext=ext)
        if ext in {".doc", ".dot"}:
            return _result("doc", signature="OLE compound file (Word hints)", signature_hex=signature_hex, confidence=0.85, ext=ext)
        return _result("unknown", signature="OLE compound document", signature_hex=signature_hex, confidence=0.8, ext=ext,
                       notes=["Legacy OLE format; extension could not identify a supported parser."])

    # --- Databases and structured data ---------------------------------
    if head[:16] == b"SQLite format 3\x00":
        return _result("sqlite", signature="SQLite 3 database", signature_hex=signature_hex, ext=ext)

    # --- Audio ----------------------------------------------------------
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return _result("wav", signature="RIFF/WAVE audio", signature_hex=signature_hex, ext=ext)
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return _result("avi", signature="RIFF/AVI video", signature_hex=signature_hex, ext=ext)
    if head[:4] == b"fLaC":
        return _result("flac", signature="FLAC audio", signature_hex=signature_hex, ext=ext)
    if head[:4] == b"OggS":
        return _result("ogg", signature="Ogg container", signature_hex=signature_hex, ext=ext)
    if head[:4] == b"FORM" and head[8:12] in {b"AIFF", b"AIFC"}:
        return _result("aiff", signature="AIFF audio", signature_hex=signature_hex, ext=ext)
    if head[:4] == b"MThd":
        return _result("midi", signature="Standard MIDI file", signature_hex=signature_hex, ext=ext)
    if head[:3] == b"ID3":
        return _result("mp3", signature="MP3 audio (ID3 tag)", signature_hex=signature_hex, ext=ext)
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        # MPEG audio frame sync; distinguish from ADTS AAC when extension says so.
        if ext == ".aac":
            return _result("m4a", signature="AAC/MPEG audio frame sync", signature_hex=signature_hex, confidence=0.85, ext=ext)
        return _result("mp3", signature="MPEG audio frame sync", signature_hex=signature_hex, confidence=0.85, ext=ext)

    # --- Video ----------------------------------------------------------
    if head[:4] == b"\x1a\x45\xdf\xa3":
        kind = "mkv"
        return _result(kind, signature="EBML/Matroska container", signature_hex=signature_hex, ext=ext)
    if head[:3] == b"FLV":
        return _result("flv", signature="Flash Video", signature_hex=signature_hex, ext=ext)
    if head[:16] == bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c"):
        return _result("wmv", signature="ASF/Windows Media container", signature_hex=signature_hex, ext=ext)
    if len(head) >= 4 and head[0] == 0 and head[1] == 0 and head[2] == 1 and head[3] in {0xBA, 0xB3}:
        return _result("mpeg", signature="MPEG program stream", signature_hex=signature_hex, ext=ext)
    if len(head) >= 189 and head[0] == 0x47 and head[188] == 0x47:
        return _result("ts", signature="MPEG transport stream sync", signature_hex=signature_hex, ext=ext)

    # --- Text-based formats --------------------------------------------
    text_info = _text_kind(path, head, ext)
    if text_info[0] != "unknown":
        kind, desc, conf, sig = text_info
        expected = list(TYPE_SPECS[kind].extensions)
        if kind == "txt" and ext and ext not in expected:
            # An unrecognised extension with plain text content: note the mismatch.
            expected = [ext]
        return _result(kind, signature=sig, signature_hex=signature_hex, confidence=conf,
                       detected_by="text_analysis", ext=ext, expected_extensions=expected,
                       notes=[desc] if conf < 0.85 else [])

    # --- Extension-only fallback ---------------------------------------
    hint = EXTENSION_FALLBACK.get(ext) or CONTAINER_EXTENSION_HINTS.get(ext)
    if hint:
        return _result(hint, signature=None, signature_hex=signature_hex, confidence=0.45,
                       detected_by="extension", ext=ext,
                       notes=["No recognised signature; type inferred from extension."])
    return _result("unknown", signature=None, signature_hex=signature_hex, confidence=0.1,
                   detected_by="none", ext=ext, expected_extensions=[],
                   notes=["Unrecognised binary signature and extension."])


def detect_file(path: str | Path, *, prefix_limit: int = 8192) -> FileTypeInfo:
    """Detect a file's type by reading a bounded prefix. Never executes it."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {p}")
    if not p.is_file():
        raise IsADirectoryError(f"Not a regular file: {p}")
    try:
        data = read_limited(p, prefix_limit)
    except OSError as exc:
        raise OSError(f"Unable to read {p}: {exc}") from exc
    info = detect_bytes(data, p.name, source_path=p)
    # ISO9660 signature is at offset 32769, beyond the default prefix.
    if info.kind == "unknown" and _extension_of(p) == ".iso":
        try:
            with p.open("rb") as handle:
                handle.seek(32769)
                if handle.read(5) == b"CD001":
                    info = _result("iso", signature="ISO 9660 filesystem", ext=".iso")
        except OSError:
            pass
    if info.extension_matches is None and info.expected_extensions:
        ext = _extension_of(p)
        if ext:
            info.extension_matches = ext in info.expected_extensions
    return info


def is_supported(info: FileTypeInfo) -> bool:
    return info.kind != "unknown" or info.category != "unknown"


def describe_detection(info: FileTypeInfo) -> str:
    if info.extension_matches is False:
        return f"{info.description} (signature) — extension mismatch"
    if info.extension_matches is True:
        return f"{info.description} (signature + extension agree)"
    return info.description


def canonical_kind(kind: str) -> str:
    return KIND_ALIASES.get(kind.lower(), kind.lower())


def category_for_kind(kind: str) -> str:
    canonical = canonical_kind(kind)
    spec = TYPE_SPECS.get(canonical)
    return spec.category if spec else "unknown"


def extension_of(path: str | Path) -> str:
    return _extension_of(Path(path))

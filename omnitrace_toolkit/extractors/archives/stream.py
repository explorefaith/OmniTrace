"""Single-stream compressed files (gzip, bzip2, xz, zstd) inspection."""

from __future__ import annotations

import bz2
import datetime as dt
import gzip
import lzma
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import human_size
from omnitrace_toolkit.extractors.archives.common import archive_limits
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult


def _stream_info(kind: str, path: Path, limits: dict[str, Any]) -> dict[str, Any]:
    compressed_size = path.stat().st_size
    max_bytes = limits["max_total_uncompressed_bytes"]
    name = path.name
    mtime: float | None = None
    uncompressed = 0
    truncated = False
    stream: Any
    if kind == "gz":
        handle = gzip.open(path, "rb")
        try:
            # GzipFile exposes original filename/mtime via header parse on read.
            if hasattr(handle, "_read_gzip_header"):
                pass
        except Exception:  # noqa: BLE001
            pass
        stream = handle
        # Read original header metadata from raw bytes.
        try:
            with path.open("rb") as raw:
                magic = raw.read(10)
            if len(magic) >= 10 and magic[:2] == b"\x1f\x8b":
                flags = magic[3]
                mtime = int.from_bytes(magic[4:8], "little")
                if flags & 0x08:  # FNAME
                    with path.open("rb") as raw:
                        raw.read(10)
                        if flags & 0x04:  # FEXTRA
                            extra_len = int.from_bytes(raw.read(2), "little")
                            raw.read(extra_len)
                        raw_name = bytearray()
                        while len(raw_name) < 1024:
                            byte = raw.read(1)
                            if not byte or byte == b"\x00":
                                break
                            raw_name.extend(byte)
                        if raw_name:
                            name = raw_name.decode("latin-1", errors="replace")
        except OSError:
            pass
    elif kind == "bz2":
        stream = bz2.open(path, "rb")
    elif kind == "xz":
        stream = lzma.open(path, "rb")
    elif kind == "zstd":
        try:
            import zstandard  # type: ignore
        except ImportError as exc:
            raise DependencyUnavailable("zstandard", "Zstandard stream inspection") from exc
        stream = zstandard.ZstdDecompressor().stream_reader(path.open("rb"))
    else:
        raise ValueError(f"Unsupported compressed stream kind: {kind}")

    try:
        with stream:
            while True:
                chunk = stream.read(262144)
                if not chunk:
                    break
                uncompressed += len(chunk)
                if uncompressed > max_bytes:
                    truncated = True
                    uncompressed = max_bytes
                    break
    except (OSError, EOFError, lzma.LZMAError) as exc:
        raise RuntimeError(f"Unable to decompress {kind} stream for size measurement: {type(exc).__name__}: {exc}") from exc
    ratio = round(uncompressed / compressed_size, 2) if compressed_size else None
    return {
        "name": name,
        "size": uncompressed,
        "compressed_size": compressed_size,
        "compression_ratio": ratio,
        "modified": dt.datetime.fromtimestamp(mtime, tz=dt.timezone.utc).isoformat() if mtime else None,
        "truncated": truncated,
    }


class CompressedStreamExtractor(BaseExtractor):
    name = "compressed_stream"
    display_name = "Compressed Stream"
    category = "archive"
    provenance = "embedded"
    description = "Single-member gzip/bzip2/xz/zstd stream inspection with bounded decompressed-size measurement."
    steps = ("archive", "stream", "metadata", "listing")

    def availability(self) -> tuple[bool, str]:
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        kind = context.file_type.kind
        limits = archive_limits(context.options)
        info = _stream_info(kind, context.path, limits)
        ratio = info.get("compression_ratio")
        suspicious = False
        findings: list[str] = []
        if info.get("truncated"):
            suspicious = True
            findings.append(
                f"Decompressed stream exceeded the configured limit ({human_size(limits['max_total_uncompressed_bytes'])}); size is a lower bound."
            )
        if isinstance(ratio, (int, float)) and ratio > limits["max_compression_ratio"] and info["size"] > 10 * 1024 * 1024:
            suspicious = True
            findings.append(f"High compression ratio ({ratio}:1) may indicate a compression bomb.")
        entry = {
            "path": info["name"],
            "normalized_path": Path(info["name"]).name,
            "path_issues": ["absolute path"] if info["name"].startswith(("/", "\\")) else [],
            "is_dir": False,
            "size": info["size"],
            "compressed_size": info["compressed_size"],
            "compression_ratio": ratio,
            "encrypted": False,
            "is_symlink": False,
            "modified": info.get("modified"),
            "modified_note": "Gzip header mtime (if present) is a Unix timestamp; other streams have no embedded timestamp.",
            "nested_archive": None,
        }
        summary = {
            "entry_count": 1,
            "file_count": 1,
            "directory_count": 0,
            "total_uncompressed_bytes": info["size"],
            "total_uncompressed_human": human_size(info["size"]),
            "total_compressed_bytes": info["compressed_size"],
            "total_compressed_human": human_size(info["compressed_size"]),
            "overall_compression_ratio": ratio,
            "findings": findings,
            "suspicious": suspicious,
            "nested_archives": [],
            "unsafe_paths": [],
        }
        result.data = {
            "format": kind,
            "entries": [entry],
            "summary": summary,
            "measurement_truncated": bool(info.get("truncated")),
            "limits": limits,
            "note": "Single-stream compressed files have no member listing; one logical entry is reported. No extraction is performed here.",
        }
        result.metadata = {
            "archive_format": kind.upper(),
            "file_count": 1,
            "logical_entry_name": info["name"],
            "total_uncompressed_bytes": info["size"],
            "total_compressed_bytes": info["compressed_size"],
            "suspicious_archive": suspicious,
        }
        if info.get("truncated"):
            result.warn(findings[0])
        if suspicious and isinstance(ratio, (int, float)) and ratio > limits["max_compression_ratio"]:
            result.warn(findings[-1])
        return result

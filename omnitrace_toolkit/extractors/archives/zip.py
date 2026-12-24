"""ZIP archive inspection (stdlib zipfile, no extraction by default)."""

from __future__ import annotations

import datetime as dt
import stat
import zipfile
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import timestamp_to_iso
from omnitrace_toolkit.extractors.archives.common import analyze_entries, analyze_entry_path, archive_limits, build_tree, detect_nested_archive, render_tree
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult

COMPRESSION_NAMES = {zipfile.ZIP_STORED: "stored", zipfile.ZIP_DEFLATED: "deflated", zipfile.ZIP_BZIP2: "bzip2", zipfile.ZIP_LZMA: "lzma"}


def _zip_time(info: zipfile.ZipInfo) -> str | None:
    try:
        value = dt.datetime(*info.date_time, tzinfo=dt.timezone.utc)
        return value.isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


class ZipExtractor(BaseExtractor):
    name = "zip"
    display_name = "ZIP Archive Explorer"
    category = "archive"
    provenance = "embedded"
    description = "ZIP listing, folder tree, compression stats, nested archives, path-safety and bomb indicators."
    steps = ("zip", "archive", "metadata", "listing", "tree")

    def availability(self) -> tuple[bool, str]:
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        limits = archive_limits(context.options)
        try:
            archive = zipfile.ZipFile(context.path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise RuntimeError(f"Invalid or unreadable ZIP archive: {exc}") from exc
        with archive:
            infos = archive.infolist()
            listing_cap = max(limits["max_entries"], 1)
            listed = infos[:listing_cap]
            truncated = len(infos) > listing_cap
            entries: list[dict[str, Any]] = []
            for info in listed:
                path_info = analyze_entry_path(info.filename)
                mode = (info.external_attr >> 16) & 0xFFFF
                is_dir = info.is_dir() or bool(info.filename.endswith("/"))
                encrypted = bool(info.flag_bits & 0x1)
                ratio = round(info.file_size / info.compress_size, 2) if info.compress_size > 0 else (None if info.file_size == 0 else float("inf"))
                entries.append(
                    {
                        "path": info.filename,
                        "normalized_path": path_info["normalized"],
                        "path_issues": path_info["issues"],
                        "is_dir": is_dir,
                        "size": info.file_size,
                        "compressed_size": info.compress_size,
                        "compression_ratio": ratio if ratio != float("inf") else "infinite",
                        "compression_method": COMPRESSION_NAMES.get(info.compress_type, f"method-{info.compress_type}"),
                        "encrypted": encrypted,
                        "is_symlink": stat.S_ISLNK(mode),
                        "is_hardlink": False,
                        "is_special": stat.S_ISCHR(mode) or stat.S_ISBLK(mode) or stat.S_ISFIFO(mode),
                        "modified": _zip_time(info),
                        "modified_note": "ZIP DOS timestamp in local time without timezone.",
                        "crc32": f"{info.CRC:08x}",
                        "create_system": info.create_system,
                        "flag_bits": info.flag_bits,
                        "nested_archive": None if is_dir else detect_nested_archive(info.filename),
                    }
                )
            summary = analyze_entries(entries, limits)
            if truncated:
                summary["entry_count"] = len(infos)
                summary["suspicious"] = True
                summary["findings"].append(
                    f"Only the first {listing_cap} of {len(infos)} entries were listed (archive_max_entries limit)."
                )
                result.warn(f"Archive contains {len(infos)} entries; listing capped at {listing_cap}.")
            tree = build_tree(entries)
            tree_text = render_tree(tree)
            comment = ""
            try:
                raw_comment = archive.comment or b""
                comment = raw_comment.decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                comment = ""
            zip64 = len(infos) >= 65535 or any((e.get("size") or 0) >= 0xFFFFFFFF for e in entries)
            if any(e.get("encrypted") for e in entries):
                result.warn("Archive contains encrypted members; no password guessing or bypass is attempted.")
            for finding in summary["findings"]:
                if "High per-file" in finding:
                    result.warn(finding)
            data: dict[str, Any] = {
                "format": "zip",
                "archive_comment": comment,
                "zip64_indicators": zip64,
                "entry_count_total": len(infos),
                "listing_truncated": truncated,
                "entries": entries,
                "summary": summary,
                "tree": tree,
                "tree_text": tree_text,
                "limits": limits,
                "extraction_note": "Listing is read-only. Use the safe extraction action to materialise files.",
            }
        result.data = data
        result.text = tree_text
        result.metadata = {
            "archive_format": "ZIP",
            "file_count": summary["file_count"],
            "directory_count": summary["directory_count"],
            "total_uncompressed_bytes": summary["total_uncompressed_bytes"],
            "encrypted_members": len(summary["encrypted_members"]),
            "nested_archives": len(summary["nested_archives"]),
            "suspicious_archive": summary["suspicious"],
        }
        if comment.strip():
            result.metadata["comment"] = comment.strip()
        return result

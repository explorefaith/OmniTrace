"""RAR archive inspection using rarfile and a local unrar-compatible backend."""

from __future__ import annotations

import datetime as dt
import importlib.util
import shutil
from pathlib import Path
from typing import Any

from omnitrace_toolkit.extractors.archives.common import analyze_entries, analyze_entry_path, archive_limits, build_tree, detect_nested_archive, render_tree
from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult


def _rar_backend(options: dict[str, Any] | None = None) -> str | None:
    options = options or {}
    configured = str(options.get("unrar_cmd") or "").strip()
    if configured and Path(configured).expanduser().exists():
        return str(Path(configured).expanduser())
    for name in ("unrar", "unar", "bsdtar", "7z", "7zz"):
        binary = shutil.which(name)
        if binary:
            return binary
    return None


class RarExtractor(BaseExtractor):
    name = "rar"
    display_name = "RAR Archive Explorer"
    category = "archive"
    provenance = "embedded"
    description = "RAR listing, tree, encryption/symlink flags, nested archives and safety indicators."
    steps = ("rar", "archive", "metadata", "listing", "tree")

    def availability(self) -> tuple[bool, str]:
        if importlib.util.find_spec("rarfile") is None:
            return False, "RAR inspection requires the optional 'rarfile' Python package."
        backend = _rar_backend()
        if backend is None:
            return False, "RAR inspection requires an 'unrar', 'unar', 'bsdtar', '7z' or '7zz' executable on PATH."
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        if importlib.util.find_spec("rarfile") is None:
            raise DependencyUnavailable("rarfile", "RAR archive inspection")
        import rarfile  # type: ignore

        backend = _rar_backend(context.options)
        if backend is None:
            raise DependencyUnavailable("unrar", "RAR archive inspection")
        # rarfile picks the tool by executable name; explicit config should match.
        if str(context.option("unrar_cmd") or "").strip():
            rarfile.UNRAR_TOOL = str(context.option("unrar_cmd"))
        result = self._result(provenance="embedded")
        limits = archive_limits(context.options)
        try:
            archive = rarfile.RarFile(str(context.path))
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Invalid or unreadable RAR archive: {type(exc).__name__}: {exc}") from exc
        with archive:
            infos = archive.infolist()
            listed = infos[: limits["max_entries"]]
            truncated = len(infos) > len(listed)
            entries: list[dict[str, Any]] = []
            for info in listed:
                path_info = analyze_entry_path(info.filename)
                modified = None
                if getattr(info, "date_time", None):
                    try:
                        modified = dt.datetime(*info.date_time, tz=dt.timezone.utc).isoformat()
                    except (ValueError, TypeError, OverflowError):
                        modified = None
                encrypted = bool(info.needs_password())
                ratio = round(info.file_size / info.compress_size, 2) if info.compress_size else None
                is_dir = info.isdir()
                try:
                    is_symlink = bool(info.is_symlink())
                except Exception:  # noqa: BLE001
                    is_symlink = False
                entries.append(
                    {
                        "path": info.filename,
                        "normalized_path": path_info["normalized"],
                        "path_issues": path_info["issues"],
                        "is_dir": is_dir,
                        "size": info.file_size,
                        "compressed_size": info.compress_size,
                        "compression_ratio": ratio,
                        "encrypted": encrypted,
                        "is_symlink": is_symlink,
                        "is_hardlink": False,
                        "is_special": not is_dir and not is_symlink and not getattr(info, "is_file", lambda: True)(),
                        "modified": modified,
                        "modified_note": "RAR DOS timestamp in local time without timezone.",
                        "crc32": f"{getattr(info, 'CRC', 0):08x}",
                        "extract_version": getattr(info, "extract_version", None),
                        "host_os": getattr(info, "host_os", None),
                        "nested_archive": None if is_dir else detect_nested_archive(info.filename),
                    }
                )
            summary = analyze_entries(entries, limits)
            if truncated:
                summary["entry_count"] = len(infos)
                summary["suspicious"] = True
                summary["findings"].append(
                    f"Only the first {len(listed)} of {len(infos)} entries were listed (archive_max_entries limit)."
                )
                result.warn(f"Archive contains {len(infos)} entries; listing capped at {len(listed)}.")
            if any(e.get("encrypted") for e in entries):
                result.warn("Archive contains encrypted members; passwords are not guessed or bypassed.")
            tree = build_tree(entries)
            tree_text = render_tree(tree)
            data: dict[str, Any] = {
                "format": "rar",
                "entry_count_total": len(infos),
                "listing_truncated": truncated,
                "entries": entries,
                "summary": summary,
                "tree": tree,
                "tree_text": tree_text,
                "limits": limits,
                "rar_backend": backend,
                "extraction_note": "Listing is read-only. Safe extraction skips encrypted members and links.",
            }
        result.data = data
        result.text = tree_text
        result.metadata = {
            "archive_format": "RAR",
            "file_count": summary["file_count"],
            "directory_count": summary["directory_count"],
            "total_uncompressed_bytes": summary["total_uncompressed_bytes"],
            "encrypted_members": len(summary["encrypted_members"]),
            "nested_archives": len(summary["nested_archives"]),
            "suspicious_archive": summary["suspicious"],
        }
        return result

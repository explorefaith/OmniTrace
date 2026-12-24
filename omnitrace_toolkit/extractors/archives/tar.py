"""TAR archive inspection (plain, gzip, bzip2, xz) via stdlib tarfile."""

from __future__ import annotations

import datetime as dt
import tarfile
from typing import Any

from omnitrace_toolkit.extractors.archives.common import analyze_entries, analyze_entry_path, archive_limits, build_tree, detect_nested_archive, render_tree
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult


def _tar_compression(path: Any, head: bytes) -> str:
    if head[:2] == b"\x1f\x8b":
        return "gzip"
    if head[:3] == b"BZh":
        return "bzip2"
    if head[:6] == b"\xfd7zXZ\x00":
        return "xz"
    name = str(path).lower()
    if name.endswith((".tar.gz", ".tgz")):
        return "gzip"
    if name.endswith((".tar.bz2", ".tbz2")):
        return "bzip2"
    if name.endswith((".tar.xz", ".txz")):
        return "xz"
    return "none"


def _tar_time(member: tarfile.TarInfo) -> str | None:
    try:
        return dt.datetime.fromtimestamp(float(member.mtime), tz=dt.timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


class TarExtractor(BaseExtractor):
    name = "tar"
    display_name = "TAR Archive Explorer"
    category = "archive"
    provenance = "embedded"
    description = "TAR/TGZ/TBZ2/TXZ listing, tree, ownership/mode metadata, links, nested archives and safety checks."
    steps = ("tar", "archive", "metadata", "listing", "tree")

    def availability(self) -> tuple[bool, str]:
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        limits = archive_limits(context.options)
        try:
            with context.path.open("rb") as handle:
                head = handle.read(8)
        except OSError as exc:
            raise RuntimeError(f"Unable to read archive header: {exc}") from exc
        compression = _tar_compression(context.path, head)
        try:
            archive = tarfile.open(context.path, "r:*")
        except (tarfile.TarError, OSError) as exc:
            raise RuntimeError(f"Invalid or unreadable TAR archive: {exc}") from exc
        with archive:
            members = archive.getmembers()
            listed = members[: limits["max_entries"]]
            truncated = len(members) > len(listed)
            entries: list[dict[str, Any]] = []
            for member in listed:
                path_info = analyze_entry_path(member.name)
                is_special = not (member.isfile() or member.isdir() or member.issym() or member.islnk())
                entries.append(
                    {
                        "path": member.name,
                        "normalized_path": path_info["normalized"],
                        "path_issues": path_info["issues"],
                        "is_dir": member.isdir(),
                        "size": member.size if member.isfile() else 0,
                        "compressed_size": 0,
                        "compression_ratio": None,
                        "encrypted": False,
                        "is_symlink": member.issym(),
                        "is_hardlink": member.islnk(),
                        "is_special": is_special,
                        "link_target": member.linkname or None,
                        "modified": _tar_time(member),
                        "mode": oct(member.mode & 0o7777),
                        "uid": member.uid,
                        "gid": member.gid,
                        "uname": member.uname or None,
                        "gname": member.gname or None,
                        "member_type": member.type.decode("ascii", errors="replace") if isinstance(member.type, bytes) else str(member.type),
                        "nested_archive": None if (member.isdir() or not member.isfile()) else detect_nested_archive(member.name),
                    }
                )
            summary = analyze_entries(entries, limits)
            if truncated:
                summary["entry_count"] = len(members)
                summary["suspicious"] = True
                summary["findings"].append(
                    f"Only the first {len(listed)} of {len(members)} members were listed (archive_max_entries limit)."
                )
                result.warn(f"Archive contains {len(members)} members; listing capped at {len(listed)}.")
            # TAR doesn't store per-member compressed sizes, so compression ratio checks are limited.
            summary["compression_ratio_note"] = "TAR members do not record compressed sizes; ratio checks apply to extraction only where measurable."
            tree = build_tree(entries)
            tree_text = render_tree(tree)
            if any(e.get("is_symlink") or e.get("is_hardlink") or e.get("is_special") for e in entries):
                result.warn("Archive contains links or special files; they are listed but not extracted.")
            data: dict[str, Any] = {
                "format": "tar",
                "compression": compression,
                "entry_count_total": len(members),
                "listing_truncated": truncated,
                "entries": entries,
                "summary": summary,
                "tree": tree,
                "tree_text": tree_text,
                "limits": limits,
                "extraction_note": "Listing is read-only. Use the safe extraction action to materialise regular files only.",
            }
        result.data = data
        result.text = tree_text
        result.metadata = {
            "archive_format": "TAR",
            "compression": compression,
            "file_count": summary["file_count"],
            "directory_count": summary["directory_count"],
            "total_uncompressed_bytes": summary["total_uncompressed_bytes"],
            "nested_archives": len(summary["nested_archives"]),
            "suspicious_archive": summary["suspicious"],
        }
        return result

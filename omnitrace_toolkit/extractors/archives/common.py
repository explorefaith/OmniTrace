"""Shared archive inventory, safety analysis, tree rendering and safe extraction."""

from __future__ import annotations

import os
import stat
import time
from pathlib import Path, PurePosixPath
from typing import Any

from omnitrace_toolkit.core.file_detector import EXTENSION_FALLBACK, _extension_of
from omnitrace_toolkit.core.utils import human_size, safe_join

ARCHIVE_EXTENSIONS = {".zip", ".tar", ".gz", ".tgz", ".bz2", ".tbz2", ".xz", ".txz", ".zst", ".zstd", ".rar", ".7z", ".jar", ".war", ".apk", ".iso"}


def archive_limits(options: dict[str, Any] | None = None) -> dict[str, Any]:
    options = options or {}
    return {
        "max_entries": int(options.get("archive_max_entries", 10000) or 10000),
        "max_total_uncompressed_bytes": int(float(options.get("archive_max_total_uncompressed_mb", 512) or 512) * 1024 * 1024),
        "max_compression_ratio": float(options.get("archive_max_compression_ratio", 100) or 100),
        "allow_symlinks": bool(options.get("archive_allow_symlinks", False)),
    }


def detect_nested_archive(name: str) -> str | None:
    """Return a nested archive type if the filename looks like an archive."""
    lower = name.lower().rstrip("/")
    if not lower:
        return None
    for compound in (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst"):
        if lower.endswith(compound):
            return "tar"
    ext = _extension_of(Path(lower))
    if ext in ARCHIVE_EXTENSIONS:
        if ext in {".tgz", ".tbz2", ".txz"}:
            return "tar"
        if ext == ".gz":
            return "gzip"
        if ext == ".bz2":
            return "bzip2"
        if ext == ".xz":
            return "xz"
        if ext in {".zst", ".zstd"}:
            return "zstd"
        return ext.lstrip(".")
    return None


def analyze_entry_path(name: str) -> dict[str, Any]:
    """Check an archive member path for traversal/absolute-path risks."""
    normalized = name.replace("\\", "/")
    issues: list[str] = []
    if normalized.startswith("/"):
        issues.append("absolute path")
    if len(normalized) >= 2 and normalized[1] == ":" and normalized[0].isalpha():
        issues.append("Windows drive path")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        issues.append("parent-directory traversal")
    if "\x00" in name:
        issues.append("NUL byte in name")
    clean = "/".join(parts)
    return {"normalized": clean, "issues": issues, "safe": not issues}


def analyze_entries(entries: list[dict[str, Any]], limits: dict[str, Any] | None = None) -> dict[str, Any]:
    """Aggregate archive inventory into totals, findings and a folder tree."""
    limits = limits or {}
    max_entries = int(limits.get("max_entries", 10000))
    max_total = int(limits.get("max_total_uncompressed_bytes", 512 * 1024 * 1024))
    max_ratio = float(limits.get("max_compression_ratio", 100))

    file_entries = [e for e in entries if not e.get("is_dir")]
    dir_entries = [e for e in entries if e.get("is_dir")]
    total_uncompressed = sum(int(e.get("size") or 0) for e in file_entries)
    total_compressed = sum(int(e.get("compressed_size") or 0) for e in file_entries)
    ratio = round(total_uncompressed / total_compressed, 2) if total_compressed > 0 else None
    extension_counts: dict[str, int] = {}
    for entry in file_entries:
        suffix = PurePosixPath(str(entry.get("path", ""))).suffix.lower() or "(none)"
        extension_counts[suffix] = extension_counts.get(suffix, 0) + 1
    unsafe = [e for e in entries if e.get("path_issues")]
    unsafe_paths = [{"path": e.get("path"), "issues": e["path_issues"]} for e in unsafe][:500]
    symlinks = [e.get("path") for e in entries if e.get("is_symlink") or e.get("is_hardlink") or e.get("is_special")][:500]
    encrypted = [e.get("path") for e in file_entries if e.get("encrypted")][:500]
    nested = [{"path": e.get("path"), "type": e.get("nested_archive")} for e in entries if e.get("nested_archive")][:500]
    duplicates: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        path = str(entry.get("normalized_path") or entry.get("path") or "")
        if path in seen and path:
            duplicates.append(path)
        seen.add(path)
    largest = sorted(file_entries, key=lambda e: int(e.get("size") or 0), reverse=True)[:10]
    top_level: dict[str, dict[str, Any]] = {}
    for entry in entries:
        path = str(entry.get("normalized_path") or entry.get("path") or "").strip("/")
        if not path:
            continue
        top = path.split("/", 1)[0]
        bucket = top_level.setdefault(top, {"name": top, "files": 0, "directories": 0, "size_bytes": 0})
        if entry.get("is_dir"):
            bucket["directories"] += 1
        else:
            bucket["files"] += 1
            bucket["size_bytes"] += int(entry.get("size") or 0)

    findings: list[str] = []
    suspicious = False
    if unsafe:
        suspicious = True
        findings.append(f"{len(unsafe)} member path(s) contain traversal/absolute-path indicators; extraction will refuse them.")
    if symlinks:
        suspicious = True
        findings.append(f"{len(symlinks)} link/special member(s) detected; links are not extracted by default.")
    if encrypted:
        findings.append(f"{len(encrypted)} encrypted member(s) detected; passwords are not guessed or bypassed.")
    if nested:
        findings.append(f"{len(nested)} nested archive(s) detected (not recursively expanded during listing).")
    if len(entries) > max_entries:
        suspicious = True
        findings.append(f"Entry count {len(entries)} exceeds configured limit {max_entries} (potential archive bomb).")
    if total_uncompressed > max_total:
        suspicious = True
        findings.append(f"Total uncompressed size {human_size(total_uncompressed)} exceeds configured limit {human_size(max_total)} (potential archive bomb).")
    if ratio is not None and ratio > max_ratio and total_uncompressed > 10 * 1024 * 1024:
        suspicious = True
        findings.append(f"Compression ratio {ratio}:1 exceeds configured limit {max_ratio}:1 (potential archive bomb).")
    for entry in file_entries:
        entry_ratio = entry.get("compression_ratio")
        if isinstance(entry_ratio, (int, float)) and entry_ratio > max_ratio and int(entry.get("size") or 0) > 10 * 1024 * 1024:
            if f"High per-file compression ratio: {entry.get('path')}" not in findings:
                findings.append(f"High per-file compression ratio ({entry_ratio}:1): {entry.get('path')}")
                suspicious = True

    return {
        "entry_count": len(entries),
        "file_count": len(file_entries),
        "directory_count": len(dir_entries),
        "total_uncompressed_bytes": total_uncompressed,
        "total_uncompressed_human": human_size(total_uncompressed),
        "total_compressed_bytes": total_compressed,
        "total_compressed_human": human_size(total_compressed),
        "overall_compression_ratio": ratio,
        "extension_counts": dict(sorted(extension_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "largest_files": [
            {"path": e.get("path"), "size": e.get("size"), "size_human": human_size(e.get("size"))}
            for e in largest
        ],
        "top_level": sorted(top_level.values(), key=lambda x: x["name"])[:200],
        "unsafe_paths": unsafe_paths,
        "links_or_special": symlinks,
        "encrypted_members": encrypted,
        "nested_archives": nested,
        "duplicate_names": duplicates[:200],
        "findings": findings,
        "suspicious": suspicious,
    }


def build_tree(entries: list[dict[str, Any]], max_nodes: int = 3000) -> list[dict[str, Any]]:
    """Build a nested folder tree from archive entries (bounded)."""
    roots: list[dict[str, Any]] = []
    index: dict[str, dict[str, Any]] = {"": {"children": roots}}

    def get_dir(parts: list[str]) -> list[dict[str, Any]]:
        current_key = ""
        current_list = roots
        for part in parts:
            current_key = f"{current_key}/{part}" if current_key else part
            node = index.get(current_key)
            if node is None:
                node = {"name": part, "type": "directory", "children": [], "size": 0}
                index[current_key] = node
                current_list.append(node)
            current_list = node["children"]
        return current_list

    for entry in entries[:max_nodes]:
        raw = str(entry.get("normalized_path") or entry.get("path") or "").strip("/")
        if not raw:
            continue
        parts = [p for p in raw.split("/") if p not in ("", ".")]
        if not parts:
            continue
        if entry.get("is_dir"):
            get_dir(parts)
        else:
            parent = get_dir(parts[:-1])
            parent.append(
                {
                    "name": parts[-1],
                    "type": "file",
                    "size": int(entry.get("size") or 0),
                    "compressed_size": entry.get("compressed_size"),
                }
            )
    return roots


def render_tree(tree: list[dict[str, Any]], max_lines: int = 500) -> str:
    """Render a nested tree as ASCII lines (terminal-safe)."""
    lines: list[str] = []

    def walk(nodes: list[dict[str, Any]], prefix: str = "") -> None:
        if len(lines) >= max_lines:
            return
        for idx, node in enumerate(nodes):
            if len(lines) >= max_lines:
                break
            last = idx == len(nodes) - 1
            connector = "`-- " if last else "|-- "
            suffix = "/" if node["type"] == "directory" else f"  ({human_size(node.get('size'))})"
            lines.append(f"{prefix}{connector}{node['name']}{suffix}")
            if node["type"] == "directory":
                walk(node.get("children", []), prefix + ("    " if last else "|   "))

    walk(tree)
    if len(lines) >= max_lines:
        lines.append(f"... tree truncated at {max_lines} lines")
    return "\n".join(lines)


def _check_preflight(entries: list[dict[str, Any]], limits: dict[str, Any]) -> None:
    if len(entries) > limits["max_entries"]:
        raise ValueError(f"Archive has {len(entries)} entries, exceeding max_entries={limits['max_entries']}.")
    total = sum(int(e.get("size") or 0) for e in entries if not e.get("is_dir"))
    if total > limits["max_total_uncompressed_bytes"]:
        raise ValueError(
            f"Archive expands to {human_size(total)}, exceeding limit {human_size(limits['max_total_uncompressed_bytes'])}."
        )
    compressed = sum(int(e.get("compressed_size") or 0) for e in entries if not e.get("is_dir"))
    ratio = total / compressed if compressed > 0 else 0
    if ratio > limits["max_compression_ratio"] and total > 10 * 1024 * 1024:
        raise ValueError(f"Archive compression ratio {ratio:.1f}:1 exceeds limit {limits['max_compression_ratio']}:1.")
    unsafe = [e for e in entries if e.get("path_issues")]
    if unsafe:
        sample = ", ".join(str(e.get("path")) for e in unsafe[:3])
        raise ValueError(f"Unsafe archive member paths rejected ({len(unsafe)}): {sample}")


def safe_extract(path: str | Path, kind: str, output_dir: str | Path, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Safely extract a supported archive with traversal and bomb protection.

    Rules: output directory must be new or empty; existing files are never
    overwritten; symlinks/hardlinks/special files are skipped; encrypted members
    are skipped; size/entry/ratio limits are enforced before and during writes.
    """
    source = Path(path)
    root = Path(output_dir).expanduser().resolve()
    if root.exists():
        if not root.is_dir():
            raise FileExistsError(f"Extraction target is not a directory: {root}")
        if any(root.iterdir()):
            raise FileExistsError(f"Extraction directory must be empty to avoid overwriting files: {root}")
    else:
        root.mkdir(parents=True, exist_ok=False)
    limits = archive_limits(options)
    kind = kind.lower()
    if kind == "zip":
        return _extract_zip(source, root, limits)
    if kind == "tar":
        return _extract_tar(source, root, limits)
    if kind == "rar":
        return _extract_rar(source, root, limits)
    raise ValueError(f"Safe extraction is not implemented for archive type: {kind}")


def _write_stream(stream: Any, target: Path, max_bytes: int) -> int:
    written = 0
    with target.open("wb") as handle:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                raise ValueError(f"Member exceeded remaining extraction budget ({max_bytes} bytes)")
            handle.write(chunk)
    return written


def _extract_zip(source: Path, root: Path, limits: dict[str, Any]) -> dict[str, Any]:
    import zipfile

    extracted: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    with zipfile.ZipFile(source) as archive:
        infos = archive.infolist()
        entries = [
            {
                "path": info.filename,
                "normalized_path": analyze_entry_path(info.filename)["normalized"],
                "path_issues": analyze_entry_path(info.filename)["issues"],
                "is_dir": info.is_dir(),
                "size": info.file_size,
                "compressed_size": info.compress_size,
                "encrypted": bool(info.flag_bits & 0x1),
                "is_symlink": stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF),
            }
            for info in infos
        ]
        _check_preflight(entries, limits)
        remaining = limits["max_total_uncompressed_bytes"]
        for info, entry in zip(infos, entries):
            if entry["path_issues"]:
                skipped.append({"path": info.filename, "reason": "unsafe path"})
                continue
            if entry["encrypted"]:
                skipped.append({"path": info.filename, "reason": "encrypted member"})
                continue
            if entry["is_symlink"]:
                skipped.append({"path": info.filename, "reason": "symlink member"})
                continue
            try:
                target = safe_join(root, info.filename)
            except ValueError as exc:
                skipped.append({"path": info.filename, "reason": str(exc)})
                continue
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                skipped.append({"path": info.filename, "reason": "destination already exists"})
                continue
            try:
                with archive.open(info, "r") as stream:
                    written = _write_stream(stream, target, remaining)
            except Exception as exc:  # noqa: BLE001
                if target.exists():
                    try:
                        target.unlink()
                    except OSError:
                        pass
                skipped.append({"path": info.filename, "reason": f"{type(exc).__name__}: {exc}"})
                continue
            remaining -= written
            extracted.append({"path": info.filename, "output_path": str(target), "size_bytes": written})
    return {
        "archive": str(source.resolve()),
        "format": "zip",
        "output_dir": str(root),
        "extracted_count": len(extracted),
        "skipped_count": len(skipped),
        "extracted": extracted,
        "skipped": skipped,
        "note": "Extracted files are untrusted data and were not executed.",
    }


def _extract_tar(source: Path, root: Path, limits: dict[str, Any]) -> dict[str, Any]:
    import tarfile

    extracted: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    with tarfile.open(source, "r:*") as archive:
        members = archive.getmembers()
        entries = []
        for member in members:
            issues = analyze_entry_path(member.name)["issues"]
            entries.append(
                {
                    "path": member.name,
                    "normalized_path": analyze_entry_path(member.name)["normalized"],
                    "path_issues": issues,
                    "is_dir": member.isdir(),
                    "size": member.size,
                    "compressed_size": 0,
                    "encrypted": False,
                    "is_symlink": member.issym() or member.islnk(),
                }
            )
        # Compressed TAR ratio is unknown per-member; entry/size checks still apply.
        preflight = dict(limits)
        preflight["max_compression_ratio"] = float("inf")
        _check_preflight(entries, preflight)
        remaining = limits["max_total_uncompressed_bytes"]
        for member, entry in zip(members, entries):
            if entry["path_issues"]:
                skipped.append({"path": member.name, "reason": "unsafe path"})
                continue
            if member.issym() or member.islnk():
                skipped.append({"path": member.name, "reason": "link member (symlink/hardlink)"})
                continue
            if not (member.isfile() or member.isdir()):
                skipped.append({"path": member.name, "reason": "special file (device/FIFO) not extracted"})
                continue
            try:
                target = safe_join(root, member.name)
            except ValueError as exc:
                skipped.append({"path": member.name, "reason": str(exc)})
                continue
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                skipped.append({"path": member.name, "reason": "destination already exists"})
                continue
            stream = archive.extractfile(member)
            if stream is None:
                skipped.append({"path": member.name, "reason": "could not open member stream"})
                continue
            try:
                with stream:
                    written = _write_stream(stream, target, remaining)
            except Exception as exc:  # noqa: BLE001
                if target.exists():
                    try:
                        target.unlink()
                    except OSError:
                        pass
                skipped.append({"path": member.name, "reason": f"{type(exc).__name__}: {exc}"})
                continue
            remaining -= written
            extracted.append({"path": member.name, "output_path": str(target), "size_bytes": written})
    return {
        "archive": str(source.resolve()),
        "format": "tar",
        "output_dir": str(root),
        "extracted_count": len(extracted),
        "skipped_count": len(skipped),
        "extracted": extracted,
        "skipped": skipped,
        "note": "Extracted files are untrusted data and were not executed.",
    }


def _extract_rar(source: Path, root: Path, limits: dict[str, Any]) -> dict[str, Any]:
    import rarfile

    extracted: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    with rarfile.RarFile(source) as archive:
        infos = archive.infolist()
        entries = []
        for info in infos:
            issues = analyze_entry_path(info.filename)["issues"]
            entries.append(
                {
                    "path": info.filename,
                    "normalized_path": analyze_entry_path(info.filename)["normalized"],
                    "path_issues": issues,
                    "is_dir": info.isdir(),
                    "size": info.file_size,
                    "compressed_size": info.compress_size,
                    "encrypted": info.needs_password(),
                    "is_symlink": bool(getattr(info, "is_symlink", lambda: False)()),
                }
            )
        _check_preflight(entries, limits)
        remaining = limits["max_total_uncompressed_bytes"]
        for info, entry in zip(infos, entries):
            if entry["path_issues"]:
                skipped.append({"path": info.filename, "reason": "unsafe path"})
                continue
            if entry["encrypted"]:
                skipped.append({"path": info.filename, "reason": "encrypted member"})
                continue
            if entry["is_symlink"]:
                skipped.append({"path": info.filename, "reason": "symlink member"})
                continue
            try:
                target = safe_join(root, info.filename)
            except ValueError as exc:
                skipped.append({"path": info.filename, "reason": str(exc)})
                continue
            if info.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                skipped.append({"path": info.filename, "reason": "destination already exists"})
                continue
            try:
                with archive.open(info) as stream:
                    written = _write_stream(stream, target, remaining)
            except Exception as exc:  # noqa: BLE001
                if target.exists():
                    try:
                        target.unlink()
                    except OSError:
                        pass
                skipped.append({"path": info.filename, "reason": f"{type(exc).__name__}: {exc}"})
                continue
            remaining -= written
            extracted.append({"path": info.filename, "output_path": str(target), "size_bytes": written})
    return {
        "archive": str(source.resolve()),
        "format": "rar",
        "output_dir": str(root),
        "extracted_count": len(extracted),
        "skipped_count": len(skipped),
        "extracted": extracted,
        "skipped": skipped,
        "note": "Extracted files are untrusted data and were not executed.",
    }

"""Exact and perceptual duplicate detection."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Callable, Iterable

from omnitrace_toolkit.core.file_detector import detect_file
from omnitrace_toolkit.core.utils import human_size
from omnitrace_toolkit.tools.file_hash import compute_hash_dict

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".heic", ".heif", ".avif"}


def _iter_files(inputs: Iterable[str | Path], recursive: bool = True, include_hidden: bool = False) -> list[Path]:
    files: list[Path] = []
    seen: set[Path] = set()
    for raw in inputs:
        path = Path(raw).expanduser()
        if path.is_file():
            candidates = [path]
        elif path.is_dir():
            iterator = path.rglob("*") if recursive else path.glob("*")
            candidates = []
            for candidate in iterator:
                if not candidate.is_file():
                    continue
                if not include_hidden and any(part.startswith(".") for part in candidate.relative_to(path).parts):
                    continue
                candidates.append(candidate)
        else:
            continue
        for candidate in candidates:
            try:
                resolved = candidate.resolve()
            except OSError:
                continue
            if resolved not in seen:
                seen.add(resolved)
                files.append(candidate)
    return sorted(files, key=lambda p: str(p).lower())


def perceptual_hash(path: str | Path) -> str | None:
    """Compute a 64-bit difference hash (dHash) for an image, or None."""
    try:
        from PIL import Image

        from omnitrace_toolkit.extractors.images.common import open_image

        with open_image(path) as image:
            gray = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = list(gray.tobytes())
        bits = 0
        for row in range(8):
            for col in range(8):
                left = pixels[row * 9 + col]
                right = pixels[row * 9 + col + 1]
                bits = (bits << 1) | (1 if left > right else 0)
        return f"{bits:016x}"
    except Exception:  # noqa: BLE001
        return None


def hamming_distance(hash_a: str, hash_b: str) -> int:
    try:
        return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()
    except (TypeError, ValueError):
        return 64


def find_duplicates(
    inputs: Iterable[str | Path],
    *,
    recursive: bool = True,
    include_hidden: bool = False,
    include_images: bool = True,
    perceptual_threshold: int = 8,
    progress: Callable[[int, int, str], None] | None = None,
    max_perceptual_images: int = 2000,
) -> dict[str, Any]:
    """Find byte-identical files (size + SHA-256) and perceptually similar images."""
    files = _iter_files(inputs, recursive=recursive, include_hidden=include_hidden)
    errors: list[str] = []
    by_size: dict[int, list[Path]] = {}
    for path in files:
        try:
            size = path.stat().st_size
        except OSError as exc:
            errors.append(f"{path}: {exc}")
            continue
        by_size.setdefault(size, []).append(path)

    exact_groups: list[dict[str, Any]] = []
    checked = 0
    total_candidates = sum(len(group) for group in by_size.values() if len(group) > 1)
    for size, group in sorted(by_size.items()):
        if len(group) < 2:
            continue
        by_hash: dict[str, list[Path]] = {}
        for path in group:
            checked += 1
            if progress:
                progress(checked, max(total_candidates, 1), str(path))
            try:
                digest = compute_hash_dict(path, ["sha256"])["sha256"]
            except OSError as exc:
                errors.append(f"{path}: {exc}")
                continue
            by_hash.setdefault(digest, []).append(path)
        for digest, matches in by_hash.items():
            if len(matches) > 1:
                exact_groups.append(
                    {
                        "kind": "exact",
                        "sha256": digest,
                        "size_bytes": size,
                        "size_human": human_size(size),
                        "file_count": len(matches),
                        "wasted_bytes": size * (len(matches) - 1),
                        "wasted_human": human_size(size * (len(matches) - 1)),
                        "files": [str(p) for p in matches],
                    }
                )
    exact_groups.sort(key=lambda g: (-g["wasted_bytes"], g["files"][0]))

    similar_groups: list[dict[str, Any]] = []
    perceptual_notes: list[str] = []
    if include_images:
        image_files = [p for p in files if p.suffix.lower() in IMAGE_SUFFIXES]
        if len(image_files) > max_perceptual_images:
            perceptual_notes.append(
                f"Perceptual hashing limited to the first {max_perceptual_images} of {len(image_files)} images."
            )
            image_files = image_files[:max_perceptual_images]
        hashes: list[tuple[Path, str]] = []
        for path in image_files:
            digest = perceptual_hash(path)
            if digest:
                hashes.append((path, digest))
        # Union-find over images within the Hamming threshold.
        parent = list(range(len(hashes)))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        threshold = max(0, min(int(perceptual_threshold), 64))
        for i in range(len(hashes)):
            for j in range(i + 1, len(hashes)):
                if hamming_distance(hashes[i][1], hashes[j][1]) <= threshold:
                    union(i, j)
        clusters: dict[int, list[int]] = {}
        for index in range(len(hashes)):
            clusters.setdefault(find(index), []).append(index)
        for indices in clusters.values():
            if len(indices) > 1:
                members = [hashes[i] for i in indices]
                distances = []
                for a in range(len(members)):
                    for b in range(a + 1, len(members)):
                        distances.append(hamming_distance(members[a][1], members[b][1]))
                similar_groups.append(
                    {
                        "kind": "perceptual",
                        "threshold_hamming": threshold,
                        "max_pairwise_distance": max(distances) if distances else 0,
                        "file_count": len(members),
                        "files": [str(p) for p, _ in members],
                        "perceptual_hashes": {str(p): h for p, h in members},
                        "note": "Perceptual similarity is an approximate visual observation, not proof of identical bytes.",
                    }
                )
        similar_groups.sort(key=lambda g: -g["file_count"])
    else:
        perceptual_notes.append("Perceptual image comparison disabled.")

    total_wasted = sum(g["wasted_bytes"] for g in exact_groups)
    return {
        "scanned_files": len(files),
        "files_hashed_for_duplicates": checked,
        "exact_groups": exact_groups,
        "exact_duplicate_groups": len(exact_groups),
        "exact_duplicate_files": sum(g["file_count"] - 1 for g in exact_groups),
        "wasted_bytes": total_wasted,
        "wasted_human": human_size(total_wasted),
        "similar_image_groups": similar_groups,
        "similar_group_count": len(similar_groups),
        "perceptual_threshold": perceptual_threshold,
        "errors": errors,
        "notes": perceptual_notes + [
            "Exact duplicates are established by identical size and SHA-256 digest.",
            "Perceptual groups use a 64-bit dHash and Hamming distance; verify visually before relying on them.",
        ],
    }


def detect_extension_mismatch(path: str | Path) -> dict[str, Any]:
    """Convenience wrapper returning signature/extension agreement facts."""
    info = detect_file(path)
    return {
        "path": str(Path(path).resolve()),
        "detected_kind": info.kind,
        "category": info.category,
        "description": info.description,
        "mime_type": info.mime_type,
        "signature": info.signature,
        "signature_hex": info.signature_hex,
        "detected_by": info.detected_by,
        "confidence": info.confidence,
        "expected_extensions": info.expected_extensions,
        "extension_matches": info.extension_matches,
        "mismatch": info.extension_matches is False,
        "notes": info.notes,
    }
